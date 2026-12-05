"""Known-root-cause evaluation: telemetry shaped like each real failure goes through the full pipeline
(ingest → detection → evidence → diagnosis → guardrails), and the diagnosis is compared with the known cause.

Log lines are the ones the demo app actually writes for each fault. A valid JSON answer is not enough to pass:
the category, the recommended action and an honest confidence level must all match expectations.
"""
import pytest

from tests.conftest import OP, push, sample, wait_for


def L(*lines):
    return [{"ts": "t", "line": x} for x in lines]


CASES = {
    "cpu_overload": dict(
        bad=sample(cpu_percent=99.0, latency_p95_ms=420.0, health="degraded", health_detail=["scheduler lag 300 ms"],
                   logs=L("2026-12-05T10:00:00 INFO shopfront-api: report-generator: recompute batch still running",
                          "2026-12-05T10:00:01 WARNING shopfront-api: watchdog: scheduler lag 40 ms")),
        category="cpu_saturation", action="restart_container", min_conf=0.6),
    "memory_exhaustion": dict(
        bad=sample(memory_percent=88.0, memory_mb=450.0,
                   logs=L("2026-12-05T10:00:00 INFO shopfront-api: cache: session cache grew to 300 MB",
                          "2026-12-05T10:00:05 WARNING shopfront-api: cache: session cache at 430 MB")),
        category="memory_exhaustion", action="restart_container", min_conf=0.6),
    "http_error_spike_upstream": dict(
        bad=sample(error_rate=0.5, availability=0.5,
                   logs=L("2026-12-05T10:00:00 ERROR shopfront-api: payments: upstream timeout after 2000 ms")),
        category="dependency_failure", action="restart_container", min_conf=0.5),
    "service_unavailable_crash": dict(
        bad=sample(health="down", health_detail=["health endpoint unreachable (ConnectError)"],
                   container_status="exited (1)", cpu_percent=None, memory_mb=None, memory_percent=None,
                   error_rate=1.0, availability=0.0,
                   logs=L("2026-12-05T10:00:00 CRITICAL shopfront-api: worker: unhandled MemoryError; process exiting")),
        category="service_crash", action="restart_container", min_conf=0.8),
    "memory_reported_by_app_health_only": dict(
        bad=sample(health="degraded", health_detail=["session cache at 86% of memory budget"]),
        category="memory_exhaustion", action="restart_container", max_conf=0.6),
    "latency_spike_pool_exhausted": dict(
        bad=sample(latency_p95_ms=950.0, health="degraded", health_detail=["request latency p95 950 ms exceeds SLO 200 ms"],
                   logs=L("2026-12-05T10:00:00 INFO shopfront-api: db: reconciliation job opened 10 long-lived transactions",
                          "2026-12-05T10:00:02 WARNING shopfront-api: db: connection pool exhausted (10/10 in use, 0 idle); "
                          "waited 830 ms for a connection")),
        category="latency_degradation", action="restart_container", min_conf=0.6),
    "bad_config": dict(
        bad=sample(error_rate=0.35, health="degraded", health_detail=["runtime config invalid"],
                   logs=L("2026-12-05T10:00:00 ERROR shopfront-api: config: invalid PAYMENTS_PROVIDER_URL")),
        category="configuration_fault", action="rollback_config", min_conf=0.6),
    # Cases where the honest answer is "not enough evidence": the engine must NOT invent a cause.
    "latency_only_no_logs": dict(
        bad=sample(latency_p95_ms=1200.0), category="unknown", action="manual_investigation", max_conf=0.35),
    "failed_health_check_only": dict(
        bad=sample(health="degraded", health_detail=["HTTP 503"]),
        category="unknown", action="manual_investigation", max_conf=0.35),
    "error_spike_without_logs": dict(
        bad=sample(error_rate=0.4, availability=0.6), category="unknown", action="manual_investigation", max_conf=0.45),
    "hung_process": dict(
        bad=sample(health="down", health_detail=["health endpoint unreachable (ReadTimeout)"], container_status="running"),
        category="service_crash", action="restart_container", max_conf=0.65),
}


@pytest.mark.parametrize("name", list(CASES))
def test_known_root_cause(client, name):
    case = CASES[name]
    push(client, sample(), 5)
    push(client, case["bad"], 4)
    iid = wait_for(lambda: next(iter(client.get("/api/incidents?status=active").json()["incidents"]), None))["id"]
    d = wait_for(lambda: (x := client.get(f"/api/incidents/{iid}").json())["diagnosis"] and x)["diagnosis"]
    assert d["root_cause_category"] == case["category"], d["probable_root_cause"]
    assert d["recommended_action"] == case["action"]
    conf = d["evaluation"]["adjusted_confidence"]
    assert conf >= case.get("min_conf", 0) and conf <= case.get("max_conf", 1)
    assert d["evidence"], "diagnosis must cite evidence"
    if case["category"] == "unknown":
        assert d["uncertainty_notes"], "an uncertain diagnosis must say why"


def test_audit_ip_is_taken_from_proxy_and_masked(client):
    client.post("/api/incidents/1/recover", headers={"X-Operator-Key": "bad",
                                                    "X-Forwarded-For": "6.6.6.6, 203.0.113.77"})
    actors = [e["actor"] for e in client.get("/api/audit", headers=OP).json()["entries"] if e["action"] == "operator_auth"]
    assert actors == ["ip:203.0.113.x"]  # proxy-appended address, last octet hidden; forged 6.6.6.6 ignored


def test_valid_operator_key_still_works_after_audit_changes(client):
    assert client.post("/api/auth/verify", headers=OP).status_code == 200


def test_SX016_edge_client_ip_header_wins_on_render(client, monkeypatch):
    # Render: XFF = "<forged>, <client>, <cloudflare edge>" + internal hop; only CF-Connecting-IP is reliable.
    from app.config import settings
    monkeypatch.setattr(settings, "client_ip_header", "cf-connecting-ip")
    client.post("/api/incidents/1/recover", headers={"X-Operator-Key": "bad", "CF-Connecting-IP": "198.51.100.23",
                                                    "X-Forwarded-For": "6.6.6.6, 198.51.100.23, 104.22.17.40, 10.21.1.5"})
    actors = [e["actor"] for e in client.get("/api/audit", headers=OP).json()["entries"] if e["action"] == "operator_auth"]
    assert actors == ["ip:198.51.100.x"]


def test_SX016_edge_header_is_ignored_when_not_configured(client, monkeypatch):
    # Without a trusted edge proxy, a client-sent CF-Connecting-IP must not be believed.
    from app.config import settings
    monkeypatch.setattr(settings, "client_ip_header", "")
    client.post("/api/incidents/1/recover", headers={"X-Operator-Key": "bad", "CF-Connecting-IP": "6.6.6.6"})
    actors = [e["actor"] for e in client.get("/api/audit", headers=OP).json()["entries"] if e["action"] == "operator_auth"]
    assert actors and "6.6.6" not in actors[0]
