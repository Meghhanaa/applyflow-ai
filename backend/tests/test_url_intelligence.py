"""Universal Job URL Intelligence: provider detection, extraction ladder, endpoints, policy, liveness."""
from __future__ import annotations

import asyncio

import pytest

from app.services.job_url_intelligence import (
    analyze_job_url,
    assert_public_http_url,
    check_job_liveness,
    detect_provider,
    UnsafeUrlError,
)

JD = "<p>" + "Build Python services with FastAPI and PostgreSQL. " * 20 + "</p>"


def run(coro):
    return asyncio.run(coro)


@pytest.mark.parametrize(
    "url,provider,slug,job,policy",
    [
        ("https://boards.greenhouse.io/stripe/jobs/5612345", "greenhouse", "stripe", "5612345", "allowed"),
        ("https://job-boards.greenhouse.io/figma/jobs/4987654?gh_src=abc", "greenhouse", "figma", "4987654", "allowed"),
        ("https://boards.greenhouse.io/embed/job_app?for=discord&token=7001", "greenhouse", "discord", "7001", "allowed"),
        ("https://jobs.lever.co/netflix/0f8e4b3c-2222-4a1b-8c9d-aabbccddeeff/apply", "lever", "netflix", "0f8e4b3c-2222-4a1b-8c9d-aabbccddeeff", "allowed"),
        ("https://jobs.ashbyhq.com/openai/6b1d6f0e-1111-4c1e-9a5a-1c2b3d4e5f60", "ashby", "openai", "6b1d6f0e-1111-4c1e-9a5a-1c2b3d4e5f60", "allowed"),
        ("https://apply.workable.com/acme/j/A1B2C3D4E5/", "workable", "acme", "A1B2C3D4E5", "allowed"),
        ("https://jobs.smartrecruiters.com/Visa/744000012345678-senior-engineer", "smartrecruiters", "Visa", "744000012345678", "allowed"),
        ("https://acme.wd5.myworkdayjobs.com/en-US/careers/job/Remote/Engineer_R123", "workday", None, None, "allowed"),
        ("https://www.linkedin.com/jobs/view/3900000000/", "linkedin", None, None, "user_paste_required"),
        ("https://in.indeed.com/viewjob?jk=abc123", "indeed", None, None, "user_paste_required"),
        ("https://www.naukri.com/job-listings-python-developer-acme-bengaluru-3-to-5-years-011225000000", "naukri", None, None, "user_paste_required"),
        ("https://wellfound.com/jobs/3000000-backend-engineer", "wellfound", None, None, "user_paste_required"),
        ("https://careers.example.com/open-roles/backend?gh_jid=5550001", "greenhouse", None, "5550001", "allowed"),
        ("https://example.com/jobs/backend", "generic", None, None, "allowed"),
    ],
)
def test_detect_provider(url, provider, slug, job, policy):
    pm = detect_provider(url)
    assert (pm.provider, pm.company_slug, pm.job_id, pm.fetch_policy) == (provider, slug, job, policy)


def test_workday_flags_candidate_account():
    pm = detect_provider("https://acme.wd1.myworkdayjobs.com/External/job/X_R1")
    assert pm.requires_candidate_account and "never creates accounts" in pm.note


def test_restricted_boards_are_not_fetched(mock_http):
    res = run(analyze_job_url("https://www.linkedin.com/jobs/view/3900000000/", render_fallback=False, check_url_safety=False))
    assert res.workflow == "MANUAL_IMPORT" and res.raw_job is None
    assert "does not permit automated access" in res.warnings[0]
    assert mock_http.calls == []


def test_greenhouse_url_uses_public_api_with_questions(mock_http):
    mock_http("https://boards-api.greenhouse.io/v1/boards/stripe/jobs/5612345", {
        "id": 5612345, "title": "Backend Engineer, Payments", "company_name": "Stripe", "location": {"name": "Remote - US"},
        "absolute_url": "https://stripe.com/jobs/listing/backend-engineer/5612345", "content": JD.replace("<", "&lt;").replace(">", "&gt;"),
        "updated_at": "2026-11-28T10:00:00-05:00",
        "questions": [
            {"label": "First Name", "required": True, "fields": [{"name": "first_name", "type": "input_text", "values": []}]},
            {"label": "Will you require sponsorship?", "required": True,
             "fields": [{"name": "question_1", "type": "multi_value_single_select", "values": [{"label": "Yes", "value": 1}, {"label": "No", "value": 0}]}]},
        ],
    })
    res = run(analyze_job_url("https://boards.greenhouse.io/stripe/jobs/5612345", render_fallback=False, check_url_safety=False))
    assert res.extraction_method == "ats_api" and res.complete
    assert res.raw_job.company == "Stripe"
    assert res.application_endpoint == "https://job-boards.greenhouse.io/stripe/jobs/5612345"
    assert res.workflow == "PORTAL_ADAPTER"
    assert res.ats_questions[1]["fields"][0]["values"] == ["Yes", "No"]


