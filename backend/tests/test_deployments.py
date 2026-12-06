"""FIXORA phase 5: real releases, bad-deploy detection, approval-gated rollback verified by the running version."""
import importlib.util
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.database import unit_of_work
from app.database.models import Deployment, MetricSample, RecoveryOperation
from app.deployments.service import DEPLOYABLE, MIN_SAMPLES, judge
from app.incidents.service import now
from app.monitoring.ingest import supervisor_tick
from tests.conftest import AGENT, OP, push, sample, wait_for

ROOT = Path(__file__).resolve().parents[2]
BAD_LOG = {"ts": "t", "line": "ERROR shopfront-api: checkout: TypeError in apply_promotions(): 'NoneType' object is "
                              "not subscriptable (release v2, build 2026.12.2)"}


def claim(c):
    return c.post("/api/agent/jobs/claim?agent_id=test-agent", headers=AGENT).json()["jobs"]


def result(c, op_id, status="succeeded", output="ok", error=None):
    return c.post(f"/api/agent/jobs/{op_id}/result?agent_id=test-agent", headers=AGENT,
                  json={"status": status, "output": output, "error": error})


def deploy(c, version="v2", key=OP):
    return c.post("/api/deployments", headers=key, json={"version": version})


def deployed_v2(c):
    """v1 healthy baseline, then an operator deploys v2 and the agent reports success. Returns the deployment id."""
    push(c, sample(version="v1"), MIN_SAMPLES + 2)
    r = deploy(c)
    assert r.status_code == 202, r.text
    job = claim(c)[0]
    assert job["action"] == "deploy_version" and job["params"]["version"] == "v2" and job["params"]["from_version"] == "v1"
    assert result(c, job["id"], output="deployed v2: the app reports version v2").status_code == 200
    return r.json()["deployment"]["id"]


def age_windows(dep_id, bad_rows=None):
    """Move the deploy 80 s into the past so its check is due; v1 samples fall in the 'before' window. Optionally
    store bad v2 samples straight into history (inside the 'after' window) without passing the live detector."""
    with unit_of_work() as db:
        dep = db.get(Deployment, dep_id)
        op = db.get(RecoveryOperation, dep.operation_id)
        t = now()
        dep.deployed_at = t - timedelta(seconds=80)
        op.queued_at = op.dispatched_at = t - timedelta(seconds=85)
        for s in db.query(MetricSample).filter(MetricSample.service == "shopfront-api"):
            v = s.data.get("version")
            if v == "v1":
                s.ts = t - timedelta(seconds=100)
            elif v == "v2":
                s.ts = t - timedelta(seconds=40)
        for i in range(bad_rows or 0):
            db.add(MetricSample(service="shopfront-api", ts=t - timedelta(seconds=60 - i * 2),
                                data=sample(version="v2", error_rate=0.22, latency_p95_ms=430.0, availability=0.78)))


# ---------------------------------------------------------------- rules
def test_judge_rules():
    ok = {"samples": MIN_SAMPLES, "error_rate": 0.0, "latency_p95_ms": 12.0, "availability": 1.0}
    assert judge(ok, {**ok, "samples": MIN_SAMPLES - 1})[0] == "inconclusive"
    assert judge(ok, ok)[0] == "clean"
    assert judge(ok, {**ok, "error_rate": 0.04})[0] == "clean"  # +4 points: below the bar
    assert judge(ok, {**ok, "error_rate": 0.06})[0] == "regressed"
    assert judge(ok, {**ok, "latency_p95_ms": 150.0})[0] == "clean"  # 12.5x, but only +138 ms
    assert judge(ok, {**ok, "latency_p95_ms": 170.0})[0] == "regressed"
    assert judge(ok, {**ok, "availability": 0.89})[0] == "regressed"
    none = {"samples": MIN_SAMPLES, "error_rate": None, "latency_p95_ms": None, "availability": None}
    assert judge(none, none)[0] == "inconclusive"  # nothing to compare is never called clean


# ---------------------------------------------------------------- deploy guards
def test_deploy_guards(client):
    assert deploy(client, key={}).status_code == 401
    assert deploy(client, "v3").status_code == 422
    assert deploy(client).status_code == 409  # no telemetry yet: running version unknown
    push(client, sample(version="v1"))
    assert deploy(client, "v1").status_code == 409  # already running
    assert deploy(client).status_code == 202
    assert deploy(client, "v1").status_code == 409  # one operation at a time
    denied = [a for a in client.get("/api/audit", headers=OP).json()["entries"]
              if a["action"] == "deploy" and a["outcome"] == "denied"]
    assert len(denied) == 3
    body = client.get("/api/deployments").json()
    assert body["running_version"] == "v1" and body["deployable"] == list(DEPLOYABLE)
    assert body["in_flight"]["action"] == "deploy_version"
    assert body["deployments"][0]["check_status"] == "waiting" and body["deployments"][0]["deployed_at"] is None


