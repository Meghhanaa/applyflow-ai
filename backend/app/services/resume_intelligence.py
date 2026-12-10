"""Advanced Resume Intelligence (Module 3).

Verifies a generated resume the way an applicant tracking system would meet it: by reading the
rendered PDF and DOCX back as plain text, rather than trusting the data we rendered from.

What it does:
- Parse-back verification: every fact we rendered (contact details, titles, companies, dates, bullets,
  skills, degrees) must be recoverable from the extracted text, under the right section heading.
- Structured parse: runs the platform's own resume parser on the extracted text to see whether
  entries split into title / company / dates the way an ATS parser would expect.
- PDF/DOCX consistency: word-level comparison of the two formats.
- Keyword coverage measured on the extracted text, split into mandatory / preferred / other, and
  whether a missing keyword is something the candidate actually has (safe to add) or a real gap.
- Section validation, layout / page-length guidance.
- Per-bullet diff of the tailored resume against the master profile, flagging any bullet that has
  no source or introduces numbers that are not in the source.
- A full factual audit (companies, titles, dates, skills, education, summary claims).

It never produces a promised ATS score. Results are pass / warn / fail checks with evidence, plus the
existing keyword-coverage estimate, and a disclaimer that no tool can predict a specific employer's ATS.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from app.services.resume_parser import _deterministic_parse_resume, extract_text_from_file, split_into_sections
from app.services.skill_taxonomy import extract_skills_from_text, normalize_skill_name

REPORT_VERSION = 1

DISCLAIMER = (
    "These checks simulate plain-text extraction and parsing of your resume files. They catch problems that "
    "commonly break ATS parsing, but no tool can predict how a specific employer's ATS will rank a resume."
)

# Content keys -> section names produced by split_into_sections.
_CONTENT_SECTION = {
    "summary": "summary",
    "skills": "skills",
    "experience": "experience",
    "projects": "projects",
    "education": "education",
    "certifications": "certifications",
}

MAX_BULLET_CHARS = 240  # roughly three printed lines at the rendered font size
MAX_BULLETS_PER_ROLE = 6
FACT_RECOVERY_REQUIRED = 0.95

_CHAR_FOLD = str.maketrans(
    {
        "–": "-",
        "—": "-",
        "‐": "-",
        "‑": "-",
        "−": "-",
        "’": "'",
        "‘": "'",
        "“": '"',
        "”": '"',
        " ": " ",
    }
)
_BULLET_MARKER_RE = re.compile(r"^\s*[•▪●‣⁃·\x7f*\-]\s*")
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
_YEARS_CLAIM_RE = re.compile(r"(\d+(?:\.\d+)?)\s*\+?\s*(?:years|yrs)\b", re.IGNORECASE)


# ----------------------------------------------------------------------------------------------
# Text helpers
# ----------------------------------------------------------------------------------------------

def normalize_text(text: str | None) -> str:
    if not text:
        return ""
    folded = text.translate(_CHAR_FOLD).lower()
    return re.sub(r"\s+", " ", folded).strip()


def _strip_bullet_markers(text: str) -> str:
    return "\n".join(_BULLET_MARKER_RE.sub("", ln) for ln in text.splitlines())


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9+#%$/.]+", normalize_text(_strip_bullet_markers(text)))


def _contains_term(haystack_norm: str, term: str) -> bool:
    term_norm = normalize_text(term)
    if not term_norm:
        return False
    escaped = re.escape(term_norm)
    return re.search(rf"(?<![a-z0-9]){escaped}(?![a-z0-9])", haystack_norm) is not None


def _numbers(text: str | None) -> set[str]:
    return {n.replace(",", "") for n in _NUMBER_RE.findall(text or "")}


def find_garbled_characters(text: str) -> list[dict[str, Any]]:
    """Lines containing characters an ATS would read as junk: control, replacement or private-use characters."""
    findings: list[dict[str, Any]] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        for ch in line:
            cat = unicodedata.category(ch)
            if ch == "�" or cat in ("Cc", "Co", "Cs", "Cn"):
                findings.append({"line": line_no, "codepoint": f"U+{ord(ch):04X}", "context": line.strip()[:80]})
                break
    return findings


def extract_document_text(path: str | Path | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    if not p.exists():
        return None
    return extract_text_from_file(p.name, p.read_bytes())


def sections_of(text: str) -> dict[str, str]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return {name: normalize_text(_strip_bullet_markers("\n".join(body))) for name, body in split_into_sections(lines).items()}


def _word_diff(original: str, tailored: str) -> list[dict[str, str]]:
    a, b = original.split(), tailored.split()
    ops: list[dict[str, str]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        ops.append({"op": tag, "original": " ".join(a[i1:i2]), "tailored": " ".join(b[j1:j2])})
    return ops


def _similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, normalize_text(a).split(), normalize_text(b).split(), autojunk=False).ratio()


# ----------------------------------------------------------------------------------------------
# Profile evidence
# ----------------------------------------------------------------------------------------------

def _profile_text_blob(profile: Any) -> str:
    parts: list[str] = [profile.headline or "", profile.summary or ""]
    for e in profile.experiences:
        parts.extend([e.title, e.company, e.location or "", e.start_date or "", e.end_date or ""])
        parts.extend([*(e.responsibilities_json or []), *(e.achievements_json or []), *(e.technologies_json or [])])
    for p in profile.projects:
        parts.extend([p.name, p.description or "", *(p.technologies_json or []), *(p.achievements_json or [])])
    for ed in profile.educations:
        parts.extend([ed.institution, ed.degree, ed.field_of_study or "", str(ed.start_year or ""), str(ed.end_year or ""), ed.cgpa or ""])
        parts.extend(ed.achievements_json or [])
    for c in profile.certifications:
        parts.extend([c.name, c.issuer or "", str(c.issue_year or "")])
    return "\n".join(parts)


def verified_skill_names(profile: Any) -> set[str]:
    """Skills the candidate has evidence for: declared skills plus technologies named in their own history."""
    names = {normalize_skill_name(s.name).lower() for s in profile.skills}
    for e in profile.experiences:
        names.update(normalize_skill_name(t).lower() for t in (e.technologies_json or []))
    for p in profile.projects:
        names.update(normalize_skill_name(t).lower() for t in (p.technologies_json or []))
    names.update(s["name"].lower() for s in extract_skills_from_text(_profile_text_blob(profile)))
    return names


def audit_summary_claims(
    profile: Any,
    summary: str,
    total_exp_years: float,
    context_phrases: list[str] | None = None,
) -> list[dict[str, str]]:
    """Checks a (possibly LLM-written) summary for claims the master profile does not support.

    context_phrases (target job title, company, template name) are removed first: naming the role being
    applied for is not a claim about the candidate.
    """
    issues: list[dict[str, str]] = []
    text = summary or ""
    for phrase in context_phrases or []:
        if phrase:
            text = re.sub(re.escape(phrase), " ", text, flags=re.IGNORECASE)

    for m in _YEARS_CLAIM_RE.finditer(text):
        claimed = float(m.group(1))
        if claimed > total_exp_years + 0.05:
            issues.append(
                {
                    "severity": "error",
                    "area": "summary",
                    "message": f"Summary claims {m.group(0).strip()} but the profile supports {total_exp_years:g} years.",
                }
            )
    text_wo_years = _YEARS_CLAIM_RE.sub(" ", text)

    allowed_numbers = _numbers(_profile_text_blob(profile))
    allowed_numbers.update({f"{total_exp_years:g}", str(int(total_exp_years)), str(round(total_exp_years))})
    for num in sorted(_numbers(text_wo_years) - allowed_numbers):
        issues.append({"severity": "error", "area": "summary", "message": f"Summary contains the figure '{num}', which does not appear in the profile."})

    verified = verified_skill_names(profile)
    for sk in extract_skills_from_text(text):
        if sk["name"].lower() not in verified:
            issues.append({"severity": "error", "area": "summary", "message": f"Summary mentions {sk['name']}, which is not in the profile."})
    return issues


# ----------------------------------------------------------------------------------------------
# Parse-back verification
# ----------------------------------------------------------------------------------------------

def expected_facts(content: dict[str, Any]) -> list[dict[str, str]]:
    facts: list[dict[str, str]] = []

    def add(kind: str, section: str, value: Any, label: str | None = None) -> None:
        if value is None or str(value).strip() == "":
            return
        facts.append({"kind": kind, "section": section, "value": str(value).strip(), "label": label or str(value).strip()})

    hdr = content.get("header") or {}
    add("name", "header", hdr.get("full_name"), "Name")
    add("email", "header", hdr.get("email"), "Email")
    add("phone", "header", hdr.get("phone"), "Phone")
    add("linkedin", "header", hdr.get("linkedin_url"), "LinkedIn URL")
    add("summary", "summary", (content.get("summary") or "")[:60], "Summary opening")
    for cat_skills in (content.get("skills_by_category") or {}).values():
        for sk in cat_skills:
            add("skill", "skills", sk, f"Skill: {sk}")
    for exp in content.get("experiences") or []:
        where = f"{exp.get('title')} @ {exp.get('company')}"
        add("title", "experience", exp.get("title"), f"Title: {where}")
        add("company", "experience", exp.get("company"), f"Company: {where}")
        add("date", "experience", exp.get("start_date"), f"Start date: {where}")
        add("date", "experience", exp.get("end_date"), f"End date: {where}")
        for b in exp.get("bullets") or []:
            add("bullet", "experience", b, f"Bullet ({exp.get('company')}): {b[:60]}")
    for proj in content.get("projects") or []:
        add("project", "projects", proj.get("name"), f"Project: {proj.get('name')}")
        for a in proj.get("achievements") or []:
            add("bullet", "projects", a, f"Project bullet ({proj.get('name')}): {a[:60]}")
    for edu in content.get("educations") or []:
        add("degree", "education", edu.get("degree"), f"Degree: {edu.get('degree')}")
        add("institution", "education", edu.get("institution"), f"Institution: {edu.get('institution')}")
    for cert in content.get("certifications") or []:
        add("certification", "certifications", cert.get("name"), f"Certification: {cert.get('name')}")
    return facts


def verify_parse_back(text: str, content: dict[str, Any]) -> dict[str, Any]:
    secs = sections_of(text)
    whole = normalize_text(_strip_bullet_markers(text))
    whole_digits = re.sub(r"\D", "", text)
    header_digits = re.sub(r"\D", "", "\n".join(text.splitlines()[:4]))
    results: dict[str, Any] = {"recovered": 0, "misplaced": [], "missing": [], "total": 0}
    for fact in expected_facts(content):
        results["total"] += 1
        if fact["kind"] == "phone":
            digits = re.sub(r"\D", "", fact["value"])
            found_any = bool(digits) and digits in whole_digits
            found_in = found_any and digits in header_digits
        else:
            needle = normalize_text(fact["value"])
            found_any = needle in whole
            found_in = needle in secs.get(fact["section"], "")
        if found_in:
            results["recovered"] += 1
        elif found_any:
            results["recovered"] += 1
            results["misplaced"].append({"label": fact["label"], "expected_section": fact["section"]})
        else:
            results["missing"].append({"label": fact["label"], "expected_section": fact["section"]})
    results["recovery_rate"] = round(results["recovered"] / results["total"], 3) if results["total"] else 1.0
    results["sections_detected"] = sorted(k for k, v in secs.items() if v and k != "header")
    return results


def structured_parse(text: str, content: dict[str, Any]) -> dict[str, Any]:
    """Runs the platform's deterministic resume parser on the extracted text and compares entries."""
    parsed = _deterministic_parse_resume(text)
    hdr = content.get("header") or {}
    contact = {
        "name": normalize_text(parsed.get("full_name")) == normalize_text(hdr.get("full_name")),
        "email": (normalize_text(parsed.get("email")) == normalize_text(hdr.get("email"))) if hdr.get("email") else None,
        "phone": (re.sub(r"\D", "", parsed.get("phone") or "")[-10:] == re.sub(r"\D", "", hdr.get("phone") or "")[-10:]) if hdr.get("phone") else None,
    }
    entries = []
    parsed_exps = parsed.get("experiences") or []
    for i, exp in enumerate(content.get("experiences") or []):
        want_title, want_company = normalize_text(exp.get("title")), normalize_text(exp.get("company"))
        hit = next(
            (p for p in parsed_exps if normalize_text(p.get("title")) == want_title and normalize_text(p.get("company")) == want_company),
            None,
        )
        closest = hit or (parsed_exps[i] if i < len(parsed_exps) else None)
        entries.append(
            {
                "expected": {"title": exp.get("title"), "company": exp.get("company"), "start_date": exp.get("start_date"), "end_date": exp.get("end_date")},
                "parsed": {k: (closest.get(k) if closest else None) for k in ("title", "company", "start_date", "end_date")},
                "matched": bool(hit),
            }
        )
    return {
        "contact": contact,
        "experience_entries": entries,
        "experiences_expected": len(content.get("experiences") or []),
        "experiences_parsed": len(parsed_exps),
        "skills_detected": [s["name"] for s in parsed.get("skills") or []],
    }


