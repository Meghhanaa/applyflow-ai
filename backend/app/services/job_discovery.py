from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from sqlalchemy.orm import Session

from app.models.agent import MonitoredSource, record_activity
from app.models.job import JobMatch, JobPosting
from app.models.notification import Notification
from app.models.profile import MasterProfile
from app.models.user import User, UserIntegrationSettings
from app.services.discovery_intelligence import (
    DiscoveryFilters,
    assess_fraud,
    generate_search_queries,
    is_cross_platform_duplicate,
    normalize_company,
)
from app.services.jd_analyzer import (
    analyze_job_description,
    check_suspicious_and_expired,
    clean_jd_html,
)
from app.services.job_connectors import (
    COMPANY_BOARD_FETCHERS,
    RawDiscoveredJob,
    fetch_arbeitnow_jobs,
    fetch_career_page_jobs,
    fetch_remotive_jobs,
    fetch_rss_jobs,
)
from app.services.job_matcher import match_job_to_profile
from app.services.llm_client import LLMClient
from app.services.sandbox_jobs import SANDBOX_JOBS

logger = logging.getLogger("karyntra.discovery")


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


def _record_sighting(job: JobPosting, raw_job: RawDiscoveredJob) -> bool:
    """Adds a cross-platform sighting. Returns True if it was new."""
    url = raw_job.source_url or raw_job.apply_url
    if raw_job.source_platform == job.source_platform and url in (job.source_url, job.apply_url):
        return False
    sightings = list(job.also_seen_on_json or [])
    if any(s.get("url") == url for s in sightings):
        return False
    sightings.append({"platform": raw_job.source_platform, "url": url, "seen_at": datetime.now(timezone.utc).isoformat()})
    job.also_seen_on_json = sightings
    return True


def _find_cross_platform_duplicate(db: Session, user: User, raw_job: RawDiscoveredJob, desc_clean: str) -> JobPosting | None:
    norm_co = normalize_company(raw_job.company)
    if not norm_co:
        return None
    first_token = norm_co.split(" ")[0]
    candidates = (
        db.query(JobPosting)
        .filter(JobPosting.user_id == user.id, JobPosting.company.ilike(f"%{first_token}%"))
        .order_by(JobPosting.created_at.desc())
        .limit(200)
        .all()
    )
    for other in candidates:
        if is_cross_platform_duplicate(
            raw_job.company, raw_job.title, desc_clean, other.company, other.title, other.description_clean
        ):
            return other
    return None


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
        if _record_sighting(existing, raw_job):
            db.commit()
        return {"status": "duplicate", "job": existing}

    desc_clean = clean_jd_html(raw_job.description_raw)
    # Exact company+title with near-identical description (original rule, kept)
    same_co_jobs = (
        db.query(JobPosting)
        .filter(JobPosting.user_id == user.id, JobPosting.company == raw_job.company)
        .all()
    )
    for other in same_co_jobs:
        if other.title.lower() == raw_job.title.lower() and _jaccard_similarity(other.description_clean, desc_clean) > 0.85:
            if _record_sighting(other, raw_job):
                db.commit()
            return {"status": "duplicate", "job": other}

    # Cross-platform: same employer (normalized), same normalized title, overlapping JD
    xdup = _find_cross_platform_duplicate(db, user, raw_job, desc_clean)
    if xdup:
        if _record_sighting(xdup, raw_job):
            db.commit()
        return {"status": "duplicate", "job": xdup}

    is_suspicious, suspicious_reason, is_expired = check_suspicious_and_expired(
        raw_job.title, desc_clean, expires_at=raw_job.expires_at
    )
    fraud = assess_fraud(raw_job.title, raw_job.company, desc_clean, raw_job.apply_url)
    if not is_suspicious and fraud.is_suspicious:
        is_suspicious = True
        suspicious_reason = "; ".join(fraud.signals)[:500]

    jd_analysis = await analyze_job_description(
        title=raw_job.title,
        company=raw_job.company,
        description_clean=desc_clean,
        location=raw_job.location,
        work_mode=raw_job.work_mode,
        salary_text=raw_job.salary_text,
        llm_client=llm_client,
    )
    if raw_job.employment_type:
        jd_analysis["employment_type"] = raw_job.employment_type

    s_min = raw_job.salary_min or jd_analysis.get("salary_min")
    s_max = raw_job.salary_max or jd_analysis.get("salary_max")
    s_cur = raw_job.salary_currency or jd_analysis.get("salary_currency")
    w_mode = raw_job.work_mode or jd_analysis.get("work_mode") or "Unspecified"
    if w_mode == "Unspecified" and jd_analysis.get("work_mode") not in (None, "Unspecified"):
        w_mode = jd_analysis["work_mode"]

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
        expires_at=raw_job.expires_at,
        is_expired=is_expired,
        is_suspicious=is_suspicious,
        suspicious_reason=suspicious_reason,
        jd_analysis_json=jd_analysis,
        ats_provider=raw_job.ats_provider,
        application_endpoint=raw_job.application_endpoint,
        fraud_score=fraud.score,
        fraud_signals_json=fraud.signals,
        also_seen_on_json=[],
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


