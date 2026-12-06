"""Safe recovery engine: approval → authorised job → agent execution → verification.

Safety properties enforced here (server side, never in the browser):
  * only allowlisted actions (EXECUTABLE_ACTIONS) can ever become jobs
  * the target is fixed by server config — no request field can choose a container
  * a job requires a human approval that is: for this incident, for this exact action,
    unexpired (10 min), unused (single-use), and for an action proposed by the diagnosis
  * one in-flight operation per incident
  * jobs time out if the agent never picks them up or never reports back
  * "recovered" is only set after N consecutive healthy samples AFTER the operation
"""
from __future__ import annotations

import time
from datetime import timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.schema import EXECUTABLE_ACTIONS
from app.anomaly.detector import METRICS, detector, fmt
from app.config import settings
from app.database import aware
from app.database.models import Approval, Incident, RecoveryOperation, Verification
from app.deployments import service as deployments
from app.incidents.service import audit, get_thresholds, latest_diagnosis, now, timeline
from app.monitoring.store import live

APPROVABLE_STATUSES = ("awaiting_approval", "recovery_failed", "rejected")
INFLIGHT = ("queued", "dispatched")


def _incident(db: Session, incident_id: int) -> Incident:
    inc = db.get(Incident, incident_id)
    if inc is None:
        raise HTTPException(404, "incident not found")
    return inc


def _inflight(db: Session, incident_id: int) -> RecoveryOperation | None:
    return db.scalars(
        select(RecoveryOperation).where(RecoveryOperation.incident_id == incident_id,
                                        RecoveryOperation.status.in_(INFLIGHT))
    ).first()


# ---------------------------------------------------------------- approval
def supersede_approvals(db: Session, inc: Incident, reason: str) -> int:
    """Invalidate unused approvals (e.g. when a newer diagnosis replaces the one they were given for)."""
    n = 0
    for old in db.scalars(select(Approval).where(Approval.incident_id == inc.id, Approval.consumed.is_(False))):
        old.consumed = True
        n += 1
        audit(db, "system", "approval_superseded", f"{inc.code}:{old.action}", "allowed", f"approval #{old.id}: {reason}")
    if n and inc.recovery_status == "approved":
        inc.recovery_status = "not_started"
    return n


def approve(db: Session, incident_id: int, action: str, operator: str, comment: str | None) -> Approval:
    inc = _incident(db, incident_id)
    target = f"{inc.code}:{action}"
    if inc.status not in APPROVABLE_STATUSES:
        audit(db, operator, "approve", target, "denied", f"incident status is {inc.status}")
        raise HTTPException(409, f"incident is '{inc.status}'; approval is only possible while awaiting approval")
    if action not in EXECUTABLE_ACTIONS:
        audit(db, operator, "approve", target, "denied", "action not in allowlist")
        raise HTTPException(400, f"'{action}' is not an allowlisted recovery action")
    diag = latest_diagnosis(db, inc.id)
    proposed = {diag.payload["recommended_action"], *diag.payload.get("alternative_actions", [])} if diag else set()
    if action not in proposed:
        audit(db, operator, "approve", target, "denied", "action not proposed by diagnosis")
        raise HTTPException(400, f"'{action}' was not proposed for this incident (proposed: {sorted(proposed)})")

    for old in db.scalars(select(Approval).where(Approval.incident_id == inc.id, Approval.consumed.is_(False))):
        old.consumed = True  # supersede older approvals
    appr = Approval(incident_id=inc.id, diagnosis_id=diag.id if diag else None, action=action, decision="approved",
                    operator=operator, comment=comment, expires_at=now() + timedelta(seconds=settings.approval_ttl_s))
    db.add(appr)
    db.flush()
    inc.recovery_status = "approved"
    if inc.status == "rejected":
        inc.status = "awaiting_approval"
    timeline(db, inc.id, "approved", "operator", f"{operator} approved {action}" + (f": {comment}" if comment else ""),
             approval_id=appr.id, action=action)
    audit(db, operator, "approve", target, "allowed", f"approval #{appr.id}")
    return appr


