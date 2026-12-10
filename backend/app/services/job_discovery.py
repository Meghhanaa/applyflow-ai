from __future__ import annotations

import hashlib
import re
from typing import Any

from sqlalchemy.orm import Session

from app.models.job import JobMatch, JobPosting
from app.models.notification import Notification
from app.models.profile import MasterProfile
from app.models.user import User, UserIntegrationSettings
from app.services.jd_analyzer import (
    analyze_job_description,
    check_suspicious_and_expired,
    clean_jd_html,
)
from app.services.job_connectors import (
    RawDiscoveredJob,
    fetch_arbeitnow_jobs,
    fetch_greenhouse_company_jobs,
    fetch_lever_company_jobs,
    fetch_remotive_jobs,
)
from app.services.job_matcher import match_job_to_profile
from app.services.llm_client import LLMClient
from app.services.sandbox_jobs import SANDBOX_JOBS


def compute_canonical_job_hash(company: str, title: str, location: str | None) -> str:
    def _norm(val: str | None) -> str:
        return re.sub(r"[^a-z0-9]+", " ", (val or "").lower()).strip()

    key = f"{_norm(company)}|{_norm(title)}|{_norm(location or 'unspecified')}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _jaccard_similarity(a: str, b: str) -> float:
    sa = set(re.findall(r"[a-z0-9]{3,}", a.lower()))
    sb = set(re.findall(r"[a-z0-9]{3,}", b.lower()))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


async def ingest_raw_job(
    db: Session,
    user: User,
    profile: MasterProfile,
    raw_job: RawDiscoveredJob,
    llm_client: LLMClient | None = None,
) -> dict[str, Any]:
    canon_hash = compute_canonical_job_hash(raw_job.company, raw_job.title, raw_job.location)
    existing = (
        db.query(JobPosting)
        .filter(JobPosting.user_id == user.id, JobPosting.canonical_hash == canon_hash)
        .first()
    )
    if existing:
        return {"status": "duplicate", "job": existing}

    desc_clean = clean_jd_html(raw_job.description_raw)
    # Secondary fuzzy duplicate check on same company + title
    same_co_jobs = (
        db.query(JobPosting)
        .filter(JobPosting.user_id == user.id, JobPosting.company == raw_job.company)
        .all()
    )
    for other in same_co_jobs:
        if other.title.lower() == raw_job.title.lower() and _jaccard_similarity(other.description_clean, desc_clean) > 0.85:
            return {"status": "duplicate", "job": other}

    is_suspicious, suspicious_reason, is_expired = check_suspicious_and_expired(
        raw_job.title, desc_clean
    )
    jd_analysis = await analyze_job_description(
        title=raw_job.title,
        company=raw_job.company,
        description_clean=desc_clean,
        location=raw_job.location,
        work_mode=raw_job.work_mode,
        salary_text=raw_job.salary_text,
        llm_client=llm_client,
    )

    s_min = raw_job.salary_min or jd_analysis.get("salary_min")
    s_max = raw_job.salary_max or jd_analysis.get("salary_max")
    s_cur = raw_job.salary_currency or jd_analysis.get("salary_currency")
    w_mode = raw_job.work_mode or jd_analysis.get("work_mode") or "Unspecified"

    job = JobPosting(
        user_id=user.id,
        canonical_hash=canon_hash,
        source_platform=raw_job.source_platform,
        external_id=raw_job.external_id,
        company=raw_job.company,
        title=raw_job.title,
        location=raw_job.location or ("Remote" if w_mode == "Remote" else None),
        work_mode=w_mode,
        salary_min=s_min,
        salary_max=s_max,
        salary_currency=s_cur,
        salary_text=raw_job.salary_text,
        apply_url=raw_job.apply_url,
        source_url=raw_job.source_url,
        description_raw=raw_job.description_raw,
        description_clean=desc_clean,
        posted_at=raw_job.posted_at,
        is_expired=is_expired,
        is_suspicious=is_suspicious,
        suspicious_reason=suspicious_reason,
        jd_analysis_json=jd_analysis,
    )
    db.add(job)
    db.flush()

    match_res = match_job_to_profile(job, profile)
    match = JobMatch(
        user_id=user.id,
        job_id=job.id,
        overall_score=match_res["overall_score"],
        classification=match_res["classification"],
        breakdown_json=match_res["breakdown"],
        matched_skills_json=match_res["matched_skills"],
        missing_skills_json=match_res["missing_skills"],
        eligibility_passed=match_res["eligibility_passed"],
        eligibility_gaps_json=match_res["eligibility_gaps"],
        recommended_template=match_res["recommended_template"],
    )
    db.add(match)

    if match.classification == "EXCELLENT_MATCH" and not job.is_expired and not job.is_suspicious:
        db.add(
            Notification(
                user_id=user.id,
                kind="HIGH_MATCH",
                title=f"High Match ({match.overall_score}%): {job.title}",
                message=f"{job.company} matches {match.overall_score}% of your verified profile ({', '.join(match.matched_skills_json[:5])}).",
                action_url=f"/jobs/{job.id}",
                entity_type="job",
                entity_id=job.id,
            )
        )

    db.commit()
    db.refresh(job)
    return {"status": "created", "job": job}


