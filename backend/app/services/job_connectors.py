"""Job source connectors.

Every connector here uses a *public, documented, unauthenticated* endpoint that the job
board or ATS publishes for exactly this purpose (embedding/syndicating job listings), or
a public RSS feed, or schema.org ``JobPosting`` structured data that sites publish for
search engines. No login automation, no anti-bot circumvention.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.services.jd_analyzer import clean_jd_html

USER_AGENT = "Karyntra-JobDiscovery/1.1 (+self-hosted personal job search agent)"

# Tests inject an httpx.MockTransport here; production leaves it None.
HTTP_TRANSPORT: httpx.AsyncBaseTransport | None = None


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
    # Phase 1 additions (all optional so existing call sites keep working)
    expires_at: datetime | None = None
    ats_provider: str | None = None
    application_endpoint: str | None = None
    employment_type: str | None = None


# --------------------------------------------------------------------------------------
# HTTP plumbing: shared client + polite per-host rate limiting
# --------------------------------------------------------------------------------------

class _HostRateLimiter:
    def __init__(self, min_interval_s: float = 0.4):
        self.min_interval_s = min_interval_s
        self._last: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def wait(self, url: str) -> None:
        host = urlparse(url).hostname or ""
        lock = self._locks.setdefault(host, asyncio.Lock())
        async with lock:
            delta = time.monotonic() - self._last.get(host, 0.0)
            if delta < self.min_interval_s:
                await asyncio.sleep(self.min_interval_s - delta)
            self._last[host] = time.monotonic()


rate_limiter = _HostRateLimiter()


def http_client(timeout: float = 15.0) -> httpx.AsyncClient:
    kwargs: dict[str, Any] = {
        "timeout": timeout,
        "follow_redirects": True,
        "headers": {"User-Agent": USER_AGENT, "Accept": "application/json, text/html;q=0.9, */*;q=0.8"},
    }
    if HTTP_TRANSPORT is not None:
        kwargs["transport"] = HTTP_TRANSPORT
    return httpx.AsyncClient(**kwargs)


async def _get(client: httpx.AsyncClient, url: str, **kwargs) -> httpx.Response:
    await rate_limiter.wait(url)
    resp = await client.get(url, **kwargs)
    resp.raise_for_status()
    return resp


def _kw_match(keywords: list[str], *texts: str) -> bool:
    kws = [k.lower().strip() for k in keywords if k and k.strip()]
    if not kws:
        return True
    blob = " ".join(t or "" for t in texts).lower()
    return any(k in blob for k in kws)


def _slug_company(slug: str) -> str:
    return slug.replace("-", " ").replace("_", " ").title()


def _parse_iso_dt(raw: Any) -> datetime | None:
    if not raw:
        return None
    if isinstance(raw, (int, float)):
        # epoch seconds or ms
        val = raw / 1000 if raw > 10_000_000_000 else raw
        return datetime.fromtimestamp(val, tz=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    try:
        dt = datetime.strptime(str(raw).strip()[:10], "%Y-%m-%d")
        return dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _mode_from(loc: str | None, remote_flag: bool | None = None, workplace: str | None = None) -> str:
    w = (workplace or "").lower()
    if remote_flag or w in ("remote",) or (loc and "remote" in loc.lower()):
        return "Remote"
    if w in ("hybrid",):
        return "Hybrid"
    if w in ("onsite", "on-site", "in-office", "office"):
        return "Onsite"
    return "Unspecified"


# --------------------------------------------------------------------------------------
# Catalog
# --------------------------------------------------------------------------------------

def get_connector_catalog() -> list[dict[str, Any]]:
    return [
        {"id": "remotive", "name": "Remotive Jobs API", "status": "ACTIVE_PUBLIC_API", "scope": "search",
         "description": "Official public JSON API for remote roles.", "requires_credentials": False},
        {"id": "arbeitnow", "name": "Arbeitnow Job Board API", "status": "ACTIVE_PUBLIC_API", "scope": "search",
         "description": "Official public JSON job feed covering global and European tech roles.", "requires_credentials": False},
        {"id": "greenhouse", "name": "Greenhouse Job Boards", "status": "ACTIVE_PUBLIC_API", "scope": "company",
         "description": "Public Greenhouse Job Board API. Add company board slugs as monitored sources.", "requires_credentials": False},
        {"id": "lever", "name": "Lever Postings", "status": "ACTIVE_PUBLIC_API", "scope": "company",
         "description": "Public Lever Postings API per company.", "requires_credentials": False},
        {"id": "ashby", "name": "Ashby Job Boards", "status": "ACTIVE_PUBLIC_API", "scope": "company",
         "description": "Public Ashby Posting API (includes compensation when published).", "requires_credentials": False},
        {"id": "smartrecruiters", "name": "SmartRecruiters Postings", "status": "ACTIVE_PUBLIC_API", "scope": "company",
         "description": "Public SmartRecruiters Posting API per company identifier.", "requires_credentials": False},
        {"id": "workable", "name": "Workable Careers", "status": "ACTIVE_PUBLIC_API", "scope": "company",
         "description": "Public Workable careers widget API per account subdomain.", "requires_credentials": False},
        {"id": "rss", "name": "RSS / Atom Job Feeds", "status": "ACTIVE_PUBLIC_FEED", "scope": "feed",
         "description": "Any public job RSS/Atom feed (e.g. We Work Remotely category feeds).", "requires_credentials": False},
        {"id": "career_page", "name": "Company Career Pages", "status": "ACTIVE_STRUCTURED_DATA", "scope": "company",
         "description": "Monitors a careers URL: reads schema.org JobPosting data or detects an embedded Greenhouse/Lever/Ashby/Workable board.",
         "requires_credentials": False},
        {"id": "sandbox_ats", "name": "Local Verification ATS Portal", "status": "BUILTIN_SANDBOX", "scope": "search",
         "description": "Built-in local ATS job board & application portal for safe end-to-end testing.", "requires_credentials": False},
        {"id": "linkedin", "name": "LinkedIn Jobs", "status": "URL_IMPORT_ONLY", "scope": "manual",
         "description": "LinkedIn prohibits automated access. Paste the JD text, or the employer's own ATS link from the posting.",
         "requires_credentials": True},
        {"id": "indeed", "name": "Indeed", "status": "URL_IMPORT_ONLY", "scope": "manual",
         "description": "Indeed's publisher API is closed to new partners and its terms prohibit scraping. Paste JD text or the employer ATS link.",
         "requires_credentials": True},
        {"id": "naukri", "name": "Naukri / Instahyre / Cutshort / Wellfound", "status": "URL_IMPORT_ONLY", "scope": "manual",
         "description": "Login-gated boards without public APIs. Paste JD text; employer ATS links are auto-detected.",
         "requires_credentials": True},
    ]


# --------------------------------------------------------------------------------------
# Search-style boards
# --------------------------------------------------------------------------------------

async def fetch_remotive_jobs(keywords: list[str], limit: int = 15) -> list[RawDiscoveredJob]:
    results: list[RawDiscoveredJob] = []
    search_q = " ".join(keywords[:2]) if keywords else "software"
    async with http_client(12.0) as client:
        data = (await _get(client, "https://remotive.com/api/remote-jobs", params={"search": search_q, "limit": limit})).json()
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
                employment_type=item.get("job_type"),
            )
        )
    return results


async def fetch_arbeitnow_jobs(keywords: list[str], limit: int = 15) -> list[RawDiscoveredJob]:
    results: list[RawDiscoveredJob] = []
    async with http_client(12.0) as client:
        data = (await _get(client, "https://www.arbeitnow.com/api/job-board-api")).json()
    for item in data.get("data") or []:
        title = item.get("title") or ""
        desc = item.get("description") or ""
        if not _kw_match(keywords, title, desc[:600]):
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
                posted_at=_parse_iso_dt(item.get("created_at")),
            )
        )
        if len(results) >= limit:
            break
    return results


# --------------------------------------------------------------------------------------
# Company ATS boards
# --------------------------------------------------------------------------------------

async def fetch_greenhouse_company_jobs(company_slug: str, keywords: list[str], limit: int = 15) -> list[RawDiscoveredJob]:
    slug = company_slug.strip().lower()
    if not slug:
        return []
    async with http_client(12.0) as client:
        data = (await _get(client, f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", params={"content": "true"})).json()
    results: list[RawDiscoveredJob] = []
    for item in data.get("jobs") or []:
        title = item.get("title") or ""
        content = item.get("content") or ""
        if not _kw_match(keywords, title, content[:800]):
            continue
        results.append(greenhouse_item_to_raw(item, slug))
        if len(results) >= limit:
            break
    return results


def greenhouse_item_to_raw(item: dict, slug: str) -> RawDiscoveredJob:
    loc = (item.get("location") or {}).get("name")
    url = item.get("absolute_url") or f"https://job-boards.greenhouse.io/{slug}/jobs/{item.get('id')}"
    return RawDiscoveredJob(
        source_platform="greenhouse",
        external_id=str(item.get("id")),
        company=item.get("company_name") or _slug_company(slug),
        title=item.get("title") or "",
        location=loc,
        work_mode=_mode_from(loc),
        salary_min=None,
        salary_max=None,
        salary_currency=None,
        salary_text=None,
        apply_url=url,
        source_url=url,
        description_raw=item.get("content") or "",
        posted_at=_parse_iso_dt(item.get("first_published") or item.get("updated_at")),
        ats_provider="greenhouse",
        application_endpoint=url,
    )


async def fetch_lever_company_jobs(company_slug: str, keywords: list[str], limit: int = 15) -> list[RawDiscoveredJob]:
    slug = company_slug.strip().lower()
    if not slug:
        return []
    async with http_client(12.0) as client:
        items = (await _get(client, f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"})).json()
    results: list[RawDiscoveredJob] = []
    for item in items:
        raw = lever_item_to_raw(item, slug)
        if not _kw_match(keywords, raw.title, raw.description_raw[:800]):
            continue
        results.append(raw)
        if len(results) >= limit:
            break
    return results


def lever_item_to_raw(item: dict, slug: str) -> RawDiscoveredJob:
    desc = item.get("descriptionPlain") or item.get("description") or ""
    lists_txt = "\n".join(f"{lst.get('text', '')}\n{lst.get('content', '')}" for lst in (item.get("lists") or []))
    extra = item.get("additionalPlain") or item.get("additional") or ""
    full_desc = f"{desc}\n{lists_txt}\n{extra}".strip()
    cats = item.get("categories") or {}
    loc = cats.get("location")
    sal = item.get("salaryRange") or {}
    hosted = item.get("hostedUrl") or f"https://jobs.lever.co/{slug}/{item.get('id')}"
    return RawDiscoveredJob(
        source_platform="lever",
        external_id=item.get("id"),
        company=_slug_company(slug),
        title=item.get("text") or "",
        location=loc,
        work_mode=_mode_from(loc, workplace=item.get("workplaceType")),
        salary_min=float(sal["min"]) if sal.get("min") is not None else None,
        salary_max=float(sal["max"]) if sal.get("max") is not None else None,
        salary_currency=sal.get("currency"),
        salary_text=(f"{sal.get('currency', '')} {sal.get('min')}–{sal.get('max')} {sal.get('interval', '')}".strip() if sal else None),
        apply_url=item.get("applyUrl") or f"{hosted}/apply",
        source_url=hosted,
        description_raw=full_desc,
        posted_at=_parse_iso_dt(item.get("createdAt")),
        ats_provider="lever",
        application_endpoint=item.get("applyUrl") or f"{hosted}/apply",
        employment_type=cats.get("commitment"),
    )


async def fetch_ashby_company_jobs(board_name: str, keywords: list[str], limit: int = 15) -> list[RawDiscoveredJob]:
    """Ashby public posting API: https://developers.ashbyhq.com/docs/public-job-posting-api"""
    board = board_name.strip()
    if not board:
        return []
    async with http_client(12.0) as client:
        data = (
            await _get(client, f"https://api.ashbyhq.com/posting-api/job-board/{board}", params={"includeCompensation": "true"})
        ).json()
    results: list[RawDiscoveredJob] = []
    for item in data.get("jobs") or []:
        if item.get("isListed") is False:
            continue
        raw = ashby_item_to_raw(item, board)
        if not _kw_match(keywords, raw.title, raw.description_raw[:800]):
            continue
        results.append(raw)
        if len(results) >= limit:
            break
    return results


