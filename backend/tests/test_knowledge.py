"""FIXORA phase 9: operational knowledge. Records, search, similarity, failure patterns, suggestions re-checked
against current conditions and policy, runbooks, the investigation evidence, the API and the Copilot tools.
Incidents are seeded directly so every outcome is known."""
import re
import time
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.ai.evidence import build_bundle
from app.ai.schema import ALL_ACTIONS, Category
from app.anomaly.detector import detector
from app.copilot.deterministic import compose, plan
from app.copilot.tools import TOOLS, run_tool
from app.database import engine, init_db, unit_of_work
from app.database.models import (
    Approval,
    AuditLog,
    Base,
    Diagnosis,
    Incident,
    RecoveryOperation,
    Verification,
)
from app.incidents.service import now
from app.knowledge import service as kn
from app.knowledge.runbooks import RUNBOOKS, all_runbooks
from app.monitoring.store import live
from app.recovery.service import APPROVABLE_STATUSES

SVC = "shopfront-api"


@pytest.fixture()
def db_only():
    Base.metadata.drop_all(engine)
    init_db()
    live.reset()
    detector.reset()
    yield
    live.reset()


def make(title, category, signals, status, *, action=None, executed=True, verification=None, version=None,
         rec=None, alts=(), cause=None, service=SVC, hours_ago=1.0, reason=None):
    with unit_of_work() as db:
        inc = Incident(title=title, service=service, severity="high", status=status, root_cause=cause,
                       root_cause_category=category, detected_at=now() - timedelta(hours=hours_ago),
                       signals=[{"metric": m, "kind": "threshold", "message": f"{m} over threshold", "value": 1}
                                for m in signals])
        db.add(inc)
        db.flush()
        if rec:
            db.add(Diagnosis(incident_id=inc.id, engine="rule-based", payload={
                "summary": title, "probable_root_cause": cause or title, "root_cause_category": category,
                "recommended_action": rec, "alternative_actions": list(alts), "confidence": 0.7}))
        if action:
            op = RecoveryOperation(incident_id=inc.id, action=action, target="demo", requested_by="op",
                                   status="succeeded" if executed else "timed_out",
                                   dispatched_at=now() if executed else None, queued_at=now(),
                                   before_metrics={"version": version} if version else {})
            db.add(op)
            db.flush()
            if verification:
                db.add(Verification(incident_id=inc.id, operation_id=op.id, status=verification, reason=reason,
                                    after={"version": version} if version else {}))
        return inc.id


def agent_online():
    live.agent.last_seen = time.time()


def view(inc_id):
    with unit_of_work() as db:
        return kn.similar_view(db, db.get(Incident, inc_id))


def suggestion(v, action):
    return next(s for s in v["suggestions"] if s["action"] == action)


def check(s, name):
    return next(c for c in s["checks"] if c["name"] == name)


# ---------------------------------------------------------------- text, runbooks, policy constants
def test_tokens_drop_question_words_and_fold_plurals():
    assert kn.tokens("What fixed the memory leaks before?") == ["memory", "leak"]
    assert kn.tokens("rollback_config failures") == ["rollback", "config", "failure"]
    assert kn.tokens("Has this happened before?") == []


def test_every_category_has_a_runbook_with_only_allowlisted_actions_and_no_commands():
    assert set(RUNBOOKS) == set(Category.__args__)
    shell = re.compile(r"docker|kubectl|sudo|systemctl|\bkill\b|\brm\b|`|\$\(|&&|\|\s*sh\b|curl|ssh", re.I)
    for rb in all_runbooks():
        assert rb["version"] and rb["title"] and rb["symptoms"] and rb["checks"] and rb["verification"]
        assert {a["action"] for a in rb["actions"]} <= set(ALL_ACTIONS)
        texts = [rb["title"], *rb["symptoms"], *rb["checks"], *rb["verification"], *rb["cautions"],
                 *(t for a in rb["actions"] for t in (a["when"], a["why"]))]
        assert not [t for t in texts if shell.search(t)], rb["category"]


def test_approvable_statuses_match_the_recovery_policy():
    assert kn.APPROVABLE == APPROVABLE_STATUSES


