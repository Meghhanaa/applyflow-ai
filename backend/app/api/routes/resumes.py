from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, log_audit
from app.db.session import get_db
from app.models.job import JobPosting
from app.models.resume import GeneratedResume
from app.models.user import User
from app.services.profile_service import compute_experience_years, get_or_create_profile
from app.services.resume_generator import generate_tailored_resume_for_job
from app.services.resume_intelligence import analyze_resume, compare_versions, intelligence_summary
from app.services.skill_taxonomy import ROLE_TEMPLATES

router = APIRouter(prefix="/resumes", tags=["resumes"])


class GenerateResumeRequest(BaseModel):
    job_id: str
    template_override: str | None = None


def _serialize_resume(r: GeneratedResume, job: JobPosting | None = None) -> dict:
    return {
        "id": r.id,
        "job_id": r.job_id,
        "company": job.company if job else None,
        "job_title": job.title if job else None,
        "template_category": r.template_category,
        "version_number": r.version_number,
        "tailored_summary": r.tailored_summary,
        "tailored_content": r.tailored_content_json,
        "ats_score": r.ats_score,
        "matched_keywords": r.matched_keywords_json,
        "missing_keywords": r.missing_keywords_json,
        "factual_audit_passed": r.factual_audit_passed,
        "factual_audit_notes": r.factual_audit_notes_json,
        "cover_letter_text": r.cover_letter_text,
        "has_pdf": bool(r.pdf_path and Path(r.pdf_path).exists()),
        "has_docx": bool(r.docx_path and Path(r.docx_path).exists()),
        "created_at": r.created_at.isoformat(),
        "intelligence_summary": intelligence_summary(r.intelligence_json),
    }


def _get_owned_resume(db: Session, user: User, resume_id: str) -> GeneratedResume:
    res = db.query(GeneratedResume).filter(GeneratedResume.id == resume_id, GeneratedResume.user_id == user.id).first()
    if not res:
        raise HTTPException(status_code=404, detail="Generated resume not found")
    return res


def _run_intelligence(db: Session, user: User, res: GeneratedResume) -> dict:
    profile = get_or_create_profile(db, user)
    job = db.query(JobPosting).filter(JobPosting.id == res.job_id).first()
    report = analyze_resume(profile, res, job, compute_experience_years(profile.experiences))
    res.intelligence_json = report
    log_audit(db, user.id, "RESUME_INTELLIGENCE_RUN", "generated_resume", res.id, {"summary": report.get("summary")})
    db.commit()
    return report


@router.get("/templates")
def list_templates():
    return {
        "templates": [
            {"name": name, "section_order": cfg["section_order"], "focus_categories": cfg["focus_categories"]}
            for name, cfg in ROLE_TEMPLATES.items()
        ]
    }


@router.post("/generate")
async def generate_resume(
    payload: GenerateResumeRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    job = db.query(JobPosting).filter(JobPosting.id == payload.job_id, JobPosting.user_id == user.id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job posting not found")
    profile = get_or_create_profile(db, user)
    res = await generate_tailored_resume_for_job(db, user, profile, job, template_override=payload.template_override)
    log_audit(db, user.id, "ATS_RESUME_GENERATED", "generated_resume", res.id, {"job_id": job.id, "template": res.template_category, "ats_score": res.ats_score})
    db.commit()
    return _serialize_resume(res, job)


@router.get("")
def list_resumes(job_id: str | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(GeneratedResume).filter(GeneratedResume.user_id == user.id)
    if job_id:
        q = q.filter(GeneratedResume.job_id == job_id)
    resumes = q.order_by(GeneratedResume.created_at.desc()).all()
    jobs_map = {j.id: j for j in db.query(JobPosting).filter(JobPosting.user_id == user.id).all()}
    return {"resumes": [_serialize_resume(r, jobs_map.get(r.job_id)) for r in resumes]}


@router.get("/compare")
def compare_resume_versions(older_id: str, newer_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    older = _get_owned_resume(db, user, older_id)
    newer = _get_owned_resume(db, user, newer_id)
    return compare_versions(older, newer)


@router.get("/{resume_id}/versions")
def list_resume_versions(resume_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    res = _get_owned_resume(db, user, resume_id)
    versions = (
        db.query(GeneratedResume)
        .filter(GeneratedResume.user_id == user.id, GeneratedResume.job_id == res.job_id)
        .order_by(GeneratedResume.version_number.asc(), GeneratedResume.created_at.asc())
        .all()
    )
    return {
        "job_id": res.job_id,
        "versions": [
            {
                "id": v.id,
                "version_number": v.version_number,
                "template_category": v.template_category,
                "ats_score": v.ats_score,
                "factual_audit_passed": v.factual_audit_passed,
                "created_at": v.created_at.isoformat(),
                "intelligence_summary": intelligence_summary(v.intelligence_json),
            }
            for v in versions
        ],
    }


@router.get("/{resume_id}/intelligence")
def get_resume_intelligence(resume_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    res = _get_owned_resume(db, user, resume_id)
    if not res.intelligence_json or res.intelligence_json.get("error"):
        # Resumes generated before Resume Intelligence existed are analysed on first view.
        return _run_intelligence(db, user, res)
    return res.intelligence_json


@router.post("/{resume_id}/analyze")
def reanalyze_resume(resume_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    res = _get_owned_resume(db, user, resume_id)
    return _run_intelligence(db, user, res)


@router.get("/{resume_id}")
def get_resume(resume_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    res = db.query(GeneratedResume).filter(GeneratedResume.id == resume_id, GeneratedResume.user_id == user.id).first()
    if not res:
        raise HTTPException(status_code=404, detail="Generated resume not found")
    job = db.query(JobPosting).filter(JobPosting.id == res.job_id).first()
    return _serialize_resume(res, job)


@router.get("/{resume_id}/download/{fmt}")
def download_resume_file(resume_id: str, fmt: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    res = db.query(GeneratedResume).filter(GeneratedResume.id == resume_id, GeneratedResume.user_id == user.id).first()
    if not res:
        raise HTTPException(status_code=404, detail="Generated resume not found")
    fmt_low = fmt.lower()
    if fmt_low == "pdf":
        path_str = res.pdf_path
        media_type = "application/pdf"
    elif fmt_low == "docx":
        path_str = res.docx_path
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        raise HTTPException(status_code=400, detail="Unsupported format; choose pdf or docx")
    if not path_str or not Path(path_str).exists():
        raise HTTPException(status_code=404, detail="Resume file not found on disk")
    return FileResponse(path=path_str, media_type=media_type, filename=Path(path_str).name)