def ashby_item_to_raw(item: dict, board: str) -> RawDiscoveredJob:
    loc = item.get("location")
    s_min = s_max = None
    s_cur = None
    comp = item.get("compensation") or {}
    for comp_part in comp.get("summaryComponents") or []:
        if (comp_part.get("compensationType") or "").lower() == "salary":
            s_min = comp_part.get("minValue")
            s_max = comp_part.get("maxValue")
            s_cur = comp_part.get("currencyCode")
            break
    job_url = item.get("jobUrl") or f"https://jobs.ashbyhq.com/{board}/{item.get('id')}"
    apply = item.get("applyUrl") or f"{job_url}/application"
    return RawDiscoveredJob(
        source_platform="ashby",
        external_id=item.get("id"),
        company=_slug_company(board),
        title=item.get("title") or "",
        location=loc,
        work_mode=_mode_from(loc, remote_flag=item.get("isRemote"), workplace=item.get("workplaceType")),
        salary_min=float(s_min) if s_min is not None else None,
        salary_max=float(s_max) if s_max is not None else None,
        salary_currency=s_cur,
        salary_text=comp.get("compensationTierSummary") or comp.get("scrapeableCompensationSalarySummary"),
        apply_url=apply,
        source_url=job_url,
        description_raw=item.get("descriptionHtml") or item.get("descriptionPlain") or "",
        posted_at=_parse_iso_dt(item.get("publishedAt")),
        ats_provider="ashby",
        application_endpoint=apply,
        employment_type=item.get("employmentType"),
    )


