from __future__ import annotations

import re
from typing import Any

from app.core.security import encryptor
from app.models.job import JobPosting
from app.models.profile import MasterProfile
from app.models.resume import GeneratedResume
from app.services.profile_service import compute_experience_years


CANONICAL_PATTERNS: list[tuple[str, list[str], bool]] = [
    # (canonical_key, regex_patterns, is_sensitive)
    ("full_name", [r"\bfull\s*name\b", r"^name$", r"\bcandidate\s*name\b", r"\byour\s*name\b"], False),
    ("first_name", [r"\bfirst\s*name\b", r"\bgiven\s*name\b"], False),
    ("last_name", [r"\blast\s*name\b", r"\bsurname\b", r"\bfamily\s*name\b"], False),
    ("email", [r"\bemail\b", r"\be-mail\b"], False),
    ("phone", [r"\bphone\b", r"\bmobile\b", r"\bcontact\s*number\b", r"\btelephone\b"], False),
    ("location", [r"\bcurrent\s*location\b", r"\bcity\b", r"^location$"], False),
    ("address", [r"\bstreet\s*address\b", r"\bmailing\s*address\b", r"^address$"], False),
    ("preferred_location", [r"\bpreferred\s*location\b", r"\bdesired\s*location\b"], False),
    ("willing_to_relocate", [r"\brelocat(e|ion)\b"], False),
    ("linkedin_url", [r"\blinkedin\b"], False),
    ("github_url", [r"\bgithub\b"], False),
    ("portfolio_url", [r"\bportfolio\b", r"\bpersonal\s*website\b", r"\bwebsite\b"], False),
    ("current_company", [r"\bcurrent\s*company\b", r"\bcurrent\s*employer\b", r"\bmost\s*recent\s*company\b"], False),
    ("current_title", [r"\bcurrent\s*(job\s*)?title\b", r"\bcurrent\s*designation\b", r"\bcurrent\s*role\b"], False),
    ("relevant_experience_years", [r"\brelevant\s*(work\s*)?experience\b"], False),
    ("total_experience_years", [r"\b(total|overall|years\s*of)\s*(work\s*)?experience\b", r"\bexperience\s*\(?(in\s*)?years\)?\b"], False),
    ("current_ctc", [r"\bcurrent\s*(ctc|salary|compensation|package)\b"], False),
    ("expected_ctc", [r"\b(expected|desired)\s*(ctc|salary|compensation|package)\b"], False),
    ("notice_period_days", [r"\bnotice\s*period\b", r"\bavailability\s*to\s*join\b", r"\bhow\s*soon\s*can\s*you\s*start\b"], False),
    ("highest_degree", [r"\b(highest\s*)?(degree|education|qualification)\b"], False),
    ("university", [r"\b(university|college|institution|school)\b"], False),
    ("graduation_year", [r"\bgraduation\s*year\b", r"\byear\s*of\s*passing\b"], False),
    ("cgpa", [r"\b(cgpa|gpa|grade)\b"], False),
    ("skills_summary", [r"\btechnical\s*skills\b", r"\bprimary\s*skills\b", r"\bkey\s*skills\b"], False),
    ("work_authorization", [r"\bwork\s*authori[sz]ation\b", r"\blegally\s*authori[sz]ed\b", r"\beligible\s*to\s*work\b"], True),
    ("visa_sponsorship", [r"\bvisa\s*sponsorship\b", r"\brequire\s*sponsorship\b"], True),
    ("resume_file", [r"\bresume\b", r"\bcv\b", r"\bcurriculum\s*vitae\b"], False),
    ("cover_letter", [r"\bcover\s*letter\b"], False),
    ("subjective_motivation", [r"\bwhy\s*(do\s*you\s*want|are\s*you\s*interested)\b", r"\btell\s*us\s*about\s*yourself\b"], True),
    ("legal_eeo", [r"\bcriminal\b", r"\bfelony\b", r"\bdisability\b", r"\bveteran\b", r"\brace\b", r"\bgender\b", r"\bethnicity\b"], True),
]