def reject(db: Session, incident_id: int, operator: str, reason: str) -> Approval:
    inc = _incident(db, incident_id)
    if inc.status not in APPROVABLE_STATUSES:
        audit(db, operator, "reject", inc.code, "denied", f"incident status is {inc.status}")
        raise HTTPException(409, f"incident is '{inc.status}'; nothing to reject")
    diag = latest_diagnosis(db, inc.id)
    action = diag.payload["recommended_action"] if diag else "none"
    for old in db.scalars(select(Approval).where(Approval.incident_id == inc.id, Approval.consumed.is_(False))):
        old.consumed = True
    appr = Approval(incident_id=inc.id, diagnosis_id=diag.id if diag else None, action=action, decision="rejected",
                    operator=operator, comment=reason, consumed=True)
    db.add(appr)
    inc.status = "rejected"
    inc.recovery_status = "rejected"
    timeline(db, inc.id, "rejected", "operator", f"{operator} rejected {action}: {reason}")
    audit(db, operator, "reject", f"{inc.code}:{action}", "allowed", reason)
    db.flush()
    return appr


# ---------------------------------------------------------------- execution request
def request_recovery(db: Session, incident_id: int, approval_id: int | None, operator: str) -> RecoveryOperation:
    inc = _incident(db, incident_id)
    target = inc.code
    if _inflight(db, inc.id):
        raise HTTPException(409, "a recovery operation is already in progress for this incident")
    if inc.status not in APPROVABLE_STATUSES:
        audit(db, operator, "recover", target, "denied", f"status {inc.status}")
        raise HTTPException(409, f"incident is '{inc.status}'; recovery cannot be started")

    q = select(Approval).where(Approval.incident_id == inc.id, Approval.decision == "approved",
                               Approval.consumed.is_(False))
    if approval_id is not None:
        q = q.where(Approval.id == approval_id)
    appr = db.scalars(q.order_by(Approval.id.desc())).first()
    if appr is None:
        audit(db, operator, "recover", target, "denied", "no valid approval")
        timeline(db, inc.id, "recovery_denied", "system", "Recovery request rejected: no valid human approval")
        raise HTTPException(403, "recovery requires a valid, unused human approval for this incident")
    if aware(appr.expires_at) < now():
        appr.consumed = True
        audit(db, operator, "recover", target, "denied", f"approval #{appr.id} expired")
        raise HTTPException(403, "approval expired; approve again")
    if appr.action not in EXECUTABLE_ACTIONS:  # defence in depth
        raise HTTPException(400, "approved action is not allowlisted")
    current = latest_diagnosis(db, inc.id)
    if current is None or appr.diagnosis_id != current.id:
        # The approval was given for an older diagnosis; the evidence and recommendation may have changed since.
        appr.consumed = True
        audit(db, operator, "recover", target, "denied", f"approval #{appr.id} was for a superseded diagnosis")
        timeline(db, inc.id, "recovery_denied", "system",
                 f"Recovery request rejected: approval #{appr.id} predates the latest diagnosis; approve again")
        raise HTTPException(403, "approval was given for an older diagnosis; review the latest diagnosis and approve again")

    if appr.action == "rollback_deployment":
        _dep, target_version, why = deployments.rollback_target(db, inc.service)
        if target_version is None:  # checked before the approval is used, so it stays valid if the cause is fixed
            audit(db, operator, "recover", f"{target}:{appr.action}", "denied", why)
            timeline(db, inc.id, "recovery_denied", "system", f"Rollback not possible: {why}")
            raise HTTPException(409, f"rollback is not possible: {why}")

    appr.consumed = True
    before = {k: v for k, v in (live.latest.get(inc.service) or {}).items() if k not in ("logs", "components")}
    op = RecoveryOperation(incident_id=inc.id, approval_id=appr.id, action=appr.action,
                           target=settings.demo_container, requested_by=appr.operator, before_metrics=before)
    db.add(op)
    db.flush()
    if op.action == "rollback_deployment":
        rb = deployments.queue_rollback(db, inc, op, appr.operator)
        timeline(db, inc.id, "deployment", "system",
                 f"Rollback #{rb.id}: {inc.service} {rb.previous_version} → {rb.version} requested", deployment_id=rb.id)
    inc.status = "recovering"
    inc.recovery_status = "queued"
    inc.attempts += 1
    agent_note = "" if live.agent.online else " (agent currently OFFLINE — job will wait)"
    timeline(db, inc.id, "recovery_queued", "system",
             f"Recovery operation #{op.id} '{op.action}' on {op.target} queued for the local agent{agent_note}",
             operation_id=op.id)
    audit(db, appr.operator, "recover", f"{target}:{op.action}", "allowed", f"operation #{op.id} via approval #{appr.id}")
    return op


