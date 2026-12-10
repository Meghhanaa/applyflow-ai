"""Resume Intelligence (Module 3): real PDF/DOCX rendering, read back with pypdf / python-docx."""
from __future__ import annotations

import asyncio
import copy
import io
import os

import pytest
from docx import Document
from fastapi.testclient import TestClient
from pypdf import PdfReader
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate

from app.core.security import create_access_token
from app.models.job import JobPosting
from app.models.resume import GeneratedResume
from app.services import resume_generator
from app.services.profile_service import compute_experience_years
from app.services.resume_intelligence import analyze_resume, audit_summary_claims, compare_versions, find_garbled_characters
from app.services.resume_parser import split_into_sections

JD = {
    "mandatory_skills": ["Python", "FastAPI", "PostgreSQL", "Kubernetes"],
    "preferred_skills": ["Docker", "Go"],
    "important_keywords": ["microservices"],
}


@pytest.fixture()
def resumes_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(resume_generator, "RESUMES_DIR", tmp_path)
    return tmp_path


@pytest.fixture()
def job(db, seeded_user):
    user, _ = seeded_user
    j = JobPosting(
        user_id=user.id, canonical_hash="r" * 64, source_platform="test", company="Acme Cloud", title="Backend Engineer",
        apply_url="https://acme.example/jobs/1", description_raw="Python FastAPI PostgreSQL Kubernetes",
        description_clean="Python FastAPI PostgreSQL Kubernetes", jd_analysis_json=JD,
    )
    db.add(j)
    db.commit()
    db.refresh(j)
    return j


def _generate(db, user, profile, job, **kw) -> GeneratedResume:
    return asyncio.run(resume_generator.generate_tailored_resume_for_job(db, user, profile, job, **kw))


def _check(report, cid):
    return next(c for c in report["checks"] if c["id"] == cid)


def test_generated_resume_reads_back_cleanly(db, seeded_user, job, resumes_dir):
    user, profile = seeded_user
    res = _generate(db, user, profile, job)
    report = res.intelligence_json
    assert report and not report.get("error"), report

    assert report["summary"]["ready"] is True, [c for c in report["checks"] if c["status"] == "fail"]
    for fmt in ("pdf", "docx"):
        assert _check(report, f"{fmt}_readable")["status"] == "pass"
        assert report["parse_back"][fmt]["recovery_rate"] == 1.0, report["parse_back"][fmt]
        assert not report["parse_back"][fmt]["misplaced"]
    assert _check(report, "structured_parse")["status"] == "pass", report["structured_parse"]
    assert report["consistency"]["similarity"] >= 0.97
    assert _check(report, "factual_audit")["status"] == "pass"
    assert res.factual_audit_passed is True

    kw = {r["keyword"]: r for g in report["keyword_coverage"].values() for r in g["keywords"]}
    assert kw["Python"]["status"] == "present"
    assert kw["Kubernetes"]["status"] == "gap"  # not in the profile: reported as a gap, never added
    assert kw["Go"]["status"] == "gap"
    assert kw["Docker"]["status"] in ("present", "listed_only")

    totals = report["bullet_diff"]["totals"]
    assert totals["kept"] == 1 and totals["unsourced"] == 0 and totals["modified"] == 0
    assert report["layout"]["pages"] == 1
    assert "no tool can predict" in report["disclaimer"]


def test_standard_font_bullet_glyph_is_detected_as_garbled():
    """Why the generator stopped using '•': standard PDF fonts read it back as U+007F."""
    buf = io.BytesIO()
    SimpleDocTemplate(buf).build([Paragraph("• Built FastAPI services", getSampleStyleSheet()["Normal"])])
    text = PdfReader(buf).pages[0].extract_text()
    found = find_garbled_characters(text)
    assert found and found[0]["codepoint"] == "U+007F"


def test_fabrications_are_flagged(db, seeded_user, job, resumes_dir):
    user, profile = seeded_user
    res = _generate(db, user, profile, job)
    content = copy.deepcopy(res.tailored_content_json)
    exp = content["experiences"][0]
    exp["bullets"] = [
        "Built FastAPI services handling 90k rpm.",             # modified: new figure
        "Led a team of 12 engineers migrating to Kubernetes.",  # no source
    ]
    exp["start_date"] = "2018-01"                               # date changed
    content["skills_by_category"]["Cloud & DevOps"] = ["Kubernetes"]  # unverified skill
    content["summary"] = "Engineer with 10+ years of Kubernetes experience."
    res.tailored_content_json = content
    db.commit()

    report = analyze_resume(profile, res, job, compute_experience_years(profile.experiences))
    messages = " ".join(i["message"] for i in report["factual_audit"]["issues"])
    assert report["factual_audit"]["passed"] is False
    assert "figures not in the original (90)" in messages
    assert "no source in the profile" in messages
    assert "employment dates differ" in messages
    assert "Skill 'Kubernetes' is not in the profile" in messages
    assert "10+ years" in messages
    assert _check(report, "factual_audit")["status"] == "fail"
    assert report["summary"]["ready"] is False

    modified = report["bullet_diff"]["experiences"][0]["bullets"][0]
    assert modified["status"] == "modified" and modified["new_numbers"] == ["90"]
    assert modified["changes"] == [{"op": "replace", "original": "50k", "tailored": "90k"}]


