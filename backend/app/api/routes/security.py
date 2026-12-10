from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, log_audit
from app.core.config import settings
from app.core.security import encryptor
from app.db.session import get_db
from app.models.application import JobApplication
from app.models.job import JobPosting
from app.models.notification import Notification
from app.models.resume import GeneratedResume
from app.models.user import AuditLog, User, UserIntegrationSettings
from app.services.profile_service import get_or_create_profile, serialize_profile

router = APIRouter(prefix="/security", tags=["security"])


class IntegrationSettingsUpdate(BaseModel):
    llm_provider: str | None = None  # builtin | openai | gemini
    llm_model: str | None = None
    llm_api_key: str | None = None
    smtp_enabled: bool | None = None
    smtp_host: str | None = None
    smtp_port: int | None = None
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    allow_live_external_submit: bool | None = None


def _get_or_create_integrations(db: Session, user: User) -> UserIntegrationSettings:
    s = db.query(UserIntegrationSettings).filter(UserIntegrationSettings.user_id == user.id).first()
    if not s:
        s = UserIntegrationSettings(user_id=user.id)
        db.add(s)
        db.commit()
        db.refresh(s)
    return s


@router.get("/settings")
def get_security_and_integration_settings(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = _get_or_create_integrations(db, user)
    return {
        "encryption_algorithm": "Fernet (AES-128-CBC + HMAC-SHA256)",
        "encrypted_fields": ["personal_info", "salary_info", "eligibility_info", "custom_qa_answers", "llm_api_key", "smtp_password"],
        "third_party_passwords_stored": False,
        "llm_provider": s.llm_provider,
        "llm_model": s.llm_model,
        "has_llm_api_key": bool(encryptor.decrypt_str(s.llm_api_key_enc)),
        "smtp_enabled": s.smtp_enabled,
        "smtp_host": s.smtp_host,
        "smtp_port": s.smtp_port,
        "smtp_user": s.smtp_user,
        "has_smtp_password": bool(encryptor.decrypt_str(s.smtp_password_enc)),
        "smtp_from": s.smtp_from,
        "allow_live_external_submit": s.allow_live_external_submit,
    }


@router.put("/settings")
def update_security_and_integration_settings(
    payload: IntegrationSettingsUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    s = _get_or_create_integrations(db, user)
    if payload.llm_provider is not None:
        s.llm_provider = payload.llm_provider
    if payload.llm_model is not None:
        s.llm_model = payload.llm_model
    if payload.llm_api_key is not None and payload.llm_api_key.strip():
        s.llm_api_key_enc = encryptor.encrypt_str(payload.llm_api_key.strip())
    if payload.smtp_enabled is not None:
        s.smtp_enabled = payload.smtp_enabled
    if payload.smtp_host is not None:
        s.smtp_host = payload.smtp_host
    if payload.smtp_port is not None:
        s.smtp_port = payload.smtp_port
    if payload.smtp_user is not None:
        s.smtp_user = payload.smtp_user
    if payload.smtp_password is not None and payload.smtp_password.strip():
        s.smtp_password_enc = encryptor.encrypt_str(payload.smtp_password.strip())
    if payload.smtp_from is not None:
        s.smtp_from = payload.smtp_from
    if payload.allow_live_external_submit is not None:
        s.allow_live_external_submit = payload.allow_live_external_submit

    log_audit(db, user.id, "SECURITY_SETTINGS_UPDATED", "user_integration_settings", s.id, {"llm_provider": s.llm_provider, "smtp_enabled": s.smtp_enabled})
    db.commit()
    return get_security_and_integration_settings(user=user, db=db)


@router.get("/audit-logs")
def list_audit_logs(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    logs = (
        db.query(AuditLog)
        .filter(AuditLog.user_id == user.id)
        .order_by(AuditLog.created_at.desc())
        .limit(100)
        .all()
    )
    return {
        "logs": [
            {
                "id": l.id,
                "action": l.action,
                "entity_type": l.entity_type,
                "entity_id": l.entity_id,
                "details": l.details_json,
                "ip_address": l.ip_address,
                "created_at": l.created_at.isoformat(),
            }
            for l in logs
        ]
    }


@router.get("/export-data")
def export_all_user_data(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    jobs = db.query(JobPosting).filter(JobPosting.user_id == user.id).all()
    apps = db.query(JobApplication).filter(JobApplication.user_id == user.id).all()
    resumes = db.query(GeneratedResume).filter(GeneratedResume.user_id == user.id).all()
    notifs = db.query(Notification).filter(Notification.user_id == user.id).all()

    log_audit(db, user.id, "ACCOUNT_DATA_EXPORTED", "user", user.id, {})
    db.commit()

    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "account": {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "created_at": user.created_at.isoformat(),
        },
        "master_profile": serialize_profile(profile),
        "jobs": [
            {
                "id": j.id,
                "company": j.company,
                "title": j.title,
                "location": j.location,
                "source_platform": j.source_platform,
                "apply_url": j.apply_url,
                "jd_analysis": j.jd_analysis_json,
            }
            for j in jobs
        ],
        "generated_resumes": [
            {
                "id": r.id,
                "job_id": r.job_id,
                "template_category": r.template_category,
                "ats_score": r.ats_score,
                "tailored_summary": r.tailored_summary,
            }
            for r in resumes
        ],
        "applications": [
            {
                "id": a.id,
                "job_id": a.job_id,
                "status": a.status,
                "confirmation_id": a.confirmation_id,
                "applied_at": a.applied_at.isoformat() if a.applied_at else None,
            }
            for a in apps
        ],
        "notifications_count": len(notifs),
    }


@router.delete("/delete-account")
def delete_account(response: Response, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # Cascading deletes remove profile, jobs, matches, resumes, applications, tasks, notifications, logs
    db.delete(user)
    db.commit()
    response.delete_cookie(settings.COOKIE_NAME)
    return {"message": "Account and all associated personal data permanently deleted."}