async def fetch_smartrecruiters_company_jobs(company_id: str, keywords: list[str], limit: int = 15) -> list[RawDiscoveredJob]:
    """SmartRecruiters public Posting API: list, then fetch details for matching postings."""
    cid = company_id.strip()
    if not cid:
        return []
    base = f"https://api.smartrecruiters.com/v1/companies/{cid}/postings"
    params: dict[str, Any] = {"limit": 100}
    q = " ".join(keywords[:1]).strip()
    if q:
        params["q"] = q
    results: list[RawDiscoveredJob] = []
    async with http_client(12.0) as client:
        listing = (await _get(client, base, params=params)).json()
        for summary in listing.get("content") or []:
            if not _kw_match(keywords, summary.get("name") or ""):
                continue
            detail = (await _get(client, f"{base}/{summary['id']}")).json()
            results.append(smartrecruiters_detail_to_raw(detail, cid))
            if len(results) >= limit:
                break
    return results


def smartrecruiters_detail_to_raw(detail: dict, company_id: str) -> RawDiscoveredJob:
    loc = detail.get("location") or {}
    loc_text = loc.get("fullLocation") or ", ".join(p for p in [loc.get("city"), loc.get("region"), loc.get("country")] if p) or None
    sections = ((detail.get("jobAd") or {}).get("sections")) or {}
    parts = []
    for key in ("jobDescription", "qualifications", "additionalInformation", "companyDescription"):
        sec = sections.get(key) or {}
        if sec.get("text"):
            parts.append(f"<h3>{sec.get('title') or key}</h3>{sec['text']}")
    posting_url = detail.get("postingUrl") or f"https://jobs.smartrecruiters.com/{company_id}/{detail.get('id')}"
    apply = detail.get("applyUrl") or posting_url
    return RawDiscoveredJob(
        source_platform="smartrecruiters",
        external_id=str(detail.get("id")),
        company=(detail.get("company") or {}).get("name") or _slug_company(company_id),
        title=detail.get("name") or "",
        location=loc_text,
        work_mode=_mode_from(loc_text, remote_flag=loc.get("remote")),
        salary_min=None,
        salary_max=None,
        salary_currency=None,
        salary_text=None,
        apply_url=apply,
        source_url=posting_url,
        description_raw="\n".join(parts),
        posted_at=_parse_iso_dt(detail.get("releasedDate")),
        ats_provider="smartrecruiters",
        application_endpoint=apply,
        employment_type=((detail.get("typeOfEmployment") or {}).get("label")),
    )


