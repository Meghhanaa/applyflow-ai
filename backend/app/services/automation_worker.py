from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.models.automation import AutomationConfig, AutomationTask
from app.models.job import JobPosting
from app.models.user import User
from app.services.application_engine import process_job_application_pipeline
from app.services.job_discovery import run_job_discovery
from app.services.profile_service import get_or_create_profile

logger = logging.getLogger("applyflow.worker")


class ResumableAutomationWorker:
    """
    Persistent, crash-resumable background worker backed by AutomationTask rows.
    On startup, any tasks left in RUNNING state from an unexpected crash are
    automatically reset to QUEUED so they resume cleanly from their checkpoint.
    """

    def __init__(self, base_url: str = "http://127.0.0.1:8000"):
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task | None = None
        self.base_url = base_url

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
        while not self._stop_event.is_set():
            try:
                processed = await self.run_one_pending_task()
                if not processed:
                    await asyncio.sleep(2.0)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.exception("Worker loop error: %s", exc)
                await asyncio.sleep(3.0)

    async def run_one_pending_task(self) -> bool:
        db: Session = SessionLocal()
        try:
            now = datetime.now(timezone.utc)
            task = (
                db.query(AutomationTask)
                .filter(
                    AutomationTask.status == "QUEUED",
                    (AutomationTask.next_retry_at.is_(None) | (AutomationTask.next_retry_at <= now)),
                )
                .order_by(AutomationTask.created_at.asc())
                .first()
            )
            if not task:
                return False

            task.status = "RUNNING"
            task.attempts += 1
            task.heartbeat_at = now
            db.commit()

            try:
                await self._execute_task(db, task)
                task.status = "COMPLETED"
                task.current_step = "DONE"
                task.error_message = None
                db.commit()
            except Exception as exc:
                if task.attempts < task.max_attempts:
                    backoff = 10 * (2 ** (task.attempts - 1))
                    task.status = "QUEUED"
                    task.next_retry_at = datetime.now(timezone.utc) + timedelta(seconds=backoff)
                    task.error_message = f"Attempt {task.attempts} failed ({exc}); retrying in {backoff}s."
                else:
                    task.status = "FAILED"
                    task.error_message = str(exc)
                db.commit()
            return True
        finally:
            db.close()

    async def _execute_task(self, db: Session, task: AutomationTask) -> None:
        user = db.query(User).filter(User.id == task.user_id).first()
        if not user:
            raise ValueError("Task user not found")
        profile = get_or_create_profile(db, user)
        payload = task.payload_json or {}

        if task.task_type == "DISCOVER":
            task.current_step = "DISCOVERING_JOBS"
            db.commit()
            config = db.query(AutomationConfig).filter(AutomationConfig.user_id == user.id).first()
            res = await run_job_discovery(
                db=db,
                user=user,
                profile=profile,
                platforms=payload.get("platforms") or (config.target_platforms_json if config else ["remotive", "sandbox_ats"]),
                keywords=payload.get("keywords") or (config.search_keywords_json if config else []),
                target_companies=payload.get("target_companies") or (config.target_companies_json if config else []),
                base_url=payload.get("base_url") or self.base_url,
            )
            task.checkpoint_json = res

            # Automatically enqueue PROCESS_JOB for eligible newly discovered jobs
            min_score = config.min_match_score if config else 65
            for jid in res.get("created_job_ids", []):
                job = db.query(JobPosting).filter(JobPosting.id == jid).first()
                if job and job.match and job.match.eligibility_passed and job.match.overall_score >= min_score:
                    if config and config.auto_apply_excellent_only and job.match.classification != "EXCELLENT_MATCH":
                        continue
                    db.add(
                        AutomationTask(
                            user_id=user.id,
                            task_type="PROCESS_JOB",
                            payload_json={"job_id": jid},
                        )
                    )
            db.commit()

        elif task.task_type in ("PROCESS_JOB", "SUBMIT_APPLICATION"):
            job_id = payload.get("job_id")
            job = db.query(JobPosting).filter(JobPosting.id == job_id, JobPosting.user_id == user.id).first()
            if not job:
                raise ValueError(f"Job {job_id} not found")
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
            db.commit()
        else:
            raise ValueError(f"Unknown task_type: {task.task_type}")


automation_worker = ResumableAutomationWorker()