def compare_formats(pdf_text: str | None, docx_text: str | None) -> dict[str, Any]:
    if pdf_text is None or docx_text is None:
        return {"available": False, "similarity": None, "differences": [], "difference_count": 0}
    a, b = _tokens(pdf_text), _tokens(docx_text)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    diffs = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        diffs.append({"op": tag, "pdf": " ".join(a[i1:i2])[:120], "docx": " ".join(b[j1:j2])[:120]})
    return {"available": True, "similarity": round(sm.ratio(), 4), "differences": diffs[:15], "difference_count": len(diffs)}


# ----------------------------------------------------------------------------------------------
# Keywords, sections, layout
# ----------------------------------------------------------------------------------------------

def keyword_coverage(jd: dict[str, Any], text: str, profile: Any) -> dict[str, Any]:
    secs = sections_of(text)
    whole = normalize_text(text)
    text_skills = {s["name"].lower() for s in extract_skills_from_text(text)}
    profile_blob = normalize_text(_profile_text_blob(profile))
    profile_skills = verified_skill_names(profile)

    groups = {
        "mandatory": list(dict.fromkeys(jd.get("mandatory_skills") or [])),
        "preferred": list(dict.fromkeys(jd.get("preferred_skills") or [])),
        "other": list(dict.fromkeys(jd.get("important_keywords") or [])),
    }
    seen: set[str] = set()
    out: dict[str, Any] = {}
    for group, kws in groups.items():
        rows = []
        for kw in kws:
            if kw.lower() in seen:
                continue
            seen.add(kw.lower())
            canon = normalize_skill_name(kw).lower()
            found_sections = [name for name, body in secs.items() if body and _contains_term(body, kw)]
            found = bool(found_sections) or _contains_term(whole, kw) or canon in text_skills
            in_profile = _contains_term(profile_blob, kw) or canon in profile_skills
            if found:
                status = "listed_only" if found_sections == ["skills"] else "present"
            else:
                status = "available_in_profile" if in_profile else "gap"
            rows.append({"keyword": kw, "status": status, "sections": found_sections, "in_profile": in_profile})
        present = sum(1 for r in rows if r["status"] in ("present", "listed_only"))
        out[group] = {"keywords": rows, "present": present, "total": len(rows), "coverage": round(present / len(rows), 3) if rows else None}
    return out


