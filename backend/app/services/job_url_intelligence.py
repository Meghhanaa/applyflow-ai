"""Universal Job URL Intelligence.

Given any job URL: identify the source, extract the complete JD, resolve the real
application endpoint, recognize the ATS, and decide which application workflow applies.

Extraction ladder (stops at the first complete result):
  1. Provider's public structured API (Greenhouse, Lever, Ashby, SmartRecruiters, Workable)
  2. schema.org JobPosting JSON-LD in the server-rendered page
  3. HTML heuristics
  4. Rendered page (Playwright) → JSON-LD → HTML heuristics   [dynamic sites]

Sites whose terms prohibit automated access (LinkedIn, Indeed, Glassdoor, Naukri, …) are
recognized but *not fetched*; the result says so and asks the user to paste the JD text
or the employer's own ATS link.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from app.services.jd_analyzer import clean_jd_html
from app.services.job_connectors import (
    RawDiscoveredJob,
    _get,
    ashby_item_to_raw,
    detect_embedded_ats_boards,
    extract_jsonld_jobpostings,
    greenhouse_item_to_raw,
    html_fallback_extract,
    http_client,
    jsonld_to_raw_job,
    lever_item_to_raw,
    smartrecruiters_detail_to_raw,
    workable_item_to_raw,
)

logger = logging.getLogger("karyntra.url_intelligence")


class UnsafeUrlError(ValueError):
    pass


def assert_public_http_url(url: str) -> None:
    """Blocks server-side fetches of internal addresses (SSRF) for user-supplied URLs.

    Set KARYNTRA_ALLOW_PRIVATE_URLS=1 to allow private hosts (local development only).
    """
    import ipaddress
    import os
    import socket

    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise UnsafeUrlError("Only http(s) URLs are supported.")
    if os.getenv("KARYNTRA_ALLOW_PRIVATE_URLS") == "1":
        return
    host = parsed.hostname
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise UnsafeUrlError(f"Host '{host}' could not be resolved.")
    nat64 = ipaddress.ip_network("64:ff9b::/96")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        # Unwrap IPv6 forms that carry an IPv4 address (NAT64 networks, IPv4-mapped) and judge the IPv4.
        if ip.version == 6:
            if ip.ipv4_mapped:
                ip = ip.ipv4_mapped
            elif ip in nat64:
                ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if not ip.is_global or ip.is_multicast:
            raise UnsafeUrlError(f"Refusing to fetch internal address {ip} for host '{host}'.")


@dataclass
class ProviderMatch:
    provider: str  # greenhouse | lever | ashby | ... | generic
    category: str  # ats | job_board | aggregator | sandbox | generic
    company_slug: str | None = None
    job_id: str | None = None
    fetch_policy: str = "allowed"  # allowed | user_paste_required
    requires_candidate_account: bool = False
    note: str | None = None


@dataclass
class UrlIntelligenceResult:
    url: str
    provider: ProviderMatch
    raw_job: RawDiscoveredJob | None
    extraction_method: str | None  # ats_api | json_ld | html | rendered_json_ld | rendered_html
    application_endpoint: str | None
    application_provider: str | None
    workflow: str  # PORTAL_ADAPTER | GENERIC_BROWSER_AGENT | MANUAL_IMPORT
    complete: bool
    warnings: list[str] = field(default_factory=list)
    ats_questions: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        rj = self.raw_job
        return {
            "url": self.url,
            "provider": self.provider.__dict__,
            "extraction_method": self.extraction_method,
            "application_endpoint": self.application_endpoint,
            "application_provider": self.application_provider,
            "workflow": self.workflow,
            "complete": self.complete,
            "warnings": self.warnings,
            "ats_questions": self.ats_questions,
            "job": None
            if rj is None
            else {
                "company": rj.company,
                "title": rj.title,
                "location": rj.location,
                "work_mode": rj.work_mode,
                "salary_text": rj.salary_text,
                "salary_min": rj.salary_min,
                "salary_max": rj.salary_max,
                "salary_currency": rj.salary_currency,
                "employment_type": rj.employment_type,
                "posted_at": rj.posted_at.isoformat() if rj.posted_at else None,
                "expires_at": rj.expires_at.isoformat() if rj.expires_at else None,
                "description_chars": len(clean_jd_html(rj.description_raw)),
            },
        }


# Providers we have a dedicated Playwright portal adapter for (app/services/application_agent.py)
ADAPTER_PROVIDERS = {"greenhouse", "lever", "ashby", "sandbox_ats"}

# (provider, category, host regex, path regex with optional (?P<slug>) / (?P<job>) groups, policy, needs_account)
_PROVIDER_RULES: list[tuple[str, str, str, str | None, str, bool]] = [
    ("greenhouse", "ats", r"(^|\.)(boards|job-boards)(\.eu)?\.greenhouse\.io$", r"^/(?:embed/job_app)?/?(?P<slug>[^/?]+)?(?:/jobs/(?P<job>\d+))?", "allowed", False),
    ("lever", "ats", r"^jobs(\.eu)?\.lever\.co$", r"^/(?P<slug>[^/]+)(?:/(?P<job>[0-9a-f-]{36}))?", "allowed", False),
    ("ashby", "ats", r"^jobs\.ashbyhq\.com$", r"^/(?P<slug>[^/]+)(?:/(?P<job>[0-9a-f-]{36}))?", "allowed", False),
    ("workable", "ats", r"^apply\.workable\.com$", r"^/(?P<slug>[^/]+)(?:/j/(?P<job>[A-Z0-9]+))?", "allowed", False),
    ("workable", "ats", r"^(?P<slug>[a-z0-9-]+)\.workable\.com$", r"^/(?:jobs|j)/(?P<job>[A-Z0-9]+)", "allowed", False),
    ("smartrecruiters", "ats", r"^(jobs|careers)\.smartrecruiters\.com$", r"^/(?P<slug>[^/]+)(?:/(?P<job>\d+))?", "allowed", False),
    ("workday", "ats", r"\.myworkdayjobs\.com$|\.myworkdaysite\.com$", None, "allowed", True),
    ("icims", "ats", r"\.icims\.com$", None, "allowed", True),
    ("taleo", "ats", r"\.taleo\.net$", None, "allowed", True),
    ("successfactors", "ats", r"\.successfactors\.(com|eu)$|jobs\.sap\.com$", None, "allowed", True),
    ("bamboohr", "ats", r"\.bamboohr\.com$", None, "allowed", False),
    ("recruitee", "ats", r"\.recruitee\.com$", None, "allowed", False),
    ("personio", "ats", r"\.jobs\.personio\.(de|com)$", None, "allowed", False),
    ("teamtailor", "ats", r"\.teamtailor\.com$", None, "allowed", False),
    ("breezy", "ats", r"\.breezy\.hr$", None, "allowed", False),
    ("jazzhr", "ats", r"\.applytojob\.com$", None, "allowed", False),
    ("jobvite", "ats", r"jobs\.jobvite\.com$", None, "allowed", False),
    ("zoho_recruit", "ats", r"\.zohorecruit\.(com|in|eu)$", None, "allowed", False),
    ("freshteam", "ats", r"\.freshteam\.com$", None, "allowed", False),
    ("keka", "ats", r"\.keka\.com$", None, "allowed", False),
    ("darwinbox", "ats", r"\.darwinbox\.in$", None, "allowed", True),
    ("remotive", "job_board", r"(^|\.)remotive\.com$", None, "allowed", False),
    ("arbeitnow", "job_board", r"(^|\.)arbeitnow\.com$", None, "allowed", False),
    ("weworkremotely", "job_board", r"(^|\.)weworkremotely\.com$", None, "allowed", False),
    ("linkedin", "job_board", r"(^|\.)linkedin\.com$", None, "user_paste_required", True),
    ("indeed", "job_board", r"(^|\.)indeed\.(com|co\.in|co\.uk|ca|de|fr)$", None, "user_paste_required", True),
    ("glassdoor", "job_board", r"(^|\.)glassdoor\.(com|co\.in|co\.uk)$", None, "user_paste_required", True),
    ("naukri", "job_board", r"(^|\.)naukri\.com$", None, "user_paste_required", True),
    ("foundit", "job_board", r"(^|\.)(foundit\.in|monsterindia\.com)$", None, "user_paste_required", True),
    ("wellfound", "job_board", r"(^|\.)(wellfound\.com|angel\.co)$", None, "user_paste_required", True),
    ("instahyre", "job_board", r"(^|\.)instahyre\.com$", None, "user_paste_required", True),
    ("cutshort", "job_board", r"(^|\.)cutshort\.io$", None, "user_paste_required", True),
]

_RESTRICTED_NOTE = (
    "{name} does not permit automated access, so Karyntra will not fetch this page. "
    "Paste the job description text (Jobs → Import → Paste JD), or open the posting and paste the "
    "employer's own application link (Greenhouse, Lever, Ashby, Workday, etc.) — those are imported automatically."
)


def detect_provider(url: str) -> ProviderMatch:
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    path = parsed.path or "/"
    qs = parse_qs(parsed.query)

    if "/api/v1/sandbox/apply/" in path:
        return ProviderMatch("sandbox_ats", "sandbox", job_id=path.rstrip("/").split("/")[-1])

    for provider, category, host_re, path_re, policy, needs_account in _PROVIDER_RULES:
        hm = re.search(host_re, host)
        if not hm:
            continue
        slug = job = None
        if "slug" in hm.groupdict():
            slug = hm.group("slug")
        if path_re:
            pm = re.search(path_re, path)
            if pm:
                gd = pm.groupdict()
                slug = gd.get("slug") or slug
                job = gd.get("job")
        if provider == "greenhouse":
            # embed form: /embed/job_app?for=slug&token=123
            slug = (qs.get("for") or [slug])[0]
            job = (qs.get("token") or qs.get("gh_jid") or [job])[0]
        if provider == "smartrecruiters" and not job:
            m = re.search(r"/(\d{6,})", path)
            job = m.group(1) if m else None
        if provider == "ashby" and slug:
            slug = unquote(slug)
        note = _RESTRICTED_NOTE.format(name=provider.title()) if policy == "user_paste_required" else None
        if needs_account and policy == "allowed":
            note = "This ATS usually requires a candidate account. The agent will pause for you to sign in; it never creates accounts or enters passwords."
        return ProviderMatch(provider, category, slug, job, policy, needs_account, note)

    # Company career site embedding Greenhouse (gh_jid) or Lever/Ashby via query params
    if "gh_jid" in qs:
        return ProviderMatch("greenhouse", "ats", None, qs["gh_jid"][0], note="Greenhouse job embedded on a company career site.")
    if "ashby_jid" in qs:
        return ProviderMatch("ashby", "ats", None, qs["ashby_jid"][0], note="Ashby job embedded on a company career site.")
    return ProviderMatch("generic", "generic")


def _is_complete(raw: RawDiscoveredJob | None) -> bool:
    if raw is None:
        return False
    if not raw.title or not raw.company or raw.company in ("Unknown Company", "Imported Company"):
        return False
    return len(clean_jd_html(raw.description_raw)) >= 300


async def _fetch_via_ats_api(pm: ProviderMatch) -> tuple[RawDiscoveredJob | None, list[dict[str, Any]]]:
    """Returns (raw_job, ats_questions) from the provider's public API, or (None, [])."""
    if not pm.company_slug or not pm.job_id:
        return None, []
    async with http_client(15.0) as client:
        if pm.provider == "greenhouse":
            data = (
                await _get(client, f"https://boards-api.greenhouse.io/v1/boards/{pm.company_slug}/jobs/{pm.job_id}", params={"questions": "true"})
            ).json()
            raw = greenhouse_item_to_raw(data, pm.company_slug)
            questions = [
                {
                    "label": q.get("label"),
                    "required": bool(q.get("required")),
                    "fields": [{"name": f.get("name"), "type": f.get("type"), "values": [v.get("label") for v in (f.get("values") or [])]} for f in (q.get("fields") or [])],
                }
                for q in (data.get("questions") or [])
            ]
            return raw, questions
        if pm.provider == "lever":
            data = (await _get(client, f"https://api.lever.co/v0/postings/{pm.company_slug}/{pm.job_id}", params={"mode": "json"})).json()
            return lever_item_to_raw(data, pm.company_slug), []
        if pm.provider == "ashby":
            data = (await _get(client, f"https://api.ashbyhq.com/posting-api/job-board/{pm.company_slug}", params={"includeCompensation": "true"})).json()
            for item in data.get("jobs") or []:
                if str(item.get("id")) == pm.job_id:
                    return ashby_item_to_raw(item, pm.company_slug), []
            return None, []
        if pm.provider == "smartrecruiters":
            data = (await _get(client, f"https://api.smartrecruiters.com/v1/companies/{pm.company_slug}/postings/{pm.job_id}")).json()
            return smartrecruiters_detail_to_raw(data, pm.company_slug), []
        if pm.provider == "workable":
            data = (await _get(client, f"https://apply.workable.com/api/v1/widget/accounts/{pm.company_slug}", params={"details": "true"})).json()
            for item in data.get("jobs") or []:
                if (item.get("shortcode") or item.get("code")) == pm.job_id:
                    return workable_item_to_raw(item, pm.company_slug, data.get("name") or pm.company_slug.title()), []
            return None, []
    return None, []


