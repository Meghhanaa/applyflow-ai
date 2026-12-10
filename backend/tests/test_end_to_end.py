from __future__ import annotations

import io
import os
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from docx import Document
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app.core.security import encryptor
from app.db.session import Base, SessionLocal, engine
from app.main import app
from app.models.automation import AutomationTask
from app.models.profile import MasterProfile
from app.services.automation_worker import ResumableAutomationWorker


@pytest.fixture(scope="module")
def live_server_url():
    """Starts a real local Uvicorn server on an ephemeral port for live Playwright browser testing."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.1)

    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


def _create_sample_docx_bytes() -> bytes:
    doc = Document()
    doc.add_paragraph("Aarav Mehta")
    doc.add_paragraph("aarav.mehta@example.com | +1-415-555-0192 | San Francisco, CA | https://linkedin.com/in/aaravmehta | https://github.com/aaravmehta")
    doc.add_paragraph("SUMMARY")
    doc.add_paragraph("Backend & AI Systems Engineer with 3+ years building high-throughput Python, FastAPI, PostgreSQL, and RAG pipelines.")
    doc.add_paragraph("EXPERIENCE")
    doc.add_paragraph("Senior Software Engineer | CloudScale Inc | 2022-03 - Present")
    doc.add_paragraph("• Built FastAPI microservices and Redis worker queues handling 50k requests/min with 99.95% uptime.")
    doc.add_paragraph("• Designed PostgreSQL schemas and Docker CI/CD pipelines, reducing p95 latency by 42%.")
    doc.add_paragraph("EDUCATION")
    doc.add_paragraph("B.Tech in Computer Science, National Institute of Technology | 2017 - 2021 | CGPA: 8.9/10")
    doc.add_paragraph("PROJECTS")
    doc.add_paragraph("DocuRAG Engine | https://github.com/aaravmehta/docurag")
    doc.add_paragraph("Built an LLM + RAG retrieval service using Python, FastAPI, Vector Databases, and Pytest.")
    doc.add_paragraph("SKILLS")
    doc.add_paragraph("Python, FastAPI, PostgreSQL, SQL, Redis, Docker, Pytest, Git, AWS, LLM, RAG, TypeScript, Next.js")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_full_platform_end_to_end(live_server_url: str):
    import httpx

    with httpx.Client(base_url=live_server_url, timeout=30.0) as client:
        # 1. Auth: Signup & Login
        resp = client.post(
            "/api/v1/auth/signup",
            json={
                "email": "aarav.test@example.com",
                "password": "StrongPassword123!",
                "full_name": "Aarav Mehta",
            },
        )
        assert resp.status_code == 201, resp.text
        token = resp.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Unauthorized check (fresh client without session cookie)
        assert httpx.get(f"{live_server_url}/api/v1/profile").status_code == 401

        # 2. Upload DOCX Resume & Parse
        docx_bytes = _create_sample_docx_bytes()
        upload_resp = client.post(
            "/api/v1/profile/upload-resume",
            headers=headers,
            files={"file": ("aarav_resume.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            data={"apply_to_profile": "true", "replace_existing": "false"},
        )
        assert upload_resp.status_code == 200, upload_resp.text
        prof_data = upload_resp.json()["profile"]
        assert prof_data["personal_info"]["linkedin_url"] == "https://linkedin.com/in/aaravmehta"
        assert len(prof_data["experiences"]) >= 1
        assert len(prof_data["educations"]) >= 1
        assert len(prof_data["skills"]) >= 8
        assert len(prof_data["missing_fields"]) > 0  # Salary & work authorization not in resume -> must be flagged!

        # Verify encryption at rest in DB
        db = SessionLocal()
        try:
            mp = db.query(MasterProfile).first()
            assert mp is not None
            assert "aarav.test@example.com" not in (mp.personal_info_enc or "")
            assert encryptor.decrypt_json(mp.personal_info_enc).get("email") == "aarav.test@example.com"
        finally:
            db.close()

        # 3. Complete remaining profile fields & verify
        core_resp = client.put(
            "/api/v1/profile/core",
            headers=headers,
            json={
                "salary_info": {"current_salary": 115000, "expected_salary": 145000, "min_acceptable_salary": 120000, "currency": "USD"},
                "eligibility_info": {"work_authorization": "Authorized to work", "visa_sponsorship_required": False},
                "preferences": {
                    "preferred_roles": ["Python Backend Engineer", "AI/ML Platform Engineer"],
                    "preferred_locations": ["Remote", "San Francisco"],
                    "work_modes": ["Remote", "Hybrid"],
                    "notice_period_days": 30,
                    "willing_to_relocate": True,
                },
            },
        )
        assert core_resp.status_code == 200, core_resp.text
        assert core_resp.json()["completeness_score"] == 100
        assert core_resp.json()["missing_fields"] == []

        client.post("/api/v1/profile/verify-all", headers=headers)

        # 4. Job Discovery via Sandbox ATS + Duplicate Prevention + Suspicious Detection
        disc_resp = client.post(
            "/api/v1/jobs/discover",
            headers=headers,
            json={"platforms": ["sandbox_ats"], "keywords": ["Python", "AI"], "limit_per_source": 10},
        )
        assert disc_resp.status_code == 200, disc_resp.text
        assert disc_resp.json()["created_count"] == 3
        assert disc_resp.json()["duplicates_avoided"] == 0

        # Re-run discovery -> must detect all 3 as duplicates!
        disc_resp2 = client.post(
            "/api/v1/jobs/discover",
            headers=headers,
            json={"platforms": ["sandbox_ats"], "keywords": ["Python", "AI"], "limit_per_source": 10},
        )
        assert disc_resp2.status_code == 200
        assert disc_resp2.json()["created_count"] == 0
        assert disc_resp2.json()["duplicates_avoided"] == 3

        # Suspicious job detection
        susp_resp = client.post(
            "/api/v1/jobs/import-manual",
            headers=headers,
            json={
                "company": "Shady Corp",
                "title": "Python Developer",
                "description": "Please pay a registration fee of $50 and contact Telegram only to proceed.",
            },
        )
        assert susp_resp.status_code == 200
        assert susp_resp.json()["job"]["is_suspicious"] is True
        assert susp_resp.json()["job"]["match"]["classification"] == "POOR_MATCH"

        jobs_list = client.get("/api/v1/jobs?hide_expired_or_suspicious=true", headers=headers).json()["jobs"]
        assert len(jobs_list) == 3
        python_job = next(j for j in jobs_list if "Senior Python" in j["title"])
        aiml_job = next(j for j in jobs_list if "AI / ML" in j["title"])
        captcha_job = next(j for j in jobs_list if "Full Stack" in j["title"])
        assert python_job["match"]["classification"] == "EXCELLENT_MATCH"

        # 5. Generate TWO separate JD-specific ATS resumes and verify uniqueness + PDF/DOCX artifacts
        res_py = client.post("/api/v1/resumes/generate", headers=headers, json={"job_id": python_job["id"]}).json()
        res_ai = client.post("/api/v1/resumes/generate", headers=headers, json={"job_id": aiml_job["id"]}).json()
        assert res_py["id"] != res_ai["id"]
        assert res_py["tailored_summary"] != res_ai["tailored_summary"]
        assert res_py["factual_audit_passed"] is True
        assert res_py["has_pdf"] is True and res_py["has_docx"] is True

        pdf_bytes = client.get(f"/api/v1/resumes/{res_py['id']}/download/pdf", headers=headers).content
        pdf_text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf_bytes)).pages)
        assert "Aarav Mehta" in pdf_text
        assert "CloudScale Inc" in pdf_text

        docx_dl = client.get(f"/api/v1/resumes/{res_py['id']}/download/docx", headers=headers).content
        docx_doc = Document(io.BytesIO(docx_dl))
        assert any("Aarav Mehta" in p.text for p in docx_doc.paragraphs)

        # 6. Mode 2 (REVIEW_BEFORE_APPLY) via real Playwright Chromium -> fills form -> PENDING_REVIEW -> Approve & Submit!
        proc_resp = client.post(
            "/api/v1/applications/process",
            headers=headers,
            json={"job_id": python_job["id"], "mode_override": "REVIEW_BEFORE_APPLY"},
        )
        assert proc_resp.status_code == 200, proc_resp.text
        app_data = proc_resp.json()
        assert app_data["status"] == "PENDING_REVIEW", app_data
        assert app_data["has_screenshot"] is True, app_data.get("error_message")
        assert len(app_data["unanswered_questions"]) == 0

        # Approve & Submit via Playwright
        sub_resp = client.post(f"/api/v1/applications/{app_data['id']}/approve-submit", headers=headers)
        assert sub_resp.status_code == 200, sub_resp.text
        submitted = sub_resp.json()
        assert submitted["status"] == "SUBMITTED"
        assert submitted["confirmation_id"].startswith("SBX-")

        # Verify confirmation receipt exists on Sandbox ATS portal
        sbx_receipt = client.get(f"/api/v1/sandbox/submissions/{submitted['confirmation_id']}")
        assert sbx_receipt.status_code == 200
        assert sbx_receipt.json()["applicant_email"] == "aarav.test@example.com"
        assert sbx_receipt.json()["resume_bytes"] > 500

        # Duplicate application protection: processing same submitted job must NOT re-submit
        dup_app = client.post(
            "/api/v1/applications/process",
            headers=headers,
            json={"job_id": python_job["id"], "mode_override": "FULL_AUTO"},
        ).json()
        assert dup_app["confirmation_id"] == submitted["confirmation_id"]

        # 7. CAPTCHA Guardrail: Mode 1 FULL_AUTO on CAPTCHA-gated job must PAUSE, never bypass!
        cap_resp = client.post(
            "/api/v1/applications/process",
            headers=headers,
            json={"job_id": captcha_job["id"], "mode_override": "FULL_AUTO"},
        )
        assert cap_resp.status_code == 200, cap_resp.text
        assert cap_resp.json()["status"] == "PAUSED_CAPTCHA"

        # 8. Dashboard, AI Intelligence, Interview Prep, Audit Logs, Export, Crash Recovery
        summary = client.get("/api/v1/dashboard/summary", headers=headers).json()
        assert summary["applications_submitted"] == 1
        assert summary["applications_pending_review"] >= 1

        intel = client.get("/api/v1/dashboard/intelligence", headers=headers).json()
        assert intel["modifies_master_profile"] is False
        assert len(intel["frequently_requested_skills"]) > 0

        prep = client.post(f"/api/v1/dashboard/interview-prep/{python_job['id']}", headers=headers).json()
        assert len(prep["technical_topics"]) > 0

        export_data = client.get("/api/v1/security/export-data", headers=headers).json()
        assert export_data["account"]["email"] == "aarav.test@example.com"
        assert len(export_data["applications"]) >= 2

        audit_logs = client.get("/api/v1/security/audit-logs", headers=headers).json()["logs"]
        assert len(audit_logs) >= 5

        # Crash recovery test
        db = SessionLocal()
        try:
            task = AutomationTask(user_id=export_data["account"]["id"], task_type="DISCOVER", status="RUNNING")
            db.add(task)
            db.commit()
            worker = ResumableAutomationWorker()
            recovered = worker.recover_interrupted_tasks()
            assert recovered >= 1
            db.refresh(task)
            assert task.status == "QUEUED"
        finally:
            db.close()

        # Delete account cleanup
        del_resp = client.delete("/api/v1/security/delete-account", headers=headers)
        assert del_resp.status_code == 200
        assert client.get("/api/v1/profile", headers=headers).status_code == 401
