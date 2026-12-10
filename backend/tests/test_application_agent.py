"""Adaptive application agent against a local multi-scenario portal (real Chromium via Playwright)."""
from __future__ import annotations

import asyncio
import socket
import threading
import time

import pytest
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse

from app.services.application_agent import ApplicationAgent, match_option, select_adapter

portal = FastAPI()
SUBMISSIONS: list[dict] = []

COMBOBOX_JS = """
<script>
const input = document.getElementById('loc');
const list = document.getElementById('loc-list');
const hidden = document.getElementById('loc-value');
const OPTIONS = ['San Diego, CA', 'San Francisco, CA', 'Seattle, WA'];
input.addEventListener('input', () => {
  list.innerHTML = '';
  OPTIONS.filter(o => o.toLowerCase().startsWith(input.value.toLowerCase())).forEach(o => {
    const li = document.createElement('li'); li.setAttribute('role', 'option'); li.textContent = o;
    li.addEventListener('click', () => { input.value = o; hidden.value = o; list.innerHTML = ''; });
    list.appendChild(li);
  });
});
</script>"""


def page(body: str, title: str = "Apply") -> HTMLResponse:
    return HTMLResponse(f"<!doctype html><html><head><title>{title}</title></head><body>{body}</body></html>")


@portal.get("/jobpage")
def jobpage():
    return page('<h1>Backend Engineer</h1><p>Thank you for your interest in Acme.</p><a href="/multi/1">Apply now</a>')


@portal.get("/multi/1")
def multi_1():
    return page("""<h1>Step 1 of 2</h1><form method="post" action="/multi/2">
      <label for="fn">First name *</label><input id="fn" name="first_name" required>
      <label for="ln">Last name *</label><input id="ln" name="last_name" required>
      <label for="em">Email *</label><input id="em" name="email" type="email" required>
      <button type="submit">Next</button></form>""")


@portal.post("/multi/2")
async def multi_2(request: Request):
    form = dict(await request.form())
    hidden = "".join(f'<input type="hidden" name="{k}" value="{v}">' for k, v in form.items())
    return page(f"""<h1>Step 2 of 2</h1><form method="post" action="/multi/done" enctype="multipart/form-data">{hidden}
      <fieldset><legend>Will you now or in the future require visa sponsorship? *</legend>
        <label><input type="radio" name="visa" value="1" required> Yes</label>
        <label><input type="radio" name="visa" value="0"> No</label></fieldset>
      <label for="rel">Are you willing to relocate? *</label>
      <select id="rel" name="relocate" required><option value="">Select...</option><option>Yes</option><option>No</option></select>
      <div class="field"><label id="loc-label">Current location *</label>
        <input id="loc" role="combobox" aria-labelledby="loc-label" aria-required="true" autocomplete="off">
        <ul id="loc-list" role="listbox"></ul><input type="hidden" id="loc-value" name="location_value"></div>
      <label for="yrs">Total years of experience *</label><input id="yrs" name="years" type="number" required>
      <label for="cv">Resume/CV *</label><input id="cv" name="resume" type="file" required>
      <button type="submit">Submit application</button></form>{COMBOBOX_JS}""")


@portal.post("/multi/done")
async def multi_done(request: Request):
    form = await request.form()
    rec = {k: (v.filename if hasattr(v, "filename") else v) for k, v in form.items()}
    SUBMISSIONS.append(rec)
    return page("<h1>Thank you for applying!</h1><p>Reference number: REF-77341</p>", "Done")


@portal.get("/silent")
def silent():
    return page('<form method="post" action="/silent/done"><label for="e">Email *</label><input id="e" name="email" required>'
                '<button type="submit">Submit</button></form>')


@portal.post("/silent/done")
def silent_done():
    return page("<p>OK</p>")


@portal.get("/consent")
def consent():
    return page("""<form method="post" action="/multi/done"><label for="e">Email *</label><input id="e" name="email" required>
      <label><input type="checkbox" name="certify" required> I certify that the information provided is true and accurate *</label>
      <button type="submit">Submit</button></form>""")


@portal.get("/login")
def login():
    return page('<form><label for="u">Email</label><input id="u" name="user"><label for="p">Password</label>'
                '<input id="p" name="pw" type="password"><button type="submit">Sign in</button></form>')


@portal.get("/reject")
def reject():
    return page('<form method="post" action="/reject"><label for="e">Email *</label><input id="e" name="email">'
                '<button type="submit">Submit</button></form>')


@portal.post("/reject")
def reject_post():
    return page('<div role="alert">Your phone number is required.</div><form method="post" action="/reject">'
                '<label for="e">Email *</label><input id="e" name="email"><button type="submit">Submit</button></form>')


@portal.get("/captcha-after")
def captcha_after():
    return page('<form method="post" action="/captcha-after"><label for="e">Email *</label><input id="e" name="email" required>'
                '<button type="submit">Submit</button></form>')


@portal.post("/captcha-after")
def captcha_after_post():
    return page('<p>Please verify you are human to continue.</p><div class="h-captcha" style="width:300px;height:80px"></div>')


