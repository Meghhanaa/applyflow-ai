from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, log_audit
from app.db.session import get_db
from app.models.job import JobMatch, JobPosting
from app.models.user import User, UserIntegrationSettings
from app.services.job_connectors import RawDiscoveredJob, fetch_job_from_url, get_connector_catalog
from app.services.job_discovery import ingest_raw_job, run_job_discovery
from app.services.job_url_intelligence import analyze_job_url
from app.services.job_matcher import match_job_to_profile
from app.services.llm_client import LLMClient
from app.services.profile_service import get_or_create_profile

router = APIRouter(prefix="/jobs", tags=["jobs"])


class DiscoverRequest(BaseModel):
    platforms: list[str] = Field(default_factory=lambda: ["remotive", "arbeitnow", "sandbox_ats"])
    keywords: list[str] = Field(default_factory=list)
    target_companies: list[str] = Field(default_factory=list)
    limit_per_source: int = Field(default=10, ge=1, le=50)
    filters: dict | None = None  # DiscoveryFilters JSON; omitted = saved agent filters


class UrlIntelligenceRequest(BaseModel):
    url: str
    ingest: bool = False
    render_fallback: bool = True


class ImportManualJobRequest(BaseModel):
    company: str
    title: str
    location: str | None = None
    work_mode: str | None = None
    salary_text: str | None = None
    apply_url: str = ""
    description: str
    source_platform: str = "manual_import"


class ImportUrlRequest(BaseModel):
    url: str


def _serialize_job(job: JobPosting) -> dict:
    m = job.match
    return {
        "id": job.id,
        "source_platform": job.source_platform,
        "external_id": job.external_id,
        "company": job.company,
        "title": job.title,
        "location": job.location,
        "work_mode": job.work_mode,
        "salary_min": job.salary_min,
        "salary_max": job.salary_max,
        "salary_currency": job.salary_currency,
        "salary_text": job.salary_text,
        "apply_url": job.apply_url,
        "source_url": job.source_url,
        "description_clean": job.description_clean,
        "is_expired": job.is_expired,
        "is_suspicious": job.is_suspicious,
        "suspicious_reason": job.suspicious_reason,
        "jd_analysis": job.jd_analysis_json or {},
        "created_at": job.created_at.isoformat(),
        "posted_at": job.posted_at.isoformat() if job.posted_at else None,
        "expires_at": job.expires_at.isoformat() if job.expires_at else None,
        "ats_provider": job.ats_provider,
        "application_endpoint": job.application_endpoint,
        "fraud_score": job.fraud_score,
        "fraud_signals": job.fraud_signals_json or [],
        "also_seen_on": job.also_seen_on_json or [],
        "last_checked_at": job.last_checked_at.isoformat() if job.last_checked_at else None,
        "match": {
            "overall_score": m.overall_score,
            "classification": m.classification,
            "breakdown": m.breakdown_json,
            "matched_skills": m.matched_skills_json,
            "missing_skills": m.missing_skills_json,
            "eligibility_passed": m.eligibility_passed,
            "eligibility_gaps": m.eligibility_gaps_json,
            "recommended_template": m.recommended_template,
            "analyzed_at": m.analyzed_at.isoformat(),
        }
        if m
        else None,
    }


@router.get("/connectors")
def list_connectors():
    return {"connectors": get_connector_catalog()}


