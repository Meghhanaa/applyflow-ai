from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx
from bs4 import BeautifulSoup

from app.services.jd_analyzer import clean_jd_html


@dataclass
class RawDiscoveredJob:
    source_platform: str
    external_id: str | None
    company: str
    title: str
    location: str | None
    work_mode: str | None
    salary_min: float | None
    salary_max: float | None
    salary_currency: str | None
    salary_text: str | None
    apply_url: str
    source_url: str | None
    description_raw: str
    posted_at: datetime | None = None
    is_sandbox: bool = False


def get_connector_catalog() -> list[dict[str, Any]]:
    return [
        {
            "id": "remotive",
            "name": "Remotive Jobs API",
            "status": "ACTIVE_PUBLIC_API",
            "description": "Official public JSON API for remote software, AI/ML, and data engineering roles.",
            "requires_credentials": False,
        },
        {
            "id": "arbeitnow",
            "name": "Arbeitnow Job Board API",
            "status": "ACTIVE_PUBLIC_API",
            "description": "Official public JSON job feed covering global and European tech roles.",
            "requires_credentials": False,
        },
        {
            "id": "greenhouse",
            "name": "Greenhouse Company Career Boards",
            "status": "ACTIVE_PUBLIC_API",
            "description": "Official public Greenhouse Boards JSON API for target companies (e.g., stripe, figma, discord, databricks).",
            "requires_credentials": False,
        },
        {
            "id": "lever",
            "name": "Lever Company Career Postings",
            "status": "ACTIVE_PUBLIC_API",
            "description": "Official public Lever Postings JSON API for target company career pages.",
            "requires_credentials": False,
        },
        {
            "id": "sandbox_ats",
            "name": "Local Verification ATS Portal",
            "status": "BUILTIN_SANDBOX",
            "description": "Built-in local ATS job board & multi-field application portal for safe end-to-end Playwright testing.",
            "requires_credentials": False,
        },
        {
            "id": "linkedin",
            "name": "LinkedIn Jobs",
            "status": "REQUIRES_OFFICIAL_INTEGRATION_OR_URL_IMPORT",
            "description": "Restricted by LinkedIn Terms/anti-bot controls; use direct JD URL/text import or official partner API.",
            "requires_credentials": True,
        },
        {
            "id": "indeed",
            "name": "Indeed",
            "status": "REQUIRES_OFFICIAL_INTEGRATION_OR_URL_IMPORT",
            "description": "Requires Indeed Publisher/Partner API access; direct JD URL import supported.",
            "requires_credentials": True,
        },
        {
            "id": "naukri",
            "name": "Naukri / Foundit / Instahyre / Cutshort / Wellfound",
            "status": "REQUIRES_OFFICIAL_INTEGRATION_OR_URL_IMPORT",
            "description": "Private authenticated boards; paste any JD URL or text to analyze, tailor resume, and track.",
            "requires_credentials": True,
        },
    ]


async def fetch_remotive_jobs(keywords: list[str], limit: int = 15) -> list[RawDiscoveredJob]:
    results: list[RawDiscoveredJob] = []
    search_q = " ".join(keywords[:2]) if keywords else "software"
    url = "https://remotive.com/api/remote-jobs"
    async with httpx.AsyncClient(timeout=12.0) as client:
        resp = await client.get(url, params={"search": search_q, "limit": limit})
        resp.raise_for_status()
        data = resp.json()
    for item in (data.get("jobs") or [])[:limit]:
        results.append(
            RawDiscoveredJob(
                source_platform="remotive",
                external_id=str(item.get("id")),
                company=item.get("company_name") or "Unknown Company",
                title=item.get("title") or "Untitled Role",
                location=item.get("candidate_required_location") or "Remote",
                work_mode="Remote",
                salary_min=None,
                salary_max=None,
                salary_currency=None,
                salary_text=item.get("salary") or None,
                apply_url=item.get("url") or "",
                source_url=item.get("url"),
                description_raw=item.get("description") or "",
                posted_at=_parse_iso_dt(item.get("publication_date")),
            )
        )
    return results


async def fetch_arbeitnow_jobs(keywords: list[str], limit: int = 15) -> list[RawDiscoveredJob]:
    results: list[RawDiscoveredJob] = []
    async with httpx.AsyncClient(timeout=12.0) as client:
        resp = await client.get("https://www.arbeitnow.com/api/job-board-api")
        resp.raise_for_status()
        data = resp.json()
    kw_lower = [k.lower() for k in keywords if k.strip()]
    for item in data.get("data") or []:
        title = item.get("title") or ""
        desc = item.get("description") or ""
        if kw_lower:
            blob = f"{title} {desc[:600]}".lower()
            if not any(k in blob for k in kw_lower):
                continue
        results.append(
            RawDiscoveredJob(
                source_platform="arbeitnow",
                external_id=item.get("slug"),
                company=item.get("company_name") or "Unknown Company",
                title=title,
                location=item.get("location") or ("Remote" if item.get("remote") else None),
                work_mode="Remote" if item.get("remote") else "Unspecified",
                salary_min=None,
                salary_max=None,
                salary_currency=None,
                salary_text=None,
                apply_url=item.get("url") or "",
                source_url=item.get("url"),
                description_raw=desc,
            )
        )
        if len(results) >= limit:
            break
    return results