REQUIRED_SECTIONS = ("summary", "skills", "experience_or_projects", "education")


def validate_sections(content: dict[str, Any], secs: dict[str, str], parse: dict[str, Any]) -> dict[str, Any]:
    present = {name for name, body in secs.items() if body and name != "header"}
    problems: list[str] = []
    rows = []
    for req in REQUIRED_SECTIONS:
        if req == "experience_or_projects":
            ok = "experience" in present or "projects" in present
            label = "Experience or projects"
        else:
            ok = req in present
            label = req.capitalize()
        rows.append({"section": label, "present": ok})
        if not ok:
            problems.append(f"{label} section was not found in the extracted text.")

    has_content = {
        "summary": bool(content.get("summary")),
        "skills": bool(content.get("skills_by_category")),
        "experience": bool(content.get("experiences")),
        "projects": bool(content.get("projects")),
        "education": bool(content.get("educations")),
        "certifications": bool(content.get("certifications")),
    }
    for key, sec in _CONTENT_SECTION.items():
        if has_content[key] and sec not in present:
            problems.append(f"The {key} content is not under a heading an ATS recognises.")

    if any(m["expected_section"] == "header" for m in parse.get("missing", [])):
        problems.append("Contact details could not be read from the resume text.")

    order = [s for s in content.get("section_order") or [] if _CONTENT_SECTION.get(s) in present]
    return {"required": rows, "detected_order": order, "problems": list(dict.fromkeys(problems))}


