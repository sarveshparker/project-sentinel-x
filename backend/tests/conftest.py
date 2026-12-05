"""Test setup: isolated SQLite file, known test secrets, no real Gemini calls."""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

_tmp = tempfile.mkdtemp(prefix="sentinel-test-")
# Set TEST_DATABASE_URL to a throwaway PostgreSQL database to run the whole suite against Postgres (its tables are
# dropped and recreated for every test). Otherwise an isolated SQLite file is used.
os.environ["DATABASE_URL"] = os.getenv("TEST_DATABASE_URL") or f"sqlite:///{_tmp}/test.db"
os.environ["OPERATOR_API_KEY"] = "test-operator-key"
os.environ["AGENT_TOKEN"] = "test-agent-token"
os.environ["GEMINI_API_KEY"] = ""  # rule-based unless a test opts in
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app.anomaly.detector import detector  # noqa: E402
from app.api.deps import failed_agent_limiter, failed_auth_limiter  # noqa: E402
from app.config import settings  # noqa: E402
from app.database import engine, init_db  # noqa: E402
from app.database.models import Base  # noqa: E402
from app.main import app  # noqa: E402
from app.monitoring import ingest as ingest_mod  # noqa: E402
from app.monitoring.store import live  # noqa: E402

OP = {"X-Operator-Key": "test-operator-key"}
AGENT = {"Authorization": "Bearer test-agent-token"}


@pytest.fixture()
def client():
    settings.operator_api_key = "test-operator-key"
    settings.agent_token = "test-agent-token"
    settings.gemini_api_key = ""
    Base.metadata.drop_all(engine)
    init_db()
    detector.reset()
    live.reset()
    failed_agent_limiter.reset()
    failed_auth_limiter.reset()
    ingest_mod._clean_streak.clear()
    with TestClient(app) as c:
        yield c


def sample(**over):
    base = {
        "service": "shopfront-api", "cpu_percent": 3.0, "memory_mb": 40.0, "memory_percent": 8.0,
        "latency_p50_ms": 6.0, "latency_p95_ms": 11.0, "error_rate": 0.0, "request_rate": 6.0,
        "availability": 1.0, "health": "healthy", "health_detail": [], "container_status": "running",
        "uptime_s": 100.0, "logs": [],
    }
    base.update(over)
    return base


def push(c: TestClient, s: dict, n: int = 1):
    for _ in range(n):
        r = c.post("/api/agent/telemetry", headers=AGENT,
                   json={"agent_id": "test-agent", "executor": "process", "services": [s]})
        assert r.status_code == 200, r.text
    return r.json()


def wait_for(fn, timeout: float = 8.0):
    end = time.time() + timeout
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError("condition not met in time")


def open_cpu_incident(c: TestClient) -> dict:
    """Healthy baseline, then a sustained CPU spike → incident awaiting approval."""
    push(c, sample(), 5)
    push(c, sample(cpu_percent=99.0, latency_p95_ms=420.0,
                   logs=[{"ts": "t", "line": "WARNING shopfront-api: watchdog: scheduler lag 40 ms"}]), 4)
    inc = wait_for(lambda: next(iter(c.get("/api/incidents?status=active").json()["incidents"]), None))
    return wait_for(lambda: (d := c.get(f"/api/incidents/{inc['id']}").json())["status"] == "awaiting_approval" and d)
