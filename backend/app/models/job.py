from __future__ import annotations

from datetime import datetime
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.models.user import _utcnow, _uuid


class JobPosting(Base):
    __tablename__ = "job_postings"
    __table_args__ = (
        UniqueConstraint("user_id", "canonical_hash", name="uq_user_job_canonical_hash"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    canonical_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    source_platform: Mapped[str] = mapped_column(String(80), nullable=False)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True)

    company: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    location: Mapped[str | None] = mapped_column(String(255), nullable=True)
    work_mode: Mapped[str | None] = mapped_column(String(50), nullable=True)  # Remote | Hybrid | Onsite | Unspecified
    salary_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    salary_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    salary_currency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    salary_text: Mapped[str | None] = mapped_column(String(255), nullable=True)

    apply_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    description_raw: Mapped[str] = mapped_column(Text, nullable=False)
    description_clean: Mapped[str] = mapped_column(Text, nullable=False)

    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_expired: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_suspicious: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    suspicious_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    is_duplicate: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    duplicate_of_job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)

    jd_analysis_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)

    # --- Phase 1: URL intelligence, fraud scoring, liveness, cross-platform sightings ---
    ats_provider: Mapped[str | None] = mapped_column(String(60), nullable=True)
    application_endpoint: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    fraud_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    fraud_signals_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    also_seen_on_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    match: Mapped["JobMatch"] = relationship(back_populates="job", uselist=False, cascade="all, delete-orphan")


class JobMatch(Base):
    __tablename__ = "job_matches"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    job_id: Mapped[str] = mapped_column(ForeignKey("job_postings.id", ondelete="CASCADE"), unique=True, nullable=False)

    overall_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    classification: Mapped[str] = mapped_column(String(50), default="POOR_MATCH", nullable=False)  # EXCELLENT_MATCH | GOOD_MATCH | POOR_MATCH
    breakdown_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    matched_skills_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    missing_skills_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    eligibility_passed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    eligibility_gaps_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    recommended_template: Mapped[str] = mapped_column(String(100), default="Software Development Engineer", nullable=False)
    analyzed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    job: Mapped["JobPosting"] = relationship(back_populates="match")

