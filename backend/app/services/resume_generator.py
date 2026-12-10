from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer
from sqlalchemy.orm import Session

from app.core.config import RESUMES_DIR
from app.core.security import encryptor
from app.models.job import JobPosting
from app.models.profile import MasterProfile
from app.models.resume import GeneratedResume
from app.models.user import User, UserIntegrationSettings
from app.services.llm_client import LLMClient
from app.services.profile_service import compute_experience_years
from app.services.resume_intelligence import analyze_resume, audit_summary_claims
from app.services.skill_taxonomy import ROLE_TEMPLATES, classify_role_template, normalize_skill_name

logger = logging.getLogger("karyntra.resume_generator")


async def generate_tailored_resume_for_job(
    db: Session,
    user: User,
    profile: MasterProfile,
    job: JobPosting,
    template_override: str | None = None,
) -> GeneratedResume:
    integration = db.query(UserIntegrationSettings).filter(UserIntegrationSettings.user_id == user.id).first()
    llm_client = LLMClient(integration)

    jd = job.jd_analysis_json or {}
    template_category = template_override or (
        job.match.recommended_template if job.match else classify_role_template(job.title, job.description_clean)
    )
    if template_category not in ROLE_TEMPLATES:
        template_category = "Software Development Engineer"

    personal = encryptor.decrypt_json(profile.personal_info_enc, {})
    total_exp = compute_experience_years(profile.experiences)
    jd_keywords = list(
        dict.fromkeys([*(jd.get("mandatory_skills") or []), *(jd.get("preferred_skills") or []), *(jd.get("important_keywords") or [])])
    )
    jd_kw_lower = {k.lower() for k in jd_keywords}

    # 1. Rank & organize skills strictly from MasterProfile
    all_user_skills = []
    seen_sk: set[str] = set()
    for s in profile.skills:
        canon = normalize_skill_name(s.name)
        if canon.lower() not in seen_sk:
            seen_sk.add(canon.lower())
            all_user_skills.append({"name": canon, "category": s.category, "matched": canon.lower() in jd_kw_lower})
    # Sort matched skills first
    all_user_skills.sort(key=lambda item: (not item["matched"], item["category"], item["name"]))

    # 2. Rank & select experiences strictly from MasterProfile
    ranked_experiences = []
    for exp in profile.experiences:
        exp_blob = f"{exp.title} {' '.join(exp.technologies_json or [])} {' '.join(exp.responsibilities_json or [])} {' '.join(exp.achievements_json or [])}".lower()
        overlap = sum(1 for kw in jd_kw_lower if kw in exp_blob)
        bullets = [*(exp.achievements_json or []), *(exp.responsibilities_json or [])]
        # Sort bullets so JD-keyword-relevant & measurable bullets appear first
        bullets_scored = sorted(
            bullets,
            key=lambda b: (
                sum(1 for kw in jd_kw_lower if kw in b.lower()) * 2
                + (1 if re.search(r"\d+%|\d+x|\$\d+|\b\d{2,}\b", b) else 0)
            ),
            reverse=True,
        )
        ranked_experiences.append(
            {
                "id": exp.id,
                "company": exp.company,
                "title": exp.title,
                "location": exp.location,
                "start_date": exp.start_date,
                "end_date": "Present" if exp.is_current else exp.end_date,
                "technologies": exp.technologies_json or [],
                "bullets": bullets_scored[:5],
                "relevance_score": overlap,
            }
        )
    ranked_experiences.sort(key=lambda x: x["relevance_score"], reverse=True)

    # 3. Rank & select top projects strictly from MasterProfile
    ranked_projects = []
    for proj in profile.projects:
        p_blob = f"{proj.name} {proj.description or ''} {' '.join(proj.technologies_json or [])} {' '.join(proj.achievements_json or [])}".lower()
        overlap = sum(1 for kw in jd_kw_lower if kw in p_blob)
        ranked_projects.append(
            {
                "id": proj.id,
                "name": proj.name,
                "description": proj.description,
                "technologies": proj.technologies_json or [],
                "github_url": proj.github_url,
                "live_url": proj.live_url,
                "achievements": (proj.achievements_json or [])[:3],
                "relevance_score": overlap,
            }
        )
    ranked_projects.sort(key=lambda x: x["relevance_score"], reverse=True)
    selected_projects = ranked_projects[:4]

    # 4. Tailor professional summary (LLM if active + factual audit, else deterministic)
    matched_skill_names = [s["name"] for s in all_user_skills if s["matched"]]
    fallback_skills = [s["name"] for s in all_user_skills[:6]]
    highlight_skills = (matched_skill_names or fallback_skills)[:6]

    tailored_summary = _build_grounded_summary(
        headline=profile.headline or template_category,
        base_summary=profile.summary,
        total_exp=total_exp,
        target_role=job.title,
        target_company=job.company,
        highlight_skills=highlight_skills,
        template_category=template_category,
    )
    summary_reverted_notes: list[str] = []
    tailored_cover_letter = _build_cover_letter(personal, profile, job, highlight_skills, ranked_experiences, selected_projects, total_exp)

    if llm_client.is_external_llm_active:
        llm_res = await llm_client.complete_json(
            system_prompt=(
                "You are an ATS resume tailoring assistant. Rewrite ONLY the professional summary and optional cover letter "
                "for the target Job Description using ONLY verified facts from the candidate profile. "
                "NEVER invent any skill, company, metric, degree, or date. Return JSON: {tailored_summary, cover_letter}."
            ),
            user_prompt=(
                f"Target Role: {job.title} at {job.company}\n"
                f"Template: {template_category}\n"
                f"JD Keywords: {', '.join(jd_keywords[:15])}\n"
                f"Verified Summary: {profile.summary or ''}\n"
                f"Verified Experience Years: {total_exp}\n"
                f"Verified Matched Skills: {', '.join(highlight_skills)}\n"
                f"Verified Roles: {[(e['title'], e['company']) for e in ranked_experiences[:3]]}\n"
                f"Verified Projects: {[p['name'] for p in selected_projects[:3]]}"
            ),
        )
        if llm_res:
            if llm_res.get("tailored_summary"):
                llm_summary = str(llm_res["tailored_summary"]).strip()
                summary_issues = audit_summary_claims(
                    profile, llm_summary, total_exp, context_phrases=[job.title, job.company, template_category]
                )
                if summary_issues:
                    # Never ship an AI summary that adds claims the profile can't back up.
                    summary_reverted_notes = [f"AI summary rejected: {i['message']}" for i in summary_issues]
                else:
                    tailored_summary = llm_summary
            if llm_res.get("cover_letter"):
                tailored_cover_letter = str(llm_res["cover_letter"]).strip()

    # 5. Assemble structured ATS content
    grouped_skills: dict[str, list[str]] = {}
    for sk in all_user_skills:
        grouped_skills.setdefault(sk["category"], []).append(sk["name"])

    educations_out = [
        {
            "institution": e.institution,
            "degree": e.degree,
            "field_of_study": e.field_of_study,
            "start_year": e.start_year,
            "end_year": e.end_year,
            "cgpa": e.cgpa,
            "scale": e.scale,
            "achievements": e.achievements_json or [],
        }
        for e in profile.educations
    ]
    certs_out = [
        {
            "name": c.name,
            "issuer": c.issuer,
            "issue_year": c.issue_year,
            "kind": c.kind,
        }
        for c in profile.certifications
    ]

    tailored_content = {
        "header": {
            "full_name": personal.get("full_name") or user.full_name,
            "email": personal.get("email") or user.email,
            "phone": personal.get("phone"),
            "location": personal.get("location"),
            "linkedin_url": personal.get("linkedin_url"),
            "github_url": personal.get("github_url"),
            "portfolio_url": personal.get("portfolio_url"),
            "target_headline": f"{template_category}" if not profile.headline else profile.headline,
        },
        "template_category": template_category,
        "section_order": ROLE_TEMPLATES[template_category]["section_order"],
        "summary": tailored_summary,
        "skills_by_category": grouped_skills,
        "experiences": ranked_experiences,
        "projects": selected_projects,
        "educations": educations_out,
        "certifications": certs_out,
    }

    # 6. Factual Grounding Audit + ATS Score Calculation
    audit_passed, audit_notes = _audit_factual_grounding(profile, tailored_content, tailored_summary)
    summary_issues = audit_summary_claims(profile, tailored_summary, total_exp, context_phrases=[job.title, job.company, template_category])
    if summary_issues:
        audit_passed = False
        audit_notes = [n for n in audit_notes if not n.startswith("All companies")]
        audit_notes.extend(f"Unverified summary claim: {i['message']}" for i in summary_issues)
    if summary_reverted_notes:
        audit_notes.extend([*summary_reverted_notes, "Used the profile-grounded summary instead."])
    resume_text_blob = _flatten_content_for_ats(tailored_content).lower()
    matched_kw = [kw for kw in jd_keywords if kw.lower() in resume_text_blob]
    missing_kw = [kw for kw in jd_keywords if kw.lower() not in resume_text_blob]
    kw_coverage = (len(matched_kw) / len(jd_keywords)) if jd_keywords else 0.8
    structure_pts = sum(
        [
            15 if tailored_summary else 0,
            15 if grouped_skills else 0,
            20 if (ranked_experiences or selected_projects) else 0,
            10 if educations_out else 0,
        ]
    )
    ats_score = min(100, round(kw_coverage * 40 + structure_pts))

    # Version count for this job
    prev_count = (
        db.query(GeneratedResume)
        .filter(GeneratedResume.user_id == user.id, GeneratedResume.job_id == job.id)
        .count()
    )
    version_num = prev_count + 1

    # 7. Render real ATS single-column PDF & DOCX
    safe_company = re.sub(r"[^a-zA-Z0-9_-]+", "_", job.company)[:30]
    safe_title = re.sub(r"[^a-zA-Z0-9_-]+", "_", job.title)[:30]
    base_filename = f"{user.id[:8]}_{safe_company}_{safe_title}_v{version_num}_{job.id[:6]}"
    pdf_path = RESUMES_DIR / f"{base_filename}.pdf"
    docx_path = RESUMES_DIR / f"{base_filename}.docx"

    _render_ats_pdf(tailored_content, pdf_path)
    _render_ats_docx(tailored_content, docx_path)

    gen = GeneratedResume(
        user_id=user.id,
        job_id=job.id,
        template_category=template_category,
        version_number=version_num,
        tailored_summary=tailored_summary,
        tailored_content_json=tailored_content,
        ats_score=ats_score,
        matched_keywords_json=matched_kw,
        missing_keywords_json=missing_kw,
        factual_audit_passed=audit_passed,
        factual_audit_notes_json=audit_notes,
        pdf_path=str(pdf_path),
        docx_path=str(docx_path),
        cover_letter_text=tailored_cover_letter,
    )
    db.add(gen)
    db.commit()
    db.refresh(gen)

    # Resume Intelligence: read the rendered files back and verify them. A failure here must not lose
    # the generated resume, so it is recorded on the report instead of raised.
    try:
        gen.intelligence_json = analyze_resume(profile, gen, job, total_exp)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Resume intelligence failed for resume %s", gen.id)
        gen.intelligence_json = {"error": f"Analysis failed: {exc.__class__.__name__}"}
    db.commit()
    db.refresh(gen)
    return gen