def layout_report(pdf_path: str | None, content: dict[str, Any], total_exp_years: float, pdf_text: str | None) -> dict[str, Any]:
    pages = None
    if pdf_path and Path(pdf_path).exists():
        pages = len(PdfReader(pdf_path).pages)
    recommended_max = 1 if total_exp_years < 5 else 2
    long_bullets: list[str] = []
    crowded_roles: list[str] = []
    for exp in content.get("experiences") or []:
        bullets = exp.get("bullets") or []
        if len(bullets) > MAX_BULLETS_PER_ROLE:
            crowded_roles.append(f"{exp.get('title')} @ {exp.get('company')}")
        long_bullets.extend(b[:80] for b in bullets if len(b) > MAX_BULLET_CHARS)
    return {
        "pages": pages,
        "recommended_max_pages": recommended_max,
        "page_guidance": (
            f"With {total_exp_years:g} years of experience, keep the resume to {recommended_max} page"
            f"{'s' if recommended_max > 1 else ''}."
        ),
        "word_count": len((pdf_text or "").split()) or None,
        "summary_words": len((content.get("summary") or "").split()),
        "long_bullets": long_bullets,
        "crowded_roles": crowded_roles,
        "single_column": True,
    }


# ----------------------------------------------------------------------------------------------
# Bullet diff and factual audit
# ----------------------------------------------------------------------------------------------