# ---------------------------------------------------------------- what counts as a success
def test_only_a_passed_verification_counts_as_a_successful_recovery(db_only):
    ok = make("Memory pressure", "memory_exhaustion", ["memory_percent"], "recovered",
              action="restart_container", verification="passed", rec="restart_container")
    bad = make("Memory pressure", "memory_exhaustion", ["memory_percent"], "recovery_failed",
               action="restart_container", verification="failed", reason="memory still high",
               rec="restart_container")
    never = make("Memory pressure", "memory_exhaustion", ["memory_percent"], "awaiting_approval",
                 action="restart_container", executed=False, rec="restart_container")
    with unit_of_work() as db:
        recs = {r["id"]: r for r in kn.recent_records(db)}
        o = kn.overview(db)
    assert recs[ok]["outcome"] == "verified_recovery" and recs[ok]["verified_action"] == "restart_container"
    assert recs[bad]["outcome"] == "active" and recs[bad]["verified_action"] is None
    assert recs[never]["attempts"][0]["executed"] is False
    mem = next(p for p in o["patterns"] if p["category"] == "memory_exhaustion")
    assert mem["count"] == 3 and mem["actions"] == [
        {"action": "restart_container", "label": "Restart the service", "verified": 1, "failed": 1}]  # never-run ignored
    assert o["totals"]["verified_recoveries"] == 1 and o["totals"]["actions_run"] == 2


def test_repeated_pattern_is_flagged_from_the_last_7_days(db_only):
    for h in (1, 2, 3):
        make("CPU saturation", "cpu_saturation", ["cpu_percent"], "auto_resolved", hours_ago=h)
    make("CPU saturation", "cpu_saturation", ["cpu_percent"], "auto_resolved", hours_ago=24 * 9)
    with unit_of_work() as db:
        cpu = next(p for p in kn.overview(db)["patterns"] if p["category"] == "cpu_saturation")
    assert (cpu["count"], cpu["last_7_days"], cpu["repeated"]) == (4, 3, True)


# ---------------------------------------------------------------- search
def test_search_ranks_by_matched_words_and_explains_the_match(db_only):
    cfg = make("Elevated error rate", "configuration_fault", ["error_rate"], "recovered",
               action="rollback_config", verification="passed", rec="rollback_config",
               cause="An invalid payments provider URL in the runtime configuration")
    make("Memory pressure", "memory_exhaustion", ["memory_percent"], "recovered",
         action="restart_container", verification="passed", cause="Unbounded cache growth")
    with unit_of_work() as db:
        r = kn.search(db, "payments configuration")
        assert r["incidents"][0]["id"] == cfg and set(r["incidents"][0]["matched"]) == {"payment", "configuration"}
        assert r["incident_total"] == 1
        assert r["runbooks"][0]["category"] == "configuration_fault"
        assert kn.search(db, f"INC-{cfg:04d}")["incidents"][0]["matched"] == ["code"]
        assert kn.search(db, "memory leak")["incidents"][0]["category"] == "memory_exhaustion"
        assert kn.search(db, "kubernetes")["incidents"] == []


# ---------------------------------------------------------------- similarity
def test_similarity_score_is_the_sum_of_explained_factors(db_only):
    a = make("Memory pressure", "memory_exhaustion", ["memory_percent"], "recovered",
             action="restart_container", verification="passed", cause="cache growth leak")
    b = make("Memory pressure", "memory_exhaustion", ["memory_percent"], "awaiting_approval",
             rec="restart_container", cause="cache growth leak")
    c = make("Elevated error rate", "dependency_failure", ["error_rate"], "recovered",
             action="restart_container", verification="passed", cause="upstream timeout")
    v = view(b)
    sims = {s["id"]: s["similarity"] for s in v["similar"]}
    assert sims[a]["score"] == 100 and sims[a]["level"] == "strong"
    assert sims[a]["score"] == sum(f["points"] for f in sims[a]["factors"])
    assert c not in sims  # same service only: 10 < the 25 shown from


# ---------------------------------------------------------------- suggestions, re-checked against now
def test_past_success_is_eligible_only_when_policy_and_conditions_allow_it(db_only):
    agent_online()
    make("Memory pressure", "memory_exhaustion", ["memory_percent"], "recovered",
         action="restart_container", verification="passed", cause="cache growth")
    cur = make("Memory pressure", "memory_exhaustion", ["memory_percent"], "awaiting_approval",
               rec="restart_container", alts=("monitor_only",), cause="cache growth")
    s = suggestion(view(cur), "restart_container")
    assert s["state"] == "eligible" and s["state_label"] == "Can be proposed for approval"
    assert len(s["verified"]) == 1 and s["verified"][0]["similarity"] == 100
    assert check(s, "Human approval")["result"] == "info"  # never auto-approved
    assert suggestion(view(cur), "monitor_only")["state"] == "manual"