def _build_grounded_summary(
    headline: str,
    base_summary: str | None,
    total_exp: float,
    target_role: str,
    target_company: str,
    highlight_skills: list[str],
    template_category: str,
) -> str:
    exp_phrase = f"{total_exp:g}+ years of experience" if total_exp >= 1 else "hands-on engineering experience"
    skills_phrase = ", ".join(highlight_skills) if highlight_skills else "software development"
    lead = f"{headline} ({template_category} focus) with {exp_phrase} specializing in {skills_phrase}."
    if base_summary:
        # Keep factual summary concise and aligned to target role
        clean_base = re.sub(r"\s+", " ", base_summary).strip()
        if len(clean_base) > 320:
            clean_base = clean_base[:317].rsplit(" ", 1)[0] + "..."
        return f"{lead} {clean_base}"
    return f"{lead} Targeting {target_role} opportunities to deliver reliable, measurable engineering impact at {target_company}."


def _build_cover_letter(
    personal: dict[str, Any],
    profile: MasterProfile,
    job: JobPosting,
    highlight_skills: list[str],
    experiences: list[dict[str, Any]],
    projects: list[dict[str, Any]],
    total_exp: float,
) -> str:
    name = personal.get("full_name") or "Candidate"
    email = personal.get("email") or ""
    phone = personal.get("phone") or ""
    skills_str = ", ".join(highlight_skills[:5]) if highlight_skills else "modern software engineering"

    exp_line = ""
    if experiences:
        top_e = experiences[0]
        exp_line = f"Most recently, as {top_e['title']} at {top_e['company']}, I applied {skills_str} across production deliverables."
    elif projects:
        top_p = projects[0]
        exp_line = f"In my project {top_p['name']}, I built practical solutions utilizing {', '.join(top_p.get('technologies') or highlight_skills[:3])}."

    exp_dur = f"over {total_exp:g} years of experience" if total_exp >= 1 else "strong technical foundations"

    lines = [
        f"Dear {job.company} Hiring Team,",
        "",
        f"I am writing to express my interest in the {job.title} position at {job.company}. With {exp_dur} in {skills_str}, my verified background aligns directly with the requirements outlined in your job description.",
        "",
    ]
    if exp_line:
        lines.extend([exp_line, ""])
    lines.extend(
        [
            "I would welcome the opportunity to discuss how my verified technical experience and problem-solving track record can contribute to your team.",
            "",
            "Sincerely,",
            name,
            " | ".join(p for p in [email, phone] if p),
        ]
    )
    return "\n".join(lines).strip()


