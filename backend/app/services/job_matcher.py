from __future__ import annotations

from typing import Any

from app.core.security import encryptor
from app.models.job import JobPosting
from app.models.profile import MasterProfile
from app.services.profile_service import compute_experience_years
from app.services.skill_taxonomy import classify_role_template, normalize_skill_name


def match_job_to_profile(job: JobPosting, profile: MasterProfile) -> dict[str, Any]:
    jd = job.jd_analysis_json or {}
    prefs = profile.preferences_json or {}
    personal = encryptor.decrypt_json(profile.personal_info_enc, {})
    salary_info = encryptor.decrypt_json(profile.salary_info_enc, {})

    # Gather all user skills (from SkillEntry + experience technologies + project technologies)
    user_skills_set: set[str] = set()
    for s in profile.skills:
        user_skills_set.add(normalize_skill_name(s.name).lower())
    for exp in profile.experiences:
        for t in (exp.technologies_json or []):
            user_skills_set.add(normalize_skill_name(t).lower())
    for proj in profile.projects:
        for t in (proj.technologies_json or []):
            user_skills_set.add(normalize_skill_name(t).lower())

    mandatory_skills = [normalize_skill_name(s) for s in (jd.get("mandatory_skills") or [])]
    preferred_skills = [normalize_skill_name(s) for s in (jd.get("preferred_skills") or [])]

    matched_mandatory = [s for s in mandatory_skills if s.lower() in user_skills_set]
    missing_mandatory = [s for s in mandatory_skills if s.lower() not in user_skills_set]
    matched_preferred = [s for s in preferred_skills if s.lower() in user_skills_set]
    missing_preferred = [s for s in preferred_skills if s.lower() not in user_skills_set]

    if mandatory_skills:
        mand_ratio = len(matched_mandatory) / len(mandatory_skills)
    else:
        mand_ratio = 0.75 if user_skills_set else 0.4

    if preferred_skills:
        pref_ratio = len(matched_preferred) / len(preferred_skills)
    else:
        pref_ratio = mand_ratio

    skill_score = round((0.75 * mand_ratio + 0.25 * pref_ratio) * 100)

    # Experience score
    total_exp = compute_experience_years(profile.experiences)
    min_exp = jd.get("min_experience_years")
    eligibility_gaps: list[str] = []
    if min_exp is None or min_exp == 0:
        experience_score = 90 if total_exp >= 0 else 75
    elif total_exp >= min_exp:
        experience_score = 100
    elif total_exp >= max(0.0, min_exp - 1.0):
        experience_score = 72
    else:
        experience_score = max(15, round((total_exp / max(min_exp, 1.0)) * 70))
        if (min_exp - total_exp) > 2.0:
            eligibility_gaps.append(
                f"Requires {min_exp}+ years of experience; verified profile shows {total_exp} years."
            )

    # Education score
    edu_reqs = jd.get("education_requirements") or []
    user_degrees = " ".join(f"{e.degree} {e.field_of_study or ''}" for e in profile.educations).lower()
    if not edu_reqs:
        education_score = 90 if profile.educations else 70
    elif any(
        ("phd" in req.lower() and "phd" in user_degrees)
        or ("master" in req.lower() and any(k in user_degrees for k in ("master", "m.tech", "m.s", "mba", "phd")))
        or ("bachelor" in req.lower() and any(k in user_degrees for k in ("bachelor", "b.tech", "b.e", "b.s", "master", "m.tech", "phd")))
        or ("cs" in req.lower() and any(k in user_degrees for k in ("computer", "software", "engineering", "technology", "data", "science")))
        for req in edu_reqs
    ):
        education_score = 100
    else:
        education_score = 50
        if any("phd" in r.lower() for r in edu_reqs) and "phd" not in user_degrees:
            eligibility_gaps.append("Job requires a PhD qualification not present in your profile.")

    # Location & work mode score
    pref_modes = [m.lower() for m in (prefs.get("work_modes") or [])]
    pref_locs = [l.lower() for l in (prefs.get("preferred_locations") or [])]
    if personal.get("location"):
        pref_locs.append(personal["location"].lower())
    job_mode = (job.work_mode or jd.get("work_mode") or "Unspecified").lower()
    job_loc = (job.location or "").lower()

    location_score = 80
    if job_mode == "remote" and ("remote" in pref_modes or not pref_modes):
        location_score = 100
    elif job_mode in pref_modes:
        location_score = 90
    elif pref_locs and any(loc in job_loc or job_loc in loc for loc in pref_locs if loc):
        location_score = 95
    elif pref_modes and job_mode != "unspecified" and job_mode not in pref_modes and job_mode != "remote":
        location_score = 45

    # Salary check
    salary_score = 85
    min_acceptable = salary_info.get("min_acceptable_salary")
    pref_currency = (salary_info.get("currency") or "USD").upper()
    if min_acceptable is not None and job.salary_max is not None:
        job_cur = (job.salary_currency or "USD").upper()
        if job_cur == pref_currency:
            if job.salary_max < float(min_acceptable):
                salary_score = 20
                eligibility_gaps.append(
                    f"Maximum offered salary ({job_cur} {job.salary_max:,.0f}) is below your minimum acceptable salary ({pref_currency} {float(min_acceptable):,.0f})."
                )
            else:
                salary_score = 100

    # Role relevance bonus/penalty
    pref_roles = [r.lower() for r in (prefs.get("preferred_roles") or [])]
    title_low = job.title.lower()
    role_alignment = 85
    if pref_roles:
        if any(any(w in title_low for w in r.split() if len(w) > 2) for r in pref_roles):
            role_alignment = 100
        else:
            role_alignment = 55

    overall_score = round(
        0.45 * skill_score
        + 0.22 * experience_score
        + 0.13 * role_alignment
        + 0.10 * location_score
        + 0.05 * education_score
        + 0.05 * salary_score
    )
    overall_score = max(0, min(100, overall_score))

    if job.is_expired:
        eligibility_gaps.append("Job posting appears to be expired.")
    if job.is_suspicious:
        eligibility_gaps.append(f"Flagged as suspicious: {job.suspicious_reason}")

    eligibility_passed = len(eligibility_gaps) == 0

    if not eligibility_passed or overall_score < 55:
        classification = "POOR_MATCH"
    elif overall_score >= 78:
        classification = "EXCELLENT_MATCH"
    else:
        classification = "GOOD_MATCH"

    recommended_template = jd.get("role_category") or classify_role_template(job.title, job.description_clean)

    return {
        "overall_score": overall_score,
        "classification": classification,
        "breakdown": {
            "skill_score": skill_score,
            "experience_score": experience_score,
            "role_alignment": role_alignment,
            "location_score": location_score,
            "education_score": education_score,
            "salary_score": salary_score,
        },
        "matched_skills": list(dict.fromkeys([*matched_mandatory, *matched_preferred])),
        "missing_skills": list(dict.fromkeys([*missing_mandatory, *missing_preferred])),
        "eligibility_passed": eligibility_passed,
        "eligibility_gaps": eligibility_gaps,
        "recommended_template": recommended_template,
    }

