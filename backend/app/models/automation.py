from __future__ import annotations

from datetime import datetime
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.models.user import _utcnow, _uuid


class AutomationConfig(Base):
    __tablename__ = "automation_configs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)

    # FULL_AUTO | REVIEW_BEFORE_APPLY | DISCOVERY_ONLY
    mode: Mapped[str] = mapped_column(String(50), default="REVIEW_BEFORE_APPLY", nullable=False)
    min_match_score: Mapped[int] = mapped_column(Integer, default=65, nullable=False)
    auto_apply_excellent_only: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    max_daily_applications: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    target_platforms_json: Mapped[list] = mapped_column(JSON, default=lambda: ["remotive", "arbeitnow", "greenhouse", "lever"], nullable=False)
    target_companies_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    search_keywords_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    # --- Autonomous agent controls (added Phase 1; see app/db/migrations.py) ---
    # RUNNING | PAUSED | STOPPED. PAUSED keeps queued work; STOPPED cancels queued work.
    agent_state: Mapped[str] = mapped_column(String(20), default="RUNNING", nullable=False)
    # 0 disables scheduled discovery.
    discovery_interval_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_discovery_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # DiscoveryFilters as JSON: remote_only, locations, min_salary, salary_currency,
    # experience_levels, max_job_age_days, exclude_companies, exclude_title_keywords.
    discovery_filters_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    user: Mapped["User"] = relationship(back_populates="automation_config")


class AutomationTask(Base):
    __tablename__ = "automation_tasks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    task_type: Mapped[str] = mapped_column(String(60), nullable=False)  # DISCOVER | PROCESS_JOB | SUBMIT_APPLICATION
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    # QUEUED | RUNNING | PAUSED | COMPLETED | FAILED | CANCELLED
    status: Mapped[str] = mapped_column(String(40), default="QUEUED", index=True, nullable=False)
    current_step: Mapped[str] = mapped_column(String(80), default="INIT", nullable=False)
    checkpoint_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Higher runs first. Submissions > processing > discovery > maintenance.
    priority: Mapped[int] = mapped_column(Integer, default=50, nullable=False)
    # Prevents the same logical unit of work being queued twice (e.g. scheduled discovery window).
    idempotency_key: Mapped[str | None] = mapped_column(String(160), index=True, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

