from __future__ import annotations

import io
import re
from typing import Any

from docx import Document
from pypdf import PdfReader

from app.services.llm_client import LLMClient
from app.services.skill_taxonomy import extract_skills_from_text


def extract_text_from_file(filename: str, content: bytes) -> str:
    lower = filename.lower()
    if lower.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(content))
        pages = []
        for page in reader.pages:
            txt = page.extract_text() or ""
            if txt.strip():
                pages.append(txt)
        return "\n".join(pages).strip()
    if lower.endswith(".docx"):
        doc = Document(io.BytesIO(content))
        lines: list[str] = []
        for para in doc.paragraphs:
            if para.text.strip():
                lines.append(para.text.strip())
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    lines.append(" | ".join(cells))
        return "\n".join(lines).strip()
    if lower.endswith(".txt") or lower.endswith(".md"):
        return content.decode("utf-8", errors="ignore").strip()
    raise ValueError("Unsupported file format. Please upload a PDF, DOCX, or TXT resume.")


async def parse_resume_to_profile(
    filename: str,
    content: bytes,
    llm_client: LLMClient | None = None,
) -> dict[str, Any]:
    raw_text = extract_text_from_file(filename, content)
    if not raw_text:
        raise ValueError("Could not extract any readable text from the uploaded resume.")

    ai_engine_used = "deterministic-nlp"
    parsed: dict[str, Any] | None = None

    if llm_client and llm_client.is_external_llm_active:
        system_prompt = (
            "You are a strict factual resume extraction parser. Extract ONLY facts explicitly written in the resume text. "
            "NEVER invent, guess, or fabricate skills, dates, companies, degrees, GPAs, URLs, or achievements. "
            "Return JSON with keys: full_name, email, phone, location, linkedin_url, github_url, portfolio_url, "
            "headline, summary, educations ([{institution, degree, field_of_study, start_year, end_year, cgpa, achievements}]), "
            "experiences ([{company, title, location, start_date, end_date, is_current, responsibilities, achievements, technologies}]), "
            "skills ([{name, category}]), projects ([{name, description, technologies, github_url, live_url, achievements}]), "
            "certifications ([{name, issuer, issue_year, kind, description}])."
        )
        parsed = await llm_client.complete_json(system_prompt, f"Resume filename: {filename}\n\n{raw_text[:12000]}")
        if parsed:
            ai_engine_used = f"{llm_client.provider}:{llm_client.model}"

    if not parsed:
        parsed = _deterministic_parse_resume(raw_text)

    parsed["raw_text_preview"] = raw_text[:2500]
    parsed["ai_engine_used"] = ai_engine_used
    parsed["source_filename"] = filename
    return parsed


# Section headings an ATS-style text parser recognises. Shared with resume_intelligence so the
# parse-back check and the profile parser agree on what a heading is.
SECTION_HEADER_PATTERNS: dict[str, str] = {
    "summary": r"^(professional\s+summary|summary|profile|objective|about(\s+me)?)$",
    "experience": r"^(work\s+experience|professional\s+experience|experience|employment(\s+history)?)$",
    "education": r"^(education|academic\s+background|qualifications)$",
    "skills": r"^(technical\s+skills|skills|core\s+competencies|technologies|tech\s+stack)$",
    "projects": r"^(projects|key\s+projects|personal\s+projects|academic\s+projects)$",
    "certifications": r"^(certifications(\s*(&|and)\s*(achievements|awards))?|certificates|licenses|internships|achievements|awards|extracurricular.*)$",
}


def match_section_heading(line: str) -> str | None:
    cleaned_heading = re.sub(r"[:\-_]+$", "", line).strip()
    if len(cleaned_heading) > 45:
        return None
    for sec_name, pat in SECTION_HEADER_PATTERNS.items():
        if re.match(pat, cleaned_heading, re.IGNORECASE):
            return sec_name
    return None


def split_into_sections(lines: list[str]) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {"header": []}
    current_sec = "header"
    for ln in lines:
        matched_sec = match_section_heading(ln)
        if matched_sec:
            current_sec = matched_sec
            sections.setdefault(current_sec, [])
        else:
            sections.setdefault(current_sec, []).append(ln)
    return sections