# --------------------------------------------------------------------------------------
# Source registry
# --------------------------------------------------------------------------------------

SearchFetcher = Callable[[list[str], int], Awaitable[list[RawDiscoveredJob]]]
SEARCH_SOURCES: dict[str, SearchFetcher] = {
    "remotive": fetch_remotive_jobs,
    "arbeitnow": fetch_arbeitnow_jobs,
}
COMPANY_SOURCES = set(COMPANY_BOARD_FETCHERS)  # greenhouse, lever, ashby, smartrecruiters, workable
URL_SOURCES = {"rss": fetch_rss_jobs, "career_page": fetch_career_page_jobs}


def _sandbox_raw_jobs(base_url: str) -> list[RawDiscoveredJob]:
    return [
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
            ats_provider="sandbox_ats",
            application_endpoint=f"{base_url}/api/v1/sandbox/apply/{sbx['external_id']}",
        )
        for sbx in SANDBOX_JOBS
    ]


def _mark_source(src: MonitoredSource, ok: bool, found: int = 0, error: str | None = None) -> None:
    src.last_checked_at = datetime.now(timezone.utc)
    src.last_status = "OK" if ok else "ERROR"
    src.last_error = None if ok else (error or "")[:1000]
    src.last_found_count = found
    src.consecutive_failures = 0 if ok else src.consecutive_failures + 1