def test_suggestion_not_proposed_by_the_current_diagnosis_is_blocked(db_only):
    agent_online()
    make("Elevated error rate", "configuration_fault", ["error_rate"], "recovered",
         action="rollback_config", verification="passed", cause="invalid configuration value")
    cur = make("Elevated error rate", "configuration_fault", ["error_rate"], "awaiting_approval",
               rec="restart_container", cause="invalid configuration value")
    s = suggestion(view(cur), "rollback_config")
    assert s["state"] == "blocked" and check(s, "Proposed by the current diagnosis")["result"] == "fail"


def test_suggestions_while_investigating_or_recovering_are_blocked_and_resolved_ones_not_needed(db_only):
    agent_online()
    make("Memory pressure", "memory_exhaustion", ["memory_percent"], "recovered",
         action="restart_container", verification="passed")
    for status in ("investigating", "verifying"):
        cur = make("Memory pressure", "memory_exhaustion", ["memory_percent"], status, rec="restart_container")
        s = suggestion(view(cur), "restart_container")
        assert s["state"] == "blocked" and check(s, "Waiting for a decision")["result"] == "fail"
    done = make("Memory pressure", "memory_exhaustion", ["memory_percent"], "recovered",
                action="restart_container", verification="passed", rec="restart_container")
    assert {s["state"] for s in view(done)["suggestions"]} == {"not_needed"}


def test_cautions_for_failed_here_other_category_other_release_and_offline_agent(db_only):
    live.latest[SVC] = {"ts": time.time(), "version": "v2"}
    make("CPU saturation", "cpu_saturation", ["cpu_percent", "latency_p95_ms"], "recovered",
         action="restart_container", verification="passed", version="v1", cause="runaway batch workload")
    cur = make("CPU saturation", "latency_degradation", ["cpu_percent", "latency_p95_ms"], "recovery_failed",
               rec="restart_container", action="restart_container", verification="failed",
               reason="latency still high", cause="runaway batch workload")
    s = suggestion(view(cur), "restart_container")
    assert s["state"] == "caution"
    assert check(s, "Not already failed here")["result"] == "warn"
    assert "latency still high" in check(s, "Not already failed here")["detail"]
    assert check(s, "Same kind of failure")["result"] == "warn"
    assert check(s, "Same release")["result"] == "warn" and "v2 is running now" in check(s, "Same release")["detail"]
    assert check(s, "Recovery agent connected")["result"] == "warn"


def test_release_rollback_is_blocked_without_a_known_previous_release(db_only):
    agent_online()
    cur = make("Elevated error rate", "deployment_regression", ["error_rate", "deployment"], "awaiting_approval",
               rec="rollback_deployment")
    s = suggestion(view(cur), "rollback_deployment")  # from the runbook
    assert s["runbook"] and s["state"] == "blocked"
    assert "running version is unknown" in check(s, "Previous release known")["detail"]
    assert check(s, "Track record")["result"] == "info"


def test_knowledge_reads_never_write(client):
    make("Memory pressure", "memory_exhaustion", ["memory_percent"], "recovered",
         action="restart_container", verification="passed")
    cur = make("Memory pressure", "memory_exhaustion", ["memory_percent"], "awaiting_approval", rec="restart_container")

    def counts():
        with unit_of_work() as db:
            return [db.scalar(select(func.count()).select_from(m)) for m in
                    (Approval, RecoveryOperation, Verification, AuditLog, Incident)]

    before = counts()
    for path in ("/api/knowledge", f"/api/knowledge/similar/{cur}", "/api/knowledge/search?q=memory",
                 "/api/knowledge/runbooks", "/api/knowledge/runbooks/memory_exhaustion"):
        assert client.get(path).status_code == 200, path
    assert counts() == before
    for path in (f"/api/knowledge/similar/{cur}", "/api/knowledge/search?q=x", "/api/knowledge"):
        assert client.post(path, json={}).status_code == 405


