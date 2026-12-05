"""Web-audit hardening: SEC-002 (audit log needs the key), SEC-005 (headers), SEC-006 (rate limit), API-001 (since)."""
from __future__ import annotations

from tests.conftest import AGENT, OP, push, sample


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


def test_SEC006_failed_sign_in_checks_are_rate_limited(client):
    codes = [client.post("/api/auth/verify", headers={"X-Operator-Key": "wrong"}).status_code for _ in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429
    r = client.post("/api/auth/verify", headers={"X-Operator-Key": "wrong"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1


def test_SEC006_correct_sign_in_is_never_throttled(client):
    assert all(client.post("/api/auth/verify", headers=OP).status_code == 200 for _ in range(15))


def test_SEC006_failed_operator_keys_are_rate_limited(client):
    bad = {"X-Operator-Key": "wrong"}
    codes = [client.put("/api/settings/thresholds", json={}, headers=bad).status_code for _ in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429


def test_SEC008_attacker_on_same_ip_cannot_lock_out_the_operator(client):
    for _ in range(12):
        client.post("/api/auth/verify", headers={"X-Operator-Key": "wrong"})
    assert client.post("/api/auth/verify", headers={"X-Operator-Key": "wrong"}).status_code == 429
    assert client.post("/api/auth/verify", headers=OP).status_code == 200
    assert client.put("/api/settings/thresholds", json={}, headers=OP).status_code == 200


def _denials(client, action):
    return [e for e in client.get("/api/audit", params={"limit": 500}, headers=OP).json()["entries"]
            if e["action"] == action]


def test_SEC008_bad_agent_tokens_are_rate_limited_and_audit_is_bounded(client):
    bad = {"Authorization": "Bearer wrong"}
    codes = [client.post("/api/agent/jobs/claim", json={}, headers=bad).status_code for _ in range(25)]
    assert codes[:10] == [401] * 10 and set(codes[10:]) == {429}
    assert len(_denials(client, "agent_auth")) == 10  # throttled attempts write no audit row
    # the real agent on the same IP keeps working
    assert client.post("/api/agent/jobs/claim", json={}, headers=AGENT).status_code != 429


def test_SEC008_auth_denial_rows_are_pruned(client, monkeypatch):
    from datetime import timedelta

    from app.database import unit_of_work
    from app.database.models import AuditLog
    from app.incidents.service import audit, now
    from app.monitoring import ingest

    monkeypatch.setattr(ingest, "AUTH_DENIAL_CAP", 5)
    with unit_of_work() as db:
        old = AuditLog(actor="ip:1.2.3.x", action="agent_auth", target="/x", outcome="denied",
                       ts=now() - timedelta(hours=25))
        db.add(old)
        for i in range(8):
            audit(db, f"ip:9.9.9.{i}", "operator_auth", "/x", "denied")
        audit(db, "operator", "approve", "INC-0001", "allowed")
    with unit_of_work() as db:
        ingest.prune_auth_denials(db)
    entries = client.get("/api/audit", params={"limit": 500}, headers=OP).json()["entries"]
    denials = [e for e in entries if e["action"] in ("operator_auth", "agent_auth")]
    assert len(denials) == 5 and all(e["action"] == "operator_auth" for e in denials)
    assert any(e["action"] == "approve" for e in entries)  # non-auth audit rows are never pruned


def test_SEC007_oversized_body_is_rejected_before_parsing(client):
    from app.config import settings
    big = b'{"pad":"' + b"a" * (settings.max_body_bytes + 10) + b'"}'
    r = client.post("/api/agent/telemetry", content=big,
                    headers={"content-type": "application/json", "Authorization": "Bearer wrong"})
    assert r.status_code == 413
    assert _denials(client, "agent_auth") == []  # rejected before auth even ran


def test_SEC007_chunked_oversized_body_is_rejected(client):
    from app.config import settings

    def gen():
        for _ in range(settings.max_body_bytes // 65536 + 2):
            yield b"a" * 65536

    r = client.post("/api/agent/telemetry", content=gen(), headers={"content-type": "application/json", **AGENT})
    assert r.status_code == 413


def test_SEC007_normal_bodies_still_work(client):
    push(client, sample())  # asserts 200
    r = client.post("/api/agent/telemetry", content=b"{}", headers={"content-type": "application/json",
                                                                     "content-length": "abc", **AGENT})
    assert r.status_code in (400, 422)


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