def test_deploy_refused_while_an_incident_is_active(client):
    push(client, sample(version="v1"), 5)
    push(client, sample(version="v1", cpu_percent=99.0), 4)
    wait_for(lambda: client.get("/api/incidents?status=active").json()["incidents"])
    r = deploy(client)
    assert r.status_code == 409 and "approval" in r.json()["detail"]


def test_failed_deploy_is_not_counted(client):
    push(client, sample(version="v1"))
    deploy(client)
    job = claim(client)[0]
    result(client, job["id"], "failed", output=None, error="app reports v1, expected v2")
    d = client.get("/api/deployments").json()["deployments"][0]
    assert d["check_status"] == "not_deployed" and d["deployed_at"] is None
    assert d["operation"]["error"] == "app reports v1, expected v2"
    assert supervisor_tick() == []  # no regression check for a deploy that did not happen


def test_clean_deploy_becomes_last_known_good(client):
    dep_id = deployed_v2(client)
    push(client, sample(version="v2"), MIN_SAMPLES + 2)
    age_windows(dep_id)
    supervisor_tick()
    body = client.get("/api/deployments").json()
    assert body["deployments"][0]["check_status"] == "clean"
    assert body["last_known_good"] == {"version": "v2", "deployment_id": dep_id, "evidence": "clean"}
    assert client.get("/api/incidents?status=active").json()["incidents"] == []


# ---------------------------------------------------------------- bad deploy → incident → approved rollback
def test_bad_deploy_detected_by_live_metrics_recommends_rollback(client):
    dep_id = deployed_v2(client)
    push(client, sample(version="v2", error_rate=0.22, latency_p95_ms=430.0, availability=0.78, logs=[BAD_LOG]), 5)
    inc = wait_for(lambda: (x := client.get("/api/incidents?status=active").json()["incidents"]) and x[0])
    d = wait_for(lambda: (x := client.get(f"/api/incidents/{inc['id']}").json())["status"] == "awaiting_approval" and x)
    diag = d["diagnoses"][-1]
    assert diag["root_cause_category"] == "deployment_regression"
    assert diag["recommended_action"] == "rollback_deployment" and "restart_container" in diag["alternative_actions"]
    assert any(e["kind"] == "deployment" for e in d["evidence"])

    push(client, sample(version="v2", error_rate=0.22, latency_p95_ms=430.0, availability=0.78), 6)
    age_windows(dep_id)
    supervisor_tick()
    dep = client.get("/api/deployments").json()["deployments"][0]
    assert dep["check_status"] == "regressed" and dep["incident"]["id"] == inc["id"]
    assert {r["metric"] for r in dep["comparison"]["rules"] if r["regressed"]} >= {"error_rate", "latency_p95_ms"}
    d = client.get(f"/api/incidents/{inc['id']}").json()
    assert any(s["metric"] == "deployment" for s in d["signals"])