async def run_job_discovery(
    db: Session,
    user: User,
    profile: MasterProfile,
    platforms: list[str],
    keywords: list[str],
    target_companies: list[str] | None = None,
    limit_per_source: int = 10,
    base_url: str = "http://127.0.0.1:8000",
    filters: DiscoveryFilters | dict | None = None,
    include_monitored_sources: bool = True,
    task_id: str | None = None,
) -> dict[str, Any]:
    integration = db.query(UserIntegrationSettings).filter(UserIntegrationSettings.user_id == user.id).first()
    llm_client = LLMClient(integration)
    if isinstance(filters, dict) or filters is None:
        filters = DiscoveryFilters.from_json(filters if isinstance(filters, dict) else None)

    queries_generated = False
    if not keywords:
        keywords = generate_search_queries(profile)
        queries_generated = True

    discovered_raw: list[RawDiscoveredJob] = []
    source_errors: list[dict[str, str]] = []
    skipped_sources: list[dict[str, str]] = []
    sources_checked: list[str] = []
    wanted = [p.lower().strip() for p in platforms]

    monitored: list[MonitoredSource] = []
    if include_monitored_sources:
        monitored = (
            db.query(MonitoredSource)
            .filter(MonitoredSource.user_id == user.id, MonitoredSource.enabled.is_(True))
            .all()
        )

    for p in wanted:
        try:
            if p == "sandbox_ats":
                discovered_raw.extend(_sandbox_raw_jobs(base_url))
                sources_checked.append(p)
            elif p == "remotive":
                # Remotive search is a phrase match; run the top queries separately.
                for q in keywords[:3]:
                    discovered_raw.extend(await fetch_remotive_jobs([q], limit=limit_per_source))
                sources_checked.append(p)
            elif p in SEARCH_SOURCES:
                discovered_raw.extend(await SEARCH_SOURCES[p](keywords, limit_per_source))
                sources_checked.append(p)
            elif p in COMPANY_SOURCES:
                slugs = [s for s in (target_companies or []) if s and s.strip()]
                slugs += [m.identifier for m in monitored if m.kind == p and m.identifier not in slugs]
                if not slugs:
                    skipped_sources.append({"source": p, "reason": "No company boards configured. Add a monitored source or target company."})
                    continue
                for slug in slugs[:10]:
                    try:
                        found = await COMPANY_BOARD_FETCHERS[p](slug, keywords, limit_per_source)
                        discovered_raw.extend(found)
                        sources_checked.append(f"{p}:{slug}")
                        for m in monitored:
                            if m.kind == p and m.identifier == slug:
                                _mark_source(m, True, len(found))
                    except Exception as exc:
                        source_errors.append({"source": f"{p}:{slug}", "error": str(exc)[:300]})
                        for m in monitored:
                            if m.kind == p and m.identifier == slug:
                                _mark_source(m, False, error=str(exc))
            elif p in URL_SOURCES:
                pass  # handled below from monitored sources
            else:
                skipped_sources.append({"source": p, "reason": "Unknown or URL-import-only source."})
        except Exception as exc:
            source_errors.append({"source": p, "error": str(exc)[:300]})

    # Feeds & career pages come from monitored sources (always checked when enabled)
    for m in monitored:
        if m.kind not in URL_SOURCES:
            continue
        try:
            found = await URL_SOURCES[m.kind](m.identifier, keywords, limit_per_source)
            discovered_raw.extend(found)
            sources_checked.append(f"{m.kind}:{m.identifier}")
            _mark_source(m, True, len(found))
        except Exception as exc:
            source_errors.append({"source": f"{m.kind}:{m.identifier}", "error": str(exc)[:300]})
            _mark_source(m, False, error=str(exc))
    db.commit()

    created_ids: list[str] = []
    duplicates_avoided = 0
    filtered_out: list[dict[str, Any]] = []
    for rj in discovered_raw:
        if not rj.title or not rj.apply_url:
            continue
        keep, reasons = filters.evaluate(rj)
        if not keep:
            filtered_out.append({"company": rj.company, "title": rj.title, "source": rj.source_platform, "reasons": reasons})
            continue
        try:
            res = await ingest_raw_job(db, user, profile, rj, llm_client=llm_client)
        except Exception as exc:  # one malformed posting must not abort the cycle
            db.rollback()
            source_errors.append({"source": rj.source_platform, "error": f"Ingest failed for '{rj.title}': {exc}"[:300]})
            continue
        if res["status"] == "created":
            created_ids.append(res["job"].id)
        else:
            duplicates_avoided += 1

    summary = {
        "discovered_count": len(discovered_raw),
        "created_count": len(created_ids),
        "duplicates_avoided": duplicates_avoided,
        "filtered_out_count": len(filtered_out),
        "created_job_ids": created_ids,
        "source_errors": source_errors,
        "skipped_sources": skipped_sources,
        "sources_checked": sources_checked,
        "queries_used": keywords,
        "queries_generated_from_profile": queries_generated,
        "filtered_out": filtered_out[:50],
    }
    record_activity(
        db,
        user.id,
        "DISCOVERY",
        f"Checked {len(sources_checked)} source(s): {len(discovered_raw)} postings, {len(created_ids)} new, "
        f"{duplicates_avoided} duplicates, {len(filtered_out)} filtered out, {len(source_errors)} source error(s).",
        level="WARN" if source_errors else "INFO",
        details={k: v for k, v in summary.items() if k not in ("created_job_ids", "filtered_out")},
        task_id=task_id,
    )
    db.commit()
    return summary
