"""Incident lifecycle: creation, correlation/dedup, timeline, audit, serialisation."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.anomaly.detector import METRICS, fmt, severity_for
from app.config import DEFAULT_THRESHOLDS
from app.database import aware
from app.database.models import (
    Approval,
    AuditLog,
    Diagnosis,
    Evidence,
    Incident,
    RecoveryOperation,
    Setting,
    TimelineEvent,
    Verification,
    utcnow,
)

ACTIVE_STATUSES = ("open", "investigating", "awaiting_approval", "recovering", "verifying", "recovery_failed", "rejected")
TERMINAL_STATUSES = ("recovered", "auto_resolved")
SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}


# ---------------------------------------------------------------- settings / audit / timeline
def get_thresholds(db: Session) -> dict[str, float]:
    row = db.get(Setting, "thresholds")
    return {**DEFAULT_THRESHOLDS, **(row.value if row else {})}


def set_thresholds(db: Session, updates: dict[str, float]) -> dict[str, float]:
    current = get_thresholds(db)
    current.update({k: v for k, v in updates.items() if v is not None})
    row = db.get(Setting, "thresholds")
    if row:
        row.value = current
    else:
        db.add(Setting(key="thresholds", value=current))
    return current


def timeline(db: Session, incident_id: int | None, kind: str, actor: str, message: str, **data: Any) -> None:
    db.add(TimelineEvent(incident_id=incident_id, kind=kind[:40], actor=actor[:40], message=message, data=data))


def audit(db: Session, actor: str, action: str, target: str, outcome: str, detail: str | None = None) -> None:
    # Clipped to the column sizes: PostgreSQL rejects over-long strings (SQLite does not), and `target` can be a
    # request path chosen by an unauthenticated client.
    db.add(AuditLog(actor=actor[:80], action=action[:60], target=target[:120], outcome=outcome[:20], detail=detail))


# ---------------------------------------------------------------- creation / correlation
def active_incident(db: Session, service: str) -> Incident | None:
    return db.scalars(
        select(Incident)
        .where(Incident.service == service, Incident.status.in_(ACTIVE_STATUSES))
        .order_by(Incident.id.desc())
    ).first()


def _title(signals: list[dict]) -> str:
    metrics = {s["metric"] for s in signals}
    if "health" in metrics and any(s["value"] == "down" for s in signals if s["metric"] == "health"):
        return "Service unavailable — health checks failing"
    parts = []
    if "cpu_percent" in metrics:
        parts.append("CPU saturation")
    if "memory_percent" in metrics:
        parts.append("memory pressure")
    if "latency_p95_ms" in metrics:
        parts.append("latency degradation")
    if "error_rate" in metrics:
        parts.append("elevated error rate")
    if "health" in metrics and not parts:
        parts.append("health check degraded")
    if "deployment" in metrics:
        parts.insert(0, "regression after a deployment")
    text = " with ".join([parts[0], ", ".join(parts[1:])]) if len(parts) > 1 else (parts[0] if parts else "Anomaly")
    return text[0].upper() + text[1:]


def open_or_correlate(db: Session, service: str, signals: list[dict]) -> tuple[Incident, bool]:
    """Returns (incident, created). Signals for an already-active incident are correlated, not duplicated."""
    inc = active_incident(db, service)
    if inc is None:
        inc = Incident(
            title=_title(signals),
            service=service,
            severity=severity_for(signals),
            status="open",
            signals=signals,
        )
        db.add(inc)
        db.flush()
        timeline(db, inc.id, "detected", "system",
                 f"Anomaly detected on {service}: " + "; ".join(s["message"] for s in signals),
                 signals=signals)
        return inc, True

    # Health is keyed by its value too, so a degraded → down escalation is correlated (and raises severity).
    key = lambda s: (s["metric"], s["value"]) if s["metric"] == "health" else s["metric"]  # noqa: E731
    known = {key(s) for s in inc.signals}
    new = [s for s in signals if key(s) not in known]
    if new:
        inc.signals = inc.signals + new
        sev = severity_for(inc.signals)
        if SEVERITY_RANK[sev] > SEVERITY_RANK[inc.severity]:
            timeline(db, inc.id, "severity_changed", "system", f"Severity raised {inc.severity} → {sev}")
            inc.severity = sev
        if inc.status in ("open", "investigating", "awaiting_approval"):
            inc.title = _title(inc.signals)
        timeline(db, inc.id, "correlated", "system",
                 "Correlated new signal(s) into this incident: " + "; ".join(s["message"] for s in new),
                 signals=new)
    return inc, False


# ---------------------------------------------------------------- serialisation
def iso(dt: datetime | None) -> str | None:
    dt = aware(dt)
    return dt.isoformat() if dt else None


def latest_diagnosis(db: Session, incident_id: int) -> Diagnosis | None:
    return db.scalars(
        select(Diagnosis).where(Diagnosis.incident_id == incident_id).order_by(Diagnosis.id.desc())
    ).first()


def serialize_diagnosis(d: Diagnosis | None) -> dict | None:
    if not d:
        return None
    return {
        "id": d.id,
        "run": d.run,
        "created_at": iso(d.created_at),
        "engine": d.engine,
        "fallback_reason": d.fallback_reason,
        "latency_ms": round(d.latency_ms, 1),
        **d.payload,
        "evaluation": d.evaluation,
    }


def serialize_incident(db: Session, inc: Incident, full: bool = False) -> dict:
    # One query for the diagnoses, so "diagnosis" is always the last of "diagnoses" in the same response. Two separate
    # queries could straddle a new diagnosis being saved and return the old one next to a list that has the new one.
    diags = db.scalars(select(Diagnosis).where(Diagnosis.incident_id == inc.id).order_by(Diagnosis.id)).all() if full else []
    diag = (diags[-1] if diags else None) if full else latest_diagnosis(db, inc.id)
    out: dict[str, Any] = {
        "id": inc.id,
        "code": inc.code,
        "title": inc.title,
        "service": inc.service,
        "severity": inc.severity,
        "status": inc.status,
        "detected_at": iso(inc.detected_at),
        "updated_at": iso(inc.updated_at),
        "resolved_at": iso(inc.resolved_at),
        "root_cause": inc.root_cause,
        "root_cause_category": inc.root_cause_category,
        "recovery_status": inc.recovery_status,
        "recovery_duration_s": inc.recovery_duration_s,
        "attempts": inc.attempts,
        "signals": inc.signals,
        "recommended_action": diag.payload.get("recommended_action") if diag else None,
        "diagnosis_engine": diag.engine if diag else None,
        "confidence": (diag.evaluation or {}).get("adjusted_confidence", diag.payload.get("confidence")) if diag else None,
    }
    if not full:
        return out

    run = inc.investigation_runs
    ev = db.scalars(
        select(Evidence).where(Evidence.incident_id == inc.id, Evidence.run == run).order_by(Evidence.id)
    ).all()
    ops = db.scalars(
        select(RecoveryOperation).where(RecoveryOperation.incident_id == inc.id).order_by(RecoveryOperation.id)
    ).all()
    vers = db.scalars(select(Verification).where(Verification.incident_id == inc.id).order_by(Verification.id)).all()
    apps = db.scalars(select(Approval).where(Approval.incident_id == inc.id).order_by(Approval.id)).all()
    out.update(
        diagnosis=serialize_diagnosis(diag),
        diagnoses=[serialize_diagnosis(d) for d in diags],
        evidence=[
            {"ref": e.ref, "kind": e.kind, "label": e.label, "content": e.content, "data": e.data,
             "captured_at": iso(e.captured_at)}
            for e in ev
        ],
        approvals=[
            {"id": a.id, "action": a.action, "decision": a.decision, "operator": a.operator, "comment": a.comment,
             "created_at": iso(a.created_at), "expires_at": iso(a.expires_at), "consumed": a.consumed}
            for a in apps
        ],
        operations=[serialize_operation(o) for o in ops],
        verifications=[
            {"id": v.id, "operation_id": v.operation_id, "status": v.status, "started_at": iso(v.started_at),
             "finished_at": iso(v.finished_at), "healthy_streak": v.healthy_streak, "samples_seen": v.samples_seen,
             "checks": v.checks, "before": v.before, "after": v.after, "reason": v.reason}
            for v in vers
        ],
    )
    return out


def serialize_operation(o: RecoveryOperation) -> dict:
    return {
        "id": o.id, "incident_id": o.incident_id, "action": o.action, "target": o.target, "params": o.params,
        "status": o.status, "requested_by": o.requested_by, "queued_at": iso(o.queued_at),
        "dispatched_at": iso(o.dispatched_at), "finished_at": iso(o.finished_at), "output": o.output,
        "error": o.error, "before_metrics": o.before_metrics,
    }


def serialize_event(e: TimelineEvent) -> dict:
    return {"id": e.id, "incident_id": e.incident_id, "ts": iso(e.ts), "kind": e.kind, "actor": e.actor,
            "message": e.message, "data": e.data}


def metric_line(metric: str, value: float | None) -> str:
    if value is None:
        return "n/a"
    return fmt(metric, value) if metric in METRICS else str(value)


def now() -> datetime:
    return datetime.now(timezone.utc)


__all__ = ["utcnow"]