async def fetch_workable_company_jobs(account: str, keywords: list[str], limit: int = 15) -> list[RawDiscoveredJob]:
    """Workable public careers widget API (the same feed Workable's embeddable widget uses)."""
    acct = account.strip().lower()
    if not acct:
        return []
    async with http_client(12.0) as client:
        data = (await _get(client, f"https://apply.workable.com/api/v1/widget/accounts/{acct}", params={"details": "true"})).json()
    company = data.get("name") or _slug_company(acct)
    results: list[RawDiscoveredJob] = []
    for item in data.get("jobs") or []:
        raw = workable_item_to_raw(item, acct, company)
        if not _kw_match(keywords, raw.title, raw.description_raw[:800]):
            continue
        results.append(raw)
        if len(results) >= limit:
            break
    return results


def workable_item_to_raw(item: dict, account: str, company: str) -> RawDiscoveredJob:
    loc = ", ".join(p for p in [item.get("city"), item.get("state"), item.get("country")] if p) or None
    shortcode = item.get("shortcode") or item.get("code")
    url = item.get("url") or item.get("shortlink") or f"https://apply.workable.com/{account}/j/{shortcode}/"
    apply = item.get("application_url") or f"https://apply.workable.com/{account}/j/{shortcode}/apply/"
    return RawDiscoveredJob(
        source_platform="workable",
        external_id=shortcode,
        company=company,
        title=item.get("title") or "",
        location=loc or ("Remote" if item.get("telecommuting") else None),
        work_mode="Remote" if item.get("telecommuting") else _mode_from(loc),
        salary_min=None,
        salary_max=None,
        salary_currency=None,
        salary_text=None,
        apply_url=apply,
        source_url=url,
        description_raw=item.get("description") or "",
        posted_at=_parse_iso_dt(item.get("published_on") or item.get("created_at")),
        ats_provider="workable",
        application_endpoint=apply,
        employment_type=item.get("employment_type"),
    )