async def fetch_greenhouse_company_jobs(company_slug: str, keywords: list[str], limit: int = 15) -> list[RawDiscoveredJob]:
    slug = company_slug.strip().lower()
    if not slug:
        return []
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
    async with httpx.AsyncClient(timeout=12.0) as client:
        resp = await client.get(url, params={"content": "true"})
        resp.raise_for_status()
        data = resp.json()
    kw_lower = [k.lower() for k in keywords if k.strip()]
    results: list[RawDiscoveredJob] = []
    for item in data.get("jobs") or []:
        title = item.get("title") or ""
        content = item.get("content") or ""
        if kw_lower:
            blob = f"{title} {content[:800]}".lower()
            if not any(k in blob for k in kw_lower):
                continue
        loc = (item.get("location") or {}).get("name")
        results.append(
            RawDiscoveredJob(
                source_platform="greenhouse",
                external_id=str(item.get("id")),
                company=slug.replace("-", " ").title(),
                title=title,
                location=loc,
                work_mode="Remote" if loc and "remote" in loc.lower() else "Unspecified",
                salary_min=None,
                salary_max=None,
                salary_currency=None,
                salary_text=None,
                apply_url=item.get("absolute_url") or "",
                source_url=item.get("absolute_url"),
                description_raw=content,
                posted_at=_parse_iso_dt(item.get("updated_at")),
            )
        )
        if len(results) >= limit:
            break
    return results


async def fetch_lever_company_jobs(company_slug: str, keywords: list[str], limit: int = 15) -> list[RawDiscoveredJob]:
    slug = company_slug.strip().lower()
    if not slug:
        return []
    url = f"https://api.lever.co/v0/postings/{slug}"
    async with httpx.AsyncClient(timeout=12.0) as client:
        resp = await client.get(url, params={"mode": "json"})
        resp.raise_for_status()
        items = resp.json()
    kw_lower = [k.lower() for k in keywords if k.strip()]
    results: list[RawDiscoveredJob] = []
    for item in items:
        title = item.get("text") or ""
        desc = item.get("descriptionPlain") or item.get("description") or ""
        lists_txt = "\n".join(
            f"{lst.get('text', '')}\n{lst.get('content', '')}" for lst in (item.get("lists") or [])
        )
        full_desc = f"{desc}\n{lists_txt}".strip()
        if kw_lower:
            blob = f"{title} {full_desc[:800]}".lower()
            if not any(k in blob for k in kw_lower):
                continue
        cats = item.get("categories") or {}
        loc = cats.get("location")
        results.append(
            RawDiscoveredJob(
                source_platform="lever",
                external_id=item.get("id"),
                company=slug.replace("-", " ").title(),
                title=title,
                location=loc,
                work_mode=item.get("workplaceType") or ("Remote" if loc and "remote" in loc.lower() else "Unspecified"),
                salary_min=None,
                salary_max=None,
                salary_currency=None,
                salary_text=None,
                apply_url=item.get("applyUrl") or item.get("hostedUrl") or "",
                source_url=item.get("hostedUrl"),
                description_raw=full_desc,
            )
        )
        if len(results) >= limit:
            break
    return results


async def fetch_job_from_url(url: str) -> RawDiscoveredJob:
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, headers={"User-Agent": "ApplyFlowAI-JobImporter/1.0"}) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        html_body = resp.text

    soup = BeautifulSoup(html_body, "html.parser")
    page_title = (soup.title.string or "").strip() if soup.title and soup.title.string else "Imported Role"
    h1 = soup.find("h1")
    title = h1.get_text(strip=True) if h1 else page_title.split("|")[0].split("-")[0].strip()

    # Try Greenhouse/Lever/domain company extraction
    company = "Imported Company"
    gh_m = re.search(r"boards\.greenhouse\.io/([^/]+)", url, re.I)
    lv_m = re.search(r"jobs\.lever\.co/([^/]+)", url, re.I)
    if gh_m:
        company = gh_m.group(1).replace("-", " ").title()
    elif lv_m:
        company = lv_m.group(1).replace("-", " ").title()
    elif "|" in page_title:
        company = page_title.split("|")[-1].strip()
    elif " at " in page_title:
        company = page_title.split(" at ")[-1].strip()

    main_el = soup.find("main") or soup.find("article") or soup.body
    raw_text = clean_jd_html(str(main_el)) if main_el else clean_jd_html(html_body)

    return RawDiscoveredJob(
        source_platform="direct_url",
        external_id=None,
        company=company[:200],
        title=title[:200],
        location=None,
        work_mode=None,
        salary_min=None,
        salary_max=None,
        salary_currency=None,
        salary_text=None,
        apply_url=str(resp.url),
        source_url=str(resp.url),
        description_raw=raw_text[:20000],
    )


def _parse_iso_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None

