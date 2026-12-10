from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models.agent import record_activity
from app.models.application import JobApplication
from app.models.automation import AutomationConfig, AutomationTask
from app.models.job import JobPosting
from app.models.user import User
from app.services.application_engine import process_job_application_pipeline
from app.services.job_discovery import run_job_discovery
from app.services.profile_service import get_or_create_profile

logger = logging.getLogger("applyflow.worker")

# Higher runs first.
TASK_PRIORITY = {
    "SUBMIT_APPLICATION": 90,
    "PROCESS_JOB": 70,
    "DISCOVER": 50,
    "CHECK_LIVENESS": 20,
}
SCHEDULER_INTERVAL_S = 30.0
LIVENESS_BATCH = 25
LIVENESS_RECHECK_HOURS = 24


class DeferTask(Exception):
    """Raised to postpone a task without counting it as a failed attempt."""

    def __init__(self, until: datetime, reason: str):
        super().__init__(reason)
        self.until = until
        self.reason = reason


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def enqueue_task(
    db: Session,
    user_id: str,
    task_type: str,
    payload: dict[str, Any] | None = None,
    *,
    priority: int | None = None,
    idempotency_key: str | None = None,
) -> tuple[AutomationTask, bool]:
    """Queues a task unless one with the same idempotency key already exists.

    Returns (task, created). Caller commits.
    """
    if idempotency_key:
        existing = (
            db.query(AutomationTask)
            .filter(AutomationTask.user_id == user_id, AutomationTask.idempotency_key == idempotency_key)
            .filter(AutomationTask.status.notin_(("FAILED", "CANCELLED")))
            .first()
        )
        if existing:
            return existing, False
    task = AutomationTask(
        user_id=user_id,
        task_type=task_type,
        payload_json=payload or {},
        status="QUEUED",
        current_step="QUEUED",
        priority=priority if priority is not None else TASK_PRIORITY.get(task_type, 50),
        idempotency_key=idempotency_key,
    )
    db.add(task)
    db.flush()
    return task, True


