from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, log_audit
from app.core.security import encryptor
from app.db.session import get_db
from app.models.application import JobApplication
from app.models.job import JobPosting
from app.models.profile import CustomQAEntry
from app.models.resume import GeneratedResume
from app.models.user import User
from app.services.application_engine import process_job_application_pipeline
from app.services.notification_service import create_notification
from app.services.profile_service import get_or_create_profile

router = APIRouter(prefix="/applications", tags=["applications"])


class PrepareOrApplyRequest(BaseModel):
    job_id: str
    mode_override: str | None = None
    user_overrides: dict[str, str] = Field(default_factory=dict)
    force_submit: bool = False


class SubmitAnswersRequest(BaseModel):
    answers: dict[str, str]
    save_to_profile_qa: bool = True
    submit_after_save: bool = True


class UpdateStatusRequest(BaseModel):
    status: str
    follow_up_date: datetime | None = None
    notes: str | None = None


def _serialize_application(app: JobApplication, job: JobPosting | None, resume: GeneratedResume | None) -> dict:
    return {
        "id": app.id,
        "job_id": app.job_id,
        "resume_id": app.resume_id,
        "company": job.company if job else None,
        "job_title": job.title if job else None,
        "location": job.location if job else None,
        "apply_url": job.apply_url if job else None,
        "source_platform": job.source_platform if job else None,
        "salary_text": job.salary_text if job else None,
        "match_score": job.match.overall_score if (job and job.match) else None,
        "match_classification": job.match.classification if (job and job.match) else None,
        "ats_score": resume.ats_score if resume else None,
        "resume_template": resume.template_category if resume else None,
        "automation_mode": app.automation_mode,
        "submission_channel": app.submission_channel,
        "is_sandbox": app.is_sandbox,
        "status": app.status,
        "form_mapping": app.form_mapping_json or [],
        "unanswered_questions": app.unanswered_questions_json or [],
        "cover_letter_used": app.cover_letter_used,
        "confirmation_id": app.confirmation_id,
        "confirmation_payload": app.confirmation_payload_json or {},
        "has_screenshot": bool(app.screenshot_path and Path(app.screenshot_path).exists()),
        "applied_at": app.applied_at.isoformat() if app.applied_at else None,
        "follow_up_date": app.follow_up_date.isoformat() if app.follow_up_date else None,
        "notes": app.notes,
        "retry_count": app.retry_count,
        "error_message": app.error_message,
        "created_at": app.created_at.isoformat(),
        "updated_at": app.updated_at.isoformat(),
    }


