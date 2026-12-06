"""Deployments, bad-deploy detection and the rollback target (FIXORA phase 5).

A deploy is a demo control: an operator picks one of the releases built into the demo app (v1, v2); the local agent
stages it, restarts the app and only reports success when the app itself says it is running that release.

About 70 s after a deploy, the regression check compares the service before and after, using stored telemetry that
carries the release the app reported (nothing estimated):
    before  the 120 s before the deploy was requested, samples from the previous release
    after   10 s to 70 s after the deploy finished, samples from the new release
    regressed if any of:  error rate rose by >= 5 points and is >= 5%;  p95 latency >= 1.5x and >= +150 ms;
                          availability fell by >= 10 points
    inconclusive if either side has fewer than 10 samples
A regression opens (or is added to) an incident, which is then diagnosed. Rolling back is an incident recovery
action (`rollback_deployment`) and needs the normal human approval; it is only "recovered" once verification sees the
app report the previous release and healthy metrics.
"""
from __future__ import annotations

import time
from datetime import timedelta
from statistics import mean, median
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import aware
from app.database.models import Deployment, Incident, MetricSample, RecoveryOperation, Verification
from app.incidents.service import active_incident, audit, iso, latest_diagnosis, now, open_or_correlate, timeline
from app.monitoring.store import live

DEPLOYABLE = ("v1", "v2")  # the releases in demo-app/main.py RELEASES and agent ALLOWED_VERSIONS (a test keeps them equal)
INFLIGHT = ("queued", "dispatched")
FRESH_S = 15  # telemetry older than this does not tell us what is running
BEFORE_WINDOW_S = 120
SETTLE_S = 10
AFTER_WINDOW_S = 60
MIN_SAMPLES = 10
RECENT_DEPLOY_S = 600  # a deploy up to 10 min before an incident is attached to it as evidence

RULES = [
    {"metric": "error_rate", "rule": "error rate rose by at least 5 points and is at least 5%"},
    {"metric": "latency_p95_ms", "rule": "p95 latency is at least 1.5x and at least 150 ms higher"},
    {"metric": "availability", "rule": "availability fell by at least 10 points"},
]


# ---------------------------------------------------------------- what is running
def running_version(service: str) -> str | None:
    """The release the service itself reports in its latest fresh telemetry, else None (never assumed)."""
    s = live.latest.get(service)
    if not s or time.time() - s.get("ts", 0) > FRESH_S:
        return None
    return s.get("version")


def _succeeded(db: Session, service: str):
    return (select(Deployment).join(RecoveryOperation, RecoveryOperation.id == Deployment.operation_id)
            .where(Deployment.service == service, RecoveryOperation.status == "succeeded")
            .order_by(Deployment.id.desc()))


def rollback_target(db: Session, service: str) -> tuple[Deployment | None, str | None, str]:
    """(deployment that put the current release in place, version to roll back to, reason when there is none)."""
    cur = running_version(service)
    if cur is None:
        return None, None, "the running version is unknown (no fresh telemetry from the agent)"
    dep = db.scalars(_succeeded(db, service)).first()
    if dep is None or dep.version != cur:
        return None, None, f"no recorded deployment put {cur} in place, so there is no known previous version"
    if dep.kind != "deploy":
        return None, None, f"{cur} is already the result of a rollback (deployment #{dep.id})"
    if not dep.previous_version or dep.previous_version == cur:
        return None, None, "the version before this deployment is not recorded"
    return dep, dep.previous_version, ""


def _status_of(db: Session, dep: Deployment, op: RecoveryOperation) -> str:
    if dep.kind == "deploy":
        return dep.check_status
    ver = db.scalars(select(Verification).where(Verification.operation_id == op.id)).first()
    if ver:
        return {"running": "verifying", "passed": "verified", "failed": "verification_failed"}[ver.status]
    return "not_deployed" if op.status in ("failed", "timed_out") else "waiting"


