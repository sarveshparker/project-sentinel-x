"""The Copilot's tools. Every one is READ-ONLY: it reads the database or the in-memory live view and returns data.

There is deliberately no tool that approves, rejects, recovers, injects failures or runs commands. Those stay behind
the operator key and the approval workflow in the dashboard, so the Copilot (and anyone talking to it) cannot change
system state, whatever a question or a log line says.

Each tool returns `Found` items: a label and link for the UI, and the data the model reads. The service gives every
item a citation ref (C1, C2, …) that answers must cite.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Callable
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database.models import Incident, MetricSample, RecoveryOperation, TimelineEvent
from app.impact.topology import NODES
from app.incidents.service import (
    ACTIVE_STATUSES,
    iso,
    latest_diagnosis,
    now,
    serialize_incident,
)
from app.monitoring.store import live

_CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def clean(text: Any, n: int = 300) -> str:
    """Untrusted text (logs, health details) → printable, bounded."""
    s = _CTRL.sub(" ", str(text if text is not None else ""))
    return s if len(s) <= n else s[: n - 1] + "…"


@dataclass
class Found:
    kind: str
    label: str
    link: str
    data: dict[str, Any]
    untrusted: bool = False  # contains text written by the monitored system (logs, health details)


@dataclass
class Tool:
    name: str
    description: str
    properties: dict[str, Any]
    run: Callable[[Session, dict[str, Any]], list[Found]]
    required: list[str] = field(default_factory=list)

    def schema(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "strict": True,
            "input_schema": {"type": "object", "properties": self.properties,
                             "required": self.required, "additionalProperties": False},
        }


class ToolInputError(ValueError):
    pass


def _int(args: dict, key: str, lo: int, hi: int, default: int) -> int:
    v = args.get(key, default)
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ToolInputError(f"{key} must be an integer from {lo} to {hi}")
    return v


def _enum(args: dict, key: str, allowed: tuple[str, ...], default: str | None = None) -> str:
    v = args.get(key, default)
    if v not in allowed:
        raise ToolInputError(f"{key} must be one of: {', '.join(allowed)}")
    return v


# ---------------------------------------------------------------- tools
def system_status(db: Session, args: dict) -> list[Found]:
    from app.api.routes import metrics  # the same function behind GET /api/metrics

    m = metrics(db)
    sample = (m["target"]["sample"] or {})
    keep = ("health", "cpu_percent", "memory_percent", "latency_p50_ms", "latency_p95_ms", "error_rate",
            "request_rate", "container_status", "age_s")
    return [Found("status", "Live system status", "/", {
        "overall": m["overall"],
        "target": {"service": m["target"]["service"], "status": m["target"]["status"],
                   "reason": clean(m["target"]["reason"]), "availability_10m": m["target"]["availability_10m"],
                   "latest_sample": {k: sample.get(k) for k in keep}},
        "agent": m["agent"],
        "incidents": m["incidents"],
        "thresholds": {k: m["thresholds"][k] for k in ("cpu_percent", "memory_percent", "latency_p95_ms", "error_rate")},
    }, untrusted=True)]


def list_incidents(db: Session, args: dict) -> list[Found]:
    status = _enum(args, "status", ("all", "active", "resolved"), "all")
    limit = _int(args, "limit", 1, 20, 10)
    q = select(Incident).order_by(Incident.id.desc()).limit(limit)
    if status == "active":
        q = q.where(Incident.status.in_(ACTIVE_STATUSES))
    elif status == "resolved":
        q = q.where(Incident.status.not_in(ACTIVE_STATUSES))
    rows = [serialize_incident(db, i) for i in db.scalars(q)]
    keep = ("code", "title", "severity", "status", "detected_at", "resolved_at", "root_cause_category",
            "recommended_action", "confidence", "recovery_status", "recovery_duration_s", "attempts")
    return [Found("incidents", f"Incident list ({status}, {len(rows)} shown)", "/incidents",
                  {"status_filter": status, "count": len(rows), "incidents": [{k: r[k] for k in keep} for r in rows]})]


def get_incident(db: Session, args: dict) -> list[Found]:
    incident_id = _int(args, "incident_id", 1, 10_000_000, 0)
    inc = db.get(Incident, incident_id)
    if not inc:
        raise ToolInputError(f"incident {incident_id} does not exist")
    full = serialize_incident(db, inc, full=True)
    diag = latest_diagnosis(db, inc.id)
    events = db.scalars(select(TimelineEvent).where(TimelineEvent.incident_id == inc.id)
                        .order_by(TimelineEvent.id.desc()).limit(15)).all()
    data = {k: full[k] for k in ("code", "title", "service", "severity", "status", "detected_at", "updated_at",
                                 "resolved_at", "root_cause", "root_cause_category", "recovery_status",
                                 "recovery_duration_s", "attempts")}
    data["signals"] = [clean(s.get("message", s), 200) if isinstance(s, dict) else clean(s, 200) for s in full["signals"]][:10]
    if diag:
        p = diag.payload
        data["diagnosis"] = {"engine": diag.engine, "summary": p.get("summary"), "probable_root_cause": p.get("probable_root_cause"),
                             "recommended_action": p.get("recommended_action"), "action_rationale": p.get("action_rationale"),
                             "confidence": full["confidence"], "risk_level": p.get("risk_level"),
                             "uncertainty_notes": p.get("uncertainty_notes"),
                             "verification_criteria": p.get("verification_criteria")}
    data["approvals"] = [{k: a[k] for k in ("action", "decision", "operator", "created_at")} for a in full["approvals"]]
    data["operations"] = [{k: o[k] for k in ("id", "action", "status", "queued_at", "finished_at", "error")} for o in full["operations"]]
    data["verifications"] = [{k: v[k] for k in ("status", "samples_seen", "reason", "finished_at")} for v in full["verifications"]]
    data["recent_timeline"] = [{"ts": iso(e.ts), "actor": e.actor, "kind": e.kind, "message": clean(e.message, 240)}
                               for e in reversed(events)]
    return [Found("incident", f"{inc.code}: {inc.title}", f"/incidents/{inc.id}", data, untrusted=True)]


def recent_logs(db: Session, args: dict) -> list[Found]:
    limit = _int(args, "limit", 1, 50, 25)
    lines = live.recent_logs(settings.demo_service, limit)
    return [Found("logs", f"Last {len(lines)} log lines of {settings.demo_service}", "/monitoring",
                  {"service": settings.demo_service,
                   "lines": [{"ts": l.get("ts"), "line": clean(l.get("line"), 300)} for l in lines]}, untrusted=True)]


def metric_history(db: Session, args: dict) -> list[Found]:
    minutes = _int(args, "minutes", 1, 120, 15)
    since = now() - timedelta(minutes=minutes)
    rows = db.scalars(select(MetricSample).where(MetricSample.service == settings.demo_service,
                                                 MetricSample.ts >= since).order_by(MetricSample.ts)).all()
    out: dict[str, Any] = {"service": settings.demo_service, "window_minutes": minutes, "samples": len(rows)}
    for k in ("cpu_percent", "memory_percent", "latency_p95_ms", "error_rate"):
        vals = [r.data.get(k) for r in rows if isinstance(r.data.get(k), (int, float))]
        out[k] = ({"min": round(min(vals), 3), "avg": round(sum(vals) / len(vals), 3), "max": round(max(vals), 3),
                   "last": round(vals[-1], 3)} if vals else None)
    out["samples_down"] = sum(1 for r in rows if r.data.get("health") == "down")
    return [Found("metrics", f"Metric summary, last {minutes} min ({len(rows)} samples)", "/monitoring", out)]


def recovery_operations(db: Session, args: dict) -> list[Found]:
    limit = _int(args, "limit", 1, 20, 10)
    ops = db.scalars(select(RecoveryOperation).order_by(RecoveryOperation.id.desc()).limit(limit)).all()
    return [Found("operations", f"Recovery operations (last {len(ops)})", "/recovery", {"operations": [
        {"id": o.id, "incident_id": o.incident_id, "action": o.action, "status": o.status, "requested_by": o.requested_by,
         "queued_at": iso(o.queued_at), "finished_at": iso(o.finished_at), "error": clean(o.error, 200) if o.error else None}
        for o in ops]})]


def impact_analysis(db: Session, args: dict) -> list[Found]:
    from app.api.fixora import observe_health
    from app.impact.analysis import analyse

    status, detail, _ = observe_health(db)
    a = analyse(status)
    return [Found("impact", "Dependency impact analysis", "/impact", {
        "components": [{"id": n.id, "label": n.label, "status": status.get(n.id, "unknown"),
                        "detail": clean(detail.get(n.id, ""), 200), "criticality": n.criticality} for n in NODES],
        "summary": a["summary"],
        "likely_origins": [{"id": o["id"], "rank": o["rank"], "status": o["status"], "score": o["score"],
                            "affected": [r["id"] for r in o["affected"]], "recommendation": o["recommendation"]}
                           for o in a["origins"]],
        "symptoms": a["symptoms"],
        "no_data": a["unknown"],
    }, untrusted=True)]


def component_detail(db: Session, args: dict) -> list[Found]:
    from app.api.fixora import impact_node

    node_id = _enum(args, "component", tuple(n.id for n in NODES))
    d = impact_node(node_id, db)
    br = d["blast_radius"]
    return [Found("component", f"Component: {d['node']['label']}", "/impact", {
        "node": {k: d["node"][k] for k in ("id", "label", "status", "criticality", "customer_facing", "business", "impact_score")}
        | {"detail": clean(d["node"]["detail"], 200)},
        "depends_on": [{"id": r["id"], "strength": r["strength"], "status": r["status"]} for r in d["upstream"]],
        "depended_on_by": [{"id": r["id"], "strength": r["strength"], "status": r["status"]} for r in d["downstream"]],
        "if_it_failed": {"fails": [r["id"] for r in br["affected"]], "degrades": [r["id"] for r in br["at_risk"]],
                         "customer_facing": br["customer_facing"], "keeps_working": br["unaffected_healthy"]},
    }, untrusted=True)]


def priority(db: Session, args: dict) -> list[Found]:
    from app.priority.scoring import queue

    q = queue(db, _enum(args, "scope", ("active", "all")), 8)
    return [Found("priority", "Incident priority queue", "/priority", {
        "model": q["model"], "weights": q["weights"], "classes": q["classes"],
        "incidents": [{"rank": r["rank"], "code": r["incident"]["code"], "title": r["incident"]["title"],
                       "status": r["incident"]["status"], "score": r["score"], "class": r["class"],
                       "factors": [{k: f[k] for k in ("label", "points", "max", "reason")} for f in r["factors"]],
                       "affected": r["affected_services"], "recommended_response": r["recommended_response"],
                       "investigation_order": [s["label"] + f" ({s['role']})" for s in r["investigation_order"]["steps"]]}
                      for r in q["incidents"]],
    })]


def predicted_risks(db: Session, args: dict) -> list[Found]:
    from app.predict.service import predictions

    window = args.get("window", 15)
    if window not in (15, 60) or isinstance(window, bool):
        raise ToolInputError("window must be 15 or 60")
    p = predictions(db, window)
    return [Found("predictions", f"Predicted risks (last {window} min)", "/predict", {
        "window_min": window, "disclaimer": p["method"]["disclaimer"],
        "confirmed_incidents": [f"{i['code']} {i['title']} ({i['status']})" for i in p["confirmed_incidents"]],
        "detected_anomalies": [f"{a['service']}: {a['message']}" for a in p["anomalies"]],
        "services": [{"service": s["service"], "risk_score": s["risk"]["score"], "risk_level": s["risk"]["level_label"],
                      "factors": [f"{f['label']} {f['points']}/{f['max']}: {f['reason']}" for f in s["risk"]["factors"]],
                      "metrics": [{"label": m["label"], "state": m["state"], "summary": m["summary"]}
                                  for m in s["metrics"]]} for s in p["services"]],
    })]


def knowledge_search(db: Session, args: dict) -> list[Found]:
    from app.knowledge.service import search

    q = args.get("query")
    if not isinstance(q, str) or not q.strip() or len(q) > 200:
        raise ToolInputError("query must be 1 to 200 characters")
    r = search(db, q, 8)
    if not r["terms"] and not r["incident_codes"]:  # nothing specific to look for: what has worked, per category
        from app.knowledge.service import overview
        o = overview(db)
        return [Found("knowledge_patterns", "Failure patterns", "/knowledge", {
            "incidents": o["totals"]["incidents"], "verified_recoveries": o["totals"]["verified_recoveries"],
            "patterns": [{"category": p["label"], "count": p["count"], "last": p["last_code"],
                          "actions": [f"{a['action']}: verified {a['verified']}, failed {a['failed']}"
                                      for a in p["actions"]]} for p in o["patterns"][:6]],
            "note": "Only a passed verification counts as a successful recovery.",
        })]
    return [Found("knowledge_search", f"Knowledge search: {clean(q, 60)}", f"/knowledge?q={quote(q[:200])}", {
        "query": clean(q, 200), "matches": r["incident_total"], "searched": r["searched"],
        "incidents": [{"code": h["code"], "title": clean(h["title"], 160), "category": h["category"],
                       "outcome": h["outcome_label"], "root_cause": clean(h["root_cause"], 240),
                       "matched_words": h["matched"],
                       "actions": [f"{a['action']}: verification {a['verification'] or 'not recorded'}"
                                   for a in h["attempts"] if a["executed"]]} for h in r["incidents"][:6]],
        "runbooks": [{"category": rb["category"], "title": rb["title"]} for rb in r["runbooks"][:3]],
        "note": "Only a passed verification counts as a successful recovery.",
    }, untrusted=True)]


def similar_incidents(db: Session, args: dict) -> list[Found]:
    from app.knowledge.service import METHOD, similar_view

    inc_id = args.get("incident_id")
    if not isinstance(inc_id, int) or isinstance(inc_id, bool) or inc_id < 1:
        raise ToolInputError("incident_id must be a positive integer")
    inc = db.get(Incident, inc_id)
    if inc is None:
        raise ToolInputError(f"incident {inc_id} does not exist")
    v = similar_view(db, inc)
    return [Found("knowledge_similar", f"Similar to {inc.code}", f"/knowledge?id={inc.id}", {
        "incident": inc.code, "status": inc.status, "category": v["incident"]["category"],
        "caveat": METHOD["caveat"],
        "similar": [{"code": s["code"], "score": s["similarity"]["score"], "level": s["similarity"]["level"],
                     "why": [f"{f['label']} {f['points']}/{f['max']}: {clean(f['reason'], 120)}"
                             for f in s["similarity"]["factors"]],
                     "outcome": s["outcome_label"], "category": s["category"]} for s in v["similar"]],
        "suggestions": [{"action": g["action"], "state": g["state"], "state_label": g["state_label"],
                         "evidence": g["evidence"],
                         "checks": [f"{c['result']}: {c['name']}: {clean(c['detail'], 200)}" for c in g["checks"]]}
                        for g in v["suggestions"]],
        "runbook": v["runbook"]["title"] if v["runbook"] else None,
    }, untrusted=True)]


def optimization(db: Session, args: dict) -> list[Found]:
    from app.optimize.service import optimize

    window = args.get("window", 1440)
    if window not in (60, 1440, 10080) or isinstance(window, bool):
        raise ToolInputError("window must be 60, 1440 or 10080")
    o = optimize(db, window)
    return [Found("optimization", f"Resource optimisation (last {o['windows'][window]})", "/optimize", {
        "window": o["windows"][window], "disclaimer": o["method"]["disclaimer"],
        "services": [{"service": s["service"], "minutes_of_data": s["minutes"], "cpu_percent": s["cpu"],
                      "memory_mb": s["memory_mb"], "memory_allocation_mb": s["allocation"]["memory_mb"],
                      "allocation_source": s["allocation"]["source"]} for s in o["services"]],
        "findings": [{"kind": f["kind"], "title": f["title"], "evidence": f["evidence"],
                      "recommendation": f["recommendation"], "estimated_savings": f["estimated_savings"],
                      "risks": f["risks"]} for f in o["findings"]],
        "no_finding": [f"{c['service']} {c['kind']}: {c['detail']}" for c in o["checks"]][:12],
        "estimated_total": o["estimated"], "verified": {"memory_mb": o["verified"]["memory_mb"],
                                                        "note": o["verified"]["note"]},
        "pricing": o["pricing"]["note"],
    })]


TOOLS: dict[str, Tool] = {t.name: t for t in (
    Tool("get_system_status", "Current overall health, the monitored service's latest metrics and status, agent "
         "connection, incident counts and detection thresholds.", {}, system_status),
    Tool("list_incidents", "List recent incidents, newest first.", {
        "status": {"type": "string", "enum": ["all", "active", "resolved"], "description": "Which incidents to list."},
        "limit": {"type": "integer", "description": "How many, 1 to 20."}}, list_incidents, ["status", "limit"]),
    Tool("get_incident", "Full detail of one incident: signals, latest AI diagnosis, approvals, recovery operations, "
         "verification results and recent timeline. INC-0007 has incident_id 7.", {
        "incident_id": {"type": "integer", "description": "Numeric incident id."}}, get_incident, ["incident_id"]),
    Tool("get_recent_logs", "Most recent log lines of the monitored service.", {
        "limit": {"type": "integer", "description": "How many lines, 1 to 50."}}, recent_logs, ["limit"]),
    Tool("get_metric_history", "Min/avg/max/last of CPU, memory, p95 latency and error rate over a recent window.", {
        "minutes": {"type": "integer", "description": "Window length in minutes, 1 to 120."}}, metric_history, ["minutes"]),
    Tool("list_recovery_operations", "Recent recovery operations (restart, config rollback, failure injection) and "
         "their outcomes.", {
        "limit": {"type": "integer", "description": "How many, 1 to 20."}}, recovery_operations, ["limit"]),
    Tool("get_impact_analysis", "Dependency map health: which components are unhealthy, the likely origin vs "
         "symptoms, and the recommended investigation order.", {}, impact_analysis),
    Tool("get_component", "One component of the dependency map: what it depends on, what depends on it, and what "
         "would fail if it went down.", {
        "component": {"type": "string", "enum": [n.id for n in NODES], "description": "Component id."}},
         component_detail, ["component"]),
    Tool("get_incident_priority", "Incidents ranked by CODE HIRA's reproducible priority score (0-100): the factor "
         "breakdown and reasons, affected components, investigation order and recommended response. Scores are "
         "computed by the backend; explain them, never change them.", {
        "scope": {"type": "string", "enum": ["active", "all"], "description": "Active incidents or recent ones."}},
         priority, ["scope"]),
    Tool("get_predicted_risks", "Trend-based predicted risks, kept apart from confirmed incidents and detected anomalies: "
         "per service a risk score with its factors, and per metric whether it is rising, falling or stable, with a "
         "time-to-threshold estimate only when statistically defensible. Estimates, never certainties.", {
        "window": {"type": "integer", "enum": [15, 60], "description": "Look-back window in minutes."}},
         predicted_risks, ["window"]),
    Tool("search_knowledge", "Search past incidents (titles, root causes, diagnoses, signals, recovery actions and "
         "verification results) and the runbooks by keywords. Only a passed verification counts as a success.", {
        "query": {"type": "string", "description": "Keywords, 1 to 200 characters."}}, knowledge_search, ["query"]),
    Tool("get_similar_incidents", "Incidents most similar to one incident (score 0-100 with reasons), what was "
         "verified for them, and suggested actions, each re-checked against current conditions and recovery policy "
         "(eligible, caution, blocked, manual). A past success is evidence, not proof that an action is safe now.", {
        "incident_id": {"type": "integer", "description": "Numeric incident id."}}, similar_incidents, ["incident_id"]),
    Tool("get_optimization", "Read-only resource review: CPU and memory use against the allocation, over-provisioned "
         "memory, excessive usage, repeated CPU spikes, memory only released by restarts, idle demo service. ESTIMATED "
         "savings are kept apart from VERIFIED savings; money only when a price is configured. CODE HIRA never changes "
         "infrastructure.", {
        "window": {"type": "integer", "enum": [60, 1440, 10080], "description": "Window in minutes."}},
         optimization, ["window"]),
)}


def run_tool(db: Session, name: str, args: Any) -> list[Found]:
    """Run an allowlisted tool with validated arguments. Unknown tools and bad arguments raise ToolInputError."""
    tool = TOOLS.get(name)
    if not tool:
        raise ToolInputError(f"unknown tool {name!r}")
    if not isinstance(args, dict) or set(args) - set(tool.properties):
        raise ToolInputError("unexpected arguments")
    return tool.run(db, args)
