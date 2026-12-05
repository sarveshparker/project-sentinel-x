"""The safety-critical path: approval, authorisation, execution, verification."""
from datetime import timedelta

from app.database import unit_of_work
from app.database.models import Verification
from app.monitoring.ingest import supervisor_tick
from tests.conftest import AGENT, OP, open_cpu_incident, push, sample, wait_for


def approve(c, iid, action="restart_container", key=OP):
    return c.post(f"/api/incidents/{iid}/approve", headers=key, json={"action": action, "operator": "tester"})


def claim(c):
    return c.post("/api/agent/jobs/claim?agent_id=test-agent", headers=AGENT).json()["jobs"]


def result(c, op_id, status="succeeded"):
    return c.post(f"/api/agent/jobs/{op_id}/result?agent_id=test-agent", headers=AGENT,
                  json={"status": status, "output": "restarted" if status == "succeeded" else None,
                        "error": None if status == "succeeded" else "docker error"})


def test_operator_endpoints_reject_missing_or_wrong_key(client):
    inc = open_cpu_incident(client)
    assert approve(client, inc["id"], key={}).status_code == 401
    assert approve(client, inc["id"], key={"X-Operator-Key": "nope"}).status_code == 401
    assert client.post("/api/demo/inject-failure", json={"scenario": "cpu_hog"}).status_code == 401
    audit = client.get("/api/audit", headers=OP).json()["entries"]
    assert any(a["outcome"] == "denied" and a["action"] == "operator_auth" for a in audit)


def test_recovery_without_approval_is_rejected(client):
    inc = open_cpu_incident(client)
    r = client.post(f"/api/incidents/{inc['id']}/recover", headers=OP, json={})
    assert r.status_code == 403
    assert claim(client) == []  # nothing was queued


def test_only_allowlisted_and_proposed_actions_can_be_approved(client):
    inc = open_cpu_incident(client)
    assert approve(client, inc["id"], "docker rm -f everything").status_code == 400
    assert approve(client, inc["id"], "rollback_config").status_code == 400  # not proposed for a CPU incident
    assert approve(client, inc["id"], "restart_container").status_code == 200


def test_full_recovery_with_verification(client):
    inc = open_cpu_incident(client)
    iid = inc["id"]
    assert approve(client, iid).status_code == 200
    r = client.post(f"/api/incidents/{iid}/recover", headers=OP, json={})
    assert r.status_code == 202
    # approval is single-use
    assert client.post(f"/api/incidents/{iid}/recover", headers=OP, json={}).status_code == 409

    jobs = claim(client)
    assert len(jobs) == 1
    assert jobs[0]["action"] == "restart_container" and jobs[0]["target"] == "sentinel-demo-app"
    assert result(client, jobs[0]["id"]).status_code == 200
    assert client.get(f"/api/incidents/{iid}").json()["status"] == "verifying"

    # still-unhealthy samples must NOT verify
    import time
    time.sleep(2.1)  # verification ignores samples from the first 2 s after the restart
    push(client, sample(cpu_percent=99.0), 3)
    assert client.get(f"/api/incidents/{iid}").json()["status"] == "verifying"
    # 5 healthy samples in a row → recovered
    push(client, sample(uptime_s=1.0), 5)
    d = client.get(f"/api/incidents/{iid}").json()
    assert d["status"] == "recovered" and d["recovery_status"] == "verified"
    v = d["verifications"][-1]
    assert v["status"] == "passed" and all(c["passed"] for c in v["checks"])
    assert v["before"]["cpu_percent"] == 99.0 and v["after"]["cpu_percent"] == 3.0
    assert d["recovery_duration_s"] is not None


def test_failed_execution_is_reported_and_reinvestigated(client):
    inc = open_cpu_incident(client)
    iid = inc["id"]
    approve(client, iid)
    client.post(f"/api/incidents/{iid}/recover", headers=OP, json={})
    job = claim(client)[0]
    result(client, job["id"], "failed")
    d = client.get(f"/api/incidents/{iid}").json()
    assert d["recovery_status"] == "execution_failed"
    # a new investigation runs and must not blindly repeat... it lands back in awaiting_approval
    d = wait_for(lambda: (x := client.get(f"/api/incidents/{iid}").json())["status"] == "awaiting_approval"
                 and len(x["diagnoses"]) == 2 and x)
    assert any(e["kind"] == "attempt" for e in d["evidence"])


def test_verification_timeout_marks_recovery_failed(client):
    inc = open_cpu_incident(client)
    iid = inc["id"]
    approve(client, iid)
    client.post(f"/api/incidents/{iid}/recover", headers=OP, json={})
    result(client, claim(client)[0]["id"])
    with unit_of_work() as db:  # pretend the verification window has elapsed
        v = db.query(Verification).filter_by(incident_id=iid).one()
        v.started_at = v.started_at - timedelta(seconds=600)
    assert iid in supervisor_tick()
    d = client.get(f"/api/incidents/{iid}").json()
    assert d["recovery_status"] == "verification_failed"
    assert d["verifications"][-1]["status"] == "failed"


def test_reject_records_decision(client):
    inc = open_cpu_incident(client)
    r = client.post(f"/api/incidents/{inc['id']}/reject", headers=OP, json={"operator": "tester", "reason": "not now"})
    assert r.status_code == 200
    d = client.get(f"/api/incidents/{inc['id']}").json()
    assert d["status"] == "rejected" and d["approvals"][-1]["decision"] == "rejected"


def test_inject_failure_queues_agent_job(client):
    r = client.post("/api/demo/inject-failure", headers=OP, json={"scenario": "cpu_hog"})
    assert r.status_code == 202
    jobs = claim(client)
    assert jobs[0]["action"] == "inject_failure" and jobs[0]["params"] == {"scenario": "cpu_hog"}
    assert client.post("/api/demo/inject-failure", headers=OP, json={"scenario": "rm -rf"}).status_code == 422