def last_known_good(db: Session, service: str) -> dict | None:
    """Newest release that was shown to be good: a deploy whose regression check was clean, or a verified rollback."""
    for dep in db.scalars(_succeeded(db, service).limit(50)):
        op = db.get(RecoveryOperation, dep.operation_id)
        status = _status_of(db, dep, op)
        if status in ("clean", "verified"):
            return {"version": dep.version, "deployment_id": dep.id, "evidence": status}
    return None


# ---------------------------------------------------------------- serialisation
def serialize(db: Session, dep: Deployment) -> dict[str, Any]:
    op = db.get(RecoveryOperation, dep.operation_id)
    inc = db.get(Incident, dep.incident_id) if dep.incident_id else None
    return {
        "id": dep.id, "service": dep.service, "kind": dep.kind, "version": dep.version,
        "previous_version": dep.previous_version, "requested_by": dep.requested_by, "note": dep.note,
        "created_at": iso(dep.created_at), "deployed_at": iso(dep.deployed_at),
        "operation": {"id": op.id, "action": op.action, "status": op.status, "output": op.output, "error": op.error},
        "check_status": _status_of(db, dep, op), "comparison": dep.comparison or None,
        "incident": {"id": inc.id, "code": inc.code, "status": inc.status} if inc else None,
    }


def overview(db: Session, limit: int = 20) -> dict[str, Any]:
    service = settings.demo_service
    rows = db.scalars(select(Deployment).where(Deployment.service == service)
                      .order_by(Deployment.id.desc()).limit(limit)).all()
    _dep, target, reason = rollback_target(db, service)
    busy = db.scalars(select(RecoveryOperation).where(RecoveryOperation.status.in_(INFLIGHT))
                      .order_by(RecoveryOperation.id)).first()
    inc = active_incident(db, service)
    return {
        "service": service, "running_version": running_version(service), "deployable": list(DEPLOYABLE),
        "last_known_good": last_known_good(db, service),
        "rollback_target": target, "rollback_unavailable_reason": reason or None,
        "in_flight": {"id": busy.id, "action": busy.action, "status": busy.status} if busy else None,
        "active_incident": {"id": inc.id, "code": inc.code, "status": inc.status} if inc else None,
        "agent_online": live.agent.online,
        "check": {"before_window_s": BEFORE_WINDOW_S, "settle_s": SETTLE_S, "after_window_s": AFTER_WINDOW_S,
                  "min_samples": MIN_SAMPLES, "rules": RULES},
        "deployments": [serialize(db, d) for d in rows],
    }


# ---------------------------------------------------------------- deploy (demo control)
def queue_deploy(db: Session, version: str, note: str | None, operator: str) -> tuple[RecoveryOperation, Deployment]:
    service = settings.demo_service
    target = f"{service}:{version}"

    def deny(code: int, why: str):
        audit(db, operator, "deploy", target, "denied", why)
        raise HTTPException(code, why)

    if version not in DEPLOYABLE:
        deny(400, f"unknown version; deployable: {', '.join(DEPLOYABLE)}")
    busy = db.scalars(select(RecoveryOperation).where(RecoveryOperation.status.in_(INFLIGHT))).first()
    if busy:
        deny(409, f"operation #{busy.id} ({busy.action}) is still in progress; wait for it to finish")
    inc = active_incident(db, service)
    if inc:
        # A deploy must not become a way around the approval workflow for an open incident.
        deny(409, f"{inc.code} is active on {service}; resolve it first (a rollback goes through its approval)")
    cur = running_version(service)
    if cur is None:
        deny(409, "the running version is unknown: the agent must be online and reporting before a deploy")
    if cur == version:
        deny(409, f"{version} is already running")

    before = {k: v for k, v in (live.latest.get(service) or {}).items() if k not in ("logs", "components")}
    op = RecoveryOperation(incident_id=None, action="deploy_version", target=settings.demo_container,
                           params={"version": version, "from_version": cur}, requested_by=operator,
                           before_metrics=before)
    db.add(op)
    db.flush()
    dep = Deployment(service=service, kind="deploy", version=version, previous_version=cur, operation_id=op.id,
                     requested_by=operator, note=note, check_status="waiting")
    db.add(dep)
    db.flush()
    op.params = {**op.params, "deployment_id": dep.id}
    timeline(db, None, "deployment", "operator",
             f"{operator} requested deployment #{dep.id}: {service} {cur} → {version} (demo control)",
             operation_id=op.id, deployment_id=dep.id)
    audit(db, operator, "deploy", target, "allowed", f"deployment #{dep.id} via operation #{op.id}")
    return op, dep


