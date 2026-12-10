from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, log_audit
from app.core.config import UPLOADS_DIR
from app.core.security import encryptor
from app.db.session import get_db
from app.models.profile import (
    CertificationEntry,
    CustomQAEntry,
    EducationEntry,
    ExperienceEntry,
    ProfileVersion,
    ProjectEntry,
    SkillEntry,
)
from app.models.user import User, UserIntegrationSettings
from app.services.llm_client import LLMClient
from app.services.profile_service import (
    apply_parsed_resume_to_profile,
    get_or_create_profile,
    recompute_profile_completeness,
    serialize_profile,
)
from app.services.resume_parser import parse_resume_to_profile
from app.services.skill_taxonomy import normalize_skill_name

router = APIRouter(prefix="/profile", tags=["profile"])


class CoreProfileUpdate(BaseModel):
    headline: str | None = None
    summary: str | None = None
    personal_info: dict[str, Any] | None = None
    salary_info: dict[str, Any] | None = None
    eligibility_info: dict[str, Any] | None = None
    preferences: dict[str, Any] | None = None
    verification_map: dict[str, bool] | None = None


class EducationPayload(BaseModel):
    institution: str
    degree: str
    field_of_study: str | None = None
    start_year: int | None = None
    end_year: int | None = None
    cgpa: str | None = None
    scale: str | None = None
    achievements: list[str] = Field(default_factory=list)
    verified: bool = True


class ExperiencePayload(BaseModel):
    company: str
    title: str
    location: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    is_current: bool = False
    employment_type: str = "Full-time"
    responsibilities: list[str] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)
    technologies: list[str] = Field(default_factory=list)
    verified: bool = True


class SkillPayload(BaseModel):
    name: str
    category: str = "Technical"
    proficiency: str = "Intermediate"
    years_used: float | None = None
    verified: bool = True


class ProjectPayload(BaseModel):
    name: str
    description: str | None = None
    technologies: list[str] = Field(default_factory=list)
    github_url: str | None = None
    live_url: str | None = None
    achievements: list[str] = Field(default_factory=list)
    verified: bool = True


class CertificationPayload(BaseModel):
    name: str
    issuer: str | None = None
    issue_year: str | None = None
    credential_url: str | None = None
    kind: str = "certification"
    description: str | None = None
    verified: bool = True


class CustomQAPayload(BaseModel):
    question_pattern: str
    canonical_key: str | None = None
    answer: str
    is_sensitive: bool = False
    verified: bool = True


class ProfileVersionPayload(BaseModel):
    version_name: str
    target_role: str | None = None