def queue_failure_injection(db: Session, scenario: str, operator: str) -> RecoveryOperation:
    op = RecoveryOperation(incident_id=None, action="inject_failure", target=settings.demo_container,
                           params={"scenario": scenario}, requested_by=operator)
    db.add(op)
    db.flush()
    timeline(db, None, "failure_injection", "operator",
             f"{operator} requested controlled failure injection '{scenario}' (demo control)", operation_id=op.id)
    audit(db, operator, "inject_failure", f"{settings.demo_container}:{scenario}", "allowed", f"operation #{op.id}")
    return op


# ---------------------------------------------------------------- agent protocol
def claim_jobs(db: Session, agent_id: str) -> list[dict[str, Any]]:
    jobs = db.scalars(select(RecoveryOperation).where(RecoveryOperation.status == "queued")
                      .order_by(RecoveryOperation.id)).all()
    out = []
    for op in jobs:
        op.status = "dispatched"
        op.dispatched_at = now()
        if op.incident_id:
            inc = db.get(Incident, op.incident_id)
            inc.recovery_status = "executing"
            timeline(db, op.incident_id, "recovery_dispatched", "agent",
                     f"Agent '{agent_id}' picked up operation #{op.id} ({op.action})")
        audit(db, f"agent:{agent_id}", "dispatch", f"op#{op.id}:{op.action}", "allowed")
        out.append({"id": op.id, "action": op.action, "target": op.target, "params": op.params,
                    "timeout_s": settings.job_execution_timeout_s})
    return out


def apply_result(db: Session, op_id: int, status: str, output: str | None, error: str | None,
                 agent_id: str) -> tuple[RecoveryOperation, bool]:
    """Returns (operation, needs_reinvestigation)."""
    op = db.get(RecoveryOperation, op_id)
    if op is None:
        raise HTTPException(404, "operation not found")
    if op.status != "dispatched":
        raise HTTPException(409, f"operation is '{op.status}', not awaiting a result")
    op.status = status
    op.finished_at = now()
    op.output, op.error = output, error
    audit(db, f"agent:{agent_id}", "execute", f"op#{op.id}:{op.action}", status, error or output)
    deployments.on_operation_finished(db, op)
    if op.incident_id is None and op.action == "deploy_version":
        return op, False
    if op.incident_id is None:
        timeline(db, None, "failure_injection", "agent",
                 f"Controlled failure '{op.params.get('scenario')}' {'injected' if status == 'succeeded' else 'FAILED: ' + (error or '')}")
        return op, False

    inc = db.get(Incident, op.incident_id)
    if status == "succeeded":
        inc.status = "verifying"
        inc.recovery_status = "verifying"
        th = get_thresholds(db)
        db.add(Verification(incident_id=inc.id, operation_id=op.id, before=op.before_metrics))
        timeline(db, inc.id, "recovery_executed", "agent",
                 f"Operation #{op.id} '{op.action}' executed on {op.target}: {output or 'ok'}")
        timeline(db, inc.id, "verification_started", "system",
                 f"Verifying recovery: need {int(th['verify_samples'])} consecutive healthy samples "
                 f"within {int(th['verify_timeout_s'])}s")
        return op, False
    inc.status = "recovery_failed"
    inc.recovery_status = "execution_failed"
    timeline(db, inc.id, "recovery_failed", "agent", f"Operation #{op.id} '{op.action}' FAILED: {error}")
    return op, True


# ---------------------------------------------------------------- verification
def _checks(sample: dict, th: dict, op: RecoveryOperation, streak: int, needed: int) -> list[dict]:
    checks = [{"name": "Health endpoint", "expected": "healthy", "observed": sample.get("health"),
               "passed": sample.get("health") == "healthy"}]
    for metric, (key, _u, label) in METRICS.items():
        v = sample.get(metric)
        checks.append({"name": label, "expected": f"<= {fmt(metric, th[key])}",
                       "observed": fmt(metric, v) if v is not None else "n/a",
                       "passed": v is None or v <= th[key]})
    if sample.get("uptime_s") is not None and op.dispatched_at:
        since = (now() - aware(op.dispatched_at)).total_seconds()
        checks.append({"name": "Fresh process after restart", "expected": f"uptime <= {since + 1:.0f}s",  # 1 s clock tolerance
                       "observed": f"{sample['uptime_s']:.0f}s", "passed": sample["uptime_s"] <= since + 1})
    if getattr(op, "action", None) == "rollback_deployment":
        want = (op.params or {}).get("version")
        checks.append({"name": "Running release", "expected": want, "observed": sample.get("version") or "n/a",
                       "passed": sample.get("version") == want})
    checks.append({"name": "Consecutive healthy samples", "expected": f">= {needed}", "observed": str(streak),
                   "passed": streak >= needed})
    return checks


