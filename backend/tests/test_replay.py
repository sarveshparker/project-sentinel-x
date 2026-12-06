"""FIXORA phase 7: incident replay from recorded data only (stages, metrics archive, durations, audit access)."""
import time
from datetime import timedelta

from app.database import unit_of_work
from app.database.models import Incident, IncidentMetricArchive, MetricSample, RecoveryOperation
from app.incidents.service import now
from app.replay.service import STAGES, archive_due
from tests.conftest import OP, open_cpu_incident, push, sample, wait_for
from tests.test_recovery import approve, claim, result


def replay(c, iid):
    r = c.get(f"/api/incidents/{iid}/replay")
    assert r.status_code == 200, r.text
    return r.json()


def stage(rp, key):
    return next(s for s in rp["stages"] if s["key"] == key)


def age_baseline(iid):
    """The test pushes its healthy baseline a moment before the spike; in reality it is minutes. Move those samples
    one minute earlier so they fall in the baseline window (which ignores the last 15 s before detection)."""
    with unit_of_work() as db:
        det = db.get(Incident, iid).detected_at
        for s in db.query(MetricSample).filter(MetricSample.ts <= det):
            if s.data.get("cpu_percent") == 3.0:
                s.ts = s.ts - timedelta(seconds=60)


def recovered_incident(c):
    inc = open_cpu_incident(c)
    age_baseline(inc["id"])
    iid = inc["id"]
    approve(c, iid)
    c.post(f"/api/incidents/{iid}/recover", headers=OP, json={})
    result(c, claim(c)[0]["id"])
    with unit_of_work() as db:  # skip the 2 s settle time
        op = db.query(RecoveryOperation).filter_by(incident_id=iid).one()
        op.finished_at = op.finished_at - timedelta(seconds=3)
    push(c, sample(uptime_s=1.0), 5)
    assert c.get(f"/api/incidents/{iid}").json()["status"] == "recovered"
    return iid


def test_full_recovery_replays_all_eleven_stages_in_order(client):
    iid = recovered_incident(client)
    rp = replay(client, iid)
    assert [s["key"] for s in rp["stages"]] == [k for k, _ in STAGES]
    assert all(s["state"] == "recorded" for s in rp["stages"]), [(s["key"], s["state"]) for s in rp["stages"]]
    times = [s["at"] for s in rp["stages"]]
    assert times == sorted(times)  # chronological, from real timestamps
    assert "healthy samples" in stage(rp, "normal")["summary"]
    assert "CPU utilisation" in stage(rp, "metric_change")["summary"]
    assert stage(rp, "recommendation")["action"] == "restart_container"
    assert stage(rp, "approval")["approvals"][0]["decision"] == "approved"
    assert stage(rp, "verification")["verifications"][-1]["status"] == "passed"

    d = rp["durations"]
    inc = client.get(f"/api/incidents/{iid}").json()
    assert d["total_s"] == inc["recovery_duration_s"]
    assert d["detection_to_diagnosis_s"] is not None and d["approval_to_execution_s"] is not None
    ba = {r["metric"]: r for r in rp["before_after"]["rows"]}
    assert ba["cpu_percent"]["before"] == 99.0 and ba["cpu_percent"]["after"] == 3.0
    assert rp["metrics"]["source"].startswith("stored telemetry") and rp["metrics"]["points"]
    assert [e["ts"] for e in rp["events"]] == sorted(e["ts"] for e in rp["events"])
    assert {"detected", "diagnosis", "approved", "recovery_executed", "recovered"} <= {e["kind"] for e in rp["events"]}


def test_metric_change_ignores_an_earlier_isolated_blip(client):
    push(client, sample(error_rate=0.5), 1)  # one bad sample, then normal again: not the start of the incident
    push(client, sample(), 4)
    inc = open_cpu_incident(client)
    with unit_of_work() as db:
        blip = next(m.ts for m in db.query(MetricSample) if m.data.get("error_rate") == 0.5)
    mc = stage(replay(client, inc["id"]), "metric_change")
    assert mc["state"] == "recorded" and "CPU utilisation" in mc["summary"] and "error rate" not in mc["summary"]
    assert mc["at"] > blip.isoformat()


