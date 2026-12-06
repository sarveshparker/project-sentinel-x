"""Builds the evidence bundle for an incident from REAL collected data.

Every item gets an ID (E1, E2, …). The AI must cite these IDs; the guardrails reject citations
to IDs that do not exist, so the model cannot invent evidence.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.anomaly.detector import METRICS, detector, fmt
from app.database import aware
from app.database.models import Incident, MetricSample, RecoveryOperation, Verification
from app.deployments import service as deployments
from app.incidents.service import get_thresholds
from app.monitoring.store import live

LOG_LEVEL = re.compile(r"\b(DEBUG|INFO|WARNING|WARN|ERROR|CRITICAL)\b")
# Lines produced by Sentinel's own demo controls are excluded so the AI has to reason from symptoms.
EXCLUDED_LOG_HINTS = ("/admin/faults", "chaos")


@dataclass
class EvidenceBundle:
    incident: dict[str, Any]
    items: list[dict[str, Any]] = field(default_factory=list)
    features: dict[str, Any] = field(default_factory=dict)  # machine-readable facts for the rule engine

    def add(self, kind: str, label: str, content: str, /, **data: Any) -> str:
        ref = f"E{len(self.items) + 1}"
        self.items.append({"ref": ref, "kind": kind, "label": label, "content": content, "data": data})
        return ref

    @property
    def refs(self) -> set[str]:
        return {i["ref"] for i in self.items}


def _samples_since(db: Session, service: str, since) -> list[dict]:
    rows = db.scalars(
        select(MetricSample).where(MetricSample.service == service, MetricSample.ts >= since).order_by(MetricSample.ts)
    ).all()
    return [r.data for r in rows]


def _baseline(db: Session, service: str, detected) -> dict[str, float]:
    """Median of healthy samples from the 10 minutes before the anomaly began (persisted, survives restarts)."""
    rows = db.scalars(
        select(MetricSample).where(MetricSample.service == service,
                                   MetricSample.ts >= detected - timedelta(minutes=10),
                                   MetricSample.ts <= detected - timedelta(seconds=15))
    ).all()
    healthy = [r.data for r in rows if r.data.get("health") == "healthy"]
    out = {}
    for metric in METRICS:
        vals = sorted(s[metric] for s in healthy if s.get(metric) is not None)
        if len(vals) >= 3:
            out[metric] = vals[len(vals) // 2]
    return out


def build_bundle(db: Session, inc: Incident) -> EvidenceBundle:
    th = get_thresholds(db)
    detected = aware(inc.detected_at)
    bundle = EvidenceBundle(
        incident={
            "id": inc.code, "title": inc.title, "service": inc.service, "severity": inc.severity,
            "detected_at": detected.isoformat(), "status": inc.status, "attempts": inc.attempts,
        }
    )
    f = bundle.features
    f["signals"] = inc.signals
    f["signal_metrics"] = sorted({s["metric"] for s in inc.signals})

    # ---- evidence window: the 45 s before detection, but never earlier than the end of the previous incident on
    # this service. Otherwise peaks and log lines of an incident that was just resolved leak into this one.
    since = detected - timedelta(seconds=45)
    prev_end = db.scalars(
        select(Incident.resolved_at).where(Incident.service == inc.service, Incident.id < inc.id,
                                           Incident.resolved_at.is_not(None))
        .order_by(Incident.resolved_at.desc())
    ).first()
    if prev_end is not None and aware(prev_end) > since:
        since = aware(prev_end)
    f["window_start"] = since.isoformat()

    # ---- metrics: baseline vs peak vs current, from persisted samples
    window = _samples_since(db, inc.service, since)
    latest = live.latest.get(inc.service) or (window[-1] if window else {})
    baseline = _baseline(db, inc.service, detected) or detector.baseline_summary(inc.service)
    f["latest"] = latest
    f["peak"] = {}
    for metric, (key, _u, label) in METRICS.items():
        vals = [s[metric] for s in window if s.get(metric) is not None]
        if not vals:
            continue
        peak, cur = max(vals), latest.get(metric, vals[-1])
        f["peak"][metric] = peak
        base = baseline.get(metric)
        breached = peak > th[key]
        bundle.add(
            "metric", f"{label} ({inc.service})",
            f"{label}: baseline {fmt(metric, base) if base is not None else 'unknown'}, "
            f"current {fmt(metric, cur) if cur is not None else 'n/a'}, peak {fmt(metric, peak)} over "
            f"{len(vals)} samples; threshold {fmt(metric, th[key])} — {'BREACHED' if breached else 'within limits'}",
            metric=metric, baseline=base, current=cur, peak=peak, threshold=th[key], samples=len(vals),
        )

    # ---- anomaly signals
    for s in inc.signals:
        bundle.add("signal", f"Anomaly signal: {s['metric']} ({s['kind']})", s["message"], **s)

    # ---- health / runtime state
    health = latest.get("health", "unknown")
    f["health"] = health
    f["container_status"] = latest.get("container_status")
    f["health_text"] = " ".join(latest.get("health_detail") or []).lower()
    bundle.add(
        "health", "Latest health check",
        f"Health probe result: {health}"
        + (f" — {'; '.join(latest.get('health_detail') or [])}" if latest.get("health_detail") else "")
        + (f"; container/process status: {latest.get('container_status')}" if latest.get("container_status") else "")
        + (f"; availability {latest['availability'] * 100:.0f}%" if latest.get("availability") is not None else "")
        + (f"; process uptime {latest['uptime_s']:.0f}s" if latest.get("uptime_s") is not None else ""),
        health=health, detail=latest.get("health_detail"), container_status=latest.get("container_status"),
    )

    # ---- recent release change (FIXORA phase 5): recorded deploys only, with the version the app reported
    dep = deployments.evidence(db, inc.service, detected)
    f["deployment"] = dep
    if dep:
        cmp = dep.get("comparison") or {}
        changed = [f"{r['metric']} {r['before']:.4g} → {r['after']:.4g}" for r in cmp.get("rules", []) if r["regressed"]]
        bundle.add(
            "deployment", f"Deployment #{dep['id']} ({dep['previous_version']} → {dep['version']})",
            f"Deployment #{dep['id']} changed {inc.service} from {dep['previous_version']} to {dep['version']} "
            f"{dep['seconds_before_detection']}s before this incident was detected (the agent confirmed the app "
            f"reported {dep['version']}). Regression check: {dep['check_status']}"
            + (f" ({'; '.join(changed)})" if changed else "")
            + f". Running version now: {dep['running_version'] or 'unknown'}; "
            + (f"rollback target {dep['rollback_target']} (the release before this deployment)." if dep["rollback_target"]
               else f"no rollback target: {dep['rollback_unavailable_reason']}."),
            **{k: v for k, v in dep.items() if k != "comparison"},
        )

    # ---- prometheus (if the agent could query it)
    prom = {k: v for k, v in (latest.get("prometheus") or {}).items() if v is not None}
    if prom:
        bundle.add(
            "prometheus", "Prometheus query results",
            "; ".join(f"{k} = {v:.4g}" for k, v in prom.items()), **prom,
        )

    # ---- logs: every WARN/ERROR/CRITICAL line individually + INFO context
    # Lines received before the window started belong to an earlier period (or an earlier incident).
    lines = [l for l in live.recent_logs(inc.service, 120, since=since.timestamp())
             if not any(h in l["line"] for h in EXCLUDED_LOG_HINTS)]
    important, context = [], []
    for l in lines:
        m = LOG_LEVEL.search(l["line"])
        lvl = m.group(1) if m else "INFO"
        (important if lvl in ("WARNING", "WARN", "ERROR", "CRITICAL") else context).append(l)
    # de-duplicate repeated error lines but keep counts
    seen: dict[str, dict] = {}
    for l in important:
        key = re.sub(r"\d+", "#", l["line"].split(": ", 1)[-1])[:160]
        if key in seen:
            seen[key]["count"] += 1
            seen[key]["last"] = l["ts"]
        else:
            seen[key] = {"line": l["line"], "first": l["ts"], "last": l["ts"], "count": 1}
    for entry in list(seen.values())[-12:]:
        bundle.add("log", "Application log (warning/error)",
                   f"{entry['line']}" + (f"  [repeated {entry['count']}x until {entry['last']}]" if entry["count"] > 1 else ""),
                   count=entry["count"])
    if context:
        bundle.add("log", "Application log context (recent INFO lines)",
                   "\n".join(l["line"] for l in context[-10:]))
    f["log_text"] = "\n".join(l["line"] for l in lines[-120:]).lower()

    # ---- previous recovery attempts on THIS incident
    attempts = []
    ops = db.scalars(select(RecoveryOperation).where(RecoveryOperation.incident_id == inc.id)).all()
    for op in ops:
        ver = db.scalars(select(Verification).where(Verification.operation_id == op.id)).first()
        outcome = ver.status if ver else op.status
        # A job the agent never picked up did not run, so it says nothing about whether the action works.
        executed = op.dispatched_at is not None
        attempts.append({"action": op.action, "status": op.status, "verification": outcome,
                         "reason": ver.reason if ver else op.error, "executed": executed})
        bundle.add("attempt", f"Previous recovery attempt #{len(attempts)}",
                   (f"Action {op.action} executed with status {op.status}; verification {outcome}"
                    + (f": {ver.reason}" if ver and ver.reason else ""))
                   if executed else
                   f"Action {op.action} was approved but NEVER EXECUTED ({op.status}: {op.error or 'not dispatched'})",
                   action=op.action, verification=outcome, executed=executed)
    f["attempts"] = attempts

    # ---- operational knowledge (FIXORA phase 9): the most similar EARLIER incidents and what was verified for them.
    # Only a passed verification counts as a success. A past outcome is context, not proof the action is safe now.
    from app.knowledge.service import history_for_investigation

    f["history"] = []
    for p in history_for_investigation(db, inc):
        sim = p["similarity"]
        tried = [a for a in p["attempts"] if a["executed"]]
        rec = {"incident": p["code"], "category": p["category"], "status": p["status"],
               "action": p["verified_action"], "duration_s": p["duration_s"], "similarity": sim["score"],
               "failed_actions": sorted({a["action"] for a in tried if a["verification"] == "failed"})}
        f["history"].append(rec)
        why = "; ".join(f"{x['label'].lower()}: {x['reason']}" for x in sim["factors"] if x["points"])
        bundle.add("history", f"Past incident {p['code']} (similarity {sim['score']}/100)",
                   f"{p['code']} '{p['title']}' on {p['service']}: category {p['category'] or 'unknown'}; "
                   f"{p['outcome_label']}"
                   + (f" in {p['duration_s']:.0f}s" if p["duration_s"] else "")
                   + "".join(f"; {a['action']} ran, verification {a['verification'] or 'not recorded'}" for a in tried)
                   + f". Similar because {why or 'of weak overlap'}"
                   + ("" if inc.root_cause_category else
                      " (scored before this incident was diagnosed, so the failure category is not compared yet)")
                   + ". A past outcome is not proof that the same action is right or safe now.", **rec)
    return bundle
