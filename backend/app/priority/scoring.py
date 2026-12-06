"""Incident priority (FIXORA phase 6): a reproducible score from recorded facts, with a reason for every point.

score = severity (25) + affected components (15) + service criticality (15) + customer impact (20)
        + urgency (15) + recovery complexity (10)                                            = 0..100
class:  P1 >= 70 · P2 >= 50 · P3 >= 30 · P4 below

`score()` is a pure function of a facts dict: the same facts always give the same score, and the facts are returned
with it, so anyone can recompute it. `facts_for()` gathers the facts from the database, the dependency map and (for
active incidents only) live component health. Nothing is estimated: a fact that is not recorded scores 0 and says so.
Neither the Copilot nor the UI can change a score; they can only show and explain it.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.schema import EXECUTABLE_ACTIONS
from app.database import aware
from app.database.models import Incident, RecoveryOperation, Verification
from app.impact.topology import NODE_BY_ID
from app.incidents.service import ACTIVE_STATUSES, TERMINAL_STATUSES, iso, latest_diagnosis, now

MODEL_VERSION = "priority-v1"

FACTORS = [  # (key, label, max points, how it is scored)
    ("severity", "Severity", 25, "critical 25 · high 18 · medium 10 · low 4"),
    ("affected", "Affected components", 15,
     "3 per component of the service that is affected (live while active, else from the diagnosis), max 15"),
    ("criticality", "Service criticality", 15, "from the dependency map: critical 15 · high 11 · medium 7 · low 3"),
    ("customer", "Customer impact", 20,
     "customer-facing services only: down 20 · error rate 6 + 14 x min(1, rate / 35%) · slow 10 · degraded 8 · "
     "resource pressure without a customer-visible symptom 4"),
    ("urgency", "Operational urgency", 15,
     "recovery failed 15 · awaiting approval 12 · open or investigating 10 · rejected 8 · recovery running 4 · "
     "resolved 0; +1 per 5 minutes unresolved (max +3), capped at 15"),
    ("complexity", "Recovery complexity", 10,
     "not diagnosed 5 · allowlisted action 2 · monitor only 1 · manual investigation 8; +2 per failed attempt; "
     "+1 if confidence < 50%; max 10"),
]
CLASSES = [(70, "P1", "Respond now"), (50, "P2", "Respond soon"), (30, "P3", "Handle in normal hours"),
           (0, "P4", "Low priority")]

SEVERITY_POINTS = {"critical": 25, "high": 18, "medium": 10, "low": 4}
CRITICALITY_POINTS = {"critical": 15, "high": 11, "medium": 7, "low": 3}
URGENCY_POINTS = {"recovery_failed": 15, "awaiting_approval": 12, "open": 10, "investigating": 10, "rejected": 8,
                  "recovering": 4, "verifying": 4}
COMPLEXITY_POINTS = {"monitor_only": 1, "manual_investigation": 8}
UNHEALTHY = ("degraded", "down")


def classify(total: int) -> tuple[str, str]:
    return next((c, label) for floor, c, label in CLASSES if total >= floor)


# ---------------------------------------------------------------- pure scoring
def score(f: dict[str, Any]) -> dict[str, Any]:
    """Score from facts. Keys: severity, service, affected[], status, minutes_open, recommended_action, confidence,
    failed_attempts, signals{error_rate, latency, health}. Returns total, class, and each factor with its reason."""
    parts: dict[str, tuple[int, str]] = {}

    sev = f.get("severity")
    parts["severity"] = (SEVERITY_POINTS.get(sev, 0), f"severity {sev}" if sev in SEVERITY_POINTS else "severity not recorded")

    affected = f.get("affected") or []
    parts["affected"] = (min(15, 3 * len(affected)),
                         f"{len(affected)} affected: {', '.join(affected)}" if affected else "no affected component recorded")

    node = NODE_BY_ID.get(f.get("service") or "")
    parts["criticality"] = ((CRITICALITY_POINTS[node.criticality], f"{node.label} is {node.criticality} in the dependency map")
                            if node else (0, f"{f.get('service')} is not in the dependency map"))

    s = f.get("signals") or {}
    if not node or not node.customer_facing:
        parts["customer"] = (0, "not a customer-facing service" if node else "customer exposure unknown")
    else:
        options = [(4, "resource pressure, no customer-visible symptom recorded")]
        if s.get("health") == "down":
            options.append((20, "service unavailable to customers"))
        if s.get("health") == "degraded":
            options.append((8, "health check degraded"))
        if s.get("latency"):
            options.append((10, "customers see slow responses (latency over threshold)"))
        if isinstance(s.get("error_rate"), (int, float)):
            e = float(s["error_rate"])
            options.append((round(6 + 14 * min(1.0, e / 0.35)), f"{e * 100:.0f}% of customer requests failed at peak"))
        parts["customer"] = max(options, key=lambda o: o[0])

    st = f.get("status")
    if st in TERMINAL_STATUSES:
        parts["urgency"] = (0, f"resolved ({st.replace('_', ' ')})")
    else:
        base = URGENCY_POINTS.get(st, 0)
        age = min(3, int((f.get("minutes_open") or 0) // 5))
        parts["urgency"] = (min(15, base + age), f"{(st or 'unknown').replace('_', ' ')}"
                            + (f", unresolved for {int(f.get('minutes_open') or 0)} min" if age else ""))

    act = f.get("recommended_action")
    if act is None:
        cx, why = 5, "not diagnosed yet"
    elif act in EXECUTABLE_ACTIONS:
        cx, why = 2, f"one allowlisted action is recommended ({act})"
    else:
        cx, why = COMPLEXITY_POINTS.get(act, 5), ("no automated action; needs an engineer" if act == "manual_investigation"
                                                  else f"recommended: {act}")
    failed = int(f.get("failed_attempts") or 0)
    if failed:
        cx, why = cx + 2 * failed, why + f"; {failed} failed attempt(s)"
    conf = f.get("confidence")
    if isinstance(conf, (int, float)) and conf < 0.5:
        cx, why = cx + 1, why + f"; low confidence ({conf:.0%})"
    parts["complexity"] = (min(10, cx), why)

    total = sum(p for p, _ in parts.values())
    cls, label = classify(total)
    factors = [{"key": k, "label": lbl, "points": parts[k][0], "max": mx, "reason": parts[k][1]}
               for k, lbl, mx, _ in FACTORS]
    top = sorted((x for x in factors if x["points"]), key=lambda x: -x["points"] / x["max"])[:3]
    return {"score": total, "class": cls, "class_label": label, "factors": factors,
            "reasons": [f"{x['label']}: {x['reason']}" for x in top]}


# ---------------------------------------------------------------- facts from recorded data
def _signal_facts(signals: list[dict]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for s in signals or []:
        m, v = s.get("metric"), s.get("value")
        if m == "error_rate" and isinstance(v, (int, float)):
            out["error_rate"] = max(out.get("error_rate", 0.0), float(v))
        elif m == "latency_p95_ms":
            out["latency"] = True
        elif m == "health" and v in UNHEALTHY:
            out["health"] = "down" if v == "down" or out.get("health") == "down" else "degraded"
    return out


def _belongs(node_id: str, service: str) -> bool:
    n = NODE_BY_ID.get(node_id)
    return bool(n) and (n.id == service or n.parent == service)


def facts_for(db: Session, inc: Incident, live_status: dict[str, str] | None, at: datetime) -> dict[str, Any]:
    diag = latest_diagnosis(db, inc.id)
    active = inc.status in ACTIVE_STATUSES
    if active and live_status is not None:
        affected = sorted(n for n, st in live_status.items() if st in UNHEALTHY and _belongs(n, inc.service))
        affected_source = "live component health"
    else:
        named = (diag.payload.get("affected_services") or []) if diag else []
        affected = sorted({n for n in named if _belongs(n, inc.service)} | ({inc.service} if diag else set()))
        affected_source = "the diagnosis" if diag else "nothing recorded"
    failed = 0
    for op in db.scalars(select(RecoveryOperation).where(RecoveryOperation.incident_id == inc.id,
                                                         RecoveryOperation.dispatched_at.is_not(None))):
        ver = db.scalars(select(Verification).where(Verification.operation_id == op.id)).first()
        if op.status in ("failed", "timed_out") or (ver and ver.status == "failed"):
            failed += 1
    end = aware(inc.resolved_at) if inc.resolved_at else at
    conf = None
    if diag:
        conf = (diag.evaluation or {}).get("adjusted_confidence", diag.payload.get("confidence"))
    return {
        "severity": inc.severity, "service": inc.service, "affected": affected, "affected_source": affected_source,
        "status": inc.status, "minutes_open": round((end - aware(inc.detected_at)).total_seconds() / 60, 1),
        "recommended_action": diag.payload.get("recommended_action") if diag else None, "confidence": conf,
        "failed_attempts": failed, "signals": _signal_facts(inc.signals),
    }


def response(inc: Incident, f: dict[str, Any], cls: str) -> str:
    """What to do next, from the incident's state and its diagnosis (never an action the policy would not allow)."""
    act = f.get("recommended_action")
    lead = {"P1": "Respond now.", "P2": "Respond soon.", "P3": "Handle in normal hours.", "P4": "Low priority."}[cls]
    st = inc.status
    if st in TERMINAL_STATUSES:
        return "Resolved; nothing to do. Review the history if it recurs."
    if st in ("open", "investigating") or act is None:
        step = "The AI investigation has not produced a diagnosis yet: read the signals and evidence while it runs."
    elif st in ("recovering", "verifying"):
        step = "Recovery is running: watch verification in the Recovery Centre."
    elif st == "recovery_failed":
        step = ("Recovery failed: read why verification or execution failed and the new diagnosis before "
                "approving anything else.")
    elif st == "rejected":
        step = "An operator rejected the recommendation: decide on a manual fix or start a new investigation."
    elif act in EXECUTABLE_ACTIONS:
        step = (f"Review the diagnosis and, if the evidence holds, approve '{EXECUTABLE_ACTIONS[act]['label']}' in the "
                "Recovery Centre. Nothing runs without that approval.")
    elif act == "manual_investigation":
        step = "No automated action is recommended: hand the evidence to an engineer."
    else:
        step = "Keep watching: no action is recommended yet."
    return f"{lead} {step}"