class ResumableAutomationWorker:
    """
    Persistent, crash-resumable background worker backed by AutomationTask rows.

    - Tasks run highest priority first; tasks for users whose agent is PAUSED/STOPPED are skipped.
    - Claiming is an atomic QUEUED→RUNNING update, so two worker processes never run the same task.
    - Failures retry with exponential backoff; DeferTask postpones without consuming an attempt.
    - On startup, tasks left RUNNING by a crash are re-queued and resume from their checkpoint.
    - A scheduler tick enqueues periodic discovery and liveness checks (idempotent per window).
    """

    def __init__(self, base_url: str = "http://127.0.0.1:8000"):
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task | None = None
        self.base_url = base_url
        self._last_scheduler_tick = 0.0
        self.scheduler_enabled = os.getenv("KARYNTRA_DISABLE_SCHEDULER", "0") != "1"

    def recover_interrupted_tasks(self) -> int:
        db = SessionLocal()
        try:
            interrupted = db.query(AutomationTask).filter(AutomationTask.status == "RUNNING").all()
            for t in interrupted:
                t.status = "QUEUED"
                t.error_message = "Recovered after server restart; resuming from last checkpoint."
            db.commit()
            return len(interrupted)
        finally:
            db.close()

    def start(self) -> None:
        recovered = self.recover_interrupted_tasks()
        if recovered:
            logger.info("Recovered %d interrupted automation tasks.", recovered)
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _loop(self) -> None:
        loop = asyncio.get_running_loop()
        while not self._stop_event.is_set():
            try:
                if self.scheduler_enabled and loop.time() - self._last_scheduler_tick >= SCHEDULER_INTERVAL_S:
                    self._last_scheduler_tick = loop.time()
                    self.scheduler_tick()
                processed = await self.run_one_pending_task()
                if not processed:
                    await asyncio.sleep(2.0)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.exception("Worker loop error: %s", exc)
                await asyncio.sleep(3.0)

    # ------------------------------------------------------------------ scheduler

    def scheduler_tick(self, now: datetime | None = None) -> int:
        """Enqueues due DISCOVER and CHECK_LIVENESS tasks. Returns number of tasks created."""
        now = now or datetime.now(timezone.utc)
        created = 0
        db = SessionLocal()
        try:
            configs = (
                db.query(AutomationConfig)
                .filter(
                    AutomationConfig.enabled.is_(True),
                    AutomationConfig.agent_state == "RUNNING",
                    AutomationConfig.discovery_interval_minutes > 0,
                )
                .all()
            )
            for cfg in configs:
                interval = timedelta(minutes=max(15, cfg.discovery_interval_minutes))
                last = _utc(cfg.last_discovery_at)
                if last is None or now - last >= interval:
                    window = int(now.timestamp() // interval.total_seconds())
                    _, was_created = enqueue_task(
                        db,
                        cfg.user_id,
                        "DISCOVER",
                        {
                            "platforms": cfg.target_platforms_json,
                            "keywords": cfg.search_keywords_json,
                            "target_companies": cfg.target_companies_json,
                            "base_url": self.base_url,
                            "scheduled": True,
                        },
                        idempotency_key=f"discover:{cfg.user_id}:{window}",
                    )
                    if was_created:
                        created += 1
                        cfg.last_discovery_at = now
                        record_activity(db, cfg.user_id, "SCHEDULER", "Scheduled discovery cycle queued.")
                _, liv_created = enqueue_task(
                    db, cfg.user_id, "CHECK_LIVENESS", {}, idempotency_key=f"liveness:{cfg.user_id}:{now.date().isoformat()}"
                )
                created += int(liv_created)
            db.commit()
            return created
        finally:
            db.close()

    # ------------------------------------------------------------------ execution

    def _claim_next(self, db: Session) -> AutomationTask | None:
        now = datetime.now(timezone.utc)
        blocked_users = select(AutomationConfig.user_id).where(AutomationConfig.agent_state != "RUNNING")
        candidates = (
            db.query(AutomationTask.id)
            .filter(
                AutomationTask.status == "QUEUED",
                or_(AutomationTask.next_retry_at.is_(None), AutomationTask.next_retry_at <= now),
                AutomationTask.user_id.notin_(blocked_users),
            )
            .order_by(AutomationTask.priority.desc(), AutomationTask.created_at.asc())
            .limit(5)
            .all()
        )
        for (task_id,) in candidates:
            res = db.execute(
                update(AutomationTask)
                .where(AutomationTask.id == task_id, AutomationTask.status == "QUEUED")
                .values(status="RUNNING", attempts=AutomationTask.attempts + 1, heartbeat_at=now)
            )
            db.commit()
            if res.rowcount == 1:
                return db.query(AutomationTask).filter(AutomationTask.id == task_id).first()
        return None

    async def run_one_pending_task(self) -> bool:
        db: Session = SessionLocal()
        try:
            task = self._claim_next(db)
            if not task:
                return False
            try:
                await self._execute_task(db, task)
                task.status = "COMPLETED"
                task.current_step = "DONE"
                task.error_message = None
                db.commit()
            except DeferTask as d:
                db.rollback()
                task.status = "QUEUED"
                task.attempts = max(0, task.attempts - 1)
                task.next_retry_at = d.until
                task.error_message = f"Deferred: {d.reason}"
                record_activity(db, task.user_id, "SCHEDULER", f"{task.task_type} deferred: {d.reason}", task_id=task.id)
                db.commit()
            except Exception as exc:
                db.rollback()
                if task.attempts < task.max_attempts:
                    backoff = 10 * (2 ** (task.attempts - 1))
                    task.status = "QUEUED"
                    task.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=backoff)
                    task.error_message = f"Attempt {task.attempts} failed ({exc}); retrying in {backoff}s."
                else:
                    task.status = "FAILED"
                    task.error_message = str(exc)
                record_activity(
                    db,
                    task.user_id,
                    "SCHEDULER",
                    f"{task.task_type} attempt {task.attempts} failed: {str(exc)[:300]}",
                    level="ERROR" if task.status == "FAILED" else "WARN",
                    task_id=task.id,
                )
                db.commit()
            return True
        finally:
            db.close()

    def _enforce_daily_cap(self, db: Session, user: User, config: AutomationConfig | None, mode: str) -> None:
        if not config or mode != "FULL_AUTO":
            return
        now = datetime.now(timezone.utc)
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        submitted_today = (
            db.query(JobApplication)
            .filter(JobApplication.user_id == user.id, JobApplication.applied_at >= day_start)
            .count()
        )
        if submitted_today >= config.max_daily_applications:
            raise DeferTask(
                day_start + timedelta(days=1, minutes=5),
                f"Daily application limit reached ({submitted_today}/{config.max_daily_applications}).",
            )

    async def _execute_task(self, db: Session, task: AutomationTask) -> None:
        user = db.query(User).filter(User.id == task.user_id).first()
        if not user:
            raise ValueError("Task user not found")
        profile = get_or_create_profile(db, user)
        payload = task.payload_json or {}
        config = db.query(AutomationConfig).filter(AutomationConfig.user_id == user.id).first()

        if task.task_type == "DISCOVER":
            task.current_step = "DISCOVERING_JOBS"
            db.commit()
            res = await run_job_discovery(
                db=db,
                user=user,
                profile=profile,
                platforms=payload.get("platforms") or (config.target_platforms_json if config else ["remotive", "sandbox_ats"]),
                keywords=payload.get("keywords") or (config.search_keywords_json if config else []),
                target_companies=payload.get("target_companies") or (config.target_companies_json if config else []),
                base_url=payload.get("base_url") or self.base_url,
                filters=(config.discovery_filters_json if config else None),
                task_id=task.id,
            )
            task.checkpoint_json = res

            # Enqueue PROCESS_JOB for eligible, non-suspicious, live jobs (idempotent per job)
            min_score = config.min_match_score if config else 65
            queued = 0
            for jid in res.get("created_job_ids", []):
                job = db.query(JobPosting).filter(JobPosting.id == jid).first()
                if not job or not job.match or job.is_expired or job.is_suspicious:
                    continue
                if not job.match.eligibility_passed or job.match.overall_score < min_score:
                    continue
                if config and config.auto_apply_excellent_only and job.match.classification != "EXCELLENT_MATCH":
                    continue
                _, created = enqueue_task(db, user.id, "PROCESS_JOB", {"job_id": jid}, idempotency_key=f"process:{jid}")
                queued += int(created)
            if queued:
                record_activity(db, user.id, "DISCOVERY", f"Queued {queued} eligible job(s) for resume tailoring and application.", task_id=task.id)
            db.commit()

        elif task.task_type in ("PROCESS_JOB", "SUBMIT_APPLICATION"):
            job_id = payload.get("job_id")
            job = db.query(JobPosting).filter(JobPosting.id == job_id, JobPosting.user_id == user.id).first()
            if not job:
                raise ValueError(f"Job {job_id} not found")
            mode = payload.get("mode_override") or (config.mode if config else "REVIEW_BEFORE_APPLY")
            if task.task_type == "PROCESS_JOB":
                self._enforce_daily_cap(db, user, config, mode)
            task.current_step = "RUNNING_APPLICATION_PIPELINE"
            db.commit()
            app = await process_job_application_pipeline(
                db=db,
                user=user,
                profile=profile,
                job=job,
                mode_override=payload.get("mode_override"),
                user_overrides=payload.get("user_overrides"),
                force_submit=(task.task_type == "SUBMIT_APPLICATION"),
            )
            task.checkpoint_json = {"application_id": app.id, "application_status": app.status}
            record_activity(
                db,
                user.id,
                "APPLICATION",
                f"{job.title} at {job.company}: {app.status.replace('_', ' ').lower()}.",
                level="WARN" if app.status in ("FAILED", "SUBMISSION_UNCONFIRMED", "PAUSED_CAPTCHA", "NEEDS_USER_INPUT") else "INFO",
                task_id=task.id,
                entity_type="application",
                entity_id=app.id,
            )
            db.commit()

        elif task.task_type == "CHECK_LIVENESS":
            await self._run_liveness(db, user, task)
        else:
            raise ValueError(f"Unknown task_type: {task.task_type}")

    async def _run_liveness(self, db: Session, user: User, task: AutomationTask) -> None:
        from app.services.job_url_intelligence import check_job_liveness

        task.current_step = "CHECKING_JOB_LIVENESS"
        db.commit()
        cutoff = datetime.now(timezone.utc) - timedelta(hours=LIVENESS_RECHECK_HOURS)
        applied_ids = select(JobApplication.job_id).where(
            JobApplication.user_id == user.id, JobApplication.status.in_(("SUBMITTED", "SHORTLISTED", "INTERVIEW", "OFFER", "REJECTED"))
        )
        jobs = (
            db.query(JobPosting)
            .filter(
                JobPosting.user_id == user.id,
                JobPosting.is_expired.is_(False),
                JobPosting.source_platform != "sandbox_ats",
                JobPosting.id.notin_(applied_ids),
                or_(JobPosting.last_checked_at.is_(None), JobPosting.last_checked_at < cutoff),
            )
            .order_by(JobPosting.created_at.desc())
            .limit(LIVENESS_BATCH)
            .all()
        )
        expired = 0
        results: dict[str, str] = {}
        for job in jobs:
            url = job.source_url or job.apply_url
            if not url or not url.startswith("http"):
                continue
            res = await check_job_liveness(url)
            job.last_checked_at = datetime.now(timezone.utc)
            results[job.id] = res.status
            if res.status == "EXPIRED":
                job.is_expired = True
                expired += 1
                if job.match:
                    job.match.eligibility_passed = False
                    job.match.eligibility_gaps_json = [*(job.match.eligibility_gaps_json or []), f"Job posting appears to be expired: {res.reason}"]
                record_activity(db, user.id, "LIVENESS", f"Marked expired: {job.title} at {job.company} ({res.reason})", entity_type="job", entity_id=job.id)
            db.commit()
        task.checkpoint_json = {"checked": len(results), "expired": expired}
        db.commit()


automation_worker = ResumableAutomationWorker()
