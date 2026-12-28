import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["SKIP_DB_INIT"] = "true"

import app as api_module  # noqa: E402


@pytest.fixture()
def client():
    fake_repo = MagicMock()
    fake_repo.ping.return_value = True
    fake_repo.list_tasks.return_value = [
        {
            "id": 1,
            "title": "Verify alert rules",
            "status": "open",
            "priority": "high",
            "owner": "sre-team",
            "created_at": "2026-12-28T05:00:00+00:00",
            "updated_at": "2026-12-28T05:00:00+00:00",
        }
    ]
    fake_repo.create_task.return_value = {
        "id": 2,
        "title": "Run DB failover test",
        "status": "open",
        "priority": "high",
        "owner": "aslam",
        "created_at": "2026-12-28T05:01:00+00:00",
        "updated_at": "2026-12-28T05:01:00+00:00",
    }
    fake_repo.update_task.return_value = {
        "id": 1,
        "title": "Verify alert rules",
        "status": "done",
        "priority": "high",
        "owner": "sre-team",
        "created_at": "2026-12-28T05:00:00+00:00",
        "updated_at": "2026-12-28T05:02:00+00:00",
    }
    fake_repo.delete_task.return_value = True
    fake_repo.stats.return_value = {
        "total": 1,
        "open": 1,
        "done": 0,
        "by_priority": {"high": 1},
    }

    original_repo = api_module.repo
    api_module.repo = fake_repo
    try:
        with TestClient(api_module.app) as c:
            yield c, fake_repo
    finally:
        api_module.repo = original_repo


def test_healthz(client):
    c, _ = client
    res = c.get("/healthz")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_readyz_healthy(client):
    c, fake_repo = client
    fake_repo.ping.return_value = True
    res = c.get("/readyz")
    assert res.status_code == 200
    assert res.json()["database"] == "connected"


def test_readyz_unhealthy(client):
    c, fake_repo = client
    fake_repo.ping.return_value = False
    res = c.get("/readyz")
    assert res.status_code == 503
    assert res.json()["database"] == "unreachable"


def test_metrics_endpoint(client):
    c, _ = client
    c.get("/api/tasks")
    res = c.get("/metrics")
    assert res.status_code == 200
    assert "taskpulse_http_requests_total" in res.text


def test_crud_flow(client):
    c, fake_repo = client
    listed = c.get("/api/tasks")
    assert listed.status_code == 200
    assert listed.json()["count"] == 1

    created = c.post(
        "/api/tasks",
        json={"title": "Run DB failover test", "priority": "high", "owner": "aslam"},
    )
    assert created.status_code == 201
    assert created.json()["id"] == 2

    updated = c.patch("/api/tasks/1", json={"status": "done"})
    assert updated.status_code == 200
    assert updated.json()["status"] == "done"

    deleted = c.delete("/api/tasks/1")
    assert deleted.status_code == 204

    fake_repo.delete_task.return_value = False
    missing = c.delete("/api/tasks/999")
    assert missing.status_code == 404


def test_list_tasks_db_error_returns_503(client):
    c, fake_repo = client
    fake_repo.list_tasks.side_effect = RuntimeError("connection refused")
    res = c.get("/api/tasks")
    assert res.status_code == 503


def test_build_database_url_validation(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "invalid://bad-url")
    with pytest.raises(ValueError):
        api_module.build_database_url()