@router.post("/discover")
async def discover_jobs(
    payload: DiscoverRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    profile = get_or_create_profile(db, user)
    base_url = str(request.base_url).rstrip("/")
    res = await run_job_discovery(
        db=db,
        user=user,
        profile=profile,
        platforms=payload.platforms,
        keywords=payload.keywords,
        target_companies=payload.target_companies,
        limit_per_source=payload.limit_per_source,
        base_url=base_url,
        filters=payload.filters if payload.filters is not None else _saved_filters(db, user),
    )
    log_audit(
        db,
        user.id,
        "JOBS_DISCOVERED",
        "job_discovery",
        None,
        {
            "platforms": payload.platforms,
            "created_count": res["created_count"],
            "duplicates_avoided": res["duplicates_avoided"],
        },
        request.client.host if request.client else None,
    )
    db.commit()
    return res


def _saved_filters(db: Session, user: User) -> dict | None:
    from app.models.automation import AutomationConfig

    cfg = db.query(AutomationConfig).filter(AutomationConfig.user_id == user.id).first()
    return cfg.discovery_filters_json if cfg else None


@router.post("/url-intelligence")
async def job_url_intelligence(
    payload: UrlIntelligenceRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Identify source/ATS, extract the full JD, resolve the application endpoint and workflow.

    With ingest=true the job is also analyzed, matched and stored (same as /import-url).
    """
    result = await analyze_job_url(payload.url, render_fallback=payload.render_fallback)
    out = result.to_dict()
    out["ingest_status"] = None
    out["job_id"] = None
    if payload.ingest and result.raw_job is not None:
        profile = get_or_create_profile(db, user)
        integration = db.query(UserIntegrationSettings).filter(UserIntegrationSettings.user_id == user.id).first()
        res = await ingest_raw_job(db, user, profile, result.raw_job, llm_client=LLMClient(integration))
        out["ingest_status"] = res["status"]
        out["job_id"] = res["job"].id
        out["stored_job"] = _serialize_job(res["job"])
    from app.models.agent import record_activity

    record_activity(
        db, user.id, "URL_INTELLIGENCE",
        f"Analyzed {result.provider.provider} URL → {result.workflow} ({result.extraction_method or 'no extraction'}).",
        level="INFO" if result.complete else "WARN",
        details={"url": payload.url, "warnings": result.warnings[:5]},
        entity_type="job" if out["job_id"] else None, entity_id=out["job_id"],
    )
    log_audit(db, user.id, "JOB_URL_ANALYZED", "job_posting", out["job_id"], {"url": payload.url, "provider": result.provider.provider},
              request.client.host if request.client else None)
    db.commit()
    return out


@router.post("/import-url")
async def import_job_from_url(
    payload: ImportUrlRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    profile = get_or_create_profile(db, user)
    integration = db.query(UserIntegrationSettings).filter(UserIntegrationSettings.user_id == user.id).first()
    llm_client = LLMClient(integration)

    try:
        raw_job = await fetch_job_from_url(payload.url)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not fetch job URL: {exc}")

    res = await ingest_raw_job(db, user, profile, raw_job, llm_client=llm_client)
    log_audit(db, user.id, "JOB_IMPORTED_URL", "job_posting", res["job"].id, {"url": payload.url})
    db.commit()
    return {"status": res["status"], "job": _serialize_job(res["job"])}


@router.post("/import-manual")
async def import_manual_job(
    payload: ImportManualJobRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    profile = get_or_create_profile(db, user)
    integration = db.query(UserIntegrationSettings).filter(UserIntegrationSettings.user_id == user.id).first()
    llm_client = LLMClient(integration)

    raw_job = RawDiscoveredJob(
        source_platform=payload.source_platform,
        external_id=None,
        company=payload.company.strip(),
        title=payload.title.strip(),
        location=payload.location,
        work_mode=payload.work_mode,
        salary_min=None,
        salary_max=None,
        salary_currency=None,
        salary_text=payload.salary_text,
        apply_url=payload.apply_url or f"https://manual-import.local/{payload.company.lower().replace(' ', '-')}",
        source_url=payload.apply_url or None,
        description_raw=payload.description,
    )
    res = await ingest_raw_job(db, user, profile, raw_job, llm_client=llm_client)
    log_audit(db, user.id, "JOB_IMPORTED_MANUAL", "job_posting", res["job"].id, {"company": payload.company, "title": payload.title})
    db.commit()
    return {"status": res["status"], "job": _serialize_job(res["job"])}


@router.get("")
def list_jobs(
    classification: str | None = Query(default=None),
    search: str | None = Query(default=None),
    platform: str | None = Query(default=None),
    hide_expired_or_suspicious: bool = Query(default=False),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(JobPosting).filter(JobPosting.user_id == user.id)
    if platform:
        q = q.filter(JobPosting.source_platform == platform)
    if hide_expired_or_suspicious:
        q = q.filter(JobPosting.is_expired.is_(False), JobPosting.is_suspicious.is_(False))
    jobs = q.order_by(JobPosting.created_at.desc()).all()

    out = []
    for j in jobs:
        if classification and (not j.match or j.match.classification != classification):
            continue
        if search:
            s = search.lower()
            if s not in j.title.lower() and s not in j.company.lower() and s not in (j.location or "").lower():
                continue
        out.append(_serialize_job(j))

    # Sort best matches first
    out.sort(key=lambda item: (item["match"]["overall_score"] if item["match"] else 0), reverse=True)
    return {"jobs": out, "total": len(out)}


@router.get("/{job_id}")
def get_job_detail(job_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    job = db.query(JobPosting).filter(JobPosting.id == job_id, JobPosting.user_id == user.id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job posting not found")
    return _serialize_job(job)


@router.post("/{job_id}/rematch")
def rematch_job(job_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    job = db.query(JobPosting).filter(JobPosting.id == job_id, JobPosting.user_id == user.id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job posting not found")
    profile = get_or_create_profile(db, user)
    res = match_job_to_profile(job, profile)
    m = job.match or JobMatch(user_id=user.id, job_id=job.id)
    m.overall_score = res["overall_score"]
    m.classification = res["classification"]
    m.breakdown_json = res["breakdown"]
    m.matched_skills_json = res["matched_skills"]
    m.missing_skills_json = res["missing_skills"]
    m.eligibility_passed = res["eligibility_passed"]
    m.eligibility_gaps_json = res["eligibility_gaps"]
    m.recommended_template = res["recommended_template"]
    db.add(m)
    db.commit()
    db.refresh(job)
    return _serialize_job(job)

