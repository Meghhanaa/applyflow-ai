from __future__ import annotations

from datetime import datetime
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base
from app.models.user import _utcnow, _uuid


class JobApplication(Base):
    __tablename__ = "job_applications"
    __table_args__ = (
        UniqueConstraint("user_id", "job_id", name="uq_user_job_application"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    job_id: Mapped[str] = mapped_column(ForeignKey("job_postings.id", ondelete="CASCADE"), index=True, nullable=False)
    resume_id: Mapped[str | None] = mapped_column(ForeignKey("generated_resumes.id", ondelete="SET NULL"), nullable=True)

    automation_mode: Mapped[str] = mapped_column(String(50), default="REVIEW_BEFORE_APPLY", nullable=False)
    submission_channel: Mapped[str] = mapped_column(String(60), default="SANDBOX_PORTAL", nullable=False)
    is_sandbox: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # DISCOVERED | RESUME_READY | NEEDS_USER_INPUT | PENDING_REVIEW | QUEUED | APPLYING | PAUSED_CAPTCHA | SUBMITTED | FAILED | SHORTLISTED | INTERVIEW | REJECTED | OFFER
    status: Mapped[str] = mapped_column(String(50), default="DISCOVERED", index=True, nullable=False)

    form_mapping_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    unanswered_questions_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    cover_letter_used: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    confirmation_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    confirmation_payload_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    screenshot_path: Mapped[str | None] = mapped_column(String(512), nullable=True)

    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    follow_up_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