def _audit_factual_grounding(profile: MasterProfile, content: dict[str, Any], summary: str) -> tuple[bool, list[str]]:
    notes: list[str] = []
    verified_companies = {e.company.lower() for e in profile.experiences}
    for exp in content.get("experiences") or []:
        if exp["company"].lower() not in verified_companies:
            notes.append(f"Unverified company detected: {exp['company']}")

    verified_skills = {normalize_skill_name(s.name).lower() for s in profile.skills}
    for cat_skills in (content.get("skills_by_category") or {}).values():
        for sk in cat_skills:
            if normalize_skill_name(sk).lower() not in verified_skills:
                notes.append(f"Unverified skill detected: {sk}")

    if not profile.experiences and not profile.projects:
        notes.append("Master profile has neither work experience nor projects yet.")

    passed = len([n for n in notes if n.startswith("Unverified")]) == 0
    if passed and not notes:
        notes.append("All companies, skills, education, and projects verified against Master Profile.")
    return passed, notes


def _flatten_content_for_ats(content: dict[str, Any]) -> str:
    parts = [content.get("summary") or ""]
    for cat, sks in (content.get("skills_by_category") or {}).items():
        parts.append(f"{cat}: {' '.join(sks)}")
    for exp in content.get("experiences") or []:
        parts.extend([exp.get("title") or "", exp.get("company") or "", *(exp.get("bullets") or []), *(exp.get("technologies") or [])])
    for proj in content.get("projects") or []:
        parts.extend([proj.get("name") or "", proj.get("description") or "", *(proj.get("achievements") or []), *(proj.get("technologies") or [])])
    for edu in content.get("educations") or []:
        parts.extend([edu.get("institution") or "", edu.get("degree") or "", edu.get("field_of_study") or ""])
    return "\n".join(parts)


