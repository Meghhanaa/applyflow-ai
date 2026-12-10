from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.core.security import encryptor
from app.models.profile import (
    CertificationEntry,
    CustomQAEntry,
    EducationEntry,
    ExperienceEntry,
    MasterProfile,
    ProfileVersion,
    ProjectEntry,
    SkillEntry,
)
from app.models.user import User
from app.services.skill_taxonomy import normalize_skill_name


def get_or_create_profile(db: Session, user: User) -> MasterProfile:
    profile = db.query(MasterProfile).filter(MasterProfile.user_id == user.id).first()
    if profile:
        return profile
    personal = {
        "full_name": user.full_name,
        "email": user.email,
        "phone": None,
        "location": None,
        "address": None,
        "linkedin_url": None,
        "github_url": None,
        "portfolio_url": None,
        "website_url": None,
    }
    profile = MasterProfile(
        user_id=user.id,
        personal_info_enc=encryptor.encrypt_json(personal),
        salary_info_enc=encryptor.encrypt_json({}),
        eligibility_info_enc=encryptor.encrypt_json({}),
        preferences_json={
            "preferred_roles": [],
            "preferred_industries": [],
            "preferred_locations": [],
            "work_modes": ["Remote", "Hybrid"],
            "experience_level": None,
            "notice_period_days": None,
            "availability": None,
            "willing_to_relocate": None,
        },
        verification_map_json={},
    )
    db.add(profile)
    db.commit()
    db.refresh(profile)
    recompute_profile_completeness(db, profile)
    return profile


def _parse_ym(date_str: str | None) -> tuple[int, int] | None:
    if not date_str:
        return None
    s = date_str.strip().lower()
    if s in ("present", "current", "now"):
        now = datetime.now(timezone.utc)
        return (now.year, now.month)
    m_ym = re.match(r"^(\d{4})-(\d{1,2})$", s)
    if m_ym:
        return (int(m_ym.group(1)), min(12, max(1, int(m_ym.group(2)))))
    months = {
        "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
        "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
    }
    m_txt = re.match(r"^([a-z]{3})[a-z.]*\s+(\d{4})$", s)
    if m_txt and m_txt.group(1) in months:
        return (int(m_txt.group(2)), months[m_txt.group(1)])
    m_y = re.match(r"^(\d{4})$", s)
    if m_y:
        return (int(m_y.group(1)), 1)
    return None


def compute_experience_years(experiences: list[ExperienceEntry], keyword_filter: str | None = None) -> float:
    total_months = 0
    now = datetime.now(timezone.utc)
    for exp in experiences:
        if keyword_filter:
            blob = f"{exp.title} {' '.join(exp.responsibilities_json or [])} {' '.join(exp.technologies_json or [])}".lower()
            if keyword_filter.lower() not in blob:
                continue
        start = _parse_ym(exp.start_date)
        end = (now.year, now.month) if exp.is_current else _parse_ym(exp.end_date)
        if start and end:
            diff = (end[0] - start[0]) * 12 + (end[1] - start[1])
            if diff > 0:
                total_months += diff
    return round(total_months / 12.0, 1)


def recompute_profile_completeness(db: Session, profile: MasterProfile) -> dict[str, Any]:
    personal = encryptor.decrypt_json(profile.personal_info_enc, {})
    salary = encryptor.decrypt_json(profile.salary_info_enc, {})
    eligibility = encryptor.decrypt_json(profile.eligibility_info_enc, {})
    prefs = profile.preferences_json or {}

    missing: list[dict[str, str]] = []
    checks = [
        ("personal.full_name", bool(personal.get("full_name")), "Personal Info", "Full name"),
        ("personal.email", bool(personal.get("email")), "Personal Info", "Email address"),
        ("personal.phone", bool(personal.get("phone")), "Personal Info", "Phone number"),
        ("personal.location", bool(personal.get("location")), "Personal Info", "Current location"),
        ("personal.linkedin_url", bool(personal.get("linkedin_url")), "Personal Info", "LinkedIn profile URL"),
        ("profile.summary", bool(profile.summary), "Profile", "Professional summary"),
        ("preferences.preferred_roles", bool(prefs.get("preferred_roles")), "Career Preferences", "Preferred job roles"),
        ("preferences.work_modes", bool(prefs.get("work_modes")), "Career Preferences", "Preferred work modes"),
        ("preferences.notice_period_days", prefs.get("notice_period_days") is not None, "Career Preferences", "Notice period (days)"),
        ("salary.expected_salary", salary.get("expected_salary") is not None, "Compensation", "Expected salary / CTC"),
        ("salary.min_acceptable_salary", salary.get("min_acceptable_salary") is not None, "Compensation", "Minimum acceptable salary"),
        ("eligibility.work_authorization", bool(eligibility.get("work_authorization")), "Work Eligibility", "Work authorization status"),
        ("eligibility.visa_sponsorship_required", eligibility.get("visa_sponsorship_required") is not None, "Work Eligibility", "Visa sponsorship requirement"),
        ("education", len(profile.educations) > 0, "Education", "At least one education entry"),
        ("skills", len(profile.skills) > 0, "Skills", "Technical skills"),
        ("experience_or_projects", (len(profile.experiences) > 0 or len(profile.projects) > 0), "Experience / Projects", "Work experience or project history"),
    ]

    passed = 0
    for key, ok, section, label in checks:
        if ok:
            passed += 1
        else:
            missing.append({"field": key, "section": section, "label": label})

    score = round((passed / len(checks)) * 100)
    profile.missing_fields_json = missing
    profile.completeness_score = score
    profile.onboarding_completed = score >= 60 and bool(personal.get("full_name")) and bool(personal.get("email"))
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return {"completeness_score": score, "missing_fields": missing}


