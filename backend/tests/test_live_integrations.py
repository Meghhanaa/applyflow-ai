"""Real-network integration tests against public job APIs.

Opt-in (they depend on third-party uptime and on companies keeping their boards):
    KARYNTRA_LIVE_TESTS=1 pytest tests/test_live_integrations.py -v

Override board slugs if a company changes ATS:
    LIVE_GREENHOUSE_BOARD, LIVE_LEVER_BOARD, LIVE_ASHBY_BOARD, LIVE_SMARTRECRUITERS_COMPANY, LIVE_WORKABLE_ACCOUNT
A 404 for a board means the slug moved (skip), anything else is a real failure.
"""
from __future__ import annotations

import asyncio
import os

import httpx
import pytest

from app.services import job_connectors as jc
from app.services.job_url_intelligence import analyze_job_url, check_job_liveness

pytestmark = pytest.mark.skipif(os.getenv("KARYNTRA_LIVE_TESTS") != "1", reason="live network tests are opt-in")


def run(coro):
    return asyncio.run(coro)


def _board(fetch, slug):
    try:
        return run(fetch(slug, [], 5))
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            pytest.skip(f"board '{slug}' not found (company may have changed ATS)")
        raise


def _assert_jobs(jobs, platform):
    assert jobs, f"{platform}: no jobs returned"
    for j in jobs:
        assert j.title and j.company and j.apply_url.startswith("https://"), j
        assert j.source_platform.startswith(platform)


def test_live_remotive():
    _assert_jobs(run(jc.fetch_remotive_jobs(["python"], 5)), "remotive")


def test_live_arbeitnow():
    _assert_jobs(run(jc.fetch_arbeitnow_jobs([], 5)), "arbeitnow")


def test_live_greenhouse_and_url_intelligence_and_liveness():
    jobs = _board(jc.fetch_greenhouse_company_jobs, os.getenv("LIVE_GREENHOUSE_BOARD", "gitlab"))
    _assert_jobs(jobs, "greenhouse")
    url = f"https://job-boards.greenhouse.io/{os.getenv('LIVE_GREENHOUSE_BOARD', 'gitlab')}/jobs/{jobs[0].external_id}"
    res = run(analyze_job_url(url, render_fallback=False))
    assert res.extraction_method == "ats_api" and res.complete, res.warnings
    assert res.workflow == "PORTAL_ADAPTER"
    assert run(check_job_liveness(url)).status == "LIVE"


def test_live_lever():
    _assert_jobs(_board(jc.fetch_lever_company_jobs, os.getenv("LIVE_LEVER_BOARD", "palantir")), "lever")


def test_live_ashby():
    _assert_jobs(_board(jc.fetch_ashby_company_jobs, os.getenv("LIVE_ASHBY_BOARD", "openai")), "ashby")


def test_live_smartrecruiters():
    _assert_jobs(_board(jc.fetch_smartrecruiters_company_jobs, os.getenv("LIVE_SMARTRECRUITERS_COMPANY", "BoschGroup")), "smartrecruiters")


def test_live_workable():
    _assert_jobs(_board(jc.fetch_workable_company_jobs, os.getenv("LIVE_WORKABLE_ACCOUNT", "huggingface")), "workable")


def test_live_restricted_board_not_fetched():
    res = run(analyze_job_url("https://www.linkedin.com/jobs/view/3900000000/", render_fallback=False))
    assert res.workflow == "MANUAL_IMPORT" and res.raw_job is None