def test_regression_check_opens_incident_and_rollback_is_verified_by_version(client):
    dep_id = deployed_v2(client)
    push(client, sample(version="v2"))  # the app is up on v2; the bad samples go straight to history
    age_windows(dep_id, bad_rows=MIN_SAMPLES + 2)
    supervisor_tick()
    inc = wait_for(lambda: (x := client.get("/api/incidents?status=active").json()["incidents"]) and x[0])
    assert inc["title"].startswith("Regression after a deployment")
    d = wait_for(lambda: (x := client.get(f"/api/incidents/{inc['id']}").json())["status"] == "awaiting_approval" and x)
    assert d["diagnoses"][-1]["recommended_action"] == "rollback_deployment"
    iid = inc["id"]

    # the frontend cannot roll back on its own: approval first, and only the proposed action
    assert client.post(f"/api/incidents/{iid}/recover", headers=OP, json={}).status_code == 403
    assert client.post(f"/api/incidents/{iid}/approve", headers=OP,
                       json={"action": "rollback_deployment", "operator": "tester"}).status_code == 200
    assert client.post(f"/api/incidents/{iid}/recover", headers=OP, json={}).status_code == 202
    job = claim(client)[0]
    assert job["action"] == "rollback_deployment" and job["target"] == "sentinel-demo-app"
    assert job["params"] == {"version": "v1", "from_version": "v2", "deployment_id": dep_id}
    result(client, job["id"], output="rolled back to v1: the app reports version v1")
    with unit_of_work() as db:  # skip the 2 s settle time instead of sleeping
        op = db.get(RecoveryOperation, job["id"])
        op.finished_at = op.finished_at - timedelta(seconds=3)

    # healthy metrics but still the old release: NOT recovered
    push(client, sample(version="v2", uptime_s=1.0), 6)
    d = client.get(f"/api/incidents/{iid}").json()
    assert d["status"] == "verifying"
    check = next(c for c in d["verifications"][-1]["checks"] if c["name"] == "Running release")
    assert check == {"name": "Running release", "expected": "v1", "observed": "v2", "passed": False}

    push(client, sample(version="v1", uptime_s=1.0), 5)
    d = client.get(f"/api/incidents/{iid}").json()
    assert d["status"] == "recovered" and all(c["passed"] for c in d["verifications"][-1]["checks"])
    body = client.get("/api/deployments").json()
    rb = body["deployments"][0]
    assert rb["kind"] == "rollback" and rb["version"] == "v1" and rb["check_status"] == "verified"
    assert body["last_known_good"]["version"] == "v1"
    assert body["rollback_target"] is None  # v1 is the result of a rollback; nothing older is recorded


def test_rollback_without_a_target_is_refused_and_keeps_the_approval(client):
    dep_id = deployed_v2(client)
    push(client, sample(version="v2"))
    age_windows(dep_id, bad_rows=MIN_SAMPLES + 2)
    supervisor_tick()
    inc = wait_for(lambda: (x := client.get("/api/incidents?status=active").json()["incidents"]) and x[0])
    wait_for(lambda: client.get(f"/api/incidents/{inc['id']}").json()["status"] == "awaiting_approval")
    client.post(f"/api/incidents/{inc['id']}/approve", headers=OP,
                json={"action": "rollback_deployment", "operator": "tester"})
    push(client, sample(version="v1"))  # the running release changed underneath: v2 is no longer what runs
    r = client.post(f"/api/incidents/{inc['id']}/recover", headers=OP, json={})
    assert r.status_code == 409 and "rollback is not possible" in r.json()["detail"]
    assert claim(client) == []
    with unit_of_work() as db:
        assert db.query(RecoveryOperation).filter_by(incident_id=inc["id"]).count() == 0


# ---------------------------------------------------------------- the demo app's releases
@pytest.fixture()
def demo_app(monkeypatch):
    monkeypatch.setenv("DATA_DIR", tempfile.mkdtemp(prefix="demo-data-"))
    monkeypatch.setenv("CHAOS_TOKEN", "test-chaos")

    from prometheus_client import REGISTRY
    added: list = []

    def forget_metrics():  # each load is a fresh process in reality; the test shares one metrics registry
        for c in added:
            REGISTRY.unregister(c)
        added.clear()

    def load():
        forget_metrics()
        known = set(REGISTRY._collector_to_names)
        spec = importlib.util.spec_from_file_location(f"demo_app_{os.urandom(4).hex()}", ROOT / "demo-app" / "main.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        added.extend(set(REGISTRY._collector_to_names) - known)
        return mod
    yield load
    forget_metrics()


def test_demo_app_release_switch_takes_effect_on_restart(demo_app):
    mod = demo_app()
    assert set(mod.RELEASES) == set(DEPLOYABLE)
    c = TestClient(mod.app)
    assert c.get("/version").json()["version"] == "v1"
    assert c.post("/admin/release", json={"version": "v2"}).status_code == 401
    assert c.post("/admin/release", json={"version": "v9"}, headers={"X-Chaos-Token": "test-chaos"}).status_code == 422
    r = c.post("/admin/release", json={"version": "v2"}, headers={"X-Chaos-Token": "test-chaos"})
    assert r.json() == {"staged": "v2", "running": "v1"}
    v = c.get("/version").json()
    assert (v["version"], v["staged"]) == ("v1", "v2")  # not live until a restart
    restarted = TestClient(demo_app().app)  # same DATA_DIR → a restart
    assert restarted.get("/version").json()["version"] == "v2"
    assert restarted.get("/health").json()["version"] == "v2"
