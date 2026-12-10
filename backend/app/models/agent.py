from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.session import Base
from app.models.user import _utcnow, _uuid


class MonitoredSource(Base):
    """A source the agent re-checks on every discovery cycle.

    kind:
      greenhouse | lever | ashby | smartrecruiters | workable  -> identifier = company board slug
      rss                                                      -> identifier = feed URL
      career_page                                              -> identifier = careers page URL (JSON-LD extraction)
    """

    __tablename__ = "monitored_sources"
    __table_args__ = (UniqueConstraint("user_id", "kind", "identifier", name="uq_user_source"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    identifier: Mapped[str] = mapped_column(String(512), nullable=False)
    label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(40), nullable=True)  # OK | ERROR
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_found_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class AgentActivity(Base):
    """Append-only, user-visible log of what the autonomous agent did and why."""

    __tablename__ = "agent_activities"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    # DISCOVERY | URL_INTELLIGENCE | APPLICATION | LIVENESS | AGENT_CONTROL | SCHEDULER
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    level: Mapped[str] = mapped_column(String(12), default="INFO", nullable=False)  # INFO | WARN | ERROR
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    task_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    entity_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)


def record_activity(
    db,
    user_id: str,
    category: str,
    message: str,
    *,
    level: str = "INFO",
    details: dict | None = None,
    task_id: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
) -> AgentActivity:
    """Adds an activity row to the session. Caller commits."""
    row = AgentActivity(
        user_id=user_id,
        category=category,
        level=level,
        message=message[:2000],
        details_json=details or {},
        task_id=task_id,
        entity_type=entity_type,
        entity_id=entity_id,
    )
    db.add(row)
    return row