def _extract_from_html(html_text: str, final_url: str, method_prefix: str = "") -> tuple[RawDiscoveredJob | None, str | None]:
    postings = extract_jsonld_jobpostings(html_text)
    if postings:
        # Prefer the posting whose url matches the page; else the one with the longest description
        best = max(postings, key=lambda p: (str(p.get("url") or "") in final_url, len(str(p.get("description") or ""))))
        raw = jsonld_to_raw_job(best, final_url, source_platform="direct_url")
        if raw.title:
            return raw, f"{method_prefix}json_ld"
    raw = html_fallback_extract(html_text, final_url)
    return raw, f"{method_prefix}html"


async def _render_page(url: str) -> tuple[str, str]:
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=25000)
            try:
                await page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass
            return await page.content(), page.url
        finally:
            await browser.close()


def resolve_application_endpoint(raw: RawDiscoveredJob, pm: ProviderMatch, html_text: str | None) -> tuple[str | None, str | None]:
    """Returns (application_endpoint, provider_of_that_endpoint)."""
    if pm.provider == "greenhouse" and pm.company_slug and pm.job_id:
        return f"https://job-boards.greenhouse.io/{pm.company_slug}/jobs/{pm.job_id}", "greenhouse"
    if pm.provider == "greenhouse" and pm.job_id and html_text:
        for prov, slug in detect_embedded_ats_boards(html_text):
            if prov == "greenhouse":
                return f"https://job-boards.greenhouse.io/{slug}/jobs/{pm.job_id}", "greenhouse"
    if raw.application_endpoint:
        return raw.application_endpoint, detect_provider(raw.application_endpoint).provider
    if pm.provider == "lever" and pm.company_slug and pm.job_id:
        return f"https://jobs.lever.co/{pm.company_slug}/{pm.job_id}/apply", "lever"
    if pm.provider == "ashby" and pm.company_slug and pm.job_id:
        return f"https://jobs.ashbyhq.com/{pm.company_slug}/{pm.job_id}/application", "ashby"
    if raw.apply_url:
        return raw.apply_url, detect_provider(raw.apply_url).provider
    return None, None


