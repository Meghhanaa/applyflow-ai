"""Autonomous Agent Control Center API: state, schedule, filters, monitored sources, activity feed."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, log_audit
from app.db.session import get_db
from app.models.agent import AgentActivity, MonitoredSource, record_activity
from app.models.automation import AutomationConfig, AutomationTask
from app.models.user import User
from app.services.automation_worker import enqueue_task
from app.services.discovery_intelligence import EXPERIENCE_LEVELS, DiscoveryFilters, generate_search_queries
from app.services.job_url_intelligence import UnsafeUrlError, assert_public_http_url
from app.services.profile_service import get_or_create_profile

router = APIRouter(prefix="/agent", tags=["agent"])

SOURCE_KINDS = {"greenhouse", "lever", "ashby", "smartrecruiters", "workable", "rss", "career_page"}
URL_KINDS = {"rss", "career_page"}


def _config(db: Session, user: User) -> AutomationConfig:
    cfg = db.query(AutomationConfig).filter(AutomationConfig.user_id == user.id).first()
    if not cfg:
        cfg = AutomationConfig(user_id=user.id)
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


def _status_payload(db: Session, user: User, cfg: AutomationConfig) -> dict:
    counts = (
        db.query(AutomationTask.status, AutomationTask.task_type, func.count())
        .filter(AutomationTask.user_id == user.id)
        .group_by(AutomationTask.status, AutomationTask.task_type)
        .all()
    )
    queue: dict[str, dict[str, int]] = {}
    for status, ttype, n in counts:
        queue.setdefault(status, {})[ttype] = n
    running = (
        db.query(AutomationTask)
        .filter(AutomationTask.user_id == user.id, AutomationTask.status == "RUNNING")
        .order_by(AutomationTask.updated_at.desc())
        .first()
    )
    return {
        "agent_state": cfg.agent_state,
        "mode": cfg.mode,
        "enabled": cfg.enabled,
        "discovery_interval_minutes": cfg.discovery_interval_minutes,
        "last_discovery_at": cfg.last_discovery_at.isoformat() if cfg.last_discovery_at else None,
        "filters": DiscoveryFilters.from_json(cfg.discovery_filters_json).to_json(),
        "max_daily_applications": cfg.max_daily_applications,
        "queue": queue,
        "current_task": None
        if not running
        else {"id": running.id, "task_type": running.task_type, "current_step": running.current_step, "attempts": running.attempts},
        "monitored_sources": db.query(MonitoredSource).filter(MonitoredSource.user_id == user.id).count(),
    }


@router.get("/status")
def agent_status(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _status_payload(db, user, _config(db, user))


def _set_state(db: Session, user: User, state: str, request: Request) -> dict:
    cfg = _config(db, user)
    previous = cfg.agent_state
    cfg.agent_state = state
    cancelled = 0
    if state == "STOPPED":
        queued = db.query(AutomationTask).filter(AutomationTask.user_id == user.id, AutomationTask.status == "QUEUED").all()
        for t in queued:
            t.status = "CANCELLED"
            t.error_message = "Cancelled because the agent was stopped."
        cancelled = len(queued)
    msg = f"Agent {state.lower()} (was {previous.lower()})." + (f" Cancelled {cancelled} queued task(s)." if cancelled else "")
    record_activity(db, user.id, "AGENT_CONTROL", msg)
    log_audit(db, user.id, f"AGENT_{state}", "automation_config", cfg.id, {"previous": previous, "cancelled": cancelled},
              request.client.host if request.client else None)
    db.commit()
    db.refresh(cfg)
    return _status_payload(db, user, cfg)


@router.post("/pause")
def pause_agent(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Queued work is kept but not started. A task already running finishes its current step."""
    return _set_state(db, user, "PAUSED", request)