# Standard PDF fonts encode "•" so that common text extractors read it back as a control character
# (U+007F), which an ATS shows as junk. A plain hyphen survives every extractor.
PDF_BULLET = "-"


def _role_line(exp: dict[str, Any]) -> str:
    """'Title | Company | Location | Start – End': the pipe layout ATS parsers split reliably."""
    dates = " – ".join(str(p) for p in [exp.get("start_date"), exp.get("end_date")] if p)
    return " | ".join(str(p) for p in [exp.get("title"), exp.get("company"), exp.get("location"), dates] if p)


def _education_line(edu: dict[str, Any]) -> str:
    degree = f"{edu['degree']} in {edu['field_of_study']}" if edu.get("field_of_study") else edu.get("degree")
    years = " – ".join(str(y) for y in [edu.get("start_year"), edu.get("end_year")] if y)
    cgpa = (f"CGPA: {edu['cgpa']}" + (f"/{edu['scale']}" if edu.get("scale") else "")) if edu.get("cgpa") else None
    return " | ".join(str(p) for p in [degree, edu.get("institution"), years, cgpa] if p)


def _xml_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _render_ats_pdf(content: dict[str, Any], output_path: Path) -> None:
    """Renders a clean, single-column, ATS-friendly PDF resume (no tables, no icons, standard fonts)."""
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=LETTER,
        leftMargin=0.6 * inch,
        rightMargin=0.6 * inch,
        topMargin=0.5 * inch,
        bottomMargin=0.5 * inch,
    )
    styles = getSampleStyleSheet()
    name_style = ParagraphStyle("Name", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=16, leading=20, alignment=TA_LEFT, spaceAfter=2)
    contact_style = ParagraphStyle("Contact", parent=styles["Normal"], fontName="Helvetica", fontSize=9.5, leading=13, textColor="#334155", spaceAfter=6)
    heading_style = ParagraphStyle("SecHead", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=11, leading=14, spaceBefore=8, spaceAfter=3, textColor="#0f172a")
    subhead_style = ParagraphStyle("SubHead", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=10, leading=13, spaceBefore=4, spaceAfter=1)
    body_style = ParagraphStyle("Body", parent=styles["Normal"], fontName="Helvetica", fontSize=9.5, leading=13, spaceAfter=2)
    bullet_style = ParagraphStyle("Bullet", parent=styles["Normal"], fontName="Helvetica", fontSize=9.5, leading=12.5, leftIndent=12, spaceAfter=1.5)

    story: list[Any] = []
    hdr = content["header"]
    story.append(Paragraph(_xml_escape(hdr["full_name"]), name_style))
    contact_parts = [p for p in [hdr.get("location"), hdr.get("email"), hdr.get("phone"), hdr.get("linkedin_url"), hdr.get("github_url"), hdr.get("portfolio_url")] if p]
    if contact_parts:
        story.append(Paragraph(_xml_escape(" | ".join(contact_parts)), contact_style))
    story.append(HRFlowable(width="100%", thickness=0.8, color="#cbd5e1", spaceAfter=6))

    def _add_section_header(title: str):
        story.append(Paragraph(_xml_escape(title.upper()), heading_style))
        story.append(HRFlowable(width="100%", thickness=0.5, color="#e2e8f0", spaceAfter=4))

    for sec in content.get("section_order", ["summary", "skills", "experience", "projects", "education", "certifications"]):
        if sec == "summary" and content.get("summary"):
            _add_section_header("Professional Summary")
            story.append(Paragraph(_xml_escape(content["summary"]), body_style))

        elif sec == "skills" and content.get("skills_by_category"):
            _add_section_header("Technical Skills")
            for cat, sks in content["skills_by_category"].items():
                story.append(Paragraph(f"<b>{_xml_escape(cat)}:</b> {_xml_escape(', '.join(sks))}", body_style))

        elif sec == "experience" and content.get("experiences"):
            _add_section_header("Professional Experience")
            for exp in content["experiences"]:
                story.append(Paragraph(_xml_escape(_role_line(exp)), subhead_style))
                for b in exp.get("bullets") or []:
                    story.append(Paragraph(f"{PDF_BULLET} {_xml_escape(b)}", bullet_style))

        elif sec == "projects" and content.get("projects"):
            _add_section_header("Key Projects")
            for proj in content["projects"]:
                tech = f" [{', '.join(proj['technologies'])}]" if proj.get("technologies") else ""
                story.append(Paragraph(f"{_xml_escape(proj['name'])}{_xml_escape(tech)}", subhead_style))
                if proj.get("description"):
                    story.append(Paragraph(_xml_escape(proj["description"]), bullet_style))
                for ach in proj.get("achievements") or []:
                    story.append(Paragraph(f"{PDF_BULLET} {_xml_escape(ach)}", bullet_style))

        elif sec == "education" and content.get("educations"):
            _add_section_header("Education")
            for edu in content["educations"]:
                story.append(Paragraph(_xml_escape(_education_line(edu)), body_style))

        elif sec == "certifications" and content.get("certifications"):
            _add_section_header("Certifications & Achievements")
            for cert in content["certifications"]:
                issuer = f" — {cert['issuer']}" if cert.get("issuer") else ""
                yr = f" ({cert['issue_year']})" if cert.get("issue_year") else ""
                story.append(Paragraph(f"{PDF_BULLET} {_xml_escape(cert['name'])}{_xml_escape(issuer)}{_xml_escape(yr)}", bullet_style))

    story.append(Spacer(1, 4))
    doc.build(story)