def _match_bullet(tailored: str, originals: list[str]) -> tuple[str, int | None, float]:
    t_norm = normalize_text(tailored)
    for idx, orig in enumerate(originals):
        if normalize_text(orig) == t_norm:
            return "kept", idx, 1.0
    best_idx, best = None, 0.0
    for idx, orig in enumerate(originals):
        score = _similarity(orig, tailored)
        if score > best:
            best_idx, best = idx, score
    if best >= 0.6:
        return "modified", best_idx, round(best, 3)
    return "unsourced", None, round(best, 3)


def _diff_bullet_list(tailored_list: list[str], originals: list[str], cap: int | None = None) -> dict[str, Any]:
    rows = []
    used: set[int] = set()
    for pos, bullet in enumerate(tailored_list):
        status, idx, score = _match_bullet(bullet, originals)
        row: dict[str, Any] = {"position": pos, "tailored": bullet, "status": status, "similarity": score}
        if idx is not None:
            used.add(idx)
            row["original"] = originals[idx]
            row["original_position"] = idx
            row["reordered"] = idx != pos
        if status == "modified" and idx is not None:
            row["changes"] = _word_diff(originals[idx], bullet)
            new_numbers = sorted(_numbers(bullet) - _numbers(originals[idx]))
            if new_numbers:
                row["new_numbers"] = new_numbers
        rows.append(row)
    omitted = [
        {
            "original": o,
            "original_position": i,
            "reason": "trimmed to the bullet limit" if cap is not None and len(originals) > cap else "not selected for this job",
        }
        for i, o in enumerate(originals)
        if i not in used
    ]
    return {"bullets": rows, "omitted": omitted}


def _unsourced_block(items: list[str]) -> list[dict[str, Any]]:
    return [{"position": i, "tailored": b, "status": "unsourced", "similarity": 0.0} for i, b in enumerate(items)]


def bullet_diff(profile: Any, content: dict[str, Any]) -> dict[str, Any]:
    exp_by_id = {e.id: e for e in profile.experiences}
    proj_by_id = {p.id: p for p in profile.projects}
    experiences = []
    for exp in content.get("experiences") or []:
        src = exp_by_id.get(exp.get("id")) or next(
            (e for e in profile.experiences if normalize_text(e.company) == normalize_text(exp.get("company")) and normalize_text(e.title) == normalize_text(exp.get("title"))),
            None,
        )
        if src is None:
            experiences.append({"title": exp.get("title"), "company": exp.get("company"), "source_found": False, "bullets": _unsourced_block(exp.get("bullets") or []), "omitted": []})
            continue
        originals = [*(src.achievements_json or []), *(src.responsibilities_json or [])]
        experiences.append({"title": exp.get("title"), "company": exp.get("company"), "source_found": True, **_diff_bullet_list(exp.get("bullets") or [], originals, cap=5)})

    projects = []
    for proj in content.get("projects") or []:
        src = proj_by_id.get(proj.get("id")) or next((p for p in profile.projects if normalize_text(p.name) == normalize_text(proj.get("name"))), None)
        if src is None:
            projects.append({"name": proj.get("name"), "source_found": False, "bullets": _unsourced_block(proj.get("achievements") or []), "omitted": []})
            continue
        projects.append({"name": proj.get("name"), "source_found": True, **_diff_bullet_list(proj.get("achievements") or [], src.achievements_json or [], cap=3)})

    all_rows = [r for block in [*experiences, *projects] for r in block["bullets"]]
    totals = {
        "kept": sum(1 for r in all_rows if r["status"] == "kept"),
        "modified": sum(1 for r in all_rows if r["status"] == "modified"),
        "unsourced": sum(1 for r in all_rows if r["status"] == "unsourced"),
        "reordered": sum(1 for r in all_rows if r.get("reordered")),
        "omitted": sum(len(b["omitted"]) for b in [*experiences, *projects]),
        "with_new_numbers": sum(1 for r in all_rows if r.get("new_numbers")),
    }
    return {
        "experiences": experiences,
        "projects": projects,
        "summary": {"original": profile.summary or "", "tailored": content.get("summary") or "", "changes": _word_diff(profile.summary or "", content.get("summary") or "")},
        "totals": totals,
    }