async def run_job_discovery(
    db: Session,
    user: User,
    profile: MasterProfile,
    platforms: list[str],
    keywords: list[str],
    target_companies: list[str] | None = None,
    limit_per_source: int = 10,
    base_url: str = "http://127.0.0.1:8000",
) -> dict[str, Any]:
    integration = db.query(UserIntegrationSettings).filter(UserIntegrationSettings.user_id == user.id).first()
    llm_client = LLMClient(integration)

    if not keywords:
        prefs = profile.preferences_json or {}
        keywords = list(prefs.get("preferred_roles") or [])
        if not keywords and profile.headline:
            keywords = [profile.headline]
        if not keywords:
            keywords = ["Python", "Software Engineer"]

    discovered_raw: list[RawDiscoveredJob] = []
    source_errors: list[dict[str, str]] = []

    for plat in platforms:
        p = plat.lower().strip()
        try:
            if p == "remotive":
                discovered_raw.extend(await fetch_remotive_jobs(keywords, limit=limit_per_source))
            elif p == "arbeitnow":
                discovered_raw.extend(await fetch_arbeitnow_jobs(keywords, limit=limit_per_source))
            elif p == "greenhouse":
                for slug in (target_companies or ["figma", "discord"])[:4]:
                    try:
                        discovered_raw.extend(await fetch_greenhouse_company_jobs(slug, keywords, limit=limit_per_source))
                    except Exception as exc:
                        source_errors.append({"source": f"greenhouse:{slug}", "error": str(exc)})
            elif p == "lever":
                for slug in (target_companies or [])[:4]:
                    try:
                        discovered_raw.extend(await fetch_lever_company_jobs(slug, keywords, limit=limit_per_source))
                    except Exception as exc:
                        source_errors.append({"source": f"lever:{slug}", "error": str(exc)})
            elif p == "sandbox_ats":
                for sbx in SANDBOX_JOBS:
                    discovered_raw.append(
                        RawDiscoveredJob(
                            source_platform="sandbox_ats",
                            external_id=sbx["external_id"],
                            company=sbx["company"],
                            title=sbx["title"],
                            location=sbx["location"],
                            work_mode=sbx["work_mode"],
                            salary_min=sbx["salary_min"],
                            salary_max=sbx["salary_max"],
                            salary_currency=sbx["salary_currency"],
                            salary_text=sbx["salary_text"],
                            apply_url=f"{base_url}/api/v1/sandbox/apply/{sbx['external_id']}",
                            source_url=f"{base_url}/api/v1/sandbox/apply/{sbx['external_id']}",
                            description_raw=sbx["description"],
                            is_sandbox=True,
                        )
                    )
        except Exception as exc:
            source_errors.append({"source": p, "error": str(exc)})

    created_ids: list[str] = []
    duplicates_avoided = 0
    for rj in discovered_raw:
        res = await ingest_raw_job(db, user, profile, rj, llm_client=llm_client)
        if res["status"] == "created":
            created_ids.append(res["job"].id)
        else:
            duplicates_avoided += 1

    return {
        "discovered_count": len(discovered_raw),
        "created_count": len(created_ids),
        "duplicates_avoided": duplicates_avoided,
        "created_job_ids": created_ids,
        "source_errors": source_errors,
    }