def investigation_order(inc: Incident, live_status: dict[str, str] | None) -> dict[str, Any]:
    """Which parts of the service to look at first: likely origins before symptoms (from the impact analysis)."""
    if inc.status not in ACTIVE_STATUSES or live_status is None:
        return {"steps": [], "note": "Only shown for active incidents (it uses live component health)."}
    from app.impact.analysis import analyse

    a = analyse({k: v for k, v in live_status.items() if _belongs(k, inc.service)})
    steps = [{"id": o["id"], "label": NODE_BY_ID[o["id"]].label, "status": o["status"], "role": "likely origin",
              "why": o["recommendation"]} for o in a["origins"]]
    steps += [{"id": s["id"], "label": NODE_BY_ID[s["id"]].label, "status": s["status"], "role": "symptom",
               "why": f"Probably caused by {', '.join(NODE_BY_ID[c].label for c in s['explained_by'])}; "
                      "check after its cause is fixed."} for s in a["symptoms"]]
    note = ("Start with the likely origins: they are unhealthy while nothing they depend on is."
            if steps else "No component of this service reports a fault right now; start from the diagnosis evidence.")
    return {"steps": steps, "note": note}


def queue(db: Session, scope: str = "active", limit: int = 20) -> dict[str, Any]:
    from app.api.fixora import observe_health

    at = now()
    live_status, _detail, _m = observe_health(db)
    q = select(Incident)
    if scope == "active":
        q = q.where(Incident.status.in_(ACTIVE_STATUSES))
    rows = db.scalars(q.order_by(Incident.id.desc()).limit(limit)).all()
    out = []
    for inc in rows:
        f = facts_for(db, inc, live_status, at)
        s = score(f)
        out.append({
            "incident": {"id": inc.id, "code": inc.code, "title": inc.title, "service": inc.service,
                         "severity": inc.severity, "status": inc.status, "detected_at": iso(inc.detected_at)},
            **s, "facts": f, "affected_services": f["affected"], "recommended_response": response(inc, f, s["class"]),
            "investigation_order": investigation_order(inc, live_status),
        })
    # Reproducible order: score, then severity, then the older incident first.
    sev = {"critical": 3, "high": 2, "medium": 1, "low": 0}
    out.sort(key=lambda r: (-r["score"], -sev.get(r["incident"]["severity"], -1), r["incident"]["detected_at"] or ""))
    for i, r in enumerate(out, 1):
        r["rank"] = i
    return {"computed_at": iso(at), "model": MODEL_VERSION, "scope": scope,
            "weights": [{"key": k, "label": lbl, "max": mx, "rule": rule} for k, lbl, mx, rule in FACTORS],
            "classes": [{"class": c, "min_score": floor, "label": lbl} for floor, c, lbl in CLASSES],
            "incidents": out}