def queue_rollback(db: Session, inc: Incident, op: RecoveryOperation, operator: str) -> Deployment:
    """Called by recovery.request_recovery for an approved rollback_deployment. Raises 409 when there is no target."""
    dep, target, reason = rollback_target(db, inc.service)
    if target is None:
        raise HTTPException(409, f"rollback is not possible: {reason}")
    op.params = {"version": target, "from_version": dep.version, "deployment_id": dep.id}
    rb = Deployment(service=inc.service, kind="rollback", version=target, previous_version=dep.version,
                    operation_id=op.id, incident_id=inc.id, requested_by=operator,
                    note=f"rollback of deployment #{dep.id} for {inc.code}", check_status="waiting")
    db.add(rb)
    db.flush()
    return rb


def on_operation_finished(db: Session, op: RecoveryOperation) -> Deployment | None:
    """Record the outcome of a deploy/rollback operation (succeeded, failed or timed out)."""
    dep = db.scalars(select(Deployment).where(Deployment.operation_id == op.id)).first()
    if dep is None:
        return None
    if op.status == "succeeded":
        dep.deployed_at = op.finished_at or now()
    elif dep.kind == "deploy":
        dep.check_status = "not_deployed"
    if dep.kind == "deploy":
        if op.status == "succeeded":
            msg = (f"Deployment #{dep.id}: {dep.service} is running {dep.version} (confirmed by the app). "
                   f"Regression check in {SETTLE_S + AFTER_WINDOW_S} s")
        elif op.status == "timed_out":
            msg = (f"Deployment #{dep.id} timed out: {op.error}. The running version is whatever the app reports "
                   "in its telemetry")
        else:
            msg = f"Deployment #{dep.id} FAILED: {op.error}"
        timeline(db, None, "deployment", "agent" if op.status != "timed_out" else "system", msg,
                 operation_id=op.id, deployment_id=dep.id)
    return dep


# ---------------------------------------------------------------- regression check
def _window(db: Session, service: str, start, end, version: str | None) -> list[dict]:
    rows = db.scalars(select(MetricSample).where(MetricSample.service == service, MetricSample.ts >= start,
                                                 MetricSample.ts <= end)).all()
    return [r.data for r in rows if version is not None and r.data.get("version") == version]


def _summary(rows: list[dict]) -> dict[str, Any]:
    def vals(k):
        return [r[k] for r in rows if r.get(k) is not None]
    er, p95, av = vals("error_rate"), vals("latency_p95_ms"), vals("availability")
    return {"samples": len(rows), "error_rate": round(mean(er), 4) if er else None,
            "latency_p95_ms": round(median(p95), 1) if p95 else None,
            "availability": round(mean(av), 4) if av else None}


def judge(before: dict, after: dict) -> tuple[str, list[dict]]:
    if before["samples"] < MIN_SAMPLES or after["samples"] < MIN_SAMPLES:
        return "inconclusive", []
    out = []
    for r in RULES:
        b, a = before[r["metric"]], after[r["metric"]]
        if b is None or a is None:
            continue
        if r["metric"] == "error_rate":
            bad = a - b >= 0.05 and a >= 0.05
        elif r["metric"] == "latency_p95_ms":
            bad = a >= max(1.5 * b, b + 150)
        else:
            bad = b - a >= 0.10
        out.append({**r, "before": b, "after": a, "regressed": bad})
    if not out:
        return "inconclusive", out
    return ("regressed" if any(x["regressed"] for x in out) else "clean"), out


def _fmt(metric: str, v: float) -> str:
    return f"{v * 100:.1f}%" if metric in ("error_rate", "availability") else f"{v:.0f} ms"