def factual_audit(profile: Any, content: dict[str, Any], total_exp_years: float, diff: dict[str, Any], context_phrases: list[str]) -> dict[str, Any]:
    issues: list[dict[str, str]] = []
    exp_by_id = {e.id: e for e in profile.experiences}
    known_companies = {normalize_text(e.company) for e in profile.experiences}
    for exp in content.get("experiences") or []:
        src = exp_by_id.get(exp.get("id"))
        label = f"{exp.get('title')} @ {exp.get('company')}"
        if src is None:
            if normalize_text(exp.get("company")) not in known_companies:
                issues.append({"severity": "error", "area": "experience", "message": f"{label}: company is not in the profile."})
            else:
                issues.append({"severity": "warning", "area": "experience", "message": f"{label}: this role was edited in the profile after the resume was generated."})
            continue
        if normalize_text(src.company) != normalize_text(exp.get("company")):
            issues.append({"severity": "error", "area": "experience", "message": f"{label}: company differs from the profile ({src.company})."})
        if normalize_text(src.title) != normalize_text(exp.get("title")):
            issues.append({"severity": "error", "area": "experience", "message": f"{label}: title differs from the profile ({src.title})."})
        want_end = "Present" if src.is_current else src.end_date
        if (src.start_date or None) != (exp.get("start_date") or None) or (want_end or None) != (exp.get("end_date") or None):
            issues.append({"severity": "error", "area": "experience", "message": f"{label}: employment dates differ from the profile ({src.start_date} – {want_end})."})

    verified = verified_skill_names(profile)
    for cat_skills in (content.get("skills_by_category") or {}).values():
        for sk in cat_skills:
            if normalize_skill_name(sk).lower() not in verified:
                issues.append({"severity": "error", "area": "skills", "message": f"Skill '{sk}' is not in the profile."})

    edu_keys = {(normalize_text(e.institution), normalize_text(e.degree)) for e in profile.educations}
    for edu in content.get("educations") or []:
        if (normalize_text(edu.get("institution")), normalize_text(edu.get("degree"))) not in edu_keys:
            issues.append({"severity": "error", "area": "education", "message": f"Education '{edu.get('degree')}, {edu.get('institution')}' is not in the profile."})

    cert_names = {normalize_text(c.name) for c in profile.certifications}
    for cert in content.get("certifications") or []:
        if normalize_text(cert.get("name")) not in cert_names:
            issues.append({"severity": "error", "area": "certifications", "message": f"Certification '{cert.get('name')}' is not in the profile."})

    issues.extend(audit_summary_claims(profile, content.get("summary") or "", total_exp_years, context_phrases))

    for block in [*diff["experiences"], *diff["projects"]]:
        where = block.get("company") or block.get("name")
        for r in block["bullets"]:
            if r["status"] == "unsourced":
                issues.append({"severity": "error", "area": "bullets", "message": f"{where}: bullet has no source in the profile: '{r['tailored'][:80]}'"})
            elif r.get("new_numbers"):
                issues.append({"severity": "error", "area": "bullets", "message": f"{where}: bullet adds figures not in the original ({', '.join(r['new_numbers'])})."})

    errors = [i for i in issues if i["severity"] == "error"]
    return {"passed": not errors, "issues": issues, "error_count": len(errors)}


# ----------------------------------------------------------------------------------------------
# Report
# ----------------------------------------------------------------------------------------------

def _check(checks: list[dict[str, Any]], cid: str, label: str, status: str, detail: str) -> None:
    checks.append({"id": cid, "label": label, "status": status, "detail": detail})


