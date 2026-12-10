from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.job import JobPosting
from app.models.user import User
from app.services.intelligence_service import (
    compute_ai_intelligence,
    compute_dashboard_summary,
    generate_interview_prep,
)
from app.services.profile_service import get_or_create_profile

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary")
def get_dashboard_summary(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return compute_dashboard_summary(db, user)


@router.get("/intelligence")
def get_ai_intelligence(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    return compute_ai_intelligence(db, user, profile)


@router.post("/interview-prep/{job_id}")
async def create_interview_prep(job_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    job = db.query(JobPosting).filter(JobPosting.id == job_id, JobPosting.user_id == user.id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job posting not found")
    profile = get_or_create_profile(db, user)
    return await generate_interview_prep(db, user, profile, job)