@router.post("/resume")
def resume_agent(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _set_state(db, user, "RUNNING", request)


@router.post("/stop")
def stop_agent(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Cancels all queued tasks and disables scheduling until resumed."""
    return _set_state(db, user, "STOPPED", request)


class ScheduleUpdate(BaseModel):
    discovery_interval_minutes: int | None = Field(default=None, ge=0, le=10080)
    filters: dict | None = None


@router.put("/schedule")
def update_schedule(payload: ScheduleUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    cfg = _config(db, user)
    if payload.discovery_interval_minutes is not None:
        if 0 < payload.discovery_interval_minutes < 15:
            raise HTTPException(status_code=400, detail="Minimum discovery interval is 15 minutes (or 0 to disable).")
        cfg.discovery_interval_minutes = payload.discovery_interval_minutes
    if payload.filters is not None:
        f = DiscoveryFilters.from_json(payload.filters)
        bad = [lvl for lvl in f.experience_levels if lvl not in EXPERIENCE_LEVELS]
        if bad:
            raise HTTPException(status_code=400, detail=f"Unknown experience levels {bad}. Use {list(EXPERIENCE_LEVELS)}.")
        cfg.discovery_filters_json = f.to_json()
    interval = cfg.discovery_interval_minutes
    schedule_text = f"discovery every {interval} min" if interval else "scheduled discovery off"
    record_activity(db, user.id, "AGENT_CONTROL", f"Schedule updated: {schedule_text}.",
                    details={"filters": cfg.discovery_filters_json})
    db.commit()
    db.refresh(cfg)
    return _status_payload(db, user, cfg)


@router.get("/query-suggestions")
def query_suggestions(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    return {"queries": generate_search_queries(profile)}


@router.get("/activity")
def activity_feed(
    limit: int = Query(default=50, ge=1, le=500),
    category: str | None = Query(default=None),
    before: datetime | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(AgentActivity).filter(AgentActivity.user_id == user.id)
    if category:
        q = q.filter(AgentActivity.category == category.upper())
    if before:
        q = q.filter(AgentActivity.created_at < before)
    rows = q.order_by(AgentActivity.created_at.desc()).limit(limit).all()
    return {
        "activities": [
            {
                "id": r.id,
                "category": r.category,
                "level": r.level,
                "message": r.message,
                "details": r.details_json,
                "task_id": r.task_id,
                "entity_type": r.entity_type,
                "entity_id": r.entity_id,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    }


class SourceCreate(BaseModel):
    kind: str
    identifier: str = Field(min_length=1, max_length=512)
    label: str | None = None


def _serialize_source(s: MonitoredSource) -> dict:
    return {
        "id": s.id,
        "kind": s.kind,
        "identifier": s.identifier,
        "label": s.label,
        "enabled": s.enabled,
        "last_checked_at": s.last_checked_at.isoformat() if s.last_checked_at else None,
        "last_status": s.last_status,
        "last_error": s.last_error,
        "last_found_count": s.last_found_count,
        "consecutive_failures": s.consecutive_failures,
    }


@router.get("/sources")
def list_sources(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(MonitoredSource).filter(MonitoredSource.user_id == user.id).order_by(MonitoredSource.created_at.asc()).all()
    return {"sources": [_serialize_source(s) for s in rows]}


@router.post("/sources", status_code=201)
def add_source(payload: SourceCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    kind = payload.kind.strip().lower()
    if kind not in SOURCE_KINDS:
        raise HTTPException(status_code=400, detail=f"Unknown source kind. Use one of {sorted(SOURCE_KINDS)}.")
    ident = payload.identifier.strip()
    if kind in URL_KINDS:
        try:
            assert_public_http_url(ident)
        except UnsafeUrlError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
    else:
        ident = ident.lower() if kind in ("greenhouse", "lever", "workable") else ident
        if not ident.replace("-", "").replace("_", "").replace(".", "").isalnum():
            raise HTTPException(status_code=400, detail="Board identifier must be the company slug, e.g. 'stripe' (not a URL).")
    existing = (
        db.query(MonitoredSource)
        .filter(MonitoredSource.user_id == user.id, MonitoredSource.kind == kind, MonitoredSource.identifier == ident)
        .first()
    )
    if existing:
        return _serialize_source(existing)
    src = MonitoredSource(user_id=user.id, kind=kind, identifier=ident, label=payload.label)
    db.add(src)
    record_activity(db, user.id, "AGENT_CONTROL", f"Now monitoring {kind}: {ident}.")
    db.commit()
    db.refresh(src)
    return _serialize_source(src)


class SourceUpdate(BaseModel):
    enabled: bool | None = None
    label: str | None = None


@router.patch("/sources/{source_id}")
def update_source(source_id: str, payload: SourceUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    src = db.query(MonitoredSource).filter(MonitoredSource.id == source_id, MonitoredSource.user_id == user.id).first()
    if not src:
        raise HTTPException(status_code=404, detail="Source not found")
    if payload.enabled is not None:
        src.enabled = payload.enabled
    if payload.label is not None:
        src.label = payload.label
    db.commit()
    db.refresh(src)
    return _serialize_source(src)


@router.delete("/sources/{source_id}", status_code=204)
def delete_source(source_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    src = db.query(MonitoredSource).filter(MonitoredSource.id == source_id, MonitoredSource.user_id == user.id).first()
    if not src:
        raise HTTPException(status_code=404, detail="Source not found")
    db.delete(src)
    db.commit()
    return None


@router.post("/liveness/run")
def run_liveness_now(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    task, created = enqueue_task(
        db, user.id, "CHECK_LIVENESS", {}, idempotency_key=f"liveness:{user.id}:manual:{datetime.now(timezone.utc):%Y%m%d%H%M}"
    )
    db.commit()
    return {"task_id": task.id, "status": task.status, "created": created}