def choose_workflow(pm: ProviderMatch, app_provider: str | None) -> str:
    if pm.fetch_policy == "user_paste_required" and (app_provider in (None, pm.provider)):
        return "MANUAL_IMPORT"
    if (app_provider or pm.provider) in ADAPTER_PROVIDERS:
        return "PORTAL_ADAPTER"
    return "GENERIC_BROWSER_AGENT"


_CLOSED_PATTERNS = re.compile(
    r"no\s+longer\s+accepting\s+applications|this\s+(job|position|posting)\s+(has\s+)?(expired|closed|been\s+filled)"
    r"|position\s+(has\s+been\s+)?filled|applications\s+are\s+(now\s+)?closed|job\s+(is\s+)?no\s+longer\s+available"
    r"|the\s+job\s+you\s+are\s+looking\s+for\s+(is\s+)?no\s+longer",
    re.I,
)


@dataclass
class LivenessResult:
    status: str  # LIVE | EXPIRED | UNKNOWN
    reason: str


async def check_job_liveness(url: str, provider_hint: str | None = None) -> LivenessResult:
    """Re-checks whether a posting is still open. Network errors return UNKNOWN (never EXPIRED)."""
    from datetime import datetime, timezone

    import httpx

    pm = detect_provider(url)
    if pm.fetch_policy == "user_paste_required" or pm.provider == "sandbox_ats":
        return LivenessResult("UNKNOWN", f"Liveness not checked for {pm.provider}.")
    try:
        async with http_client(12.0) as client:
            if pm.provider == "greenhouse" and pm.company_slug and pm.job_id:
                r = await client.get(f"https://boards-api.greenhouse.io/v1/boards/{pm.company_slug}/jobs/{pm.job_id}")
                if r.status_code == 404:
                    return LivenessResult("EXPIRED", "Greenhouse job board returns 404 for this job.")
                if r.status_code == 200:
                    return LivenessResult("LIVE", "Greenhouse job board lists this job.")
            if pm.provider == "lever" and pm.company_slug and pm.job_id:
                r = await client.get(f"https://api.lever.co/v0/postings/{pm.company_slug}/{pm.job_id}")
                if r.status_code == 404:
                    return LivenessResult("EXPIRED", "Lever postings API returns 404 for this job.")
                if r.status_code == 200:
                    return LivenessResult("LIVE", "Lever postings API lists this job.")
            if pm.provider == "ashby" and pm.company_slug and pm.job_id:
                r = await client.get(f"https://api.ashbyhq.com/posting-api/job-board/{pm.company_slug}")
                if r.status_code == 200:
                    ids = {str(j.get("id")) for j in (r.json().get("jobs") or [])}
                    if pm.job_id in ids:
                        return LivenessResult("LIVE", "Ashby job board lists this job.")
                    return LivenessResult("EXPIRED", "Job no longer listed on the Ashby job board.")
            await rate_limit_wait(url)
            r = await client.get(url, headers={"Accept": "text/html"})
            if r.status_code in (404, 410):
                return LivenessResult("EXPIRED", f"Posting URL returns HTTP {r.status_code}.")
            if r.status_code >= 400:
                return LivenessResult("UNKNOWN", f"Posting URL returns HTTP {r.status_code}.")
            text = r.text
            for jp in extract_jsonld_jobpostings(text):
                vt = jsonld_to_raw_job(jp, url).expires_at
                if vt and vt < datetime.now(timezone.utc):
                    return LivenessResult("EXPIRED", f"Structured data validThrough {vt.date().isoformat()} has passed.")
            if _CLOSED_PATTERNS.search(clean_jd_html(text)[:20000]):
                return LivenessResult("EXPIRED", "Posting page says applications are closed.")
            return LivenessResult("LIVE", "Posting page is reachable and shows no closed notice.")
    except httpx.HTTPError as exc:
        return LivenessResult("UNKNOWN", f"Network error: {exc.__class__.__name__}")


