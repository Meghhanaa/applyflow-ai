from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from typing import Any

from bs4 import BeautifulSoup

from app.services.llm_client import LLMClient
from app.services.skill_taxonomy import classify_role_template, extract_skills_from_text

SUSPICIOUS_PATTERNS = [
    (r"\b(registration\s+fee|security\s+deposit|pay\s+to\s+apply|upfront\s+payment)\b", "Requests upfront fee or deposit"),
    (r"\b(telegram\s+only|whatsapp\s+interview\s+only|send\s+bank\s+details)\b", "Suspicious unofficial contact/payment request"),
    (r"\b(guaranteed\s+\$?\d{4,}\s+per\s+day|work\s+1\s+hour\s+earn)\b", "Unrealistic compensation claim"),
]

EXPIRED_PATTERNS = [
    r"\bno\s+longer\s+accepting\s+applications\b",
    r"\bthis\s+job\s+(?:has\s+)?expired\b",
    r"\bposition\s+(?:has\s+been\s+)?filled\b",
    r"\bapplications\s+are\s+closed\b",
]


def clean_jd_html(raw_html_or_text: str) -> str:
    if not raw_html_or_text:
        return ""
    unescaped = html.unescape(raw_html_or_text)
    if "<" in unescaped and ">" in unescaped:
        soup = BeautifulSoup(unescaped, "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        text = soup.get_text(separator="\n")
    else:
        text = unescaped
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def check_suspicious_and_expired(
    title: str,
    description_clean: str,
    expires_at: datetime | None = None,
) -> tuple[bool, str | None, bool]:
    blob = f"{title}\n{description_clean}".lower()
    for pat, reason in SUSPICIOUS_PATTERNS:
        if re.search(pat, blob, re.IGNORECASE):
            return True, reason, False

    is_expired = False
    if expires_at and expires_at < datetime.now(timezone.utc):
        is_expired = True
    else:
        for pat in EXPIRED_PATTERNS:
            if re.search(pat, blob, re.IGNORECASE):
                is_expired = True
                break
    return False, None, is_expired


async def analyze_job_description(
    title: str,
    company: str,
    description_clean: str,
    location: str | None = None,
    work_mode: str | None = None,
    salary_text: str | None = None,
    llm_client: LLMClient | None = None,
) -> dict[str, Any]:
    ai_engine_used = "deterministic-nlp"
    llm_analysis: dict[str, Any] | None = None

    if llm_client and llm_client.is_external_llm_active:
        system_prompt = (
            "Analyze the Job Description accurately. Return JSON with keys: "
            "mandatory_skills (list of strings), preferred_skills (list of strings), "
            "min_experience_years (number or null), max_experience_years (number or null), "
            "education_requirements (list of strings), work_mode (Remote|Hybrid|Onsite|Unspecified), "
            "salary_min (number or null), salary_max (number or null), salary_currency (string or null), "
            "key_responsibilities (list of strings), important_keywords (list of strings)."
        )
        llm_analysis = await llm_client.complete_json(
            system_prompt,
            f"Company: {company}\nTitle: {title}\nLocation: {location or ''}\nSalary: {salary_text or ''}\n\nJD:\n{description_clean[:10000]}",
        )
        if llm_analysis:
            ai_engine_used = f"{llm_client.provider}:{llm_client.model}"

    det = _deterministic_analyze_jd(title, description_clean, location, work_mode, salary_text)
    if llm_analysis:
        # Merge LLM findings with deterministic extraction for completeness
        det["mandatory_skills"] = list(dict.fromkeys([*(llm_analysis.get("mandatory_skills") or []), *det["mandatory_skills"]]))[:20]
        det["preferred_skills"] = list(dict.fromkeys([*(llm_analysis.get("preferred_skills") or []), *det["preferred_skills"]]))[:15]
        if llm_analysis.get("min_experience_years") is not None:
            det["min_experience_years"] = llm_analysis["min_experience_years"]
        if llm_analysis.get("max_experience_years") is not None:
            det["max_experience_years"] = llm_analysis["max_experience_years"]
        if llm_analysis.get("education_requirements"):
            det["education_requirements"] = llm_analysis["education_requirements"]
        if llm_analysis.get("key_responsibilities"):
            det["key_responsibilities"] = llm_analysis["key_responsibilities"][:8]
        if llm_analysis.get("important_keywords"):
            det["important_keywords"] = list(dict.fromkeys([*llm_analysis["important_keywords"], *det["important_keywords"]]))[:25]
    det["ai_engine_used"] = ai_engine_used
    return det


def _deterministic_analyze_jd(
    title: str,
    description_clean: str,
    location: str | None,
    work_mode: str | None,
    salary_text: str | None,
) -> dict[str, Any]:
    lines = [ln.strip() for ln in description_clean.splitlines() if ln.strip()]
    mandatory_skills: list[str] = []
    preferred_skills: list[str] = []

    in_preferred_section = False
    for ln in lines:
        low = ln.lower()
        if re.search(r"\b(nice to have|preferred|bonus|plus|good to have)\b", low):
            in_preferred_section = True
        elif re.search(r"\b(requirements|must have|qualifications|required skills|responsibilities)\b", low):
            in_preferred_section = False

        extracted = [s["name"] for s in extract_skills_from_text(ln)]
        for sk in extracted:
            if in_preferred_section:
                if sk not in mandatory_skills and sk not in preferred_skills:
                    preferred_skills.append(sk)
            else:
                if sk not in mandatory_skills:
                    mandatory_skills.append(sk)
                if sk in preferred_skills:
                    preferred_skills.remove(sk)

    # Experience extraction (e.g., "3+ years", "2-5 years", "0-2 years")
    min_exp: float | None = None
    max_exp: float | None = None
    exp_range_m = re.search(r"(\d+(?:\.\d+)?)\s*[-–to]+\s*(\d+(?:\.\d+)?)\s*\+?\s*(?:years|yrs)\b", description_clean, re.I)
    exp_plus_m = re.search(r"(\d+(?:\.\d+)?)\s*\+\s*(?:years|yrs)\s+(?:of\s+)?(?:experience|exp)?", description_clean, re.I)
    exp_min_m = re.search(r"(?:minimum|at\s+least)\s+(\d+(?:\.\d+)?)\s*(?:years|yrs)\b", description_clean, re.I)
    if exp_range_m:
        min_exp = float(exp_range_m.group(1))
        max_exp = float(exp_range_m.group(2))
    elif exp_plus_m:
        min_exp = float(exp_plus_m.group(1))
    elif exp_min_m:
        min_exp = float(exp_min_m.group(1))

    # Education extraction
    edu_reqs: list[str] = []
    for pat, label in [
        (r"\b(bachelor'?s|b\.?tech|b\.?e\.?|b\.?s\.?)\b", "Bachelor's degree"),
        (r"\b(master'?s|m\.?tech|m\.?s\.?|mba)\b", "Master's degree"),
        (r"\b(ph\.?d|doctorate)\b", "PhD"),
        (r"\b(computer science|software engineering|data science|information technology)\b", "CS / Engineering / Related field"),
    ]:
        if re.search(pat, description_clean, re.I):
            edu_reqs.append(label)

    # Work mode inference
    detected_mode = work_mode or "Unspecified"
    combined_loc = f"{title} {location or ''} {description_clean[:1200]}".lower()
    if detected_mode == "Unspecified":
        if "hybrid" in combined_loc:
            detected_mode = "Hybrid"
        elif "remote" in combined_loc or "work from home" in combined_loc:
            detected_mode = "Remote"
        elif "on-site" in combined_loc or "onsite" in combined_loc or "in-office" in combined_loc:
            detected_mode = "Onsite"

    # Salary parsing
    s_min, s_max, s_cur = parse_salary_range(salary_text or description_clean)

    # Key responsibilities
    responsibilities = [
        ln.lstrip("•-*▪– ").strip()
        for ln in lines
        if ln.startswith(("•", "-", "*", "▪")) and len(ln) > 25
    ][:8]

    role_category = classify_role_template(title, description_clean)
    important_keywords = list(dict.fromkeys([*mandatory_skills, *preferred_skills]))[:20]

    return {
        "role_category": role_category,
        "mandatory_skills": mandatory_skills,
        "preferred_skills": preferred_skills,
        "min_experience_years": min_exp,
        "max_experience_years": max_exp,
        "education_requirements": edu_reqs,
        "work_mode": detected_mode,
        "salary_min": s_min,
        "salary_max": s_max,
        "salary_currency": s_cur,
        "key_responsibilities": responsibilities,
        "important_keywords": important_keywords,
    }


def parse_salary_range(text: str) -> tuple[float | None, float | None, str | None]:
    if not text:
        return None, None, None
    # USD e.g. $120,000 - $160,000 or $120k - $150k
    m_usd = re.search(r"\$\s*(\d{2,3}(?:,\d{3})+|\d{2,3}k)\s*[-–to]+\s*\$?\s*(\d{2,3}(?:,\d{3})+|\d{2,3}k)", text, re.I)
    if m_usd:
        def _to_num(v: str) -> float:
            v = v.lower().replace(",", "")
            return float(v[:-1]) * 1000 if v.endswith("k") else float(v)
        return _to_num(m_usd.group(1)), _to_num(m_usd.group(2)), "USD"

    # INR LPA e.g. 15 - 25 LPA or ₹15,00,000 - ₹25,00,000
    m_lpa = re.search(r"(\d+(?:\.\d+)?)\s*[-–to]+\s*(\d+(?:\.\d+)?)\s*LPA\b", text, re.I)
    if m_lpa:
        return float(m_lpa.group(1)) * 100000, float(m_lpa.group(2)) * 100000, "INR"

    m_single_usd = re.search(r"\$\s*(\d{2,3}(?:,\d{3})+|\d{2,3}k)\b", text, re.I)
    if m_single_usd:
        val = m_single_usd.group(1).lower().replace(",", "")
        num = float(val[:-1]) * 1000 if val.endswith("k") else float(val)
        return num, num, "USD"

    return None, None, None