def analyze_resume(profile: Any, resume: Any, job: Any, total_exp_years: float) -> dict[str, Any]:
    content = resume.tailored_content_json or {}
    pdf_text = extract_document_text(resume.pdf_path)
    docx_text = extract_document_text(resume.docx_path)
    primary_text = pdf_text if pdf_text is not None else docx_text

    files = {
        fmt: {"exists": text is not None, "text_chars": len(text) if text else 0, "garbled": find_garbled_characters(text)[:10] if text else []}
        for fmt, text in (("pdf", pdf_text), ("docx", docx_text))
    }
    parse = {fmt: verify_parse_back(text, content) for fmt, text in (("pdf", pdf_text), ("docx", docx_text)) if text is not None}
    structure = structured_parse(primary_text, content) if primary_text else None
    consistency = compare_formats(pdf_text, docx_text)
    jd = (job.jd_analysis_json or {}) if job is not None else {}
    keywords = keyword_coverage(jd, primary_text, profile) if primary_text else None
    sections = validate_sections(content, sections_of(primary_text), parse.get("pdf") or parse.get("docx") or {}) if primary_text else None
    layout = layout_report(resume.pdf_path, content, total_exp_years, pdf_text)
    diff = bullet_diff(profile, content)
    context = [job.title, job.company] if job is not None else []
    context.append(content.get("template_category") or "")
    audit = factual_audit(profile, content, total_exp_years, diff, context)

    checks: list[dict[str, Any]] = []
    for fmt in ("pdf", "docx"):
        info = files[fmt]
        if not info["exists"]:
            _check(checks, f"{fmt}_readable", f"{fmt.upper()} text extraction", "fail", f"The {fmt.upper()} file is missing or has no extractable text.")
            continue
        if info["garbled"]:
            g = info["garbled"][0]
            _check(checks, f"{fmt}_readable", f"{fmt.upper()} text extraction", "fail",
                   f"{len(info['garbled'])} line(s) contain unreadable characters, e.g. {g['codepoint']} in '{g['context']}'.")
        else:
            _check(checks, f"{fmt}_readable", f"{fmt.upper()} text extraction", "pass", f"{info['text_chars']} characters extracted, none unreadable.")
        p = parse[fmt]
        if p["recovery_rate"] < FACT_RECOVERY_REQUIRED:
            status = "fail"
        else:
            status = "warn" if (p["missing"] or p["misplaced"]) else "pass"
        detail = f"{p['recovered']}/{p['total']} facts recovered from the {fmt.upper()} text."
        if p["missing"]:
            detail += " Missing: " + "; ".join(m["label"] for m in p["missing"][:3]) + "."
        if p["misplaced"]:
            detail += " Under the wrong heading: " + "; ".join(m["label"] for m in p["misplaced"][:3]) + "."
        _check(checks, f"{fmt}_parse_back", f"{fmt.upper()} parse-back", status, detail)

    if structure:
        bad = [e for e in structure["experience_entries"] if not e["matched"]]
        if bad:
            e = bad[0]
            _check(checks, "structured_parse", "Role / company / dates parsing", "warn",
                   f"{len(bad)} role(s) did not split cleanly, e.g. expected '{e['expected']['title']}' at '{e['expected']['company']}', "
                   f"parsed '{e['parsed']['title']}' at '{e['parsed']['company']}'.")
        else:
            _check(checks, "structured_parse", "Role / company / dates parsing", "pass", f"All {structure['experiences_expected']} role(s) parsed into title, company and dates.")
        missing_contact = [k for k, v in structure["contact"].items() if v is False]
        _check(checks, "contact_parse", "Contact details parsing", "warn" if missing_contact else "pass",
               ("Could not parse: " + ", ".join(missing_contact) + ".") if missing_contact else "Name, email and phone parse correctly.")

    if consistency["available"]:
        sim = consistency["similarity"]
        _check(checks, "format_consistency", "PDF / DOCX consistency", "pass" if sim >= 0.97 else ("warn" if sim >= 0.9 else "fail"),
               f"Word-level similarity {sim:.1%}" + (f"; {consistency['difference_count']} differing span(s)." if consistency["difference_count"] else "."))

    if keywords:
        mand = keywords["mandatory"]
        if mand["total"]:
            addable = [r["keyword"] for r in mand["keywords"] if r["status"] == "available_in_profile"]
            detail = f"{mand['present']}/{mand['total']} mandatory keywords appear in the resume text."
            gaps = [r["keyword"] for r in mand["keywords"] if r["status"] == "gap"]
            if addable:
                detail += f" In your profile but not on this resume: {', '.join(addable[:5])}."
            if gaps:
                detail += f" Not in your profile, so not added: {', '.join(gaps[:5])}."
            _check(checks, "keyword_coverage", "Mandatory keyword coverage", "pass" if mand["coverage"] >= 0.7 else "warn", detail)
        listed_only = [r["keyword"] for g in ("mandatory", "preferred") for r in keywords[g]["keywords"] if r["status"] == "listed_only"]
        if listed_only:
            _check(checks, "keyword_context", "Keywords backed by experience", "warn",
                   f"Only listed under skills, never shown in experience or projects: {', '.join(listed_only[:6])}.")

    if sections:
        _check(checks, "sections", "Section structure", "fail" if sections["problems"] else "pass",
               " ".join(sections["problems"]) if sections["problems"] else "All required sections found under recognised headings.")

    if layout["pages"] is not None:
        over = layout["pages"] > layout["recommended_max_pages"]
        _check(checks, "page_length", "Page length", "warn" if over else "pass", f"{layout['pages']} page(s). {layout['page_guidance']}")
    if layout["long_bullets"] or layout["crowded_roles"]:
        parts = []
        if layout["long_bullets"]:
            parts.append(f"{len(layout['long_bullets'])} bullet(s) run past three lines")
        if layout["crowded_roles"]:
            parts.append(f"{len(layout['crowded_roles'])} role(s) have more than {MAX_BULLETS_PER_ROLE} bullets")
        _check(checks, "readability", "Bullet readability", "warn", "; ".join(parts) + ".")

    errors = [i["message"] for i in audit["issues"] if i["severity"] == "error"]
    _check(checks, "factual_audit", "Factual audit", "pass" if audit["passed"] else "fail",
           "Everything on the resume traces back to your master profile." if audit["passed"]
           else f"{len(errors)} claim(s) are not supported by your profile. " + " ".join(errors)[:400])

    counts = {s: sum(1 for c in checks if c["status"] == s) for s in ("pass", "warn", "fail")}
    return {
        "report_version": REPORT_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "summary": {**counts, "ready": counts["fail"] == 0},
        "checks": checks,
        "files": files,
        "parse_back": parse,
        "structured_parse": structure,
        "consistency": consistency,
        "keyword_coverage": keywords,
        "sections": sections,
        "layout": layout,
        "bullet_diff": diff,
        "factual_audit": audit,
        "keyword_score_note": "ats_score is a keyword-coverage and structure estimate, not a prediction of any employer's ATS ranking.",
        "disclaimer": DISCLAIMER,
    }