def test_career_site_with_gh_jid_resolves_board_from_page(mock_http):
    page = f"""<html><head><title>Backend Engineer | Omega</title></head><body>
      <div id="grnhse_app"></div><script src="https://boards.greenhouse.io/embed/job_board/js?for=omega"></script></body></html>"""
    mock_http("https://careers.omega.example/jobs?gh_jid=5550001", page)
    mock_http("https://boards-api.greenhouse.io/v1/boards/omega/jobs/5550001", {
        "id": 5550001, "title": "Backend Engineer", "company_name": "Omega", "location": {"name": "London"},
        "absolute_url": "https://careers.omega.example/jobs?gh_jid=5550001", "content": JD})
    res = run(analyze_job_url("https://careers.omega.example/jobs?gh_jid=5550001", render_fallback=False, check_url_safety=False))
    assert res.extraction_method == "ats_api"
    assert res.application_endpoint == "https://job-boards.greenhouse.io/omega/jobs/5550001"
    assert res.raw_job.ats_provider == "greenhouse"


def test_generic_page_jsonld_then_apply_link(mock_http):
    page = """<html><head><script type="application/ld+json">{"@context":"https://schema.org","@type":"JobPosting",
      "title":"Data Engineer","hiringOrganization":{"name":"Sigma"},"datePosted":"2026-11-20",
      "jobLocation":{"@type":"Place","address":{"addressLocality":"Pune","addressCountry":"IN"}},
      "description":"%s"}</script></head><body><a href="/apply/77">Apply now</a></body></html>""" % JD.replace('"', "'")
    mock_http("https://sigma.example/careers/data-engineer", page)
    res = run(analyze_job_url("https://sigma.example/careers/data-engineer", render_fallback=False, check_url_safety=False))
    assert res.extraction_method == "json_ld" and res.complete
    assert res.raw_job.company == "Sigma" and res.raw_job.location == "Pune, IN"
    assert res.workflow == "GENERIC_BROWSER_AGENT"


def test_html_fallback_marks_incomplete(mock_http):
    mock_http("https://tiny.example/job", "<html><head><title>Role</title></head><body><h1>Role</h1><p>Short.</p></body></html>")
    res = run(analyze_job_url("https://tiny.example/job", render_fallback=False, check_url_safety=False))
    assert res.extraction_method == "html" and not res.complete
    assert any("incomplete" in w for w in res.warnings)


def test_ssrf_guard_blocks_internal_hosts():
    for bad in ("http://127.0.0.1:8000/x", "http://localhost/x", "http://169.254.169.254/latest/meta-data", "file:///etc/passwd"):
        with pytest.raises(UnsafeUrlError):
            assert_public_http_url(bad)
    res = run(analyze_job_url("http://127.0.0.1:9/job", render_fallback=False))
    assert res.raw_job is None and "internal address" in res.warnings[0]


def test_liveness(mock_http):
    mock_http("https://boards-api.greenhouse.io/v1/boards/stripe/jobs/1", {}, status=404)
    assert run(check_job_liveness("https://boards.greenhouse.io/stripe/jobs/1")).status == "EXPIRED"
    mock_http("https://api.ashbyhq.com/posting-api/job-board/acme", {"jobs": [{"id": "6b1d6f0e-1111-4c1e-9a5a-1c2b3d4e5f60"}]})
    assert run(check_job_liveness("https://jobs.ashbyhq.com/acme/6b1d6f0e-1111-4c1e-9a5a-1c2b3d4e5f60")).status == "LIVE"
    assert run(check_job_liveness("https://jobs.ashbyhq.com/acme/00000000-1111-4c1e-9a5a-1c2b3d4e5f60")).status == "EXPIRED"
    mock_http("https://closed.example/job", "<html><body><h1>Engineer</h1><p>This position has been filled.</p></body></html>")
    assert run(check_job_liveness("https://closed.example/job")).status == "EXPIRED"
    mock_http("https://gone.example/job", "gone", status=410)
    assert run(check_job_liveness("https://gone.example/job")).status == "EXPIRED"
    mock_http("https://flaky.example/job", "err", status=503)
    assert run(check_job_liveness("https://flaky.example/job")).status == "UNKNOWN"
