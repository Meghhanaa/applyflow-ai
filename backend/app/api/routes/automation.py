from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, log_audit
from app.db.session import get_db
from app.models.automation import AutomationConfig, AutomationTask
from app.models.user import User

router = APIRouter(prefix="/automation", tags=["automation"])

VALID_MODES = {"FULL_AUTO", "REVIEW_BEFORE_APPLY", "DISCOVERY_ONLY"}


class AutomationConfigUpdate(BaseModel):
    mode: str | None = None
    min_match_score: int | None = Field(default=None, ge=0, le=100)
    auto_apply_excellent_only: bool | None = None
    max_daily_applications: int | None = Field(default=None, ge=1, le=100)
    target_platforms: list[str] | None = None
    target_companies: list[str] | None = None
    search_keywords: list[str] | None = None
    enabled: bool | None = None


class TriggerPipelineRequest(BaseModel):
    platforms: list[str] | None = None
    keywords: list[str] | None = None
    target_companies: list[str] | None = None


def _get_or_create_config(db: Session, user: User) -> AutomationConfig:
    cfg = db.query(AutomationConfig).filter(AutomationConfig.user_id == user.id).first()
    if not cfg:
        cfg = AutomationConfig(user_id=user.id)
        db.add(cfg)
        db.commit()
        db.refresh(cfg)
    return cfg


def _serialize_config(cfg: AutomationConfig) -> dict:
    return {
        "mode": cfg.mode,
        "min_match_score": cfg.min_match_score,
        "auto_apply_excellent_only": cfg.auto_apply_excellent_only,
        "max_daily_applications": cfg.max_daily_applications,
        "target_platforms": cfg.target_platforms_json,
        "target_companies": cfg.target_companies_json,
        "search_keywords": cfg.search_keywords_json,
        "enabled": cfg.enabled,
        "updated_at": cfg.updated_at.isoformat() if cfg.updated_at else None,
    }


@router.get("/config")
def get_automation_config(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _serialize_config(_get_or_create_config(db, user))


@router.put("/config")
def update_automation_config(
    payload: AutomationConfigUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    cfg = _get_or_create_config(db, user)
    if payload.mode is not None:
        if payload.mode not in VALID_MODES:
            raise HTTPException(status_code=400, detail=f"Invalid mode. Choose from {sorted(VALID_MODES)}")
        cfg.mode = payload.mode
    if payload.min_match_score is not None:
        cfg.min_match_score = payload.min_match_score
    if payload.auto_apply_excellent_only is not None:
        cfg.auto_apply_excellent_only = payload.auto_apply_excellent_only
    if payload.max_daily_applications is not None:
        cfg.max_daily_applications = payload.max_daily_applications
    if payload.target_platforms is not None:
        cfg.target_platforms_json = payload.target_platforms
    if payload.target_companies is not None:
        cfg.target_companies_json = payload.target_companies
    if payload.search_keywords is not None:
        cfg.search_keywords_json = payload.search_keywords
    if payload.enabled is not None:
        cfg.enabled = payload.enabled

    log_audit(db, user.id, "AUTOMATION_CONFIG_UPDATED", "automation_config", cfg.id, {"mode": cfg.mode})
    db.commit()
    db.refresh(cfg)
    return _serialize_config(cfg)


@router.post("/run-cycle")
def trigger_automation_cycle(
    payload: TriggerPipelineRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    cfg = _get_or_create_config(db, user)
    base_url = str(request.base_url).rstrip("/")
    task = AutomationTask(
        user_id=user.id,
        task_type="DISCOVER",
        payload_json={
            "platforms": payload.platforms or cfg.target_platforms_json,
            "keywords": payload.keywords or cfg.search_keywords_json,
            "target_companies": payload.target_companies or cfg.target_companies_json,
            "base_url": base_url,
        },
        status="QUEUED",
        current_step="QUEUED",
    )
    db.add(task)
    log_audit(db, user.id, "AUTOMATION_CYCLE_QUEUED", "automation_task", task.id, {"mode": cfg.mode})
    db.commit()
    db.refresh(task)
    return {"task_id": task.id, "status": task.status}


@router.get("/tasks")
def list_tasks(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    tasks = (
        db.query(AutomationTask)
        .filter(AutomationTask.user_id == user.id)
        .order_by(AutomationTask.created_at.desc())
        .limit(50)
        .all()
    )
    return {
        "tasks": [
            {
                "id": t.id,
                "task_type": t.task_type,
                "status": t.status,
                "current_step": t.current_step,
                "attempts": t.attempts,
                "max_attempts": t.max_attempts,
                "error_message": t.error_message,
                "checkpoint": t.checkpoint_json,
                "created_at": t.created_at.isoformat(),
                "updated_at": t.updated_at.isoformat(),
            }
            for t in tasks
        ]
    }


@router.post("/tasks/{task_id}/retry")
def retry_task(task_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    task = db.query(AutomationTask).filter(AutomationTask.id == task_id, AutomationTask.user_id == user.id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    task.status = "QUEUED"
    task.next_retry_at = None
    task.error_message = None
    db.commit()
    return {"task_id": task.id, "status": task.status}