def _deterministic_parse_resume(raw_text: str) -> dict[str, Any]:
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    full_text = "\n".join(lines)

    email_m = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", full_text)
    phone_m = re.search(r"(\+?\d{1,3}[\s.-]?)?(\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}|\d{10})", full_text)
    linkedin_m = re.search(r"(https?://)?(www\.)?linkedin\.com/in/[A-Za-z0-9_-]+/?", full_text, re.IGNORECASE)
    github_m = re.search(r"(https?://)?(www\.)?github\.com/[A-Za-z0-9_.-]+/?", full_text, re.IGNORECASE)
    url_matches = re.findall(r"https?://[^\s|,;)>]+", full_text, re.IGNORECASE)

    portfolio_url = None
    for u in url_matches:
        lu = u.lower()
        if "linkedin.com" not in lu and "github.com" not in lu:
            portfolio_url = u
            break

    # Guess full name from top lines that don't look like headers or contact details
    full_name = None
    for ln in lines[:5]:
        if "@" in ln or "http" in ln.lower() or re.search(r"\d{4,}", ln):
            continue
        words = ln.split()
        if 1 < len(words) <= 5 and all(re.match(r"^[A-Za-z.'-]+$", w) for w in words):
            full_name = ln
            break

    sections = split_into_sections(lines)

    summary_text = " ".join(sections.get("summary", []))[:1000] or None

    # Location heuristic in header
    location = None
    for ln in sections.get("header", [])[:6]:
        loc_m = re.search(r"\b([A-Z][a-zA-Z\s]+,\s*(?:[A-Z]{2}|India|USA|UK|Canada|Germany|Remote))\b", ln)
        if loc_m:
            location = loc_m.group(1).strip()
            break

    experiences = _parse_experience_lines(sections.get("experience", []))
    educations = _parse_education_lines(sections.get("education", []))
    projects = _parse_project_lines(sections.get("projects", []))
    certifications = _parse_certification_lines(sections.get("certifications", []))
    skills = extract_skills_from_text(full_text)

    def _norm_url(raw_u: str | None) -> str | None:
        if not raw_u:
            return None
        return raw_u if raw_u.startswith("http") else f"https://{raw_u}"

    return {
        "full_name": full_name,
        "email": email_m.group(0) if email_m else None,
        "phone": phone_m.group(0).strip() if phone_m else None,
        "location": location,
        "linkedin_url": _norm_url(linkedin_m.group(0)) if linkedin_m else None,
        "github_url": _norm_url(github_m.group(0)) if github_m else None,
        "portfolio_url": portfolio_url,
        "headline": experiences[0]["title"] if experiences else None,
        "summary": summary_text,
        "educations": educations,
        "experiences": experiences,
        "skills": skills,
        "projects": projects,
        "certifications": certifications,
    }


_DATE_RANGE_RE = re.compile(
    r"((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{4}|\d{4}-\d{2}|\d{4})\s*[-–—to]+\s*(Present|Current|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{4}|\d{4}-\d{2}|\d{4})",
    re.IGNORECASE,
)


