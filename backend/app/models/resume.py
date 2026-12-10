from __future__ import annotations

from datetime import datetime
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base
from app.models.user import _utcnow, _uuid


class GeneratedResume(Base):
    __tablename__ = "generated_resumes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    job_id: Mapped[str] = mapped_column(ForeignKey("job_postings.id", ondelete="CASCADE"), index=True, nullable=False)

    template_category: Mapped[str] = mapped_column(String(120), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    tailored_summary: Mapped[str] = mapped_column(Text, nullable=False)
    tailored_content_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    ats_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    matched_keywords_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    missing_keywords_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    factual_audit_passed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    factual_audit_notes_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)

    pdf_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    docx_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    cover_letter_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Resume Intelligence report (parse-back, consistency, keyword coverage, bullet diff, factual audit).
    intelligence_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