def intelligence_summary(report: dict[str, Any] | None) -> dict[str, Any] | None:
    if not report:
        return None
    if report.get("error"):
        return {"error": report["error"]}
    return {**report.get("summary", {}), "generated_at": report.get("generated_at")}


# ----------------------------------------------------------------------------------------------
# Versions
# ----------------------------------------------------------------------------------------------

def compare_versions(older: Any, newer: Any) -> dict[str, Any]:
    a, b = older.tailored_content_json or {}, newer.tailored_content_json or {}

    def skills(c: dict[str, Any]) -> set[str]:
        return {s for group in (c.get("skills_by_category") or {}).values() for s in group}

    def bullets(c: dict[str, Any]) -> dict[str, list[str]]:
        return {f"{e.get('title')} @ {e.get('company')}": list(e.get("bullets") or []) for e in c.get("experiences") or []}

    def project_names(c: dict[str, Any]) -> set[str]:
        return {p.get("name") for p in c.get("projects") or []}

    ba, bb = bullets(a), bullets(b)
    roles = []
    for role in list(dict.fromkeys([*ba.keys(), *bb.keys()])):
        old_b, new_b = ba.get(role, []), bb.get(role, [])
        roles.append(
            {
                "role": role,
                "added": [x for x in new_b if x not in old_b],
                "removed": [x for x in old_b if x not in new_b],
                "order_changed": [x for x in new_b if x in old_b] != [x for x in old_b if x in new_b],
            }
        )
    old_kw, new_kw = set(older.matched_keywords_json or []), set(newer.matched_keywords_json or [])
    return {
        "older": {"id": older.id, "version": older.version_number, "created_at": older.created_at.isoformat() if older.created_at else None},
        "newer": {"id": newer.id, "version": newer.version_number, "created_at": newer.created_at.isoformat() if newer.created_at else None},
        "template": {"older": older.template_category, "newer": newer.template_category},
        "summary_changes": _word_diff(older.tailored_summary or "", newer.tailored_summary or ""),
        "skills_added": sorted(skills(b) - skills(a)),
        "skills_removed": sorted(skills(a) - skills(b)),
        "roles": roles,
        "projects_added": sorted(project_names(b) - project_names(a)),
        "projects_removed": sorted(project_names(a) - project_names(b)),
        "keywords_gained": sorted(new_kw - old_kw),
        "keywords_lost": sorted(old_kw - new_kw),
        "ats_score": {"older": older.ats_score, "newer": newer.ats_score, "delta": newer.ats_score - older.ats_score},
        "factual_audit": {"older": older.factual_audit_passed, "newer": newer.factual_audit_passed},
    }