def _parse_experience_lines(lines: list[str]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    for ln in lines:
        is_bullet = ln.startswith(("•", "-", "*", "▪", "–"))
        date_m = _DATE_RANGE_RE.search(ln)
        if not is_bullet and (date_m or ("|" in ln and len(ln) < 120) or (" at " in ln.lower() and len(ln) < 100)):
            if current:
                entries.append(current)
            start_d = date_m.group(1).strip() if date_m else None
            end_d = date_m.group(2).strip() if date_m else None
            is_cur = bool(end_d and end_d.lower() in ("present", "current"))
            text_wo_date = _DATE_RANGE_RE.sub("", ln).strip(" |-–—,")
            parts = [p.strip() for p in re.split(r"\s*\|\s*|\s+at\s+|\s+-\s+", text_wo_date, maxsplit=2) if p.strip()]
            title = parts[0] if parts else text_wo_date or "Software Role"
            company = parts[1] if len(parts) > 1 else "Specified in Resume"
            loc = parts[2] if len(parts) > 2 else None
            current = {
                "company": company[:200],
                "title": title[:200],
                "location": loc,
                "start_date": start_d,
                "end_date": end_d,
                "is_current": is_cur,
                "employment_type": "Full-time",
                "responsibilities": [],
                "achievements": [],
                "technologies": [s["name"] for s in extract_skills_from_text(ln)],
            }
        elif current:
            clean_b = ln.lstrip("•-*▪– ").strip()
            if clean_b:
                if re.search(r"\b\d+%|\$\d+|\d+x\b|\b(?:reduced|increased|improved|built|scaled|launched)\b", clean_b, re.I):
                    current["achievements"].append(clean_b)
                else:
                    current["responsibilities"].append(clean_b)
                for s in extract_skills_from_text(clean_b):
                    if s["name"] not in current["technologies"]:
                        current["technologies"].append(s["name"])

    if current:
        entries.append(current)
    return entries


def _parse_education_lines(lines: list[str]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    degree_kw = re.compile(r"\b(B\.?Tech|B\.?E\.?|B\.?S\.?|M\.?Tech|M\.?S\.?|MBA|Ph\.?D|Bachelor|Master|Associate|Diploma)\b", re.I)
    cgpa_re = re.compile(r"(?:CGPA|GPA|Grade)\s*[:\-]?\s*(\d+(?:\.\d+)?)(?:\s*/\s*(\d+(?:\.\d+)?))?", re.I)
    years_re = re.compile(r"\b(19\d{2}|20\d{2})\b")

    current: dict[str, Any] | None = None
    for ln in lines:
        if degree_kw.search(ln) or re.search(r"\b(University|Institute|College|School)\b", ln, re.I):
            if current and current.get("degree") and current.get("institution"):
                entries.append(current)
                current = None
            if current is None:
                current = {
                    "institution": "",
                    "degree": "",
                    "field_of_study": None,
                    "start_year": None,
                    "end_year": None,
                    "cgpa": None,
                    "scale": None,
                    "achievements": [],
                }
            yrs = [int(y) for y in years_re.findall(ln)]
            if yrs:
                current["start_year"] = yrs[0] if len(yrs) > 1 else None
                current["end_year"] = yrs[-1]
            cgpa_m = cgpa_re.search(ln)
            if cgpa_m:
                current["cgpa"] = cgpa_m.group(1)
                current["scale"] = cgpa_m.group(2)

            if re.search(r"\b(University|Institute|College|School)\b", ln, re.I) and not current["institution"]:
                parts = [p.strip() for p in re.split(r"\s*[|\-–,]\s*", ln) if p.strip()]
                for p in parts:
                    if re.search(r"\b(University|Institute|College|School)\b", p, re.I):
                        current["institution"] = p[:200]
                    elif degree_kw.search(p) and not current["degree"]:
                        current["degree"] = p[:200]
                if not current["institution"]:
                    current["institution"] = ln[:200]
            elif degree_kw.search(ln) and not current["degree"]:
                current["degree"] = years_re.sub("", ln).strip(" |-–,")[:200]
        elif current:
            cgpa_m = cgpa_re.search(ln)
            if cgpa_m and not current["cgpa"]:
                current["cgpa"] = cgpa_m.group(1)
                current["scale"] = cgpa_m.group(2)
            else:
                current["achievements"].append(ln.lstrip("•-* ").strip())

    if current and (current.get("institution") or current.get("degree")):
        current["institution"] = current["institution"] or "Specified in Resume"
        current["degree"] = current["degree"] or "Degree"
        entries.append(current)
    return entries


def _parse_project_lines(lines: list[str]) -> list[dict[str, Any]]:
    projects: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for ln in lines:
        is_bullet = ln.startswith(("•", "-", "*", "▪", "–"))
        if not is_bullet and len(ln) < 110:
            if current:
                projects.append(current)
            gh = re.search(r"https?://github\.com/[^\s)]+", ln, re.I)
            live = re.search(r"https?://(?!github\.com)[^\s)]+", ln, re.I)
            name = re.sub(r"https?://\S+", "", ln).split("|")[0].strip(" -–:")
            current = {
                "name": name[:200] or "Project",
                "description": "",
                "technologies": [s["name"] for s in extract_skills_from_text(ln)],
                "github_url": gh.group(0) if gh else None,
                "live_url": live.group(0) if live else None,
                "achievements": [],
            }
        elif current:
            clean = ln.lstrip("•-*▪– ").strip()
            if clean:
                if not current["description"]:
                    current["description"] = clean
                else:
                    current["achievements"].append(clean)
                for s in extract_skills_from_text(clean):
                    if s["name"] not in current["technologies"]:
                        current["technologies"].append(s["name"])
    if current:
        projects.append(current)
    return projects


def _parse_certification_lines(lines: list[str]) -> list[dict[str, Any]]:
    certs: list[dict[str, Any]] = []
    for ln in lines:
        clean = ln.lstrip("•-*▪– ").strip()
        if not clean:
            continue
        yr_m = re.search(r"\b(20\d{2}|19\d{2})\b", clean)
        kind = "certification"
        if re.search(r"\bintern(ship)?\b", clean, re.I):
            kind = "internship"
        elif re.search(r"\b(hackathon|volunteer|club|lead|president|extracurricular)\b", clean, re.I):
            kind = "extracurricular"
        elif re.search(r"\b(award|winner|rank|scholarship|finalist)\b", clean, re.I):
            kind = "achievement"
        parts = [p.strip() for p in re.split(r"\s*[|\-–]\s*", clean, maxsplit=1)]
        certs.append(
            {
                "name": parts[0][:200],
                "issuer": parts[1][:200] if len(parts) > 1 else None,
                "issue_year": yr_m.group(1) if yr_m else None,
                "kind": kind,
                "description": None,
            }
        )
    return certs