def build_verified_profile_answer_bank(
    profile: MasterProfile,
    job: JobPosting,
    resume: GeneratedResume | None = None,
) -> dict[str, Any]:
    personal = encryptor.decrypt_json(profile.personal_info_enc, {})
    salary = encryptor.decrypt_json(profile.salary_info_enc, {})
    eligibility = encryptor.decrypt_json(profile.eligibility_info_enc, {})
    prefs = profile.preferences_json or {}

    full_name = (personal.get("full_name") or "").strip()
    name_parts = full_name.split()
    first_name = name_parts[0] if name_parts else None
    last_name = " ".join(name_parts[1:]) if len(name_parts) > 1 else None

    sorted_exps = sorted(profile.experiences, key=lambda e: (not e.is_current, e.start_date or ""), reverse=False)
    current_exp = next((e for e in profile.experiences if e.is_current), None) or (sorted_exps[0] if sorted_exps else None)

    total_exp = compute_experience_years(profile.experiences)
    # Relevant experience: filter by primary keyword in job title or top mandatory skill
    jd_skills = (job.jd_analysis_json or {}).get("mandatory_skills") or []
    relevant_kw = jd_skills[0] if jd_skills else (job.title.split()[0] if job.title else None)
    relevant_exp = compute_experience_years(profile.experiences, keyword_filter=relevant_kw) if relevant_kw else total_exp
    if relevant_exp == 0 and total_exp > 0:
        # Check title overlap across experiences
        title_words = {w.lower() for w in job.title.split() if len(w) > 3}
        matched_exps = [e for e in profile.experiences if any(w in e.title.lower() for w in title_words)]
        if matched_exps:
            relevant_exp = compute_experience_years(matched_exps)

    latest_edu = sorted(profile.educations, key=lambda e: e.end_year or 0, reverse=True)[0] if profile.educations else None

    currency = salary.get("currency") or ""
    cur_sal = salary.get("current_salary")
    exp_sal = salary.get("expected_salary")

    def _fmt_salary(val: Any) -> str | None:
        if val is None or val == "":
            return None
        return f"{currency} {val}".strip()

    willing_relocate = prefs.get("willing_to_relocate")
    relocate_str = None if willing_relocate is None else ("Yes" if willing_relocate else "No")

    visa_req = eligibility.get("visa_sponsorship_required")
    visa_str = None if visa_req is None else ("Yes" if visa_req else "No")

    return {
        "full_name": full_name or None,
        "first_name": first_name,
        "last_name": last_name,
        "email": personal.get("email"),
        "phone": personal.get("phone"),
        "location": personal.get("location"),
        "address": personal.get("address"),
        "preferred_location": ", ".join(prefs.get("preferred_locations") or []) or personal.get("location"),
        "willing_to_relocate": relocate_str,
        "linkedin_url": personal.get("linkedin_url"),
        "github_url": personal.get("github_url"),
        "portfolio_url": personal.get("portfolio_url") or personal.get("website_url"),
        "current_company": current_exp.company if current_exp else None,
        "current_title": current_exp.title if current_exp else None,
        "total_experience_years": str(total_exp) if profile.experiences else None,
        "relevant_experience_years": str(relevant_exp) if profile.experiences else None,
        "current_ctc": _fmt_salary(cur_sal),
        "expected_ctc": _fmt_salary(exp_sal),
        "notice_period_days": str(prefs["notice_period_days"]) if prefs.get("notice_period_days") is not None else None,
        "highest_degree": f"{latest_edu.degree}" + (f" in {latest_edu.field_of_study}" if latest_edu.field_of_study else "") if latest_edu else None,
        "university": latest_edu.institution if latest_edu else None,
        "graduation_year": str(latest_edu.end_year) if (latest_edu and latest_edu.end_year) else None,
        "cgpa": latest_edu.cgpa if latest_edu else None,
        "skills_summary": ", ".join(s.name for s in profile.skills[:15]) if profile.skills else None,
        "work_authorization": eligibility.get("work_authorization"),
        "visa_sponsorship": visa_str,
        "resume_file": resume.pdf_path if resume else None,
        "cover_letter": resume.cover_letter_text if resume else None,
    }