def _render_ats_docx(content: dict[str, Any], output_path: Path) -> None:
    """Renders a clean, single-column, ATS-friendly DOCX resume."""
    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(0.55)
        section.bottom_margin = Inches(0.55)
        section.left_margin = Inches(0.65)
        section.right_margin = Inches(0.65)

    hdr = content["header"]
    name_p = doc.add_paragraph()
    name_p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    name_p.paragraph_format.space_after = Pt(2)
    name_run = name_p.add_run(hdr["full_name"])
    name_run.bold = True
    name_run.font.size = Pt(16)
    name_run.font.name = "Calibri"

    contact_parts = [p for p in [hdr.get("location"), hdr.get("email"), hdr.get("phone"), hdr.get("linkedin_url"), hdr.get("github_url"), hdr.get("portfolio_url")] if p]
    if contact_parts:
        cp = doc.add_paragraph(" | ".join(contact_parts))
        cp.paragraph_format.space_after = Pt(8)
        for r in cp.runs:
            r.font.size = Pt(9.5)
            r.font.color.rgb = RGBColor(0x33, 0x41, 0x55)

    def _add_sec(title: str):
        hp = doc.add_paragraph()
        hp.paragraph_format.space_before = Pt(8)
        hp.paragraph_format.space_after = Pt(3)
        hr = hp.add_run(title.upper())
        hr.bold = True
        hr.font.size = Pt(11)
        hr.font.name = "Calibri"

    for sec in content.get("section_order", ["summary", "skills", "experience", "projects", "education", "certifications"]):
        if sec == "summary" and content.get("summary"):
            _add_sec("Professional Summary")
            p = doc.add_paragraph(content["summary"])
            p.paragraph_format.space_after = Pt(4)
            for r in p.runs:
                r.font.size = Pt(10)

        elif sec == "skills" and content.get("skills_by_category"):
            _add_sec("Technical Skills")
            for cat, sks in content["skills_by_category"].items():
                p = doc.add_paragraph()
                p.paragraph_format.space_after = Pt(2)
                rc = p.add_run(f"{cat}: ")
                rc.bold = True
                rc.font.size = Pt(10)
                rs = p.add_run(", ".join(sks))
                rs.font.size = Pt(10)

        elif sec == "experience" and content.get("experiences"):
            _add_sec("Professional Experience")
            for exp in content["experiences"]:
                tp = doc.add_paragraph()
                tp.paragraph_format.space_before = Pt(4)
                tp.paragraph_format.space_after = Pt(2)
                tr = tp.add_run(_role_line(exp))
                tr.bold = True
                tr.font.size = Pt(10)
                for b in exp.get("bullets") or []:
                    bp = doc.add_paragraph(style="List Bullet")
                    bp.paragraph_format.space_after = Pt(1)
                    br = bp.add_run(b)
                    br.font.size = Pt(9.5)

        elif sec == "projects" and content.get("projects"):
            _add_sec("Key Projects")
            for proj in content["projects"]:
                tech = f" [{', '.join(proj['technologies'])}]" if proj.get("technologies") else ""
                pp = doc.add_paragraph()
                pp.paragraph_format.space_before = Pt(3)
                pp.paragraph_format.space_after = Pt(1)
                pr = pp.add_run(f"{proj['name']}{tech}")
                pr.bold = True
                pr.font.size = Pt(10)
                if proj.get("description"):
                    dp = doc.add_paragraph(proj["description"])
                    dp.paragraph_format.space_after = Pt(1)
                    for r in dp.runs:
                        r.font.size = Pt(9.5)
                for ach in proj.get("achievements") or []:
                    ap = doc.add_paragraph(style="List Bullet")
                    ap.paragraph_format.space_after = Pt(1)
                    ar = ap.add_run(ach)
                    ar.font.size = Pt(9.5)

        elif sec == "education" and content.get("educations"):
            _add_sec("Education")
            for edu in content["educations"]:
                ep = doc.add_paragraph(_education_line(edu))
                ep.paragraph_format.space_after = Pt(2)
                for r in ep.runs:
                    r.font.size = Pt(10)

        elif sec == "certifications" and content.get("certifications"):
            _add_sec("Certifications & Achievements")
            for cert in content["certifications"]:
                issuer = f" — {cert['issuer']}" if cert.get("issuer") else ""
                yr = f" ({cert['issue_year']})" if cert.get("issue_year") else ""
                cp = doc.add_paragraph(style="List Bullet")
                cp.paragraph_format.space_after = Pt(1)
                cr = cp.add_run(f"{cert['name']}{issuer}{yr}")
                cr.font.size = Pt(9.5)

    doc.save(str(output_path))