# --------------------------------------------------------------------------------------
# RSS / Atom feeds
# --------------------------------------------------------------------------------------

def parse_job_feed(xml_text: str, feed_url: str) -> list[RawDiscoveredJob]:
    root = ET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
    ns_atom = "{http://www.w3.org/2005/Atom}"
    host = urlparse(feed_url).hostname or "rss"
    items = root.findall(".//item")
    out: list[RawDiscoveredJob] = []
    if items:
        for it in items:
            title = (it.findtext("title") or "").strip()
            link = (it.findtext("link") or "").strip()
            desc = it.findtext("description") or it.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or ""
            pub = it.findtext("pubDate")
            company, role = _split_feed_title(title)
            region = it.findtext("region") or it.findtext("location")
            posted = None
            if pub:
                try:
                    posted = parsedate_to_datetime(pub)
                except (TypeError, ValueError):
                    posted = _parse_iso_dt(pub)
            out.append(
                RawDiscoveredJob(
                    source_platform=f"rss:{host}",
                    external_id=(it.findtext("guid") or link)[:255],
                    company=company or host,
                    title=role or title,
                    location=region,
                    work_mode=_mode_from(region or title),
                    salary_min=None, salary_max=None, salary_currency=None, salary_text=None,
                    apply_url=link,
                    source_url=link,
                    description_raw=desc,
                    posted_at=posted,
                )
            )
        return out
    for entry in root.findall(f"{ns_atom}entry"):
        title = (entry.findtext(f"{ns_atom}title") or "").strip()
        link_el = entry.find(f"{ns_atom}link")
        link = link_el.get("href") if link_el is not None else ""
        desc = entry.findtext(f"{ns_atom}content") or entry.findtext(f"{ns_atom}summary") or ""
        company, role = _split_feed_title(title)
        out.append(
            RawDiscoveredJob(
                source_platform=f"rss:{host}",
                external_id=(entry.findtext(f"{ns_atom}id") or link)[:255],
                company=company or host,
                title=role or title,
                location=None,
                work_mode=_mode_from(title),
                salary_min=None, salary_max=None, salary_currency=None, salary_text=None,
                apply_url=link,
                source_url=link,
                description_raw=desc,
                posted_at=_parse_iso_dt(entry.findtext(f"{ns_atom}updated") or entry.findtext(f"{ns_atom}published")),
            )
        )
    return out


