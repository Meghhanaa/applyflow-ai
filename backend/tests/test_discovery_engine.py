"""Universal Job Discovery Engine — connectors, intelligence, ingestion, scheduler.

HTTP is served by an in-process MockTransport whose payloads mirror each provider's
public API response shape. Real-network checks live in test_live_integrations.py.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from app.services import job_connectors as jc
from app.services.discovery_intelligence import (
    DiscoveryFilters,
    assess_fraud,
    generate_search_queries,
    infer_experience_level,
    is_cross_platform_duplicate,
    normalize_company,
    normalize_title,
)

LONG_JD = (
    "<h2>About the role</h2><p>We are hiring a Backend Engineer to build Python and FastAPI services on PostgreSQL. "
    "You will own APIs end to end, design schemas, and run services in Docker on AWS.</p>"
    "<h3>Requirements</h3><ul><li>3+ years of Python experience</li><li>FastAPI or Django</li><li>PostgreSQL</li></ul>"
    "<h3>Nice to have</h3><ul><li>Kubernetes</li><li>Redis</li></ul>"
)


def run(coro):
    return asyncio.run(coro)


# ----------------------------------------------------------------------------- connectors

def test_ashby_connector_parses_compensation_and_skips_unlisted(mock_http):
    mock_http("https://api.ashbyhq.com/posting-api/job-board/acme", {
        "apiVersion": "1",
        "jobs": [
            {"id": "6b1d6f0e-1111-4c1e-9a5a-1c2b3d4e5f60", "title": "Backend Engineer", "location": "Remote - US", "isRemote": True,
             "workplaceType": "Remote", "employmentType": "FullTime", "isListed": True, "publishedAt": "2026-11-20T10:00:00.000+00:00",
             "jobUrl": "https://jobs.ashbyhq.com/acme/6b1d6f0e-1111-4c1e-9a5a-1c2b3d4e5f60",
             "applyUrl": "https://jobs.ashbyhq.com/acme/6b1d6f0e-1111-4c1e-9a5a-1c2b3d4e5f60/application",
             "descriptionHtml": LONG_JD,
             "compensation": {"compensationTierSummary": "$140K – $180K", "summaryComponents": [
                 {"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "USD", "minValue": 140000, "maxValue": 180000}]}},
            {"id": "x-unlisted", "title": "Backend Engineer (internal)", "isListed": False, "descriptionHtml": LONG_JD},
        ],
    })
    jobs = run(jc.fetch_ashby_company_jobs("acme", ["backend"], 10))
    assert len(jobs) == 1
    j = jobs[0]
    assert (j.source_platform, j.ats_provider, j.work_mode) == ("ashby", "ashby", "Remote")
    assert (j.salary_min, j.salary_max, j.salary_currency) == (140000.0, 180000.0, "USD")
    assert j.application_endpoint.endswith("/application")
    assert j.posted_at.year == 2026


def test_smartrecruiters_connector_fetches_details(mock_http):
    base = "https://api.smartrecruiters.com/v1/companies/AcmeCorp/postings"
    mock_http(base + "?", {"offset": 0, "limit": 100, "totalFound": 1,
                           "content": [{"id": "744000012345678", "name": "Python Backend Engineer"}]})
    mock_http(base + "/744000012345678", {
        "id": "744000012345678", "name": "Python Backend Engineer", "releasedDate": "2026-11-01T08:00:00.000Z",
        "company": {"identifier": "AcmeCorp", "name": "Acme Corp"},
        "location": {"city": "Berlin", "country": "de", "remote": False, "fullLocation": "Berlin, Germany"},
        "typeOfEmployment": {"label": "Full-time"},
        "jobAd": {"sections": {"jobDescription": {"title": "Job Description", "text": LONG_JD},
                               "qualifications": {"title": "Qualifications", "text": "<p>Python, PostgreSQL</p>"}}},
        "postingUrl": "https://jobs.smartrecruiters.com/AcmeCorp/744000012345678-python-backend-engineer",
        "applyUrl": "https://jobs.smartrecruiters.com/AcmeCorp/744000012345678-python-backend-engineer?oga=true",
    })
    jobs = run(jc.fetch_smartrecruiters_company_jobs("AcmeCorp", ["python"], 5))
    assert len(jobs) == 1
    assert jobs[0].company == "Acme Corp"
    assert jobs[0].location == "Berlin, Germany"
    assert "Qualifications" in jobs[0].description_raw
    assert jobs[0].employment_type == "Full-time"


def test_workable_connector(mock_http):
    mock_http("https://apply.workable.com/api/v1/widget/accounts/acme", {
        "name": "Acme", "description": "",
        "jobs": [{"title": "Backend Engineer", "shortcode": "A1B2C3D4E5", "employment_type": "Full-time", "telecommuting": True,
                  "country": "United States", "city": "", "state": "", "published_on": "2026-11-15",
                  "url": "https://apply.workable.com/j/A1B2C3D4E5", "application_url": "https://apply.workable.com/j/A1B2C3D4E5/apply",
                  "description": LONG_JD}],
    })
    jobs = run(jc.fetch_workable_company_jobs("acme", [], 5))
    assert jobs[0].work_mode == "Remote"
    assert jobs[0].application_endpoint.endswith("/apply")


def test_lever_connector_salary_range(mock_http):
    mock_http("https://api.lever.co/v0/postings/acme", [{
        "id": "0f8e4b3c-2222-4a1b-8c9d-aabbccddeeff", "text": "Backend Engineer", "createdAt": 1764500000000,
        "categories": {"location": "New York, NY", "commitment": "Full-time"}, "workplaceType": "hybrid",
        "descriptionPlain": "Build Python services. " * 30, "lists": [{"text": "Requirements", "content": "<li>Python</li>"}],
        "hostedUrl": "https://jobs.lever.co/acme/0f8e4b3c-2222-4a1b-8c9d-aabbccddeeff",
        "applyUrl": "https://jobs.lever.co/acme/0f8e4b3c-2222-4a1b-8c9d-aabbccddeeff/apply",
        "salaryRange": {"min": 150000, "max": 190000, "currency": "USD", "interval": "per-year-salary"},
    }])
    jobs = run(jc.fetch_lever_company_jobs("acme", ["backend"], 5))
    assert jobs[0].work_mode == "Hybrid"
    assert jobs[0].salary_max == 190000.0
    assert jobs[0].posted_at.year in (2025, 2026)


def test_rss_and_atom_feeds():
    rss = """<?xml version="1.0"?><rss version="2.0"><channel><title>Jobs</title>
      <item><title>Acme Corp: Senior Python Engineer</title><link>https://example.com/jobs/1</link>
      <guid>https://example.com/jobs/1</guid><pubDate>Mon, 30 Nov 2026 10:00:00 +0000</pubDate>
      <region>Anywhere in the World</region><description>&lt;p&gt;Python role&lt;/p&gt;</description></item>
    </channel></rss>"""
    jobs = jc.parse_job_feed(rss, "https://weworkremotely.com/categories/remote-back-end-programming-jobs.rss")
    assert jobs[0].company == "Acme Corp" and jobs[0].title == "Senior Python Engineer"
    assert jobs[0].source_platform == "rss:weworkremotely.com"
    assert jobs[0].posted_at.day == 30

    atom = """<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom"><title>t</title>
      <entry><title>Data Engineer at Beta GmbH</title><link href="https://example.com/b"/><id>urn:b</id>
      <updated>2026-12-01T00:00:00Z</updated><summary>Spark and Python</summary></entry></feed>"""
    a = jc.parse_job_feed(atom, "https://example.com/feed.atom")
    assert (a[0].company, a[0].title) == ("Beta GmbH", "Data Engineer")


def test_jsonld_extraction_handles_graph_salary_units_and_remote():
    html = """<html><head><script type="application/ld+json">
    {"@context":"https://schema.org","@graph":[{"@type":"Organization","name":"X"},
     {"@type":"JobPosting","title":"Platform Engineer","description":"%s",
      "datePosted":"2026-11-02","validThrough":"2027-01-31T00:00:00Z","employmentType":["FULL_TIME"],
      "hiringOrganization":{"@type":"Organization","name":"Gamma Labs"},
      "jobLocationType":"TELECOMMUTE","applicantLocationRequirements":{"@type":"Country","name":"India"},
      "baseSalary":{"@type":"MonetaryAmount","currency":"INR","value":{"@type":"QuantitativeValue","minValue":200000,"maxValue":300000,"unitText":"MONTH"}},
      "identifier":{"@type":"PropertyValue","value":"GL-42"}}]}
    </script></head><body></body></html>""" % LONG_JD.replace('"', "'")
    postings = jc.extract_jsonld_jobpostings(html)
    assert len(postings) == 1
    raw = jc.jsonld_to_raw_job(postings[0], "https://gamma.example/careers/42")
    assert raw.company == "Gamma Labs"
    assert raw.work_mode == "Remote" and "India" in raw.location
    assert (raw.salary_min, raw.salary_max) == (2_400_000.0, 3_600_000.0)  # monthly → annual
    assert raw.expires_at.year == 2027
    assert raw.external_id == "GL-42"
    assert raw.employment_type == "FULL_TIME"


def test_career_page_falls_back_to_embedded_greenhouse_board(mock_http):
    mock_http("https://careers.delta.example/", '<html><body><div id="grnhse_app"></div>'
              '<script src="https://boards.greenhouse.io/embed/job_board/js?for=deltaco"></script></body></html>')
    mock_http("https://boards-api.greenhouse.io/v1/boards/deltaco/jobs", {"jobs": [
        {"id": 4012345, "title": "Backend Engineer", "location": {"name": "Remote"}, "content": LONG_JD,
         "absolute_url": "https://job-boards.greenhouse.io/deltaco/jobs/4012345", "updated_at": "2026-11-20T00:00:00-05:00",
         "company_name": "Delta Co"}]})
    jobs = run(jc.fetch_career_page_jobs("https://careers.delta.example/", ["backend"], 5))
    assert len(jobs) == 1
    assert jobs[0].company == "Delta Co" and jobs[0].ats_provider == "greenhouse"


# ----------------------------------------------------------------------------- intelligence

def test_query_generation_from_profile(seeded_user):
    _, profile = seeded_user
    qs = generate_search_queries(profile)
    assert qs[0] == "Backend Engineer"
    assert "Software Engineer" in qs  # current title with seniority stripped
    assert "Python" in qs  # most-evidenced skill
    assert len(qs) == len({q.lower() for q in qs})


def _raw(**kw):
    base = dict(source_platform="t", external_id=None, company="Acme", title="Backend Engineer", location="Berlin",
                work_mode="Onsite", salary_min=None, salary_max=None, salary_currency=None, salary_text=None,
                apply_url="https://x.example/apply", source_url=None, description_raw=LONG_JD)
    base.update(kw)
    return jc.RawDiscoveredJob(**base)


def test_filters_explain_rejections():
    f = DiscoveryFilters(remote_only=True)
    keep, reasons = f.evaluate(_raw())
    assert not keep and "remote" in reasons[0].lower()
    assert f.evaluate(_raw(work_mode="Remote"))[0]

    f = DiscoveryFilters(locations=["Bangalore"], remote_ok=True)
    assert not f.evaluate(_raw())[0]
    assert f.evaluate(_raw(location="Remote, India", work_mode="Remote"))[0]

    f = DiscoveryFilters(min_salary=120000, salary_currency="USD")
    assert not f.evaluate(_raw(salary_max=90000, salary_currency="USD"))[0]
    assert f.evaluate(_raw(salary_max=90000, salary_currency="EUR"))[0]  # different currency: never auto-reject
    assert f.evaluate(_raw())[0]  # unknown salary: never auto-reject

    f = DiscoveryFilters(experience_levels=["mid", "senior"], exclude_title_keywords=["intern"], max_job_age_days=30)
    assert not f.evaluate(_raw(title="Staff Engineer"))[0]
    assert not f.evaluate(_raw(title="Software Intern"))[0]
    assert not f.evaluate(_raw(posted_at=datetime.now(timezone.utc) - timedelta(days=60)))[0]
    assert f.evaluate(_raw(title="Senior Backend Engineer"))[0]


def test_experience_level_inference():
    assert infer_experience_level("Sr. Data Engineer") == "senior"
    assert infer_experience_level("Engineering Manager") == "lead"
    assert infer_experience_level("Backend Engineer", 6) == "senior"
    assert infer_experience_level("Graduate Software Engineer") == "entry"


def test_fraud_scoring():
    legit = assess_fraud("Backend Engineer", "Acme", LONG_JD, "https://jobs.lever.co/acme/1")
    assert legit.score < 50 and not legit.is_suspicious
    scam = assess_fraud(
        "Data Entry - Work From Home", "Global Jobs",
        "Earn $500 per day! A small registration fee is required. Interview on Telegram only. Contact hr.globaljobs@gmail.com",
        "https://bit.ly/abc",
    )
    assert scam.is_suspicious and scam.score >= 80
    assert any("fee" in s.lower() for s in scam.signals)


def test_cross_platform_identity():
    assert normalize_company("Acme Technologies Pvt. Ltd.") == normalize_company("ACME")
    assert normalize_title("Sr. Backend Eng (m/w/d)") == normalize_title("Senior Backend Engineer")
    assert is_cross_platform_duplicate("Acme Inc", "Senior Backend Engineer", LONG_JD, "ACME", "Sr. Backend Engineer - Remote", LONG_JD)
    assert not is_cross_platform_duplicate("Acme", "Backend Engineer", LONG_JD, "Acme", "Frontend Engineer", LONG_JD)


# ----------------------------------------------------------------------------- ingestion + discovery

def test_discovery_records_cross_platform_sighting_and_filters(db, seeded_user, mock_http):
    from app.models.agent import AgentActivity, MonitoredSource
    from app.models.job import JobPosting
    from app.services.job_discovery import run_job_discovery

    user, profile = seeded_user
    mock_http("https://api.lever.co/v0/postings/acme", [{
        "id": "0f8e4b3c-2222-4a1b-8c9d-aabbccddeeff", "text": "Senior Backend Engineer",
        "categories": {"location": "Remote"}, "workplaceType": "remote", "descriptionPlain": LONG_JD,
        "hostedUrl": "https://jobs.lever.co/acme/0f8e4b3c-2222-4a1b-8c9d-aabbccddeeff"}])
    mock_http("https://api.ashbyhq.com/posting-api/job-board/acme", {"jobs": [
        {"id": "6b1d6f0e-1111-4c1e-9a5a-1c2b3d4e5f60", "title": "Sr. Backend Engineer (Remote)", "location": "Remote",
         "isRemote": True, "isListed": True, "descriptionHtml": LONG_JD,
         "jobUrl": "https://jobs.ashbyhq.com/acme/6b1d6f0e-1111-4c1e-9a5a-1c2b3d4e5f60"},
        {"id": "7c2e7f1f-2222-4c1e-9a5a-1c2b3d4e5f61", "title": "Backend Engineer, Onsite Berlin", "location": "Berlin",
         "isRemote": False, "isListed": True, "descriptionHtml": LONG_JD.replace("Backend", "Platform"),
         "jobUrl": "https://jobs.ashbyhq.com/acme/7c2e7f1f-2222-4c1e-9a5a-1c2b3d4e5f61"},
    ]})
    db.add(MonitoredSource(user_id=user.id, kind="ashby", identifier="acme"))
    db.commit()

    res = run(run_job_discovery(db, user, profile, platforms=["lever", "ashby", "greenhouse"], keywords=["backend"],
                                target_companies=["acme"], filters={"remote_only": True}))
    assert res["created_count"] == 1, res
    assert res["duplicates_avoided"] == 1  # Ashby copy of the Lever job
    assert res["filtered_out_count"] == 1  # Berlin onsite job
    assert res["source_errors"] == [] or all("ashby:acme" not in e["source"] for e in res["source_errors"])

    job = db.query(JobPosting).filter(JobPosting.user_id == user.id).one()
    assert job.source_platform == "lever"
    assert [s["platform"] for s in job.also_seen_on_json] == ["ashby"]
    assert job.fraud_score < 50 and job.ats_provider == "lever"

    src = db.query(MonitoredSource).filter(MonitoredSource.user_id == user.id).one()
    assert src.last_status == "OK" and src.last_found_count == 2
    assert db.query(AgentActivity).filter(AgentActivity.user_id == user.id, AgentActivity.category == "DISCOVERY").count() == 1


def test_greenhouse_without_boards_is_reported_not_guessed(db, seeded_user, mock_http):
    from app.services.job_discovery import run_job_discovery

    user, profile = seeded_user
    res = run(run_job_discovery(db, user, profile, platforms=["greenhouse"], keywords=["python"], target_companies=[]))
    assert res["discovered_count"] == 0
    assert res["skipped_sources"][0]["source"] == "greenhouse"
    assert not any("greenhouse.io" in c for c in mock_http.calls)


def test_suspicious_jobs_flagged_on_ingest(db, seeded_user):
    from app.services.job_discovery import ingest_raw_job

    user, profile = seeded_user
    raw = _raw(company="Quick Hire", title="Remote Assistant",
               description_raw="Pay a refundable security deposit before you start. Interview via WhatsApp only. " * 3,
               apply_url="https://wa.me/123")
    job = run(ingest_raw_job(db, user, profile, raw))["job"]
    assert job.is_suspicious and job.fraud_score >= 50
    assert job.match.eligibility_passed is False


# ----------------------------------------------------------------------------- orchestrator

def test_scheduler_is_idempotent_and_respects_pause(db, seeded_user):
    from app.models.automation import AutomationConfig, AutomationTask
    from app.services.automation_worker import ResumableAutomationWorker

    user, _ = seeded_user
    cfg = AutomationConfig(user_id=user.id, discovery_interval_minutes=60, target_platforms_json=["remotive"])
    db.add(cfg)
    db.commit()
    w = ResumableAutomationWorker()
    now = datetime.now(timezone.utc)
    assert w.scheduler_tick(now) == 2  # DISCOVER + CHECK_LIVENESS
    assert w.scheduler_tick(now + timedelta(minutes=1)) == 0  # same window → nothing new
    tasks = db.query(AutomationTask).filter(AutomationTask.user_id == user.id).all()
    assert sorted(t.task_type for t in tasks) == ["CHECK_LIVENESS", "DISCOVER"]
    assert {t.priority for t in tasks} == {50, 20}

    db.refresh(cfg)
    cfg.agent_state = "PAUSED"
    db.commit()
    assert run(w.run_one_pending_task()) is False  # paused users' tasks are not claimed
    assert w.scheduler_tick(now + timedelta(hours=3)) == 0


def test_daily_cap_defers_without_consuming_attempts(db, seeded_user):
    from app.models.application import JobApplication
    from app.models.automation import AutomationConfig, AutomationTask
    from app.models.job import JobPosting
    from app.services.automation_worker import ResumableAutomationWorker

    user, _ = seeded_user
    db.add(AutomationConfig(user_id=user.id, mode="FULL_AUTO", max_daily_applications=1))
    job = JobPosting(user_id=user.id, canonical_hash="h" * 64, source_platform="t", company="A", title="B",
                     apply_url="https://x.example", description_raw="d", description_clean="d")
    db.add(job)
    db.flush()
    db.add(JobApplication(user_id=user.id, job_id=job.id, status="SUBMITTED", applied_at=datetime.now(timezone.utc)))
    task = AutomationTask(user_id=user.id, task_type="PROCESS_JOB", payload_json={"job_id": job.id})
    db.add(task)
    db.commit()

    assert run(ResumableAutomationWorker().run_one_pending_task()) is True
    db.expire_all()
    t = db.query(AutomationTask).filter(AutomationTask.id == task.id).one()
    assert t.status == "QUEUED" and t.attempts == 0
    assert "Daily application limit" in t.error_message
    assert t.next_retry_at.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc)


def test_additive_migrations_preserve_rows(tmp_path):
    from sqlalchemy import create_engine, text

    from app.db.migrations import run_additive_migrations

    eng = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE job_postings (id VARCHAR(36) PRIMARY KEY, title VARCHAR(255))"))
        c.execute(text("INSERT INTO job_postings VALUES ('j1', 'Old Job')"))
    added = run_additive_migrations(eng)
    assert "job_postings.fraud_score" in added and "job_postings.also_seen_on_json" in added
    assert run_additive_migrations(eng) == []
    with eng.connect() as c:
        row = c.execute(text("SELECT title, fraud_score, also_seen_on_json FROM job_postings")).one()
    assert row[0] == "Old Job" and row[1] == 0 and row[2] == "[]"