def serialize_profile(profile: MasterProfile) -> dict[str, Any]:
    personal = encryptor.decrypt_json(profile.personal_info_enc, {})
    salary = encryptor.decrypt_json(profile.salary_info_enc, {})
    eligibility = encryptor.decrypt_json(profile.eligibility_info_enc, {})
    total_exp = compute_experience_years(profile.experiences)
    current_exp = next((e for e in profile.experiences if e.is_current), None)
    if not current_exp and profile.experiences:
        current_exp = profile.experiences[0]

    return {
        "id": profile.id,
        "user_id": profile.user_id,
        "headline": profile.headline,
        "summary": profile.summary,
        "personal_info": personal,
        "salary_info": salary,
        "eligibility_info": eligibility,
        "preferences": profile.preferences_json or {},
        "verification_map": profile.verification_map_json or {},
        "missing_fields": profile.missing_fields_json or [],
        "completeness_score": profile.completeness_score,
        "onboarding_completed": profile.onboarding_completed,
        "computed": {
            "total_experience_years": total_exp,
            "current_company": current_exp.company if current_exp else None,
            "current_title": current_exp.title if current_exp else None,
        },
        "educations": [
            {
                "id": e.id,
                "institution": e.institution,
                "degree": e.degree,
                "field_of_study": e.field_of_study,
                "start_year": e.start_year,
                "end_year": e.end_year,
                "cgpa": e.cgpa,
                "scale": e.scale,
                "achievements": e.achievements_json or [],
                "verified": e.verified,
                "source": e.source,
            }
            for e in profile.educations
        ],
        "experiences": [
            {
                "id": x.id,
                "company": x.company,
                "title": x.title,
                "location": x.location,
                "start_date": x.start_date,
                "end_date": x.end_date,
                "is_current": x.is_current,
                "employment_type": x.employment_type,
                "responsibilities": x.responsibilities_json or [],
                "achievements": x.achievements_json or [],
                "technologies": x.technologies_json or [],
                "verified": x.verified,
                "source": x.source,
            }
            for x in profile.experiences
        ],
        "skills": [
            {
                "id": s.id,
                "name": s.name,
                "category": s.category,
                "proficiency": s.proficiency,
                "years_used": s.years_used,
                "verified": s.verified,
                "source": s.source,
            }
            for s in profile.skills
        ],
        "projects": [
            {
                "id": p.id,
                "name": p.name,
                "description": p.description,
                "technologies": p.technologies_json or [],
                "github_url": p.github_url,
                "live_url": p.live_url,
                "achievements": p.achievements_json or [],
                "verified": p.verified,
                "source": p.source,
            }
            for p in profile.projects
        ],
        "certifications": [
            {
                "id": c.id,
                "name": c.name,
                "issuer": c.issuer,
                "issue_year": c.issue_year,
                "credential_url": c.credential_url,
                "kind": c.kind,
                "description": c.description,
                "verified": c.verified,
                "source": c.source,
            }
            for c in profile.certifications
        ],
        "custom_qa": [
            {
                "id": q.id,
                "question_pattern": q.question_pattern,
                "canonical_key": q.canonical_key,
                "answer": encryptor.decrypt_str(q.answer_enc),
                "is_sensitive": q.is_sensitive,
                "verified": q.verified,
            }
            for q in profile.custom_qa
        ],
        "versions": [
            {
                "id": v.id,
                "version_name": v.version_name,
                "target_role": v.target_role,
                "source_resume_filename": v.source_resume_filename,
                "is_active": v.is_active,
                "created_at": v.created_at.isoformat(),
            }
            for v in sorted(profile.versions, key=lambda item: item.created_at, reverse=True)
        ],
        "updated_at": profile.updated_at.isoformat() if profile.updated_at else None,
    }