def map_application_questions(
    questions: list[dict[str, Any]],
    profile: MasterProfile,
    job: JobPosting,
    resume: GeneratedResume | None = None,
    user_overrides: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Maps arbitrary form questions to verified profile answers.
    Returns (mapped_fields, unanswered_questions).
    NEVER fabricates answers for missing or sensitive/subjective fields.
    """
    bank = build_verified_profile_answer_bank(profile, job, resume)
    overrides = user_overrides or {}

    # Decrypt Custom Q&A bank
    custom_qas = []
    for qa in profile.custom_qa:
        custom_qas.append(
            {
                "pattern": qa.question_pattern.lower(),
                "canonical_key": qa.canonical_key,
                "answer": encryptor.decrypt_str(qa.answer_enc),
                "is_sensitive": qa.is_sensitive,
            }
        )

    mapped: list[dict[str, Any]] = []
    unanswered: list[dict[str, Any]] = []

    for q in questions:
        field_name = q.get("name") or q.get("id") or q.get("label") or "unknown"
        label = (q.get("label") or field_name).strip()
        q_type = (q.get("type") or "text").lower()
        required = bool(q.get("required", False))
        search_text = f"{field_name} {label}".lower()

        # 1. Explicit user override for this application
        if field_name in overrides and overrides[field_name] != "":
            mapped.append(
                {
                    "field_name": field_name,
                    "label": label,
                    "type": q_type,
                    "required": required,
                    "canonical_key": "user_override",
                    "value": overrides[field_name],
                    "source": "user_override",
                    "confidence": 1.0,
                    "status": "MAPPED",
                }
            )
            continue

        # 2. Match canonical key
        matched_key: str | None = None
        is_sensitive = False
        if q_type == "file" or "resume" in search_text or "cv" in search_text:
            matched_key = "resume_file"
        else:
            for c_key, patterns, sensitive in CANONICAL_PATTERNS:
                if any(re.search(pat, search_text, re.IGNORECASE) for pat in patterns):
                    matched_key = c_key
                    is_sensitive = sensitive
                    break

        value = bank.get(matched_key) if matched_key else None
        source = "master_profile"

        # 3. Fallback to Custom Q&A Bank if not answered by master profile
        if value is None:
            for cqa in custom_qas:
                if (cqa["canonical_key"] and cqa["canonical_key"] == matched_key) or (
                    cqa["pattern"] in search_text or search_text in cqa["pattern"]
                ):
                    if cqa["answer"]:
                        value = cqa["answer"]
                        source = "custom_qa_bank"
                        break

        if value is not None and value != "":
            mapped.append(
                {
                    "field_name": field_name,
                    "label": label,
                    "type": q_type,
                    "required": required,
                    "canonical_key": matched_key,
                    "value": value,
                    "source": source,
                    "confidence": 0.96 if matched_key else 0.85,
                    "status": "MAPPED",
                }
            )
        else:
            reason = (
                "Sensitive/legal/subjective question requires explicit user input; system will never guess."
                if is_sensitive
                else f"Missing verified profile value for '{label}'."
            )
            item = {
                "field_name": field_name,
                "label": label,
                "type": q_type,
                "required": required,
                "canonical_key": matched_key,
                "value": None,
                "source": None,
                "confidence": 0.0,
                "status": "NEEDS_USER_INPUT" if (required or is_sensitive) else "OPTIONAL_MISSING",
                "reason": reason,
            }
            mapped.append(item)
            if required or is_sensitive:
                unanswered.append(item)

    return mapped, unanswered