def _split_feed_title(title: str) -> tuple[str | None, str | None]:
    """'Acme Corp: Senior Backend Engineer' or 'Senior Backend Engineer at Acme Corp'."""
    m = re.match(r"^\s*([^:]{2,80}):\s+(.+)$", title)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    m = re.match(r"^(.+?)\s+at\s+([^|]{2,80})$", title)
    if m:
        return m.group(2).strip(), m.group(1).strip()
    return None, None


async def fetch_rss_jobs(feed_url: str, keywords: list[str], limit: int = 20) -> list[RawDiscoveredJob]:
    async with http_client(12.0) as client:
        text = (await _get(client, feed_url, headers={"Accept": "application/rss+xml, application/atom+xml, application/xml"})).text
    jobs = parse_job_feed(text, feed_url)
    return [j for j in jobs if _kw_match(keywords, j.title, clean_jd_html(j.description_raw)[:800])][:limit]


# --------------------------------------------------------------------------------------
# schema.org JobPosting (JSON-LD) — used by career pages and the URL intelligence service
# --------------------------------------------------------------------------------------

def extract_jsonld_jobpostings(html_text: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html_text, "html.parser")
    found: list[dict[str, Any]] = []

    def _walk(node: Any) -> None:
        if isinstance(node, list):
            for n in node:
                _walk(n)
        elif isinstance(node, dict):
            t = node.get("@type")
            types = t if isinstance(t, list) else [t]
            if "JobPosting" in types:
                found.append(node)
            for key in ("@graph", "itemListElement", "item", "mainEntity"):
                if key in node:
                    _walk(node[key])

    for tag in soup.find_all("script", attrs={"type": re.compile(r"application/ld\+json", re.I)}):
        raw = tag.string or tag.get_text() or ""
        raw = raw.strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            # Some sites emit trailing commas / control chars; try a light cleanup once.
            try:
                data = json.loads(re.sub(r",\s*([}\]])", r"\1", raw.replace("\n", " ")))
            except json.JSONDecodeError:
                continue
        _walk(data)
    return found


def _jsonld_text(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, str):
        return val
    if isinstance(val, dict):
        return val.get("name") or val.get("value") or None
    if isinstance(val, list) and val:
        return _jsonld_text(val[0])
    return str(val)


def _jsonld_location(job: dict) -> tuple[str | None, bool]:
    remote = str(job.get("jobLocationType") or "").upper() == "TELECOMMUTE"
    locs = job.get("jobLocation")
    locs = locs if isinstance(locs, list) else ([locs] if locs else [])
    names: list[str] = []
    for loc in locs:
        if not isinstance(loc, dict):
            continue
        addr = loc.get("address") or {}
        if isinstance(addr, str):
            names.append(addr)
            continue
        parts = [addr.get("addressLocality"), addr.get("addressRegion"), _jsonld_text(addr.get("addressCountry"))]
        name = ", ".join(p for p in parts if p)
        if name:
            names.append(name)
    if not names and remote:
        app_loc = job.get("applicantLocationRequirements")
        app_loc = app_loc if isinstance(app_loc, list) else ([app_loc] if app_loc else [])
        req = [_jsonld_text(a) for a in app_loc if a]
        names.append("Remote" + (f" ({', '.join(r for r in req if r)})" if req else ""))
    return ("; ".join(dict.fromkeys(names)) or None), remote


