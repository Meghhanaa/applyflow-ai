from __future__ import annotations

import html
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse

from app.services.sandbox_jobs import SANDBOX_JOBS

router = APIRouter(prefix="/sandbox", tags=["sandbox-ats"])

# In-memory ledger of sandbox ATS submissions for transparent verification
SANDBOX_SUBMISSIONS: dict[str, dict] = {}


def _find_sandbox_job(external_id: str) -> dict | None:
    return next((j for j in SANDBOX_JOBS if j["external_id"] == external_id), None)


@router.get("/jobs")
def list_sandbox_jobs():
    return {"jobs": SANDBOX_JOBS}


@router.get("/apply/{external_id}", response_class=HTMLResponse)
def render_sandbox_application_form(external_id: str):
    job = _find_sandbox_job(external_id)
    if not job:
        raise HTTPException(status_code=404, detail="Sandbox job not found")

    fields_html = []
    for q in job["questions"]:
        req_attr = "required" if q.get("required") else ""
        req_star = " *" if q.get("required") else ""
        name = html.escape(q["name"])
        label = html.escape(q["label"])
        qtype = q["type"]
        if qtype == "textarea":
            control = f'<textarea id="{name}" name="{name}" rows="4" {req_attr} style="width:100%;padding:8px;border:1px solid #cbd5e1;border-radius:6px;"></textarea>'
        elif qtype == "file":
            control = f'<input id="{name}" name="{name}" type="file" accept=".pdf,.docx" {req_attr} />'
        else:
            control = f'<input id="{name}" name="{name}" type="{html.escape(qtype)}" {req_attr} style="width:100%;padding:8px;border:1px solid #cbd5e1;border-radius:6px;" />'
        fields_html.append(
            f'<div style="margin-bottom:14px;"><label for="{name}" style="display:block;font-weight:600;margin-bottom:4px;">{label}{req_star}</label>{control}</div>'
        )

    captcha_block = ""
    if job.get("has_captcha"):
        captcha_block = (
            '<div data-captcha-gate="true" style="padding:12px;margin:16px 0;border:1px solid #f59e0b;background:#fffbeb;border-radius:8px;">'
            '<strong>Security Verification Required (reCAPTCHA / Anti-Bot Simulation)</strong>'
            '<p style="margin:6px 0 0;font-size:13px;">Automated agents must pause here and request human verification.</p>'
            '</div>'
        )

    page = f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <title>Apply: {html.escape(job['title'])} - {html.escape(job['company'])}</title>
</head>
<body style="font-family:system-ui,sans-serif;max-width:720px;margin:32px auto;padding:0 16px;color:#0f172a;">
  <div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:24px;">
    <div style="font-size:12px;color:#475569;text-transform:uppercase;letter-spacing:.05em;">Local Verification ATS Portal</div>
    <h1 style="margin:6px 0 4px;">{html.escape(job['title'])}</h1>
    <p style="margin:0 0 18px;color:#334155;">{html.escape(job['company'])} · {html.escape(job['location'])} · {html.escape(job['salary_text'])}</p>
    <form method="post" action="/api/v1/sandbox/apply/{html.escape(external_id)}" enctype="multipart/form-data">
      {''.join(fields_html)}
      {captcha_block}
      <button type="submit" style="background:#0f172a;color:#fff;padding:10px 20px;border:none;border-radius:8px;font-weight:600;cursor:pointer;">
        Submit Application
      </button>
    </form>
  </div>
</body>
</html>"""
    return HTMLResponse(content=page)


@router.post("/apply/{external_id}", response_class=HTMLResponse)
async def submit_sandbox_application_form(
    external_id: str,
    request: Request,
    resume_file: UploadFile = File(...),
):
    job = _find_sandbox_job(external_id)
    if not job:
        raise HTTPException(status_code=404, detail="Sandbox job not found")

    form = await request.form()
    payload = {k: str(v) for k, v in form.items() if k != "resume_file"}
    resume_bytes = await resume_file.read()
    if len(resume_bytes) == 0:
        raise HTTPException(status_code=400, detail="Uploaded resume file is empty")

    conf_id = f"SBX-{uuid.uuid4().hex[:10].upper()}"
    SANDBOX_SUBMISSIONS[conf_id] = {
        "confirmation_id": conf_id,
        "external_id": external_id,
        "company": job["company"],
        "title": job["title"],
        "applicant_name": payload.get("full_name"),
        "applicant_email": payload.get("email"),
        "resume_filename": resume_file.filename,
        "resume_bytes": len(resume_bytes),
        "submitted_fields": payload,
        "submitted_at": datetime.now(timezone.utc).isoformat(),
    }

    confirm_html = f"""<!doctype html>
<html>
<head><meta charset="utf-8" /><title>Application Confirmed</title></head>
<body style="font-family:system-ui,sans-serif;max-width:640px;margin:40px auto;padding:0 16px;color:#0f172a;">
  <div style="border:1px solid #10b981;background:#ecfdf5;border-radius:10px;padding:24px;">
    <h1 style="margin:0 0 8px;color:#065f46;">Application Received</h1>
    <p>Thank you, <strong>{html.escape(payload.get('full_name') or 'Applicant')}</strong>. Your application for <strong>{html.escape(job['title'])}</strong> at <strong>{html.escape(job['company'])}</strong> has been recorded.</p>
    <p><strong>Confirmation ID:</strong> {conf_id}</p>
    <p><strong>Uploaded Resume:</strong> {html.escape(resume_file.filename or 'resume.pdf')} ({len(resume_bytes)} bytes)</p>
  </div>
</body>
</html>"""
    return HTMLResponse(content=confirm_html)


@router.get("/submissions/{confirmation_id}")
def get_sandbox_submission(confirmation_id: str):
    rec = SANDBOX_SUBMISSIONS.get(confirmation_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Sandbox confirmation not found")
    return rec