@pytest.fixture(scope="module")
def portal_url():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = uvicorn.Server(uvicorn.Config(portal, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    t.join(timeout=5)


@pytest.fixture()
def agent_inputs(db, seeded_user, tmp_path):
    from app.models.job import JobPosting
    from app.models.resume import GeneratedResume

    user, profile = seeded_user
    job = JobPosting(user_id=user.id, canonical_hash="a" * 64, source_platform="test", company="Acme", title="Backend Engineer",
                     apply_url="http://x", description_raw="Python", description_clean="Python", jd_analysis_json={"mandatory_skills": ["Python"]})
    db.add(job)
    db.flush()
    pdf = tmp_path / "resume.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%test resume\n")
    resume = GeneratedResume(user_id=user.id, job_id=job.id, template_category="Software Development Engineer",
                             tailored_summary="s", pdf_path=str(pdf), cover_letter_text="Dear team,\n\nI am interested.")
    db.add(resume)
    db.commit()
    db.refresh(profile)
    return job, profile, resume


def run_agent(inputs, url, submit, overrides=None):
    job, profile, resume = inputs
    return asyncio.run(ApplicationAgent("test-app-0001", job, profile, resume, user_overrides=overrides).run(url, submit=submit))


def test_multistep_review_then_submit_with_evidence(portal_url, agent_inputs):
    review = run_agent(agent_inputs, f"{portal_url}/jobpage", submit=False)
    assert review["outcome"] == "PENDING_REVIEW", review["reason"]
    events = [e["event"] for e in review["confirmation_payload"]["agent_log"]]
    assert "followed_apply_entry" in events and "advanced" in events

    SUBMISSIONS.clear()
    res = run_agent(agent_inputs, f"{portal_url}/multi/1", submit=True)
    assert res["outcome"] == "SUBMITTED", res["reason"]
    assert res["confirmation_id"] == "REF-77341"
    assert res["confirmation_payload"]["evidence"]
    sub = SUBMISSIONS[-1]
    assert (sub["first_name"], sub["last_name"], sub["email"]) == ("Test", "Candidate", "candidate@example.com")
    assert sub["visa"] == "0"  # verified "No sponsorship" mapped to the No radio
    assert sub["relocate"] == "Yes"
    assert sub["location_value"] == "San Francisco, CA"  # custom combobox option chosen, not the first match
    assert float(sub["years"]) > 0
    assert sub["resume"] == "resume.pdf"


def test_no_confirmation_is_unconfirmed_not_submitted(portal_url, agent_inputs):
    res = run_agent(agent_inputs, f"{portal_url}/silent", submit=True)
    assert res["outcome"] == "SUBMISSION_UNCONFIRMED"
    assert res.get("confirmation_id") is None


def test_consent_requires_explicit_user_answer(portal_url, agent_inputs):
    res = run_agent(agent_inputs, f"{portal_url}/consent", submit=True)
    assert res["outcome"] == "NEEDS_USER_INPUT"
    assert res["unanswered_questions"][0]["canonical_key"] == "consent"
    ok = run_agent(agent_inputs, f"{portal_url}/consent", submit=True, overrides={"certify": "yes"})
    assert ok["outcome"] == "SUBMITTED"


def test_login_wall_pauses(portal_url, agent_inputs):
    res = run_agent(agent_inputs, f"{portal_url}/login", submit=True)
    assert res["outcome"] == "NEEDS_USER_INPUT" and "never enters passwords" in res["reason"]


def test_portal_rejection_is_failed_with_errors(portal_url, agent_inputs):
    res = run_agent(agent_inputs, f"{portal_url}/reject", submit=True)
    assert res["outcome"] == "FAILED" and "phone number is required" in res["reason"]


def test_captcha_after_submit_pauses(portal_url, agent_inputs):
    res = run_agent(agent_inputs, f"{portal_url}/captcha-after", submit=True)
    assert res["outcome"] == "PAUSED_CAPTCHA"


def test_option_matching_never_guesses():
    assert match_option("No", ["Yes", "No"]) == "No"
    assert match_option("yes", ["Yes, I am authorized", "No, I am not"]) == "Yes, I am authorized"
    assert match_option("30", ["Immediately", "30 days", "60 days"]) == "30 days"
    assert match_option("Authorized to work in the US", ["Citizen", "Green card", "H1B"]) is None
    assert match_option("San", ["San Diego", "San Francisco"]) is None


def test_adapter_selection_and_url_preparation():
    assert select_adapter("https://job-boards.greenhouse.io/stripe/jobs/1").name == "greenhouse"
    lever = select_adapter("https://jobs.lever.co/acme/0f8e4b3c-2222-4a1b-8c9d-aabbccddeeff")
    assert lever.prepare_url("https://jobs.lever.co/acme/0f8e4b3c-2222-4a1b-8c9d-aabbccddeeff").endswith("/apply")
    ashby = select_adapter("https://jobs.ashbyhq.com/acme/6b1d6f0e-1111-4c1e-9a5a-1c2b3d4e5f60")
    assert ashby.prepare_url("https://jobs.ashbyhq.com/acme/6b1d6f0e-1111-4c1e-9a5a-1c2b3d4e5f60").endswith("/application")
    assert select_adapter("https://unknown.example/apply").name == "generic"