def test_llm_summary_with_unsupported_claims_is_rejected(db, seeded_user, job, resumes_dir, monkeypatch):
    user, profile = seeded_user

    class FakeLLM:
        def __init__(self, *_a, **_k):
            self.is_external_llm_active = True

        async def complete_json(self, **_k):
            return {"tailored_summary": "Backend leader with 12+ years running Kubernetes at scale for 40M users.", "cover_letter": "Hi"}

    monkeypatch.setattr(resume_generator, "LLMClient", FakeLLM)
    res = _generate(db, user, profile, job)
    assert "12+" not in res.tailored_summary and "Kubernetes" not in res.tailored_summary
    assert any(n.startswith("AI summary rejected") for n in res.factual_audit_notes_json)
    assert res.intelligence_json["factual_audit"]["passed"] is True


def test_grounded_llm_summary_is_kept(db, seeded_user, job, resumes_dir, monkeypatch):
    user, profile = seeded_user
    years = compute_experience_years(profile.experiences)

    class FakeLLM:
        def __init__(self, *_a, **_k):
            self.is_external_llm_active = True

        async def complete_json(self, **_k):
            return {"tailored_summary": f"Backend engineer with {int(years)}+ years building Python and FastAPI services on PostgreSQL."}

    monkeypatch.setattr(resume_generator, "LLMClient", FakeLLM)
    res = _generate(db, user, profile, job)
    assert res.tailored_summary.startswith("Backend engineer with")
    assert res.factual_audit_passed is True


def test_summary_audit_ignores_target_role_and_company(seeded_user):
    _, profile = seeded_user
    issues = audit_summary_claims(profile, "Targeting Senior Go Engineer roles at Acme 2025.", 6.0,
                                  context_phrases=["Senior Go Engineer", "Acme 2025"])
    assert issues == []
    issues = audit_summary_claims(profile, "Experienced in Go and Rust.", 6.0)
    assert {i["message"] for i in issues} == {
        "Summary mentions Go, which is not in the profile.",
        "Summary mentions Rust, which is not in the profile.",
    }


def test_pdf_docx_inconsistency_and_missing_file(db, seeded_user, job, resumes_dir):
    user, profile = seeded_user
    res = _generate(db, user, profile, job)
    doc = Document(res.docx_path)
    doc.add_paragraph("Extra line only in the Word version")
    doc.save(res.docx_path)
    report = analyze_resume(profile, res, job, 6.0)
    assert report["consistency"]["similarity"] < 1.0
    assert any("word version" in d["docx"] for d in report["consistency"]["differences"])

    os.remove(res.pdf_path)
    report = analyze_resume(profile, res, job, 6.0)
    assert _check(report, "pdf_readable")["status"] == "fail"
    assert report["summary"]["ready"] is False


def test_certifications_heading_is_recognised():
    secs = split_into_sections(["EDUCATION", "B.Tech", "CERTIFICATIONS & ACHIEVEMENTS", "AWS Certified Developer"])
    assert secs["certifications"] == ["AWS Certified Developer"]
    assert secs["education"] == ["B.Tech"]


def test_versions_compare_and_api(db, seeded_user, job, resumes_dir):
    user, profile = seeded_user
    v1 = _generate(db, user, profile, job)
    v2 = _generate(db, user, profile, job, template_override="Python Developer")
    assert (v1.version_number, v2.version_number) == (1, 2)

    diff = compare_versions(v1, v2)
    assert diff["template"] == {"older": v1.template_category, "newer": "Python Developer"}
    assert diff["older"]["version"] == 1 and diff["newer"]["version"] == 2

    from app.main import app
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_access_token(user.id, user.email)}"

    versions = client.get(f"/api/v1/resumes/{v2.id}/versions").json()["versions"]
    assert [v["version_number"] for v in versions] == [1, 2]
    assert versions[0]["intelligence_summary"]["ready"] is True

    cmp = client.get(f"/api/v1/resumes/compare?older_id={v1.id}&newer_id={v2.id}").json()
    assert cmp["template"]["newer"] == "Python Developer"

    # Resumes generated before this feature have no report: it is built on first view.
    v1_row = db.query(GeneratedResume).filter(GeneratedResume.id == v1.id).one()
    v1_row.intelligence_json = None
    db.commit()
    report = client.get(f"/api/v1/resumes/{v1.id}/intelligence").json()
    assert report["summary"]["ready"] is True
    assert client.post(f"/api/v1/resumes/{v1.id}/analyze").json()["report_version"] == 1
    assert client.get(f"/api/v1/resumes/{v1.id}").json()["intelligence_summary"]["ready"] is True
    assert client.get("/api/v1/resumes/compare?older_id=nope&newer_id=nope").status_code == 404