def _jsonld_salary(job: dict) -> tuple[float | None, float | None, str | None, str | None]:
    sal = job.get("baseSalary") or job.get("estimatedSalary")
    if isinstance(sal, list):
        sal = sal[0] if sal else None
    if not isinstance(sal, dict):
        return None, None, None, None
    cur = sal.get("currency")
    val = sal.get("value")
    if isinstance(val, dict):
        lo = val.get("minValue", val.get("value"))
        hi = val.get("maxValue", val.get("value"))
        unit = val.get("unitText")
    else:
        lo = hi = val
        unit = None
    try:
        lo_f = float(lo) if lo not in (None, "") else None
        hi_f = float(hi) if hi not in (None, "") else None
    except (TypeError, ValueError):
        return None, None, cur, None
    text = None
    if lo_f is not None or hi_f is not None:
        text = f"{cur or ''} {lo_f:,.0f}–{hi_f:,.0f}".strip() if (lo_f is not None and hi_f is not None) else None
        if text and unit:
            text += f" per {str(unit).lower()}"
        # Normalize hourly/monthly to annual for filters
        factor = {"HOUR": 2080, "DAY": 260, "WEEK": 52, "MONTH": 12}.get(str(unit or "").upper(), 1)
        lo_f = lo_f * factor if lo_f is not None else None
        hi_f = hi_f * factor if hi_f is not None else None
    return lo_f, hi_f, cur, text


def jsonld_to_raw_job(job: dict, page_url: str, source_platform: str = "career_page") -> RawDiscoveredJob:
    org = job.get("hiringOrganization")
    company = _jsonld_text(org) or "Unknown Company"
    location, remote = _jsonld_location(job)
    s_min, s_max, s_cur, s_text = _jsonld_salary(job)
    url = _jsonld_text(job.get("url")) or page_url
    ident = job.get("identifier")
    ext_id = _jsonld_text(ident) if ident else None
    emp = job.get("employmentType")
    emp_text = ", ".join(emp) if isinstance(emp, list) else (emp if isinstance(emp, str) else None)
    return RawDiscoveredJob(
        source_platform=source_platform,
        external_id=str(ext_id)[:255] if ext_id else None,
        company=str(company)[:200],
        title=str(job.get("title") or "").strip()[:200],
        location=location,
        work_mode="Remote" if remote else _mode_from(location),
        salary_min=s_min,
        salary_max=s_max,
        salary_currency=s_cur,
        salary_text=s_text,
        apply_url=url,
        source_url=page_url,
        description_raw=str(job.get("description") or ""),
        posted_at=_parse_iso_dt(job.get("datePosted")),
        expires_at=_parse_iso_dt(job.get("validThrough")),
        employment_type=emp_text,
    )


_EMBED_PATTERNS: list[tuple[str, str]] = [
    ("greenhouse", r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board(?:/js)?\?for=)?([a-z0-9_-]+)"),
    ("lever", r"jobs(?:\.eu)?\.lever\.co/([a-z0-9_.-]+)"),
    ("ashby", r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)"),
    ("workable", r"apply\.workable\.com/([a-z0-9_-]+)"),
    ("smartrecruiters", r"(?:careers|jobs)\.smartrecruiters\.com/([A-Za-z0-9_-]+)"),
]
_EMBED_IGNORE = {"embed", "api", "v1", "j", "jobs", "static", "assets", "js"}