def apply_parsed_resume_to_profile(
    db: Session,
    profile: MasterProfile,
    parsed: dict[str, Any],
    replace_existing: bool = False,
) -> dict[str, Any]:
    personal = encryptor.decrypt_json(profile.personal_info_enc, {})
    for key in ("full_name", "email", "phone", "location", "linkedin_url", "github_url", "portfolio_url"):
        val = parsed.get(key)
        if val and (replace_existing or not personal.get(key)):
            personal[key] = val
    profile.personal_info_enc = encryptor.encrypt_json(personal)

    if parsed.get("headline") and (replace_existing or not profile.headline):
        profile.headline = parsed["headline"]
    if parsed.get("summary") and (replace_existing or not profile.summary):
        profile.summary = parsed["summary"]

    if replace_existing:
        db.query(EducationEntry).filter(EducationEntry.profile_id == profile.id).delete()
        db.query(ExperienceEntry).filter(ExperienceEntry.profile_id == profile.id).delete()
        db.query(SkillEntry).filter(SkillEntry.profile_id == profile.id).delete()
        db.query(ProjectEntry).filter(ProjectEntry.profile_id == profile.id).delete()
        db.query(CertificationEntry).filter(CertificationEntry.profile_id == profile.id).delete()
        db.flush()

    existing_skill_names = {s.name.lower() for s in profile.skills}
    for s in parsed.get("skills") or []:
        name = normalize_skill_name(s.get("name", ""))
        if name and name.lower() not in existing_skill_names:
            existing_skill_names.add(name.lower())
            db.add(
                SkillEntry(
                    profile_id=profile.id,
                    name=name,
                    category=s.get("category") or "Technical",
                    proficiency="Intermediate",
                    verified=False,
                    source="resume_upload",
                )
            )

    existing_edus = {(e.institution.lower(), e.degree.lower()) for e in profile.educations}
    for edu in parsed.get("educations") or []:
        inst = (edu.get("institution") or "").strip()
        deg = (edu.get("degree") or "").strip()
        if inst and deg and (inst.lower(), deg.lower()) not in existing_edus:
            existing_edus.add((inst.lower(), deg.lower()))
            db.add(
                EducationEntry(
                    profile_id=profile.id,
                    institution=inst,
                    degree=deg,
                    field_of_study=edu.get("field_of_study"),
                    start_year=edu.get("start_year"),
                    end_year=edu.get("end_year"),
                    cgpa=str(edu["cgpa"]) if edu.get("cgpa") is not None else None,
                    scale=str(edu["scale"]) if edu.get("scale") is not None else None,
                    achievements_json=edu.get("achievements") or [],
                    verified=False,
                    source="resume_upload",
                )
            )

    existing_exps = {(x.company.lower(), x.title.lower(), (x.start_date or "").lower()) for x in profile.experiences}
    for exp in parsed.get("experiences") or []:
        comp = (exp.get("company") or "").strip()
        title = (exp.get("title") or "").strip()
        sd = (exp.get("start_date") or "").strip()
        if comp and title and (comp.lower(), title.lower(), sd.lower()) not in existing_exps:
            existing_exps.add((comp.lower(), title.lower(), sd.lower()))
            db.add(
                ExperienceEntry(
                    profile_id=profile.id,
                    company=comp,
                    title=title,
                    location=exp.get("location"),
                    start_date=exp.get("start_date"),
                    end_date=exp.get("end_date"),
                    is_current=bool(exp.get("is_current")),
                    employment_type=exp.get("employment_type") or "Full-time",
                    responsibilities_json=exp.get("responsibilities") or [],
                    achievements_json=exp.get("achievements") or [],
                    technologies_json=exp.get("technologies") or [],
                    verified=False,
                    source="resume_upload",
                )
            )

    existing_projs = {p.name.lower() for p in profile.projects}
    for proj in parsed.get("projects") or []:
        pname = (proj.get("name") or "").strip()
        if pname and pname.lower() not in existing_projs:
            existing_projs.add(pname.lower())
            db.add(
                ProjectEntry(
                    profile_id=profile.id,
                    name=pname,
                    description=proj.get("description"),
                    technologies_json=proj.get("technologies") or [],
                    github_url=proj.get("github_url"),
                    live_url=proj.get("live_url"),
                    achievements_json=proj.get("achievements") or [],
                    verified=False,
                    source="resume_upload",
                )
            )

    existing_certs = {c.name.lower() for c in profile.certifications}
    for cert in parsed.get("certifications") or []:
        cname = (cert.get("name") or "").strip()
        if cname and cname.lower() not in existing_certs:
            existing_certs.add(cname.lower())
            db.add(
                CertificationEntry(
                    profile_id=profile.id,
                    name=cname,
                    issuer=cert.get("issuer"),
                    issue_year=str(cert["issue_year"]) if cert.get("issue_year") else None,
                    kind=cert.get("kind") or "certification",
                    description=cert.get("description"),
                    verified=False,
                    source="resume_upload",
                )
            )

    db.commit()
    db.refresh(profile)

    # Create a ProfileVersion snapshot
    snapshot = serialize_profile(profile)
    # Remove recursive versions key from snapshot
    snapshot.pop("versions", None)
    for v in profile.versions:
        v.is_active = False
    version = ProfileVersion(
        profile_id=profile.id,
        version_name=f"Imported: {parsed.get('source_filename', 'Resume')}",
        target_role=profile.headline,
        source_resume_filename=parsed.get("source_filename"),
        snapshot_json=snapshot,
        is_active=True,
    )
    db.add(version)
    db.commit()
    db.refresh(profile)
    recompute_profile_completeness(db, profile)
    return serialize_profile(profile)