# ---------------------------------------------------------------- API
def test_api_validation_and_shapes(client):
    assert client.get("/api/knowledge/search?q=").status_code == 422
    assert client.get("/api/knowledge/search", params={"q": "x" * 201}).status_code == 422
    assert client.get("/api/knowledge/similar/999").status_code == 404
    assert client.get("/api/knowledge/runbooks/not_a_category").status_code == 404
    rb = client.get("/api/knowledge/runbooks").json()
    assert rb["version"] and len(rb["runbooks"]) == len(Category.__args__)
    o = client.get("/api/knowledge").json()
    assert o["totals"]["incidents"] == 0 and o["patterns"] == [] and "caveat" in o["method"]


# ---------------------------------------------------------------- investigation evidence
def test_investigation_history_uses_similarity_and_only_verified_successes(db_only):
    make("Memory pressure", "memory_exhaustion", ["memory_percent"], "recovered",
         action="restart_container", verification="passed", cause="cache growth")
    make("Memory pressure", "memory_exhaustion", ["memory_percent"], "auto_resolved",
         action="restart_container", verification="failed", reason="memory still high", cause="cache growth")
    make("Elevated error rate", "dependency_failure", ["error_rate"], "recovered",
         action="restart_container", verification="passed")
    cur = make("Memory pressure", None, ["memory_percent"], "investigating")
    later = make("Memory pressure", "memory_exhaustion", ["memory_percent"], "recovered",
                 action="restart_container", verification="passed")
    with unit_of_work() as db:
        b = build_bundle(db, db.get(Incident, cur))
    hist = [i for i in b.items if i["kind"] == "history"]
    assert sorted(h["data"]["incident"] for h in hist) == ["INC-0001", "INC-0002"]  # similar AND earlier only
    assert f"INC-{later:04d}" not in str(hist)
    first, second = sorted(hist, key=lambda h: h["data"]["incident"])
    assert first["data"]["action"] == "restart_container" and "verification passed" in first["content"]
    assert second["data"]["action"] is None and second["data"]["failed_actions"] == ["restart_container"]
    assert all("not proof" in h["content"] for h in hist)
    assert all("before this incident was diagnosed" in h["content"] for h in hist)


# ---------------------------------------------------------------- Copilot
def test_copilot_knowledge_tools_are_read_only_and_routed(db_only):
    agent_online()
    make("Memory pressure", "memory_exhaustion", ["memory_percent"], "recovered",
         action="restart_container", verification="passed", cause="cache growth")
    cur = make("Memory pressure", "memory_exhaustion", ["memory_percent"], "awaiting_approval",
               rec="restart_container", cause="cache growth")
    assert {"search_knowledge", "get_similar_incidents"} <= set(TOOLS)
    assert ("get_similar_incidents", {"incident_id": cur}) in plan(f"Has INC-{cur:04d} happened before?")
    assert plan("Is there a runbook for memory leaks?")[0][0] == "search_knowledge"

    with unit_of_work() as db:
        generic = run_tool(db, "search_knowledge", {"query": "What has fixed incidents like these before?"})
        assert generic[0].kind == "knowledge_patterns"
        sim = run_tool(db, "get_similar_incidents", {"incident_id": cur})
    items = [{"ref": "C1", "kind": generic[0].kind, "data": generic[0].data},
             {"ref": "C2", "kind": sim[0].kind, "data": sim[0].data}]
    text = compose("What fixed this before?", items, [])
    assert "restart_container: verified 1, failed 0" in text
    assert "not proof" in text and "restart_container: **Can be proposed for approval**" in text
    with unit_of_work() as db, pytest.raises(Exception):
        run_tool(db, "get_similar_incidents", {"incident_id": "1; DROP"})


def test_unverified_or_never_run_attempts_are_not_evidence_for_a_suggestion(db_only):
    agent_online()
    make("Memory pressure", "memory_exhaustion", ["memory_percent"], "auto_resolved",
         action="restart_container", verification=None)  # ran, never verified
    make("Memory pressure", "memory_exhaustion", ["memory_percent"], "auto_resolved",
         action="restart_container", executed=False, verification="failed")  # never ran
    cur = make("Memory pressure", "memory_exhaustion", ["memory_percent"], "awaiting_approval", rec="restart_container")
    s = suggestion(view(cur), "restart_container")
    assert s["verified"] == [] and s["failed"] == []
    assert s["evidence"] == "No verified success on a similar incident."