def test_auto_resolved_incident_marks_unused_stages_not_applicable(client):
    with unit_of_work() as db:
        inc = Incident(title="t", service="shopfront-api", severity="medium", status="auto_resolved",
                       signals=[], detected_at=now() - timedelta(minutes=2), resolved_at=now())
        db.add(inc)
        db.flush()
        iid = inc.id
    rp = replay(client, iid)
    for key in ("approval", "execution", "verification"):
        assert stage(rp, key)["state"] == "not_applicable"
    assert stage(rp, "root_cause")["state"] == "not_reached"
    assert stage(rp, "final")["state"] == "recorded"
    assert rp["before_after"] is None


def test_active_incident_is_not_finished(client):
    inc = open_cpu_incident(client)
    rp = replay(client, inc["id"])
    assert stage(rp, "approval")["state"] == "not_reached"
    assert stage(rp, "final")["state"] == "not_reached" and stage(rp, "final")["at"] is None
    assert rp["durations"]["total_s"] is None


def test_metric_window_is_archived_before_retention_deletes_it(client):
    inc = open_cpu_incident(client)
    age_baseline(inc["id"])
    shift = timedelta(minutes=115)  # pretend this happened 115 min ago; retention is 120 min
    with unit_of_work() as db:
        i = db.get(Incident, inc["id"])
        i.detected_at = i.detected_at - shift
        for s in db.query(MetricSample):
            s.ts = s.ts - shift
    with unit_of_work() as db:
        assert archive_due(db) == 1
        assert archive_due(db) == 0  # once per incident
    with unit_of_work() as db:
        db.query(MetricSample).delete()  # retention ran
        arch = db.get(IncidentMetricArchive, inc["id"])
        assert arch.samples >= 9 and arch.points
    rp = replay(client, inc["id"])
    assert rp["metrics"]["source"].startswith("archived") and rp["metrics"]["points"]
    assert stage(rp, "normal")["state"] == "recorded"
    assert max(p["cpu_percent"] for p in rp["metrics"]["points"]) == 99.0  # worst value per bucket is kept


def test_missing_samples_are_reported_not_invented(client):
    with unit_of_work() as db:
        inc = Incident(title="t", service="shopfront-api", severity="high", status="recovered", signals=[],
                       detected_at=now() - timedelta(hours=5), resolved_at=now() - timedelta(hours=5))
        db.add(inc)
        db.flush()
        iid = inc.id
    rp = replay(client, iid)
    assert rp["metrics"]["points"] == [] and rp["metrics"]["source"].startswith("unavailable")
    assert stage(rp, "normal")["state"] == "unavailable"
    assert stage(rp, "metric_change")["state"] == "unavailable"


def test_audit_events_need_the_operator_key(client):
    iid = recovered_incident(client)
    assert client.get(f"/api/incidents/{iid}/replay/audit").status_code == 401
    entries = client.get(f"/api/incidents/{iid}/replay/audit", headers=OP).json()["entries"]
    actions = [e["action"] for e in entries]
    assert {"approve", "recover", "dispatch", "execute"} <= set(actions)
    assert all(not e["actor"].startswith("ip:") for e in entries)
    assert "audit" not in replay(client, iid)  # the public replay carries no audit rows


def test_demo_control_before_detection_is_related(client):
    push(client, sample(), 5)
    assert client.post("/api/demo/inject-failure", headers=OP, json={"scenario": "cpu_hog"}).status_code == 202
    time.sleep(0.05)
    inc = open_cpu_incident(client)
    rp = replay(client, inc["id"])
    [ctl] = rp["relationships"]["demo_controls"]
    assert ctl["kind"] == "failure_injection" and ctl["before_detection_s"] >= 0
    assert any(e["source"] == "demo control" for e in rp["events"])


def test_unknown_incident(client):
    assert client.get("/api/incidents/999/replay").status_code == 404
    assert client.get("/api/incidents/abc/replay").status_code == 422
    wait_for(lambda: True)