def detect_embedded_ats_boards(html_text: str) -> list[tuple[str, str]]:
    """Finds ATS boards a careers page embeds or links to: [(provider, slug)]."""
    out: list[tuple[str, str]] = []
    for provider, pat in _EMBED_PATTERNS:
        for m in re.finditer(pat, html_text, re.I):
            slug = m.group(1).strip("/").split("/")[0]
            if slug.lower() in _EMBED_IGNORE:
                continue
            if (provider, slug) not in out:
                out.append((provider, slug))
    return out


async def fetch_career_page_jobs(page_url: str, keywords: list[str], limit: int = 20) -> list[RawDiscoveredJob]:
    """Monitors a company careers page.

    1. schema.org JobPosting entries on the page itself.
    2. Otherwise, an embedded/linked public ATS board (Greenhouse/Lever/Ashby/Workable/SmartRecruiters)
       is fetched through its public API.
    """
    async with http_client(15.0) as client:
        html_text = (await _get(client, page_url, headers={"Accept": "text/html"})).text
    postings = extract_jsonld_jobpostings(html_text)
    results: list[RawDiscoveredJob] = []
    for jp in postings:
        raw = jsonld_to_raw_job(jp, page_url)
        if raw.title and _kw_match(keywords, raw.title, clean_jd_html(raw.description_raw)[:800]):
            results.append(raw)
    if results:
        return results[:limit]
    for provider, slug in detect_embedded_ats_boards(html_text)[:3]:
        fetcher = COMPANY_BOARD_FETCHERS.get(provider)
        if fetcher:
            results.extend(await fetcher(slug, keywords, limit))
        if len(results) >= limit:
            break
    return results[:limit]


COMPANY_BOARD_FETCHERS = {
    "greenhouse": fetch_greenhouse_company_jobs,
    "lever": fetch_lever_company_jobs,
    "ashby": fetch_ashby_company_jobs,
    "smartrecruiters": fetch_smartrecruiters_company_jobs,
    "workable": fetch_workable_company_jobs,
}


# --------------------------------------------------------------------------------------
# Back-compat: one-off URL import now delegates to the Universal Job URL Intelligence service
# --------------------------------------------------------------------------------------

async def fetch_job_from_url(url: str) -> RawDiscoveredJob:
    from app.services.job_url_intelligence import analyze_job_url

    result = await analyze_job_url(url)
    if result.raw_job is None:
        raise ValueError("; ".join(result.warnings) or "Could not extract a job description from this URL.")
    return result.raw_job


def html_fallback_extract(html_body: str, final_url: str) -> RawDiscoveredJob:
    """Heuristic extraction for pages without structured data (original importer logic, kept)."""
    soup = BeautifulSoup(html_body, "html.parser")
    page_title = (soup.title.string or "").strip() if soup.title and soup.title.string else "Imported Role"
    og_site = soup.find("meta", attrs={"property": "og:site_name"})
    h1 = soup.find("h1")
    title = h1.get_text(strip=True) if h1 else re.split(r"\s[|–-]\s", page_title)[0].strip()

    company = "Imported Company"
    gh_m = re.search(r"greenhouse\.io/([^/]+)", final_url, re.I)
    lv_m = re.search(r"jobs\.lever\.co/([^/]+)", final_url, re.I)
    if gh_m:
        company = _slug_company(gh_m.group(1))
    elif lv_m:
        company = _slug_company(lv_m.group(1))
    elif og_site and og_site.get("content"):
        company = og_site["content"].strip()
    elif " at " in page_title:
        company = page_title.split(" at ")[-1].split("|")[0].strip()
    elif "|" in page_title:
        company = page_title.split("|")[-1].strip()

    main_el = soup.find("main") or soup.find("article") or soup.body
    raw_text = clean_jd_html(str(main_el)) if main_el else clean_jd_html(html_body)

    apply_link = None
    for a in soup.find_all("a", href=True):
        if re.search(r"\bapply\b", a.get_text(" ", strip=True), re.I):
            apply_link = urljoin(final_url, a["href"])
            break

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
        apply_url=apply_link or final_url,
        source_url=final_url,
        description_raw=raw_text[:20000],
        application_endpoint=apply_link,
    )
