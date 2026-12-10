"""Test isolation: never let the test suite touch the developer's real database.

The end-to-end suite calls ``Base.metadata.drop_all``. Without this file that would
wipe ``backend/data/applyflow.db``. We point DATABASE_URL at a throwaway SQLite file
*before* any ``app.*`` module is imported (settings are read at import time).
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

_TEST_DB_DIR = Path(os.getenv("KARYNTRA_TEST_DB_DIR") or tempfile.mkdtemp(prefix="karyntra-test-"))
_TEST_DB_DIR.mkdir(parents=True, exist_ok=True)
os.environ["DATABASE_URL"] = f"sqlite:///{(_TEST_DB_DIR / 'test.db').as_posix()}"
os.environ.setdefault("KARYNTRA_DISABLE_SCHEDULER", "1")


# ---------------------------------------------------------------------------------------
# Shared fixtures for the Phase 1 test suites
# ---------------------------------------------------------------------------------------
import json  # noqa: E402
import uuid  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402


@pytest.fixture()
def db():
    import app.models  # noqa: F401
    from app.db.session import Base, SessionLocal, engine

    Base.metadata.create_all(bind=engine)
    session = SessionLocal()
    # Every test starts from empty tables (the isolated test DB only — see top of file).
    for table in reversed(Base.metadata.sorted_tables):
        session.execute(table.delete())
    session.commit()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def mock_http():
    """Routes every connector HTTP call to a dict of {url_prefix: response}. Unknown URLs -> 404."""
    from app.services import job_connectors

    routes: dict[str, tuple[int, object, str]] = {}
    calls: list[str] = []

    def add(prefix: str, body, status: int = 200, content_type: str | None = None):
        if content_type is None:
            content_type = "application/json" if isinstance(body, (dict, list)) else "text/html"
        routes[prefix] = (status, body, content_type)

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        for prefix in sorted(routes, key=len, reverse=True):
            if url.startswith(prefix):
                status, body, ctype = routes[prefix]
                content = json.dumps(body).encode() if isinstance(body, (dict, list)) else str(body).encode()
                return httpx.Response(status, content=content, headers={"content-type": ctype}, request=request)
        return httpx.Response(404, content=b"not found", request=request)

    job_connectors.HTTP_TRANSPORT = httpx.MockTransport(handler)
    job_connectors.rate_limiter.min_interval_s = 0.0
    add.calls = calls  # type: ignore[attr-defined]
    try:
        yield add
    finally:
        job_connectors.HTTP_TRANSPORT = None
        job_connectors.rate_limiter.min_interval_s = 0.4


@pytest.fixture()
def seeded_user(db):
    """A user with a verified master profile (synthetic data)."""
    from app.core.security import encryptor, hash_password
    from app.models.profile import EducationEntry, ExperienceEntry, MasterProfile, ProjectEntry, SkillEntry
    from app.models.user import User

    user = User(email=f"agent-{uuid.uuid4().hex[:8]}@example.com", password_hash=hash_password("x" * 12), full_name="Test Candidate")
    db.add(user)
    db.flush()
    profile = MasterProfile(
        user_id=user.id,
        headline="Senior Backend Engineer | Python",
        summary="Backend engineer building Python and FastAPI services.",
        personal_info_enc=encryptor.encrypt_json({
            "full_name": "Test Candidate", "email": "candidate@example.com", "phone": "+1-555-0100",
            "location": "San Francisco, CA", "linkedin_url": "https://linkedin.com/in/test-candidate",
        }),
        salary_info_enc=encryptor.encrypt_json({"currency": "USD", "expected_salary": 150000, "min_acceptable_salary": 120000}),
        eligibility_info_enc=encryptor.encrypt_json({"work_authorization": "Authorized to work in the US", "visa_sponsorship_required": False}),
        preferences_json={"preferred_roles": ["Backend Engineer"], "willing_to_relocate": True, "notice_period_days": 30, "work_modes": ["Remote"]},
        onboarding_completed=True,
    )
    db.add(profile)
    db.flush()
    db.add_all([
        ExperienceEntry(profile_id=profile.id, company="CloudScale Inc", title="Senior Software Engineer", start_date="2020-01",
                        end_date="Present", is_current=True, technologies_json=["Python", "FastAPI", "PostgreSQL", "Docker"],
                        achievements_json=["Built FastAPI services handling 50k rpm."], verified=True),
        EducationEntry(profile_id=profile.id, institution="State University", degree="B.Tech", field_of_study="Computer Science",
                       start_year=2015, end_year=2019, verified=True),
        SkillEntry(profile_id=profile.id, name="Python", verified=True),
        SkillEntry(profile_id=profile.id, name="FastAPI", verified=True),
        SkillEntry(profile_id=profile.id, name="PostgreSQL", verified=True),
        SkillEntry(profile_id=profile.id, name="Docker", verified=True),
        ProjectEntry(profile_id=profile.id, name="DocuRAG", technologies_json=["Python", "LLM"], verified=True),
    ])
    db.commit()
    db.refresh(user)
    db.refresh(profile)
    return user, profile