@router.post("/process")
async def process_application(
    payload: PrepareOrApplyRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    job = db.query(JobPosting).filter(JobPosting.id == payload.job_id, JobPosting.user_id == user.id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job posting not found")
    profile = get_or_create_profile(db, user)
    try:
        app = await process_job_application_pipeline(
            db=db,
            user=user,
            profile=profile,
            job=job,
            mode_override=payload.mode_override,
            user_overrides=payload.user_overrides,
            force_submit=payload.force_submit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    log_audit(db, user.id, "APPLICATION_PROCESSED", "job_application", app.id, {"status": app.status, "job_id": job.id})
    db.commit()
    resume = db.query(GeneratedResume).filter(GeneratedResume.id == app.resume_id).first() if app.resume_id else None
    return _serialize_application(app, job, resume)


@router.post("/{application_id}/approve-submit")
async def approve_and_submit(
    application_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    app = db.query(JobApplication).filter(JobApplication.id == application_id, JobApplication.user_id == user.id).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")
    job = db.query(JobPosting).filter(JobPosting.id == app.job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Associated job not found")
    profile = get_or_create_profile(db, user)

    overrides = {
        f["field_name"]: str(f["value"])
        for f in (app.form_mapping_json or [])
        if f.get("source") == "user_override" and f.get("value") is not None
    }
    try:
        updated = await process_job_application_pipeline(
            db=db,
            user=user,
            profile=profile,
            job=job,
            mode_override="FULL_AUTO",
            user_overrides=overrides,
            force_submit=True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    log_audit(db, user.id, "APPLICATION_APPROVED_AND_SUBMITTED", "job_application", updated.id, {"status": updated.status})
    db.commit()
    resume = db.query(GeneratedResume).filter(GeneratedResume.id == updated.resume_id).first() if updated.resume_id else None
    return _serialize_application(updated, job, resume)


@router.post("/{application_id}/answer-questions")
async def answer_flagged_questions(
    application_id: str,
    payload: SubmitAnswersRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    app = db.query(JobApplication).filter(JobApplication.id == application_id, JobApplication.user_id == user.id).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")
    job = db.query(JobPosting).filter(JobPosting.id == app.job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    profile = get_or_create_profile(db, user)

    if payload.save_to_profile_qa:
        unanswered_by_name = {q["field_name"]: q for q in (app.unanswered_questions_json or [])}
        for fname, ans in payload.answers.items():
            if not ans.strip():
                continue
            qinfo = unanswered_by_name.get(fname, {})
            label = qinfo.get("label") or fname
            db.add(
                CustomQAEntry(
                    profile_id=profile.id,
                    question_pattern=label,
                    canonical_key=qinfo.get("canonical_key"),
                    answer_enc=encryptor.encrypt_str(ans.strip()) or "",
                    is_sensitive=True,
                    verified=True,
                )
            )
        db.commit()
        db.refresh(profile)

    updated = await process_job_application_pipeline(
        db=db,
        user=user,
        profile=profile,
        job=job,
        mode_override="FULL_AUTO" if payload.submit_after_save else "REVIEW_BEFORE_APPLY",
        user_overrides=payload.answers,
        force_submit=payload.submit_after_save,
    )
    resume = db.query(GeneratedResume).filter(GeneratedResume.id == updated.resume_id).first() if updated.resume_id else None
    return _serialize_application(updated, job, resume)


@router.patch("/{application_id}/status")
def update_application_status(
    application_id: str,
    payload: UpdateStatusRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    allowed = {
        "DISCOVERED", "RESUME_READY", "NEEDS_USER_INPUT", "PENDING_REVIEW",
        "PAUSED_CAPTCHA", "SUBMITTED", "FAILED", "SHORTLISTED", "INTERVIEW", "REJECTED", "OFFER",
        "SUBMISSION_UNCONFIRMED",
    }
    if payload.status not in allowed:
        raise HTTPException(status_code=400, detail=f"Invalid status. Must be one of {sorted(allowed)}")

    app = db.query(JobApplication).filter(JobApplication.id == application_id, JobApplication.user_id == user.id).first()
    if not app:
        raise HTTPException(status_code=404, detail="Application not found")
    app.status = payload.status
    if payload.follow_up_date is not None:
        app.follow_up_date = payload.follow_up_date
    if payload.notes is not None:
        app.notes = payload.notes
    if payload.status == "SUBMITTED" and not app.applied_at:
        app.applied_at = datetime.now(timezone.utc)

    job = db.query(JobPosting).filter(JobPosting.id == app.job_id).first()
    if payload.status in ("SHORTLISTED", "INTERVIEW"):
        create_notification(
            db,
            user,
            kind="INTERVIEW",
            title=f"{payload.status.title()}: {job.title if job else 'Job'}",
            message=f"Application status updated to {payload.status} at {job.company if job else ''}. Interview prep material is ready.",
            action_url="/applications",
            entity_type="application",
            entity_id=app.id,
        )

    log_audit(db, user.id, "APPLICATION_STATUS_UPDATED", "job_application", app.id, {"status": payload.status})
    db.commit()
    db.refresh(app)
    resume = db.query(GeneratedResume).filter(GeneratedResume.id == app.resume_id).first() if app.resume_id else None
    return _serialize_application(app, job, resume)


@router.get("")
def list_applications(
    company: str | None = Query(default=None),
    role: str | None = Query(default=None),
    location: str | None = Query(default=None),
    status: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    apps = (
        db.query(JobApplication)
        .filter(JobApplication.user_id == user.id)
        .order_by(JobApplication.updated_at.desc())
        .all()
    )
    jobs_map = {j.id: j for j in db.query(JobPosting).filter(JobPosting.user_id == user.id).all()}
    resumes_map = {r.id: r for r in db.query(GeneratedResume).filter(GeneratedResume.user_id == user.id).all()}

    out = []
    for a in apps:
        j = jobs_map.get(a.job_id)
        r = resumes_map.get(a.resume_id) if a.resume_id else None
        if status and a.status != status:
            continue
        if company and (not j or company.lower() not in j.company.lower()):
            continue
        if role and (not j or role.lower() not in j.title.lower()):
            continue
        if location and (not j or location.lower() not in (j.location or "").lower()):
            continue
        out.append(_serialize_application(a, j, r))
    return {"applications": out, "total": len(out)}


@router.get("/{application_id}/screenshot")
def get_application_screenshot(application_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    app = db.query(JobApplication).filter(JobApplication.id == application_id, JobApplication.user_id == user.id).first()
    if not app or not app.screenshot_path or not Path(app.screenshot_path).exists():
        raise HTTPException(status_code=404, detail="Screenshot not found")
    return FileResponse(app.screenshot_path, media_type="image/png")

