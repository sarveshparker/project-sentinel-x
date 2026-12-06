"""Incident replay (FIXORA phase 7): reconstructs what happened from what was recorded, in order, with real timestamps.

Sources, all written while the incident happened: metric samples (or their archive), timeline events, diagnoses,
approvals, recovery operations, verifications, deployments and demo-control events. A stage that has no record is
shown as not reached / not applicable / unavailable, never filled in.

Metric windows: samples are kept for `sample_retention_minutes` (120). Before they are deleted, `archive_due()` copies
each incident's window into `incident_metric_archives`, bucketed to at most MAX_POINTS points (worst value per bucket).
Incidents whose samples were deleted before archiving existed have no metric curve, and the replay says so.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from statistics import median
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.anomaly.detector import METRICS, detector, fmt
from app.config import settings
from app.database import aware
from app.database.models import (
    Approval,
    AuditLog,
    Deployment,
    Diagnosis,
    Evidence,
    Incident,
    IncidentMetricArchive,
    MetricSample,
    RecoveryOperation,
    TimelineEvent,
    Verification,
)
from app.incidents.service import ACTIVE_STATUSES, get_thresholds, iso, now, serialize_event

BEFORE_S = 300  # metric window starts 5 min before detection
AFTER_S = 60  # and ends 1 min after resolution
MAX_WINDOW_S = 3600  # at most 1 h after detection
MAX_POINTS = 300
TRIGGER_LOOKBACK_S = 180  # a demo control this long before detection is shown as a related event
HEALTH_RANK = {"healthy": 0, "unknown": 1, "degraded": 2, "down": 3}
POINT_KEYS = ("cpu_percent", "memory_percent", "memory_mb", "latency_p50_ms", "latency_p95_ms", "error_rate",
              "request_rate")

STAGES = [
    ("normal", "Normal system state"), ("metric_change", "Metric changes"), ("detection", "Anomaly detection"),
    ("created", "Incident created"), ("investigation", "AI investigation"), ("root_cause", "Root cause analysis"),
    ("recommendation", "Recovery recommendation"), ("approval", "Approval decision"),
    ("execution", "Recovery execution"), ("verification", "Verification"), ("final", "Final status"),
]
EVENT_STAGE = {
    "detected": "detection", "correlated": "detection", "severity_changed": "detection",
    "investigation_started": "investigation", "investigation_failed": "investigation", "diagnosis": "root_cause",
    "approval_requested": "recommendation", "approved": "approval", "rejected": "approval",
    "approval_superseded": "approval", "recovery_denied": "approval", "recovery_queued": "execution",
    "recovery_dispatched": "execution", "recovery_executed": "execution", "recovery_failed": "execution",
    "deployment": "execution", "verification_started": "verification", "verification_failed": "verification",
    "recovered": "final", "auto_resolved": "final",
}


# ---------------------------------------------------------------- metric window
def window(inc: Incident, at: datetime) -> tuple[datetime, datetime]:
    detected = aware(inc.detected_at)
    end = (aware(inc.resolved_at) + timedelta(seconds=AFTER_S)) if inc.resolved_at else at
    return detected - timedelta(seconds=BEFORE_S), min(end, detected + timedelta(seconds=MAX_WINDOW_S), at)


def bucket(rows: list[tuple[datetime, dict]], start: datetime, end: datetime) -> tuple[list[dict], int]:
    """Worst value per bucket (max of load/latency/errors, min availability, worst health, last version)."""
    span = max(1.0, (end - start).total_seconds())
    size = max(2, math.ceil(span / MAX_POINTS))
    groups: dict[int, list[tuple[datetime, dict]]] = {}
    for ts, d in rows:
        groups.setdefault(int((ts - start).total_seconds() // size), []).append((ts, d))
    pts = []
    for _k, g in sorted(groups.items()):
        p: dict[str, Any] = {"ts": iso(g[0][0])}
        for key in POINT_KEYS:
            vals = [d[key] for _t, d in g if d.get(key) is not None]
            p[key] = max(vals) if vals else None
        av = [d["availability"] for _t, d in g if d.get("availability") is not None]
        p["availability"] = min(av) if av else None
        p["health"] = max((d.get("health") or "unknown" for _t, d in g), key=lambda h: HEALTH_RANK.get(h, 1))
        p["version"] = next((d.get("version") for _t, d in reversed(g) if d.get("version")), None)
        p["samples"] = len(g)
        pts.append(p)
    return pts, size


def _raw(db: Session, service: str, start: datetime, end: datetime) -> list[tuple[datetime, dict]]:
    rows = db.scalars(select(MetricSample).where(MetricSample.service == service, MetricSample.ts >= start,
                                                 MetricSample.ts <= end).order_by(MetricSample.ts)).all()
    return [(aware(r.ts), r.data) for r in rows]


def metrics_for(db: Session, inc: Incident, at: datetime) -> dict[str, Any]:
    start, end = window(inc, at)
    arch = db.get(IncidentMetricArchive, inc.id)
    raw = _raw(db, inc.service, aware(arch.window_end) if arch else start, end)
    if arch:
        later = [(ts, d) for ts, d in raw if ts > aware(arch.window_end)]
        pts, _size = bucket(later, aware(arch.window_end), end) if later else ([], 0)
        points = list(arch.points) + pts
        source = f"archived {iso(arch.archived_at)} ({arch.samples} samples, worst value per {arch.bucket_s} s)" + (
            f" + {len(later)} stored samples" if later else "")
        size = arch.bucket_s
        # Stage analysis works on the archived buckets (each one the worst value of its bucket) plus newer samples.
        raw = [(datetime.fromisoformat(p["ts"]), p) for p in arch.points] + later
    else:
        points, size = bucket(raw, start, end) if raw else ([], 0)
        source = f"stored telemetry ({len(raw)} samples)" if raw else (
            f"unavailable: samples older than {settings.sample_retention_minutes} min are deleted, and this incident's "
            "window was not archived (archiving started with Phase 7)")
    return {"window_start": iso(start), "window_end": iso(end), "bucket_s": size, "source": source, "points": points,
            "raw": raw}


def archive_due(db: Session) -> int:
    """Archive the metric window of incidents whose samples will start being deleted within 10 minutes."""
    t = now()
    cutoff = t - timedelta(minutes=settings.sample_retention_minutes)
    soon = cutoff + timedelta(minutes=10)
    have = set(db.scalars(select(IncidentMetricArchive.incident_id)))
    n = 0
    for inc in db.scalars(select(Incident).where(Incident.detected_at >= cutoff - timedelta(hours=2),
                                                 Incident.detected_at <= soon + timedelta(seconds=BEFORE_S))):
        if inc.id in have:
            continue
        start, end = window(inc, t)
        raw = _raw(db, inc.service, start, end)
        pts, size = bucket(raw, start, end) if raw else ([], 0)
        db.add(IncidentMetricArchive(incident_id=inc.id, archived_at=t, window_start=start, window_end=end,
                                     bucket_s=size, samples=len(raw), points=pts))
        n += 1
    return n


# ---------------------------------------------------------------- stages
def _stage(key: str, state: str, at: Any = None, summary: str = "", **data: Any) -> dict:
    return {"key": key, "label": dict(STAGES)[key], "state": state, "at": at, "summary": summary, **data}


def _baseline(raw: list[tuple[datetime, dict]], detected: datetime) -> dict | None:
    pre = [d for ts, d in raw if ts <= detected - timedelta(seconds=15) and d.get("health") == "healthy"]
    # An archived bucket stands for several samples; its worst health is "healthy" only if all of them were.
    count = sum(int(d.get("samples") or 1) for d in pre)
    if count < 3:
        return None
    out: dict[str, Any] = {"samples": count}
    for m in METRICS:
        vals = sorted(d[m] for d in pre if d.get(m) is not None)
        out[m] = vals[len(vals) // 2] if vals else None
    out["version"] = next((d.get("version") for d in reversed(pre) if d.get("version")), None)
    return out


def _before_after(vers: list[Verification]) -> dict | None:
    v = next((x for x in reversed(vers) if x.status == "passed"), vers[-1] if vers else None)
    if not v or not v.before or not v.after:
        return None
    rows = [{"metric": m, "label": label, "before": v.before.get(m), "after": v.after.get(m),
             "before_text": fmt(m, v.before[m]) if v.before.get(m) is not None else "—",
             "after_text": fmt(m, v.after[m]) if v.after.get(m) is not None else "—"}
            for m, (_k, _u, label) in METRICS.items()]
    rows.append({"metric": "health", "label": "Health", "before": v.before.get("health"), "after": v.after.get("health"),
                 "before_text": v.before.get("health") or "—", "after_text": v.after.get("health") or "—"})
    if v.before.get("version") or v.after.get("version"):
        rows.append({"metric": "version", "label": "Release", "before": v.before.get("version"),
                     "after": v.after.get("version"), "before_text": v.before.get("version") or "—",
                     "after_text": v.after.get("version") or "—"})
    return {"verification_id": v.id, "status": v.status,
            "note": "Before: the last sample when the recovery operation was queued. After: the sample that completed "
                    "verification.", "rows": rows}


def _secs(a: Any, b: Any) -> float | None:
    a, b = aware(a), aware(b)
    return round((b - a).total_seconds(), 1) if a and b else None


def build(db: Session, inc: Incident) -> dict[str, Any]:
    t = now()
    detected = aware(inc.detected_at)
    th = get_thresholds(db)
    m = metrics_for(db, inc, t)
    raw = m.pop("raw")
    events = db.scalars(select(TimelineEvent).where(TimelineEvent.incident_id == inc.id)
                        .order_by(TimelineEvent.ts, TimelineEvent.id)).all()
    diags = db.scalars(select(Diagnosis).where(Diagnosis.incident_id == inc.id).order_by(Diagnosis.id)).all()
    apps = db.scalars(select(Approval).where(Approval.incident_id == inc.id).order_by(Approval.id)).all()
    ops = db.scalars(select(RecoveryOperation).where(RecoveryOperation.incident_id == inc.id)
                     .order_by(RecoveryOperation.id)).all()
    vers = db.scalars(select(Verification).where(Verification.incident_id == inc.id).order_by(Verification.id)).all()
    first = lambda *kinds: next((e for e in events if e.kind in kinds), None)  # noqa: E731
    terminal = inc.status not in ACTIVE_STATUSES
    stages = []

    # 1. normal state
    base = _baseline(raw, detected)
    stages.append(_stage("normal", "recorded", iso(detected - timedelta(seconds=BEFORE_S)),
                         f"{base['samples']} healthy samples in the 5 min before detection: "
                         + ", ".join(f"{METRICS[k][2]} {fmt(k, base[k])}" for k in METRICS if base.get(k) is not None)
                         + (f"; release {base['version']}" if base.get("version") else ""), baseline=base)
                  if base else _stage("normal", "unavailable", summary="No healthy samples recorded in the 5 min "
                                      "before detection (or they were deleted before archiving)."))

    # 2. metric changes: where the unbroken run of out-of-threshold samples that ended in detection began. An
    # isolated blip earlier in the window (one bad sample, then normal again) is not the start of this incident.
    first_bad = None
    for ts, d in raw:
        if ts > detected + timedelta(seconds=2):
            break
        b = detector.breaches(d, th)
        first_bad = (first_bad or (ts, b)) if b else None
    if first_bad:
        ts, b = first_bad
        stages.append(_stage("metric_change", "recorded", iso(ts),
                             "First sample outside a threshold: " + "; ".join(s.message for s in b[:3]),
                             lead_s=_secs(ts, detected)))
    elif raw:
        stages.append(_stage("metric_change", "recorded", iso(detected),
                             "No single sample crossed a fixed threshold before detection; detection came from the "
                             "statistical (z-score) rule. Signals: " + "; ".join(s["message"] for s in inc.signals[:3])))
    else:
        stages.append(_stage("metric_change", "unavailable", summary="No metric samples for this window."))

    # 3. detection, 4. creation
    det = first("detected")
    # The detector's decision time is the incident's detected_at; the record is written right after it (the
    # "detected" timeline event), so creation uses that event's own timestamp.
    stages.append(_stage("detection", "recorded", iso(detected),
                         det.message if det else "; ".join(s["message"] for s in inc.signals),
                         signals=inc.signals, correlated=sum(1 for e in events if e.kind == "correlated")))
    stages.append(_stage("created", "recorded", iso(max(detected, aware(det.ts))) if det else iso(detected),
                         f"{inc.code} opened: {inc.title} (severity {inc.severity})"))

    # 5. investigation, 6. root cause, 7. recommendation
    inv = [e for e in events if e.kind in ("investigation_started", "investigation_failed")]
    ev_count = db.query(Evidence).filter(Evidence.incident_id == inc.id).count()
    stages.append(_stage("investigation", "recorded" if inv or diags else "not_reached",
                         iso(inv[0].ts) if inv else (iso(diags[0].created_at) if diags else None),
                         f"{inc.investigation_runs} investigation run(s), {ev_count} evidence items collected"
                         + (f", {sum(1 for e in inv if e.kind == 'investigation_failed')} failed"
                            if any(e.kind == "investigation_failed" for e in inv) else "")
                         if inv or diags else "No investigation recorded."))
    if diags:
        d = diags[-1]
        conf = (d.evaluation or {}).get("adjusted_confidence", d.payload.get("confidence"))
        conf_text = f"confidence {conf:.0%}" if isinstance(conf, (int, float)) else "confidence not recorded"
        stages.append(_stage("root_cause", "recorded", iso(diags[0].created_at),
                             f"{d.payload.get('probable_root_cause')} ({d.payload.get('root_cause_category')}, "
                             f"{d.engine}, {conf_text}, {(d.evaluation or {}).get('verdict', 'unchecked')})",
                             diagnoses=[{"id": x.id, "run": x.run, "at": iso(x.created_at), "engine": x.engine,
                                         "category": x.payload.get("root_cause_category"),
                                         "root_cause": x.payload.get("probable_root_cause"),
                                         "action": x.payload.get("recommended_action"),
                                         "verdict": (x.evaluation or {}).get("verdict")} for x in diags]))
        req = first("approval_requested")
        act = d.payload.get("recommended_action")
        alts = d.payload.get("alternative_actions") or []
        # The request event and the diagnosis row are written in the same step; never show it before the diagnosis.
        rec_at = max(aware(req.ts), aware(d.created_at)) if req else aware(d.created_at)
        stages.append(_stage("recommendation", "recorded", iso(rec_at),
                             f"Recommended {act}" + (f" (alternatives: {', '.join(alts)})" if alts else "")
                             + (": human approval required" if req else ""), action=act))
    else:
        stages.append(_stage("root_cause", "not_reached", summary="No diagnosis recorded."))
        stages.append(_stage("recommendation", "not_reached", summary="No recommendation recorded."))

    # 8. approval
    if apps:
        stages.append(_stage("approval", "recorded", iso(apps[0].created_at),
                             "; ".join(f"{a.operator} {a.decision} {a.action}" + (f" ({a.comment})" if a.comment else "")
                                       for a in apps),
                             approvals=[{"id": a.id, "at": iso(a.created_at), "decision": a.decision, "action": a.action,
                                         "operator": a.operator, "comment": a.comment} for a in apps]))
    else:
        stages.append(_stage("approval", "not_applicable" if terminal else "not_reached",
                             summary="Resolved without any recovery action, so no approval was needed."
                             if terminal else "Waiting for an operator decision."))

    # 9. execution
    if ops:
        stages.append(_stage("execution", "recorded", iso(ops[0].queued_at),
                             "; ".join(f"#{o.id} {o.action} {o.status}" + (f" ({o.error})" if o.error else "") for o in ops),
                             operations=[{"id": o.id, "action": o.action, "status": o.status, "queued_at": iso(o.queued_at),
                                          "dispatched_at": iso(o.dispatched_at), "finished_at": iso(o.finished_at),
                                          "output": o.output, "error": o.error, "params": o.params} for o in ops]))
    else:
        stages.append(_stage("execution", "not_applicable" if terminal else "not_reached",
                             summary="No recovery operation ran." if terminal else "No recovery operation yet."))

    # 10. verification
    if vers:
        v = vers[-1]
        failing = [c["name"] for c in (v.checks or []) if not c.get("passed")]
        stages.append(_stage("verification", "recorded", iso(v.started_at),
                             f"{len(vers)} verification(s); last {v.status}"
                             + (f": {v.reason}" if v.reason else "")
                             + (f" (failing: {', '.join(failing)})" if failing and v.status != "passed" else ""),
                             verifications=[{"id": x.id, "status": x.status, "started_at": iso(x.started_at),
                                             "finished_at": iso(x.finished_at), "checks": x.checks, "reason": x.reason}
                                            for x in vers]))
    else:
        stages.append(_stage("verification", "not_applicable" if terminal else "not_reached",
                             summary="Nothing to verify: no recovery ran." if terminal else "Not started."))

    # 11. final
    stages.append(_stage("final", "recorded" if terminal else "not_reached", iso(inc.resolved_at),
                         f"{inc.status.replace('_', ' ')}" + (f" after {inc.recovery_duration_s:.0f} s"
                                                              if inc.recovery_duration_s else "")
                         if terminal else f"Still {inc.status.replace('_', ' ')}."))

    # durations, from recorded timestamps only
    appr = next((a for a in apps if a.decision == "approved"), None)
    done_op = next((o for o in ops if o.finished_at), None)
    passed = next((v for v in vers if v.status == "passed"), None)
    durations = {
        "first_breach_to_detection_s": stages[1].get("lead_s"),
        "detection_to_diagnosis_s": _secs(detected, diags[0].created_at) if diags else None,
        "diagnosis_to_approval_s": _secs(diags[0].created_at, appr.created_at) if diags and appr else None,
        "approval_to_execution_s": _secs(appr.created_at, done_op.finished_at) if appr and done_op else None,
        "execution_to_verified_s": _secs(done_op.finished_at, passed.finished_at) if done_op and passed else None,
        "total_s": inc.recovery_duration_s if inc.recovery_duration_s is not None else _secs(detected, inc.resolved_at),
    }

    # related records: demo controls just before detection, deployments, neighbouring incidents
    related_events = db.scalars(select(TimelineEvent).where(
        TimelineEvent.incident_id.is_(None), TimelineEvent.kind.in_(("failure_injection", "deployment", "deployment_check")),
        TimelineEvent.ts >= detected - timedelta(seconds=TRIGGER_LOOKBACK_S),
        TimelineEvent.ts <= (aware(inc.resolved_at) or t))).all()
    deps = db.scalars(select(Deployment).where(Deployment.incident_id == inc.id).order_by(Deployment.id)).all()
    prev = db.scalars(select(Incident).where(Incident.service == inc.service, Incident.id < inc.id)
                      .order_by(Incident.id.desc())).first()
    nxt = db.scalars(select(Incident).where(Incident.service == inc.service, Incident.id > inc.id)
                     .order_by(Incident.id)).first()
    relationships = {
        "demo_controls": [{**serialize_event(e), "before_detection_s": _secs(e.ts, detected)}
                          for e in related_events if aware(e.ts) <= detected],
        "deployments": [{"id": x.id, "kind": x.kind, "from": x.previous_version, "to": x.version,
                         "check_status": x.check_status} for x in deps],
        "previous_incident": {"id": prev.id, "code": prev.code, "title": prev.title, "status": prev.status,
                              "gap_s": _secs(prev.resolved_at or prev.detected_at, detected)} if prev else None,
        "next_incident": {"id": nxt.id, "code": nxt.code, "title": nxt.title, "status": nxt.status} if nxt else None,
    }

    merged = [{**serialize_event(e), "stage": EVENT_STAGE.get(e.kind), "source": "incident"} for e in events]
    merged += [{**serialize_event(e), "stage": "execution" if e.kind != "failure_injection" and aware(e.ts) > detected
                else None,
                "source": "demo control" if e.kind == "failure_injection" else "deployment"} for e in related_events]
    merged.sort(key=lambda e: (e["ts"], e["id"]))

    return {
        "incident": {"id": inc.id, "code": inc.code, "title": inc.title, "service": inc.service,
                     "severity": inc.severity, "status": inc.status, "detected_at": iso(inc.detected_at),
                     "resolved_at": iso(inc.resolved_at), "root_cause_category": inc.root_cause_category},
        "generated_at": iso(t), "stages": stages, "durations": durations, "metrics": m,
        "thresholds": {k: th[METRICS[k][0]] for k in METRICS},
        "before_after": _before_after(vers), "relationships": relationships, "events": merged,
    }


def audit_for(db: Session, inc: Incident) -> list[dict]:
    """Audit rows about this incident and its operations (operator-only endpoint; actors here are never IPs)."""
    op_ids = list(db.scalars(select(RecoveryOperation.id).where(RecoveryOperation.incident_id == inc.id)))
    prefixes = (inc.code,) + tuple(f"op#{i}:" for i in op_ids)
    rows = db.scalars(select(AuditLog).where(or_(*(AuditLog.target.like(p + "%") for p in prefixes)))
                      .order_by(AuditLog.ts, AuditLog.id)).all()
    return [{"id": r.id, "ts": iso(r.ts), "actor": r.actor, "action": r.action, "target": r.target,
             "outcome": r.outcome, "detail": r.detail}
            for r in rows if r.target.startswith(prefixes) and not r.actor.startswith("ip:")]
