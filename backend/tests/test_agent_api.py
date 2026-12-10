"""Agent Control Center API: pause/resume/stop, schedule & filters, monitored sources, activity, URL intelligence."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.security import create_access_token
from app.main import app


@pytest.fixture()
def client_and_user(db, seeded_user):
    user, _ = seeded_user
    client = TestClient(app)  # no context manager → lifespan (background worker) is not started
    client.headers["Authorization"] = f"Bearer {create_access_token(user.id, user.email)}"
    return client, user


def test_pause_resume_stop_cycle(client_and_user, db):
    from app.models.automation import AutomationTask

    client, user = client_and_user
    assert client.get("/api/v1/agent/status").json()["agent_state"] == "RUNNING"
    client.post("/api/v1/automation/run-cycle", json={"platforms": ["sandbox_ats"]})
    assert client.post("/api/v1/agent/pause").json()["agent_state"] == "PAUSED"
    assert db.query(AutomationTask).filter(AutomationTask.user_id == user.id, AutomationTask.status == "QUEUED").count() == 1

    stopped = client.post("/api/v1/agent/stop").json()
    assert stopped["agent_state"] == "STOPPED"
    db.expire_all()
    assert db.query(AutomationTask).filter(AutomationTask.user_id == user.id, AutomationTask.status == "CANCELLED").count() == 1
    assert client.post("/api/v1/agent/resume").json()["agent_state"] == "RUNNING"

    feed = client.get("/api/v1/agent/activity?category=agent_control").json()["activities"]
    assert [a["message"].split(" ")[1] for a in feed[:3]] == ["running", "stopped", "paused"]


def test_schedule_and_filters_validation(client_and_user):
    client, _ = client_and_user
    assert client.put("/api/v1/agent/schedule", json={"discovery_interval_minutes": 5}).status_code == 400
    assert client.put("/api/v1/agent/schedule", json={"filters": {"experience_levels": ["godlike"]}}).status_code == 400
    ok = client.put("/api/v1/agent/schedule", json={"discovery_interval_minutes": 120,
                                                    "filters": {"remote_only": True, "min_salary": 100000, "experience_levels": ["senior"]}}).json()
    assert ok["discovery_interval_minutes"] == 120
    assert ok["filters"]["remote_only"] is True and ok["filters"]["experience_levels"] == ["senior"]
    assert client.get("/api/v1/agent/query-suggestions").json()["queries"][0] == "Backend Engineer"


def test_monitored_sources_crud_and_validation(client_and_user):
    client, _ = client_and_user
    assert client.post("/api/v1/agent/sources", json={"kind": "linkedin", "identifier": "x"}).status_code == 400
    assert client.post("/api/v1/agent/sources", json={"kind": "greenhouse", "identifier": "https://boards.greenhouse.io/x"}).status_code == 400
    assert client.post("/api/v1/agent/sources", json={"kind": "rss", "identifier": "http://127.0.0.1/feed"}).status_code == 400
    created = client.post("/api/v1/agent/sources", json={"kind": "greenhouse", "identifier": "Stripe"})
    assert created.status_code == 201 and created.json()["identifier"] == "stripe"
    again = client.post("/api/v1/agent/sources", json={"kind": "greenhouse", "identifier": "stripe"}).json()
    assert again["id"] == created.json()["id"]
    sid = created.json()["id"]
    assert client.patch(f"/api/v1/agent/sources/{sid}", json={"enabled": False}).json()["enabled"] is False
    assert client.delete(f"/api/v1/agent/sources/{sid}").status_code == 204
    assert client.get("/api/v1/agent/sources").json()["sources"] == []


def test_url_intelligence_endpoint_ingests(client_and_user, mock_http):
    client, _ = client_and_user
    jd = "<p>" + "Own Python and FastAPI services on PostgreSQL. " * 20 + "</p>"
    mock_http("https://api.lever.co/v0/postings/acme/0f8e4b3c-2222-4a1b-8c9d-aabbccddeeff", {
        "id": "0f8e4b3c-2222-4a1b-8c9d-aabbccddeeff", "text": "Backend Engineer", "categories": {"location": "Remote"},
        "descriptionPlain": jd, "hostedUrl": "https://jobs.lever.co/acme/0f8e4b3c-2222-4a1b-8c9d-aabbccddeeff"})
    import socket

    real = socket.getaddrinfo
    socket.getaddrinfo = lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
    try:
        res = client.post("/api/v1/jobs/url-intelligence", json={
            "url": "https://jobs.lever.co/acme/0f8e4b3c-2222-4a1b-8c9d-aabbccddeeff", "ingest": True, "render_fallback": False}).json()
    finally:
        socket.getaddrinfo = real
    assert res["provider"]["provider"] == "lever" and res["workflow"] == "PORTAL_ADAPTER"
    assert res["ingest_status"] == "created"
    assert res["stored_job"]["application_endpoint"].endswith("/apply")
    assert res["stored_job"]["match"]["overall_score"] > 0
