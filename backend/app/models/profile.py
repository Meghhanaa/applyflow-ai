from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.models.user import _utcnow, _uuid


class MasterProfile(Base):
    __tablename__ = "master_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    headline: Mapped[str | None] = mapped_column(String(255), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Encrypted JSON blobs for sensitive PII, salary, and legal/eligibility fields
    personal_info_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    salary_info_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    eligibility_info_enc: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Non-sensitive structured career preferences & verification metadata
    preferences_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    verification_map_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    missing_fields_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    completeness_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    onboarding_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    user: Mapped["User"] = relationship(back_populates="profile")
    educations: Mapped[list["EducationEntry"]] = relationship(back_populates="profile", cascade="all, delete-orphan")
    experiences: Mapped[list["ExperienceEntry"]] = relationship(back_populates="profile", cascade="all, delete-orphan")
    skills: Mapped[list["SkillEntry"]] = relationship(back_populates="profile", cascade="all, delete-orphan")
    projects: Mapped[list["ProjectEntry"]] = relationship(back_populates="profile", cascade="all, delete-orphan")
    certifications: Mapped[list["CertificationEntry"]] = relationship(back_populates="profile", cascade="all, delete-orphan")
    custom_qa: Mapped[list["CustomQAEntry"]] = relationship(back_populates="profile", cascade="all, delete-orphan")
    versions: Mapped[list["ProfileVersion"]] = relationship(back_populates="profile", cascade="all, delete-orphan")


class EducationEntry(Base):
    __tablename__ = "education_entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    profile_id: Mapped[str] = mapped_column(ForeignKey("master_profiles.id", ondelete="CASCADE"), index=True, nullable=False)
    institution: Mapped[str] = mapped_column(String(255), nullable=False)
    degree: Mapped[str] = mapped_column(String(255), nullable=False)
    field_of_study: Mapped[str | None] = mapped_column(String(255), nullable=True)
    start_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cgpa: Mapped[str | None] = mapped_column(String(32), nullable=True)
    scale: Mapped[str | None] = mapped_column(String(32), nullable=True)
    achievements_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source: Mapped[str] = mapped_column(String(50), default="manual", nullable=False)

    profile: Mapped["MasterProfile"] = relationship(back_populates="educations")


class ExperienceEntry(Base):
    __tablename__ = "experience_entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    profile_id: Mapped[str] = mapped_column(ForeignKey("master_profiles.id", ondelete="CASCADE"), index=True, nullable=False)
    company: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    start_date: Mapped[str | None] = mapped_column(String(32), nullable=True)  # YYYY-MM or YYYY
    end_date: Mapped[str | None] = mapped_column(String(32), nullable=True)    # YYYY-MM or Present
    is_current: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    employment_type: Mapped[str] = mapped_column(String(50), default="Full-time", nullable=False)
    responsibilities_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    achievements_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    technologies_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source: Mapped[str] = mapped_column(String(50), default="manual", nullable=False)

    profile: Mapped["MasterProfile"] = relationship(back_populates="experiences")


class SkillEntry(Base):
    __tablename__ = "skill_entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    profile_id: Mapped[str] = mapped_column(ForeignKey("master_profiles.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(80), default="Technical", nullable=False)
    proficiency: Mapped[str] = mapped_column(String(50), default="Intermediate", nullable=False)
    years_used: Mapped[float | None] = mapped_column(Float, nullable=True)
    verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source: Mapped[str] = mapped_column(String(50), default="manual", nullable=False)

    profile: Mapped["MasterProfile"] = relationship(back_populates="skills")


class ProjectEntry(Base):
    __tablename__ = "project_entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    profile_id: Mapped[str] = mapped_column(ForeignKey("master_profiles.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    technologies_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    github_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    live_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    achievements_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source: Mapped[str] = mapped_column(String(50), default="manual", nullable=False)

    profile: Mapped["MasterProfile"] = relationship(back_populates="projects")


class CertificationEntry(Base):
    __tablename__ = "certification_entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    profile_id: Mapped[str] = mapped_column(ForeignKey("master_profiles.id", ondelete="CASCADE"), index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    issuer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    issue_year: Mapped[str | None] = mapped_column(String(32), nullable=True)
    credential_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    kind: Mapped[str] = mapped_column(String(50), default="certification", nullable=False)  # certification | internship | extracurricular | achievement
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source: Mapped[str] = mapped_column(String(50), default="manual", nullable=False)

    profile: Mapped["MasterProfile"] = relationship(back_populates="certifications")


class CustomQAEntry(Base):
    __tablename__ = "custom_qa_entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    profile_id: Mapped[str] = mapped_column(ForeignKey("master_profiles.id", ondelete="CASCADE"), index=True, nullable=False)
    question_pattern: Mapped[str] = mapped_column(String(512), nullable=False)
    canonical_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    answer_enc: Mapped[str] = mapped_column(Text, nullable=False)
    is_sensitive: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verified: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    profile: Mapped["MasterProfile"] = relationship(back_populates="custom_qa")


class ProfileVersion(Base):
    __tablename__ = "profile_versions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    profile_id: Mapped[str] = mapped_column(ForeignKey("master_profiles.id", ondelete="CASCADE"), index=True, nullable=False)
    version_name: Mapped[str] = mapped_column(String(150), nullable=False)
    target_role: Mapped[str | None] = mapped_column(String(150), nullable=True)
    source_resume_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    snapshot_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    profile: Mapped["MasterProfile"] = relationship(back_populates="versions")