def check_regressions(db: Session) -> list[tuple[int, str]]:
    """Run due regression checks. Returns (incident id, trigger) pairs that need an investigation."""
    investigate: list[tuple[int, str]] = []
    t = now()
    due = db.scalars(select(Deployment).where(Deployment.kind == "deploy", Deployment.check_status == "waiting",
                                              Deployment.deployed_at.is_not(None))).all()
    for dep in due:
        deployed = aware(dep.deployed_at)
        if (t - deployed).total_seconds() < SETTLE_S + AFTER_WINDOW_S:
            continue
        op = db.get(RecoveryOperation, dep.operation_id)
        queued = aware(op.queued_at)
        before = _summary(_window(db, dep.service, queued - timedelta(seconds=BEFORE_WINDOW_S), queued,
                                  dep.previous_version))
        after = _summary(_window(db, dep.service, deployed + timedelta(seconds=SETTLE_S),
                                 deployed + timedelta(seconds=SETTLE_S + AFTER_WINDOW_S), dep.version))
        verdict, rules = judge(before, after)
        dep.check_status = verdict
        dep.comparison = {"before": before, "after": after, "rules": rules, "checked_at": iso(t),
                          "windows": {"before": f"{BEFORE_WINDOW_S} s before the deploy, release {dep.previous_version}",
                                      "after": f"{SETTLE_S}-{SETTLE_S + AFTER_WINDOW_S} s after, release {dep.version}"}}
        changed = "; ".join(f"{r['metric']} {_fmt(r['metric'], r['before'])} → {_fmt(r['metric'], r['after'])}"
                            for r in rules if r["regressed"])
        if verdict == "inconclusive":
            msg = (f"Deployment #{dep.id} check inconclusive: {before['samples']} samples before and "
                   f"{after['samples']} after (need {MIN_SAMPLES} each)")
        elif verdict == "clean":
            msg = f"Deployment #{dep.id} check clean: {dep.version} is no worse than {dep.previous_version}"
        else:
            msg = f"Deployment #{dep.id} REGRESSED: {changed}"
        timeline(db, None, "deployment_check", "system", msg, deployment_id=dep.id, verdict=verdict)
        if verdict != "regressed":
            continue
        if running_version(dep.service) != dep.version:
            continue  # already replaced (e.g. rolled back); nothing to open
        signal = {"metric": "deployment", "kind": "regression", "value": dep.version, "threshold": dep.previous_version,
                  "message": f"release {dep.version} (deployment #{dep.id}) regressed against "
                             f"{dep.previous_version}: {changed}"}
        existing = active_incident(db, dep.service)
        known = existing is not None and any(s["metric"] == "deployment" for s in existing.signals)
        inc, created = open_or_correlate(db, dep.service, [signal])
        dep.incident_id = inc.id
        if created:
            investigate.append((inc.id, "automatic, deployment regression check"))
        elif not known and inc.status == "awaiting_approval":
            d = latest_diagnosis(db, inc.id)
            if not d or d.payload.get("recommended_action") != "rollback_deployment":
                investigate.append((inc.id, "new correlated signal: deployment regression"))
    return investigate


# ---------------------------------------------------------------- evidence for diagnosis
def evidence(db: Session, service: str, detected) -> dict[str, Any] | None:
    """The most recent successful release change shortly before an incident was detected, if any."""
    dep = db.scalars(_succeeded(db, service).where(
        Deployment.deployed_at >= detected - timedelta(seconds=RECENT_DEPLOY_S),
        Deployment.deployed_at <= detected)).first()
    if dep is None or dep.kind != "deploy":
        return None
    _d, target, reason = rollback_target(db, service)
    return {"id": dep.id, "version": dep.version, "previous_version": dep.previous_version,
            "deployed_at": iso(dep.deployed_at),
            "seconds_before_detection": round((detected - aware(dep.deployed_at)).total_seconds()),
            "check_status": dep.check_status, "comparison": dep.comparison or None,
            "running_version": running_version(service), "rollback_target": target,
            "rollback_unavailable_reason": reason or None}
