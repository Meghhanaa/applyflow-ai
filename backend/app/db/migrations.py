"""Additive, idempotent schema migrations.

The project creates tables with ``Base.metadata.create_all`` which never adds new
columns to tables that already exist. Without this module an existing SQLite/Postgres
database would be missing every column added after its first boot.

Rules:
- Only ``ADD COLUMN`` with a server-side default (or NULL). Never drop, rename or rewrite.
- Safe to run on every startup; columns that already exist are skipped.
"""
from __future__ import annotations

import logging

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

logger = logging.getLogger("karyntra.migrations")

# table -> [(column, DDL type + default)]
ADDITIVE_COLUMNS: dict[str, list[tuple[str, str]]] = {
    "automation_configs": [
        ("agent_state", "VARCHAR(20) NOT NULL DEFAULT 'RUNNING'"),
        ("discovery_interval_minutes", "INTEGER NOT NULL DEFAULT 0"),
        ("last_discovery_at", "TIMESTAMP NULL"),
        ("discovery_filters_json", "JSON NOT NULL DEFAULT '{}'"),
    ],
    "automation_tasks": [
        ("priority", "INTEGER NOT NULL DEFAULT 50"),
        ("idempotency_key", "VARCHAR(160) NULL"),
    ],
    "job_postings": [
        ("ats_provider", "VARCHAR(60) NULL"),
        ("application_endpoint", "VARCHAR(1024) NULL"),
        ("fraud_score", "INTEGER NOT NULL DEFAULT 0"),
        ("fraud_signals_json", "JSON NOT NULL DEFAULT '[]'"),
        ("also_seen_on_json", "JSON NOT NULL DEFAULT '[]'"),
        ("last_checked_at", "TIMESTAMP NULL"),
    ],
    "generated_resumes": [
        ("intelligence_json", "JSON NULL"),
    ],
}


def run_additive_migrations(engine: Engine) -> list[str]:
    """Adds any missing columns. Returns the list of ``table.column`` added."""
    added: list[str] = []
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    is_pg = engine.dialect.name == "postgresql"
    with engine.begin() as conn:
        for table, columns in ADDITIVE_COLUMNS.items():
            if table not in existing_tables:
                continue  # create_all will have created it with every column
            present = {c["name"] for c in inspector.get_columns(table)}
            for col, ddl in columns:
                if col in present:
                    continue
                if is_pg:
                    ddl = ddl.replace("JSON NOT NULL DEFAULT '{}'", "JSONB NOT NULL DEFAULT '{}'::jsonb")
                    ddl = ddl.replace("JSON NOT NULL DEFAULT '[]'", "JSONB NOT NULL DEFAULT '[]'::jsonb")
                    ddl = ddl.replace("TIMESTAMP NULL", "TIMESTAMPTZ NULL")
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}"))
                added.append(f"{table}.{col}")
    if added:
        logger.info("Applied additive migrations: %s", ", ".join(added))
    return added