def verification_step(db: Session, service: str, sample: dict) -> None:
    th = get_thresholds(db)
    needed = int(th["verify_samples"])
    running = db.scalars(
        select(Verification).join(Incident, Incident.id == Verification.incident_id)
        .where(Verification.status == "running", Incident.service == service)
    ).all()
    for ver in running:
        op = db.get(RecoveryOperation, ver.operation_id)
        if time.time() - aware(op.finished_at).timestamp() < 2:
            continue  # ignore samples collected before the restart settled
        ok = sample.get("health") == "healthy" and not detector.breaches(sample, th) and (
            op.action != "rollback_deployment" or sample.get("version") == (op.params or {}).get("version"))
        ver.samples_seen += 1
        ver.healthy_streak = ver.healthy_streak + 1 if ok else 0
        ver.after = {k: v for k, v in sample.items() if k != "logs"}
        checks = _checks(sample, th, op, ver.healthy_streak, needed)
        ver.checks = checks
        if ver.healthy_streak >= needed and all(c["passed"] for c in checks):
            inc = db.get(Incident, ver.incident_id)
            ver.status = "passed"
            ver.finished_at = now()
            inc.status = "recovered"
            inc.recovery_status = "verified"
            inc.resolved_at = now()
            inc.recovery_duration_s = round((inc.resolved_at - aware(inc.detected_at)).total_seconds(), 1)
            mttr = (ver.finished_at - aware(op.queued_at)).total_seconds()
            timeline(db, inc.id, "recovered", "system",
                     f"Recovery VERIFIED: {needed} consecutive healthy samples, all checks passed. "
                     f"Incident duration {inc.recovery_duration_s:.0f}s (approval→verified {mttr:.0f}s)",
                     checks=checks)


def fail_verification(db: Session, ver: Verification, reason: str) -> None:
    inc = db.get(Incident, ver.incident_id)
    ver.status = "failed"
    ver.finished_at = now()
    ver.reason = reason
    inc.status = "recovery_failed"
    inc.recovery_status = "verification_failed"
    timeline(db, inc.id, "verification_failed", "system", f"Recovery verification FAILED: {reason}")


def supervise(db: Session) -> list[int]:
    """Called every ~2 s. Enforces timeouts. Returns incident ids that need re-investigation."""
    reinvestigate: list[int] = []
    t = now()
    th = get_thresholds(db)
    for op in db.scalars(select(RecoveryOperation).where(RecoveryOperation.status.in_(INFLIGHT))):
        if op.status == "queued" and (t - aware(op.queued_at)).total_seconds() > settings.job_dispatch_timeout_s:
            reason = "no agent picked up the job (agent offline?)"
        elif op.status == "dispatched" and (t - aware(op.dispatched_at)).total_seconds() > settings.job_execution_timeout_s:
            reason = "agent did not report a result before the execution timeout"
        else:
            continue
        op.status, op.error, op.finished_at = "timed_out", reason, t
        audit(db, "system", "timeout", f"op#{op.id}:{op.action}", "failed", reason)
        dep = deployments.on_operation_finished(db, op)
        if op.incident_id:
            inc = db.get(Incident, op.incident_id)
            inc.status, inc.recovery_status = "recovery_failed", "timed_out"
            timeline(db, inc.id, "recovery_failed", "system", f"Operation #{op.id} timed out: {reason}")
            reinvestigate.append(inc.id)
        elif dep is None:
            timeline(db, None, "failure_injection", "system", f"Failure injection #{op.id} timed out: {reason}")

    for ver in db.scalars(select(Verification).where(Verification.status == "running")):
        if (t - aware(ver.started_at)).total_seconds() > th["verify_timeout_s"]:
            failing = [c["name"] + f" (observed {c['observed']})" for c in ver.checks if not c["passed"]]
            if not ver.samples_seen:
                reason = "no telemetry received after the operation (service or agent unreachable)"
            else:
                reason = (f"service did not stay healthy within {int(th['verify_timeout_s'])}s; failing checks: "
                          + (", ".join(failing) or "unstable"))
            fail_verification(db, ver, reason)
            reinvestigate.append(ver.incident_id)
    return reinvestigate