async def rate_limit_wait(url: str) -> None:
    from app.services.job_connectors import rate_limiter

    await rate_limiter.wait(url)


async def analyze_job_url(url: str, render_fallback: bool = True, check_url_safety: bool = True) -> UrlIntelligenceResult:
    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        pm = ProviderMatch("invalid", "generic")
        return UrlIntelligenceResult(url, pm, None, None, None, None, "MANUAL_IMPORT", False, ["Only http(s) URLs are supported."])

    pm = detect_provider(url)
    warnings: list[str] = []
    if pm.note:
        warnings.append(pm.note)

    if check_url_safety:
        try:
            assert_public_http_url(url)
        except UnsafeUrlError as exc:
            return UrlIntelligenceResult(url, pm, None, None, None, None, "MANUAL_IMPORT", False, [str(exc)])

    if pm.fetch_policy == "user_paste_required":
        return UrlIntelligenceResult(url, pm, None, None, None, None, "MANUAL_IMPORT", False, warnings)

    raw: RawDiscoveredJob | None = None
    method: str | None = None
    questions: list[dict[str, Any]] = []
    html_text: str | None = None
    final_url = url

    # 1. Structured ATS API
    if pm.category == "ats" and pm.company_slug and pm.job_id:
        try:
            raw, questions = await _fetch_via_ats_api(pm)
            method = "ats_api" if raw else None
        except Exception as exc:  # fall through to page extraction
            warnings.append(f"{pm.provider} API lookup failed ({exc.__class__.__name__}); falling back to page extraction.")
            raw = None

    # 2/3. Server-rendered page → JSON-LD → HTML heuristics
    if not _is_complete(raw):
        try:
            async with http_client(15.0) as client:
                resp = await _get(client, url, headers={"Accept": "text/html,application/xhtml+xml"})
                html_text, final_url = resp.text, str(resp.url)
            page_raw, page_method = _extract_from_html(html_text, final_url)
            if _is_complete(page_raw) or raw is None:
                raw, method = page_raw, page_method
            # A careers page with gh_jid but no slug: now that we have HTML, retry the API.
            if pm.provider in ("greenhouse", "ashby") and not pm.company_slug and html_text:
                for prov, slug in detect_embedded_ats_boards(html_text):
                    if prov == pm.provider:
                        pm.company_slug = slug
                        try:
                            api_raw, questions = await _fetch_via_ats_api(pm)
                            if api_raw:
                                raw, method = api_raw, "ats_api"
                        except Exception:
                            pass
                        break
        except Exception as exc:
            warnings.append(f"Page fetch failed: {exc.__class__.__name__}: {str(exc)[:160]}")

    # 4. Rendered fallback for dynamic (JS-only) pages
    if not _is_complete(raw) and render_fallback:
        try:
            rendered_html, rendered_url = await _render_page(url)
            r_raw, r_method = _extract_from_html(rendered_html, rendered_url, method_prefix="rendered_")
            if _is_complete(r_raw) or raw is None:
                raw, method, html_text, final_url = r_raw, r_method, rendered_html, rendered_url
        except Exception as exc:
            warnings.append(f"Rendered fetch failed: {exc.__class__.__name__}")

    if raw is None:
        return UrlIntelligenceResult(url, pm, None, None, None, None, "MANUAL_IMPORT", False, warnings or ["No job content found."])

    if pm.provider not in ("generic",) and raw.source_platform == "direct_url":
        raw.source_platform = pm.provider
    endpoint, app_provider = resolve_application_endpoint(raw, pm, html_text)
    raw.application_endpoint = endpoint
    raw.ats_provider = app_provider if app_provider and app_provider != "generic" else (pm.provider if pm.category == "ats" else None)
    if endpoint and not raw.apply_url:
        raw.apply_url = endpoint
    raw.source_url = raw.source_url or final_url

    complete = _is_complete(raw)
    if not complete:
        warnings.append("Extracted job is incomplete (missing company or description under 300 characters). Review before applying.")
    workflow = choose_workflow(pm, app_provider)
    return UrlIntelligenceResult(url, pm, raw, method, endpoint, app_provider, workflow, complete, warnings, questions)
