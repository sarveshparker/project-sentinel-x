"""Web-audit hardening: SEC-002 (audit log needs the key), SEC-005 (headers), SEC-006 (rate limit), API-001 (since)."""
from __future__ import annotations

from tests.conftest import OP, push, sample


def test_SEC002_audit_log_requires_operator_key(client):
    assert client.get("/api/audit").status_code == 401
    assert client.get("/api/audit", headers={"X-Operator-Key": "nope"}).status_code == 401
    assert client.get("/api/audit", headers=OP).status_code == 200


def test_SEC005_security_headers(client):
    r = client.get("/api/status")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["strict-transport-security"].startswith("max-age=63072000")
    assert r.headers["cache-control"] == "no-store"
    assert "no-store" not in client.get("/health").headers.get("cache-control", "")


def test_SEC006_verify_is_rate_limited(client):
    codes = [client.post("/api/auth/verify", headers=OP).status_code for _ in range(11)]
    assert codes[:10] == [200] * 10
    assert codes[10] == 429
    r = client.post("/api/auth/verify", headers=OP)
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1


def test_SEC006_failed_operator_keys_are_rate_limited(client):
    bad = {"X-Operator-Key": "wrong"}
    codes = [client.put("/api/settings/thresholds", json={}, headers=bad).status_code for _ in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429
    # a blocked IP cannot use a correct key either until the window passes
    assert client.put("/api/settings/thresholds", json={}, headers=OP).status_code == 429


def test_API001_metrics_history_since_returns_only_newer_points(client):
    push(client, sample(), 3)
    full = client.get("/api/metrics/history").json()["points"]
    assert len(full) >= 3
    newer = client.get("/api/metrics/history", params={"since": full[-1]["ts"]}).json()["points"]
    assert newer == []
    some = client.get("/api/metrics/history", params={"since": full[0]["ts"]}).json()["points"]
    assert len(some) == len(full) - 1


def test_long_request_path_is_clipped_in_the_audit_log(client):
    # PostgreSQL enforces VARCHAR(120); an unauthenticated client controls the path.
    path = "/api/incidents/1/" + "x" * 300
    client.post(path, headers={"X-Operator-Key": "bad"})
    from app.database import unit_of_work
    from app.incidents.service import audit
    with unit_of_work() as db:
        audit(db, "ip:" + "9" * 100, "operator_auth", "/" + "y" * 500, "denied")
    targets = [e["target"] for e in client.get("/api/audit", headers=OP).json()["entries"]]
    assert targets and all(len(t) <= 120 for t in targets)