@router.get("")
def get_profile(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    recompute_profile_completeness(db, profile)
    return serialize_profile(profile)


@router.put("/core")
def update_core_profile(
    payload: CoreProfileUpdate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    profile = get_or_create_profile(db, user)
    if payload.headline is not None:
        profile.headline = payload.headline
    if payload.summary is not None:
        profile.summary = payload.summary
    if payload.personal_info is not None:
        cur = encryptor.decrypt_json(profile.personal_info_enc, {})
        cur.update(payload.personal_info)
        profile.personal_info_enc = encryptor.encrypt_json(cur)
        if cur.get("full_name"):
            user.full_name = cur["full_name"]
    if payload.salary_info is not None:
        cur = encryptor.decrypt_json(profile.salary_info_enc, {})
        cur.update(payload.salary_info)
        profile.salary_info_enc = encryptor.encrypt_json(cur)
    if payload.eligibility_info is not None:
        cur = encryptor.decrypt_json(profile.eligibility_info_enc, {})
        cur.update(payload.eligibility_info)
        profile.eligibility_info_enc = encryptor.encrypt_json(cur)
    if payload.preferences is not None:
        cur_p = dict(profile.preferences_json or {})
        cur_p.update(payload.preferences)
        profile.preferences_json = cur_p
    if payload.verification_map is not None:
        cur_v = dict(profile.verification_map_json or {})
        cur_v.update(payload.verification_map)
        profile.verification_map_json = cur_v

    db.add(profile)
    log_audit(db, user.id, "PROFILE_CORE_UPDATED", "master_profile", profile.id, {}, request.client.host if request.client else None)
    db.commit()
    db.refresh(profile)
    recompute_profile_completeness(db, profile)
    return serialize_profile(profile)


@router.post("/upload-resume")
async def upload_and_parse_resume(
    request: Request,
    file: UploadFile = File(...),
    apply_to_profile: bool = Form(default=True),
    replace_existing: bool = Form(default=False),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Resume file must be <= 10 MB")
    filename = file.filename or "resume.pdf"

    # Persist uploaded file cleanly
    safe_name = f"{user.id}_{filename.replace('/', '_')}"
    (UPLOADS_DIR / safe_name).write_bytes(content)

    integration = db.query(UserIntegrationSettings).filter(UserIntegrationSettings.user_id == user.id).first()
    llm_client = LLMClient(integration)

    try:
        parsed = await parse_resume_to_profile(filename, content, llm_client=llm_client)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    profile = get_or_create_profile(db, user)
    updated_profile = None
    if apply_to_profile:
        updated_profile = apply_parsed_resume_to_profile(db, profile, parsed, replace_existing=replace_existing)

    log_audit(
        db,
        user.id,
        "RESUME_UPLOADED_AND_PARSED",
        "master_profile",
        profile.id,
        {"filename": filename, "ai_engine": parsed.get("ai_engine_used"), "applied": apply_to_profile},
        request.client.host if request.client else None,
    )
    db.commit()

    return {
        "parsed": parsed,
        "profile": updated_profile or serialize_profile(profile),
    }


@router.post("/verify-all")
def verify_all_extracted_fields(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    for col in (profile.educations, profile.experiences, profile.skills, profile.projects, profile.certifications):
        for item in col:
            item.verified = True
    vmap = dict(profile.verification_map_json or {})
    vmap.update({"personal_info": True, "salary_info": True, "eligibility_info": True, "preferences": True})
    profile.verification_map_json = vmap
    log_audit(db, user.id, "PROFILE_VERIFIED_ALL", "master_profile", profile.id, {})
    db.commit()
    db.refresh(profile)
    return serialize_profile(profile)


# ---- Educations CRUD ----
@router.post("/educations")
def add_education(payload: EducationPayload, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    entry = EducationEntry(
        profile_id=profile.id,
        institution=payload.institution,
        degree=payload.degree,
        field_of_study=payload.field_of_study,
        start_year=payload.start_year,
        end_year=payload.end_year,
        cgpa=payload.cgpa,
        scale=payload.scale,
        achievements_json=payload.achievements,
        verified=payload.verified,
        source="manual",
    )
    db.add(entry)
    db.commit()
    db.refresh(profile)
    recompute_profile_completeness(db, profile)
    return serialize_profile(profile)


@router.put("/educations/{entry_id}")
def update_education(entry_id: str, payload: EducationPayload, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    entry = db.query(EducationEntry).filter(EducationEntry.id == entry_id, EducationEntry.profile_id == profile.id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Education entry not found")
    entry.institution = payload.institution
    entry.degree = payload.degree
    entry.field_of_study = payload.field_of_study
    entry.start_year = payload.start_year
    entry.end_year = payload.end_year
    entry.cgpa = payload.cgpa
    entry.scale = payload.scale
    entry.achievements_json = payload.achievements
    entry.verified = payload.verified
    db.commit()
    db.refresh(profile)
    recompute_profile_completeness(db, profile)
    return serialize_profile(profile)


@router.delete("/educations/{entry_id}")
def delete_education(entry_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    entry = db.query(EducationEntry).filter(EducationEntry.id == entry_id, EducationEntry.profile_id == profile.id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Education entry not found")
    db.delete(entry)
    db.commit()
    db.refresh(profile)
    recompute_profile_completeness(db, profile)
    return serialize_profile(profile)


# ---- Experiences CRUD ----
@router.post("/experiences")
def add_experience(payload: ExperiencePayload, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    entry = ExperienceEntry(
        profile_id=profile.id,
        company=payload.company,
        title=payload.title,
        location=payload.location,
        start_date=payload.start_date,
        end_date=payload.end_date,
        is_current=payload.is_current,
        employment_type=payload.employment_type,
        responsibilities_json=payload.responsibilities,
        achievements_json=payload.achievements,
        technologies_json=payload.technologies,
        verified=payload.verified,
        source="manual",
    )
    db.add(entry)
    db.commit()
    db.refresh(profile)
    recompute_profile_completeness(db, profile)
    return serialize_profile(profile)


@router.put("/experiences/{entry_id}")
def update_experience(entry_id: str, payload: ExperiencePayload, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    entry = db.query(ExperienceEntry).filter(ExperienceEntry.id == entry_id, ExperienceEntry.profile_id == profile.id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Experience entry not found")
    entry.company = payload.company
    entry.title = payload.title
    entry.location = payload.location
    entry.start_date = payload.start_date
    entry.end_date = payload.end_date
    entry.is_current = payload.is_current
    entry.employment_type = payload.employment_type
    entry.responsibilities_json = payload.responsibilities
    entry.achievements_json = payload.achievements
    entry.technologies_json = payload.technologies
    entry.verified = payload.verified
    db.commit()
    db.refresh(profile)
    recompute_profile_completeness(db, profile)
    return serialize_profile(profile)


@router.delete("/experiences/{entry_id}")
def delete_experience(entry_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    entry = db.query(ExperienceEntry).filter(ExperienceEntry.id == entry_id, ExperienceEntry.profile_id == profile.id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Experience entry not found")
    db.delete(entry)
    db.commit()
    db.refresh(profile)
    recompute_profile_completeness(db, profile)
    return serialize_profile(profile)


# ---- Skills CRUD ----
@router.post("/skills")
def add_skill(payload: SkillPayload, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    canon = normalize_skill_name(payload.name)
    if any(s.name.lower() == canon.lower() for s in profile.skills):
        raise HTTPException(status_code=400, detail=f"Skill '{canon}' already exists")
    entry = SkillEntry(
        profile_id=profile.id,
        name=canon,
        category=payload.category,
        proficiency=payload.proficiency,
        years_used=payload.years_used,
        verified=payload.verified,
        source="manual",
    )
    db.add(entry)
    db.commit()
    db.refresh(profile)
    recompute_profile_completeness(db, profile)
    return serialize_profile(profile)


@router.put("/skills/{entry_id}")
def update_skill(entry_id: str, payload: SkillPayload, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    entry = db.query(SkillEntry).filter(SkillEntry.id == entry_id, SkillEntry.profile_id == profile.id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Skill not found")
    entry.name = normalize_skill_name(payload.name)
    entry.category = payload.category
    entry.proficiency = payload.proficiency
    entry.years_used = payload.years_used
    entry.verified = payload.verified
    db.commit()
    db.refresh(profile)
    return serialize_profile(profile)


@router.delete("/skills/{entry_id}")
def delete_skill(entry_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    entry = db.query(SkillEntry).filter(SkillEntry.id == entry_id, SkillEntry.profile_id == profile.id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Skill not found")
    db.delete(entry)
    db.commit()
    db.refresh(profile)
    recompute_profile_completeness(db, profile)
    return serialize_profile(profile)


# ---- Projects CRUD ----
@router.post("/projects")
def add_project(payload: ProjectPayload, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    entry = ProjectEntry(
        profile_id=profile.id,
        name=payload.name,
        description=payload.description,
        technologies_json=payload.technologies,
        github_url=payload.github_url,
        live_url=payload.live_url,
        achievements_json=payload.achievements,
        verified=payload.verified,
        source="manual",
    )
    db.add(entry)
    db.commit()
    db.refresh(profile)
    recompute_profile_completeness(db, profile)
    return serialize_profile(profile)


@router.put("/projects/{entry_id}")
def update_project(entry_id: str, payload: ProjectPayload, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    entry = db.query(ProjectEntry).filter(ProjectEntry.id == entry_id, ProjectEntry.profile_id == profile.id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Project not found")
    entry.name = payload.name
    entry.description = payload.description
    entry.technologies_json = payload.technologies
    entry.github_url = payload.github_url
    entry.live_url = payload.live_url
    entry.achievements_json = payload.achievements
    entry.verified = payload.verified
    db.commit()
    db.refresh(profile)
    return serialize_profile(profile)


@router.delete("/projects/{entry_id}")
def delete_project(entry_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    entry = db.query(ProjectEntry).filter(ProjectEntry.id == entry_id, ProjectEntry.profile_id == profile.id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Project not found")
    db.delete(entry)
    db.commit()
    db.refresh(profile)
    recompute_profile_completeness(db, profile)
    return serialize_profile(profile)


# ---- Certifications / Internships / Extracurriculars / Achievements CRUD ----
@router.post("/certifications")
def add_certification(payload: CertificationPayload, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    entry = CertificationEntry(
        profile_id=profile.id,
        name=payload.name,
        issuer=payload.issuer,
        issue_year=payload.issue_year,
        credential_url=payload.credential_url,
        kind=payload.kind,
        description=payload.description,
        verified=payload.verified,
        source="manual",
    )
    db.add(entry)
    db.commit()
    db.refresh(profile)
    return serialize_profile(profile)


@router.delete("/certifications/{entry_id}")
def delete_certification(entry_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    entry = db.query(CertificationEntry).filter(CertificationEntry.id == entry_id, CertificationEntry.profile_id == profile.id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Certification not found")
    db.delete(entry)
    db.commit()
    db.refresh(profile)
    return serialize_profile(profile)


# ---- Custom Form Q&A Bank ----
@router.post("/custom-qa")
def add_custom_qa(payload: CustomQAPayload, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    entry = CustomQAEntry(
        profile_id=profile.id,
        question_pattern=payload.question_pattern.strip(),
        canonical_key=payload.canonical_key,
        answer_enc=encryptor.encrypt_str(payload.answer) or "",
        is_sensitive=payload.is_sensitive,
        verified=payload.verified,
    )
    db.add(entry)
    db.commit()
    db.refresh(profile)
    return serialize_profile(profile)


@router.delete("/custom-qa/{entry_id}")
def delete_custom_qa(entry_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    entry = db.query(CustomQAEntry).filter(CustomQAEntry.id == entry_id, CustomQAEntry.profile_id == profile.id).first()
    if not entry:
        raise HTTPException(status_code=404, detail="Q&A entry not found")
    db.delete(entry)
    db.commit()
    db.refresh(profile)
    return serialize_profile(profile)


# ---- Profile / Resume Versions ----
@router.post("/versions")
def save_profile_version(payload: ProfileVersionPayload, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    snapshot = serialize_profile(profile)
    snapshot.pop("versions", None)
    for v in profile.versions:
        v.is_active = False
    version = ProfileVersion(
        profile_id=profile.id,
        version_name=payload.version_name,
        target_role=payload.target_role or profile.headline,
        snapshot_json=snapshot,
        is_active=True,
    )
    db.add(version)
    db.commit()
    db.refresh(profile)
    return serialize_profile(profile)


@router.post("/versions/{version_id}/activate")
def activate_profile_version(version_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    profile = get_or_create_profile(db, user)
    target = db.query(ProfileVersion).filter(ProfileVersion.id == version_id, ProfileVersion.profile_id == profile.id).first()
    if not target:
        raise HTTPException(status_code=404, detail="Profile version not found")
    for v in profile.versions:
        v.is_active = (v.id == version_id)
    db.commit()
    db.refresh(profile)
    return serialize_profile(profile)

