"""Operational knowledge (FIXORA phase 9): search, similar incidents, failure patterns and suggestions.

Everything is computed on demand from what CODE HIRA already stores (incidents, diagnoses, recovery operations,
verifications) plus the versioned runbooks in runbooks.py. Nothing here changes state, and no function here can start
a recovery: suggestions only say whether the normal approval workflow would accept an action right now.

Methods (deterministic, explained in METHOD and shown in the UI):
  search      keyword match with field weights and inverse document frequency; every result lists the matched words
  similarity  0-100: same failure category 40, shared anomaly signals 30 (Jaccard), same service 10, shared words in
              title/cause/summary 20 (Jaccard, full marks at 0.5)
  success     only a recovery whose verification PASSED counts; an operation that ran without a passed verification
              does not, and a job that never ran says nothing either way
  suggestions past outcomes on similar incidents + the runbook for the incident's category, each re-checked against
              the current incident status, the current diagnosis, the allowlist, the release now running, the agent
              and earlier attempts on this incident; they never bypass approval
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from statistics import median
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.schema import ALL_ACTIONS, EXECUTABLE_ACTIONS
from app.database import aware
from app.database.models import Diagnosis, Incident, RecoveryOperation, Verification
from app.incidents.service import ACTIVE_STATUSES, TERMINAL_STATUSES, iso, now
from app.knowledge.runbooks import RUNBOOK_VERSION, all_runbooks, runbook

MAX_RECORDS = 500  # newest incidents considered; older ones are listed as not searched
SHOW_SIMILAR_FROM = 25
STRONG, PARTIAL = 70, 45
INCIDENT_ACTIONS = tuple(EXECUTABLE_ACTIONS)
APPROVABLE = ("awaiting_approval", "recovery_failed", "rejected")  # == recovery.service.APPROVABLE_STATUSES (tested)

CATEGORY_LABEL = {
    "cpu_saturation": "CPU saturation", "memory_exhaustion": "Memory exhaustion",
    "dependency_failure": "Dependency failure", "service_crash": "Service crash",
    "configuration_fault": "Configuration fault", "latency_degradation": "Latency degradation",
    "deployment_regression": "Deployment regression", "unknown": "Unknown cause",
}
SIGNAL_LABEL = {"cpu_percent": "CPU", "memory_percent": "memory", "latency_p95_ms": "p95 latency",
                "error_rate": "error rate", "health": "health check", "deployment": "deployment"}
SIGNAL_WORDS = {"cpu_percent": "cpu processor", "memory_percent": "memory ram leak", "latency_p95_ms": "latency slow p95",
                "error_rate": "error errors 5xx failures", "health": "health down unavailable crash",
                "deployment": "deployment deploy release"}
ACTION_LABEL = {"restart_container": "Restart the service", "rollback_config": "Roll back configuration",
                "rollback_deployment": "Roll back the release", "monitor_only": "Monitor only",
                "manual_investigation": "Manual investigation"}
ACTION_PAST = {"restart_container": "a restart", "rollback_config": "a configuration rollback",
               "rollback_deployment": "a release rollback"}
STATE_LABEL = {"eligible": "Can be proposed for approval", "caution": "Possible, with cautions",
               "blocked": "Not usable now", "manual": "Manual step (nothing is executed)",
               "not_needed": "Incident already resolved"}
STATE_ORDER = {"eligible": 0, "caution": 1, "manual": 2, "blocked": 3, "not_needed": 4}

METHOD = {
    "search": "Keyword match over incident titles, services, failure categories, root causes, diagnosis summaries, "
              "anomaly signals, recovery actions and verification results, and over the runbooks. Rare words weigh "
              "more than common ones; titles and categories weigh more than summaries. Each result lists the words "
              "that matched.",
    "similarity": [
        {"label": "Same failure category", "max": 40, "rule": "40 if both incidents were diagnosed with the same "
         "category (unknown does not count)."},
        {"label": "Shared anomaly signals", "max": 30, "rule": "30 × the share of signals in common (Jaccard)."},
        {"label": "Same service", "max": 10, "rule": "10 if it happened on the same service."},
        {"label": "Shared words", "max": 20, "rule": "Words in common in the title, root cause and summary "
         "(Jaccard; full marks at 0.5)."},
    ],
    "levels": {"strong": STRONG, "partial": PARTIAL, "weak": SHOW_SIMILAR_FROM},
    "success": "A past recovery counts as successful only if CODE HIRA's verification passed. An operation that ran "
               "but failed or was never verified does not count, and a job that never ran is ignored.",
    "validation": [
        "The action is in the recovery allowlist (executable actions only).",
        "The incident is waiting for an approval decision (not still being investigated, not mid-recovery).",
        "The current diagnosis proposes the action; otherwise the approval workflow would refuse it.",
        "For a release rollback: a previous release is recorded and the running release is known.",
        "It has not already failed verification on this incident (a caution, not a block).",
        "The failure category and the release running now match the past successes (cautions if not).",
        "The recovery agent is connected (a caution: an approved job would wait).",
    ],
    "caveat": "A past success is evidence, not proof that the same action is safe now. Every suggestion is re-checked "
              "against current conditions when it is shown, and still needs an operator's approval in the "
              "Recovery Centre. Knowledge cannot start, approve or run anything.",
}

# ---------------------------------------------------------------- text
_WORD = re.compile(r"[a-z0-9]+")
STOP = frozenset(
    "a an and are as at be been by can could did do does for from had has have how i in into is it its me my no not "
    "of on or our so than that the their them then there these this those to was we were what when where which who "
    "why will with you your after before again any all also just only same very more most about over under via per "
    "incident incidents service happen happened ever past previous last time times fix fixed fixes worked work works "
    "similar before solution solutions runbook runbooks procedure procedures playbook knowledge seen help show tell "
    "find search like kind anything something thing way should would use used go".split())


def _stem(w: str) -> str:
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith("es") and w[-3] in "sxz":
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def tokens(text: Any) -> list[str]:
    words = _WORD.findall(str(text or "").lower().replace("_", " "))
    return [_stem(w) for w in words if w not in STOP and len(w) > 1]


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


# ---------------------------------------------------------------- records
def _attempt(op: RecoveryOperation, ver: Verification | None) -> dict[str, Any]:
    after = (ver.after if ver else None) or {}
    return {
        "operation_id": op.id, "action": op.action, "action_label": ACTION_LABEL.get(op.action, op.action),
        "status": op.status, "executed": op.dispatched_at is not None,
        "verification": ver.status if ver else None,
        "reason": (ver.reason if ver else None) or op.error,
        "at": iso(op.queued_at),
        # the release the app reported: after recovery if verified, else before the operation
        "version": after.get("version") or (op.before_metrics or {}).get("version"),
    }


def _outcome(inc: Incident, attempts: list[dict]) -> tuple[str, str, str | None]:
    verified = next((a for a in reversed(attempts) if a["verification"] == "passed"), None)
    if inc.status == "recovered":
        return ("verified_recovery", f"Recovered after {ACTION_PAST.get(verified['action'], verified['action'])} (verified)" if verified
                else "Recovered", verified["action"] if verified else None)
    if inc.status == "auto_resolved":
        return "auto_resolved", "Back to normal without a verified action", None
    if inc.status in ACTIVE_STATUSES:
        return "active", f"Still active ({inc.status.replace('_', ' ')})", None
    return inc.status, inc.status.replace("_", " "), None


def records(db: Session, incidents: list[Incident]) -> list[dict[str, Any]]:
    """One knowledge record per incident: what happened, why (diagnosis), what was tried and what was verified."""
    ids = [i.id for i in incidents]
    if not ids:
        return []
    diags: dict[int, Diagnosis] = {}
    for d in db.scalars(select(Diagnosis).where(Diagnosis.incident_id.in_(ids)).order_by(Diagnosis.id)):
        diags[d.incident_id] = d  # ascending, so the latest wins
    vers = {v.operation_id: v for v in db.scalars(select(Verification).where(Verification.incident_id.in_(ids)))}
    ops: dict[int, list[RecoveryOperation]] = defaultdict(list)
    for op in db.scalars(select(RecoveryOperation).where(RecoveryOperation.incident_id.in_(ids),
                                                         RecoveryOperation.action.in_(INCIDENT_ACTIONS))
                         .order_by(RecoveryOperation.id)):
        ops[op.incident_id].append(op)

    out = []
    for inc in incidents:
        d = diags.get(inc.id)
        p = d.payload if d else {}
        attempts = [_attempt(op, vers.get(op.id)) for op in ops[inc.id]]
        outcome, outcome_label, verified_action = _outcome(inc, attempts)
        category = inc.root_cause_category or p.get("root_cause_category")
        signals = sorted({s.get("metric") for s in (inc.signals or []) if s.get("metric")})
        out.append({
            "id": inc.id, "code": inc.code, "title": inc.title, "service": inc.service, "severity": inc.severity,
            "status": inc.status, "detected_at": iso(inc.detected_at), "resolved_at": iso(inc.resolved_at),
            "duration_s": inc.recovery_duration_s,
            "category": category, "category_label": CATEGORY_LABEL.get(category or "", "Not diagnosed"),
            "root_cause": inc.root_cause or p.get("probable_root_cause"),
            "summary": p.get("summary"),
            "diagnosis": {"engine": d.engine, "recommended_action": p.get("recommended_action"),
                          "confidence": p.get("confidence")} if d else None,
            "signals": signals, "signal_labels": [SIGNAL_LABEL.get(s, s) for s in signals],
            "signal_messages": [str(s.get("message", ""))[:200] for s in (inc.signals or [])][:6],
            "attempts": attempts,
            "outcome": outcome, "outcome_label": outcome_label, "verified_action": verified_action,
        })
    return out


def recent_records(db: Session) -> list[dict[str, Any]]:
    return records(db, list(db.scalars(select(Incident).order_by(Incident.id.desc()).limit(MAX_RECORDS))))


def _record_of(db: Session, inc: Incident, pool: list[dict]) -> dict:
    return next((r for r in pool if r["id"] == inc.id), None) or records(db, [inc])[0]


# ---------------------------------------------------------------- search
def _incident_fields(r: dict) -> list[tuple[float, list[str]]]:
    attempts = r["attempts"]
    return [
        (3.0, tokens(r["title"])),
        (2.0, tokens(r["service"])),
        (3.0, tokens(f"{r['category'] or ''} {r['category_label']}")),
        (2.0, tokens(r["root_cause"])),
        (1.0, tokens(r["summary"])),
        (2.0, tokens(" ".join(SIGNAL_WORDS.get(s, s) for s in r["signals"]))),
        (1.0, tokens(" ".join(r["signal_messages"]))),
        (1.5, tokens(" ".join(f"{a['action']} {a['action_label']}" for a in attempts))),
        (1.0, tokens(" ".join(f"verification {a['verification']} {a['reason'] or ''}" for a in attempts
                              if a["verification"]))),
        (1.0, tokens(r["outcome_label"])),
    ]


def _runbook_fields(rb: dict) -> list[tuple[float, list[str]]]:
    return [
        (3.0, tokens(f"{rb['title']} {rb['category']}")),
        (2.0, tokens(" ".join(rb["symptoms"]))),
        (1.0, tokens(" ".join(rb["checks"]))),
        (1.5, tokens(" ".join(f"{a['action']} {ACTION_LABEL.get(a['action'], '')} {a['when']} {a['why']}"
                              for a in rb["actions"]))),
        (1.0, tokens(" ".join(rb["cautions"] + rb["verification"]))),
    ]


def _rank(query: list[str], docs: list[list[tuple[float, list[str]]]]) -> list[tuple[float, list[str]]]:
    n = len(docs)
    sets = [[(w, set(t)) for w, t in fields] for fields in docs]
    df = Counter(q for doc in sets for q in set(query) if any(q in s for _w, s in doc))
    out = []
    for doc in sets:
        score, matched = 0.0, []
        for q in dict.fromkeys(query):
            best = max((w for w, s in doc if q in s), default=0.0)
            if best:
                score += best * math.log(1 + n / df[q])
                matched.append(q)
        coverage = len(matched) / len(set(query))
        out.append((round(score * (0.5 + 0.5 * coverage), 2), matched))
    return out


INC_CODE = re.compile(r"\binc-?0*(\d{1,7})\b", re.I)


def search(db: Session, q: str, limit: int = 20) -> dict[str, Any]:
    pool = recent_records(db)
    query = tokens(INC_CODE.sub(" ", q))
    codes = {int(m) for m in INC_CODE.findall(q)}
    inc_hits: list[dict] = []
    if query or codes:
        ranked = _rank(query, [_incident_fields(r) for r in pool]) if query else [(0.0, [])] * len(pool)
        for r, (score, matched) in zip(pool, ranked):
            exact = r["id"] in codes
            if exact or score > 0:
                inc_hits.append({**r, "score": 1000.0 if exact else score,
                                 "matched": (["code"] if exact else []) + matched})
        inc_hits.sort(key=lambda h: (-h["score"], -h["id"]))
    rbs = all_runbooks()
    rb_hits = []
    if query:
        for rb, (score, matched) in zip(rbs, _rank(query, [_runbook_fields(rb) for rb in rbs])):
            if score > 0:
                rb_hits.append({"category": rb["category"], "title": rb["title"], "version": rb["version"],
                                "symptoms": rb["symptoms"], "score": score, "matched": matched})
        rb_hits.sort(key=lambda h: -h["score"])
        rb_hits = [h for h in rb_hits if h["score"] >= rb_hits[0]["score"] / 2]  # drop incidental one-word matches
    return {
        "query": q, "terms": list(dict.fromkeys(query)), "incident_codes": sorted(codes),
        "incidents": inc_hits[:limit], "incident_total": len(inc_hits),
        "runbooks": rb_hits[:5], "searched": len(pool), "method": METHOD["search"],
    }


# ---------------------------------------------------------------- similarity
def _text(r: dict) -> set[str]:
    # The service name says nothing about the failure (and is scored on its own), so its words are left out.
    return set(tokens(f"{r['title']} {r['root_cause'] or ''} {r['summary'] or ''}")) - set(tokens(r["service"]))


def similarity(a: dict, b: dict) -> dict[str, Any]:
    factors = []
    known = a["category"] and b["category"] and "unknown" not in (a["category"], b["category"])
    same_cat = known and a["category"] == b["category"]
    factors.append({"label": "Same failure category", "max": 40, "points": 40 if same_cat else 0,
                    "reason": (f"both {CATEGORY_LABEL.get(a['category'], a['category'])}" if same_cat else
                               f"{b['category_label']} vs {a['category_label']}" if known else
                               "not comparable: one of them has no known category")})
    sa, sb = set(a["signals"]), set(b["signals"])
    j = _jaccard(sa, sb)
    factors.append({"label": "Shared anomaly signals", "max": 30, "points": round(30 * j),
                    "reason": (f"{', '.join(SIGNAL_LABEL.get(s, s) for s in sorted(sa & sb))} "
                               f"({len(sa & sb)} of {len(sa | sb)})" if sa & sb else "no signal in common")})
    same_svc = a["service"] == b["service"]
    factors.append({"label": "Same service", "max": 10, "points": 10 if same_svc else 0,
                    "reason": b["service"] if same_svc else f"{b['service']}, not {a['service']}"})
    ta, tb = _text(a), _text(b)
    jt = _jaccard(ta, tb)
    shared = sorted(ta & tb)[:6]
    factors.append({"label": "Shared words", "max": 20, "points": round(20 * min(1.0, jt / 0.5)),
                    "reason": ", ".join(shared) if shared else "none"})
    score = sum(f["points"] for f in factors)
    level = "strong" if score >= STRONG else "partial" if score >= PARTIAL else "weak"
    return {"score": score, "level": level, "factors": factors}


def similar_records(db: Session, inc: Incident, limit: int = 5, pool: list[dict] | None = None,
                    before_only: bool = False) -> tuple[dict, list[dict]]:
    pool = pool if pool is not None else recent_records(db)
    target = _record_of(db, inc, pool)
    out = []
    for r in pool:
        if r["id"] == inc.id or (before_only and r["id"] > inc.id):
            continue
        sim = similarity(target, r)
        if sim["score"] >= SHOW_SIMILAR_FROM:
            out.append({**r, "similarity": sim, "earlier": r["id"] < inc.id})
    out.sort(key=lambda r: (-r["similarity"]["score"], -r["id"]))
    return target, out[:limit]


# ---------------------------------------------------------------- suggestions
def _check(name: str, result: str, detail: str) -> dict[str, str]:
    return {"name": name, "result": result, "detail": detail}  # result: pass|fail|warn|info


def validate(db: Session, inc: Incident, target: dict, action: str, verified: list[dict],
             failed: list[dict]) -> tuple[str, list[dict]]:
    """Re-check one suggested action against the current incident, diagnosis, allowlist, release and agent."""
    from app.deployments import service as deployments
    from app.incidents.service import latest_diagnosis
    from app.monitoring.store import live

    checks: list[dict] = []
    executable = action in EXECUTABLE_ACTIONS
    terminal = inc.status in TERMINAL_STATUSES
    if executable:
        checks.append(_check("Allowlisted action", "pass", f"{action} is in the recovery allowlist."))
    else:
        checks.append(_check("Automated action", "info", "Not an automated action: a person does this; CODE HIRA "
                             "executes nothing."))
    if terminal:
        checks.append(_check("Incident needs recovery", "info", f"{inc.code} is already "
                             f"{inc.status.replace('_', ' ')}; there is nothing to approve."))
    elif executable:
        if inc.status in APPROVABLE:
            checks.append(_check("Waiting for a decision", "pass", f"{inc.code} is waiting for an approval decision."))
        elif inc.status in ("recovering", "verifying"):
            checks.append(_check("Waiting for a decision", "fail", "A recovery operation is running; wait for its "
                                 "verification before considering another action."))
        else:
            checks.append(_check("Waiting for a decision", "fail", "The investigation has not finished; approval "
                                 "opens once a diagnosis exists."))
        d = latest_diagnosis(db, inc.id)
        p = d.payload if d else {}
        if action == p.get("recommended_action"):
            checks.append(_check("Proposed by the current diagnosis", "pass",
                                 f"The latest diagnosis ({d.engine}) recommends it."))
        elif action in (p.get("alternative_actions") or []):
            checks.append(_check("Proposed by the current diagnosis", "pass",
                                 f"The latest diagnosis ({d.engine}) lists it as an alternative."))
        else:
            checks.append(_check("Proposed by the current diagnosis", "fail",
                                 "The latest diagnosis does not propose it, so the approval workflow would refuse it. "
                                 "Re-investigate if the evidence has changed." if d else
                                 "There is no diagnosis yet."))
        here = [a for a in target["attempts"] if a["action"] == action and a["executed"]
                and a["verification"] == "failed"]
        if here:
            checks.append(_check("Not already failed here", "warn", f"Already tried on {inc.code}; verification "
                                 f"failed: {here[-1]['reason'] or 'no reason recorded'}."))
        if action == "rollback_deployment":
            _dep, version, why = deployments.rollback_target(db, inc.service)
            checks.append(_check("Previous release known", "pass" if version else "fail",
                                 f"Would roll back to {version}." if version else f"Rollback not possible: {why}."))
        checks.append(_check("Recovery agent connected", "pass" if live.agent.online else "warn",
                             "The agent is online." if live.agent.online else
                             "The agent is offline; an approved job would wait until it reconnects."))
    if verified:
        cats = sorted({v["category"] for v in verified if v["category"]})
        cur = target["category"]
        if cur and cats and cur not in cats:
            checks.append(_check("Same kind of failure", "warn", f"It worked for {', '.join(CATEGORY_LABEL.get(c, c) for c in cats)}; "
                                 f"this incident is diagnosed as {CATEGORY_LABEL.get(cur, cur)}."))
        elif cur in cats:
            checks.append(_check("Same kind of failure", "pass", f"It worked on {CATEGORY_LABEL.get(cur, cur)} before."))
        versions = sorted({v["version"] for v in verified if v["version"]})
        running = deployments.running_version(inc.service)
        if running and versions and running not in versions:
            checks.append(_check("Same release", "warn", f"It worked on release {', '.join(versions)}; "
                                 f"{running} is running now."))
        elif running and running in versions:
            checks.append(_check("Same release", "pass", f"It worked on {running}, which is running now."))
        if len(failed) > len(verified):
            checks.append(_check("Track record", "warn", f"On similar incidents it failed verification more often "
                                 f"({len(failed)}) than it passed ({len(verified)})."))
    elif executable and not terminal:
        checks.append(_check("Track record", "info", "No verified success on a similar incident; this comes from the "
                             "runbook only."))
    if executable and not terminal:
        checks.append(_check("Human approval", "info", "Still needs an operator's approval in the Recovery Centre. "
                             "Knowledge cannot start, approve or run it."))

    results = {c["result"] for c in checks}
    state = ("not_needed" if terminal else "manual" if not executable else "blocked" if "fail" in results
             else "caution" if "warn" in results else "eligible")
    return state, checks


def suggestions(db: Session, inc: Incident, target: dict, similar: list[dict]) -> list[dict[str, Any]]:
    by_action: dict[str, dict[str, list]] = {}
    for s in similar:
        for a in s["attempts"]:
            if not a["executed"] or a["verification"] not in ("passed", "failed"):
                continue  # a job that never ran, or is still verifying, proves nothing
            ev = {"incident_id": s["id"], "code": s["code"], "similarity": s["similarity"]["score"],
                  "category": s["category"], "version": a["version"], "reason": a["reason"], "at": a["at"]}
            rec = by_action.setdefault(a["action"], {"verified": [], "failed": []})
            rec["verified" if a["verification"] == "passed" else "failed"].append(ev)
    rb = runbook(target["category"]) if target["category"] else None
    rb_actions = {a["action"]: a for a in (rb["actions"] if rb else [])}
    out = []
    for action in dict.fromkeys([*by_action, *rb_actions]):
        if action not in ALL_ACTIONS:
            continue
        rec = by_action.get(action, {"verified": [], "failed": []})
        state, checks = validate(db, inc, target, action, rec["verified"], rec["failed"])
        v, f = len(rec["verified"]), len(rec["failed"])
        evidence = (f"Verified on {v} similar incident(s)" if v else "No verified success on a similar incident") + (
            f"; failed verification on {f}" if f else "") + "."
        out.append({
            "action": action, "label": ACTION_LABEL.get(action, action), "executable": action in EXECUTABLE_ACTIONS,
            "state": state, "state_label": STATE_LABEL[state], "checks": checks,
            "verified": rec["verified"], "failed": rec["failed"], "evidence": evidence,
            "runbook": {"category": rb["category"], "when": rb_actions[action]["when"],
                        "why": rb_actions[action]["why"]} if action in rb_actions else None,
            "support": sum(e["similarity"] for e in rec["verified"]),
        })
    out.sort(key=lambda s: (STATE_ORDER[s["state"]], -s["support"], -len(s["verified"])))
    return out


def similar_view(db: Session, inc: Incident, limit: int = 5) -> dict[str, Any]:
    pool = recent_records(db)
    target, similar = similar_records(db, inc, limit=limit, pool=pool)
    return {
        "computed_at": iso(now()), "incident": target, "similar": similar,
        "suggestions": suggestions(db, inc, target, similar),
        "runbook": runbook(target["category"]) if target["category"] else None,
        "searched": len(pool), "method": METHOD,
    }


# ---------------------------------------------------------------- patterns
def overview(db: Session) -> dict[str, Any]:
    pool = recent_records(db)
    week = now() - timedelta(days=7)
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in pool:
        groups[r["category"] or "undiagnosed"].append(r)
    patterns = []
    for cat, rs in groups.items():
        actions: dict[str, dict[str, int]] = defaultdict(lambda: {"verified": 0, "failed": 0})
        for r in rs:
            for a in r["attempts"]:
                if a["executed"] and a["verification"] in ("passed", "failed"):
                    actions[a["action"]]["verified" if a["verification"] == "passed" else "failed"] += 1
        combos = Counter(tuple(r["signal_labels"]) for r in rs if r["signals"])
        durations = [r["duration_s"] for r in rs if r["outcome"] == "verified_recovery" and r["duration_s"]]
        recent = [r for r in rs if r["detected_at"] and aware(datetime.fromisoformat(r["detected_at"])) >= week]
        patterns.append({
            "category": cat, "label": CATEGORY_LABEL.get(cat, "Not diagnosed yet"),
            "count": len(rs), "last_7_days": len(recent), "repeated": len(recent) >= 3,
            "last_seen": max(r["detected_at"] for r in rs), "last_code": rs[0]["code"], "last_id": rs[0]["id"],
            "services": sorted({r["service"] for r in rs}),
            "signal_patterns": [{"signals": list(k), "count": n} for k, n in combos.most_common(3)],
            "outcomes": dict(Counter(r["outcome"] for r in rs)),
            "actions": [{"action": a, "label": ACTION_LABEL.get(a, a), **c} for a, c in
                        sorted(actions.items(), key=lambda kv: -kv[1]["verified"])],
            "median_recovery_s": round(median(durations), 1) if durations else None,
            "has_runbook": runbook(cat) is not None,
        })
    patterns.sort(key=lambda p: (-p["count"], p["category"]))
    executed = [a for r in pool for a in r["attempts"] if a["executed"]]
    total = db.scalar(select(func.count(Incident.id))) or 0
    return {
        "computed_at": iso(now()),
        "totals": {
            "incidents": len(pool),
            "verified_recoveries": sum(r["outcome"] == "verified_recovery" for r in pool),
            "auto_resolved": sum(r["outcome"] == "auto_resolved" for r in pool),
            "active": sum(r["outcome"] == "active" for r in pool),
            "actions_run": len(executed),
            "verification_passed": sum(a["verification"] == "passed" for a in executed),
            "verification_failed": sum(a["verification"] == "failed" for a in executed),
        },
        "patterns": patterns,
        "runbooks": [{"category": rb["category"], "title": rb["title"], "symptoms": rb["symptoms"],
                      "actions": [a["action"] for a in rb["actions"]]} for rb in all_runbooks()],
        "runbook_version": RUNBOOK_VERSION,
        "searched": len(pool), "not_searched": max(0, total - len(pool)),
        "method": METHOD,
    }


# ---------------------------------------------------------------- investigation evidence
def history_for_investigation(db: Session, inc: Incident, limit: int = 5) -> list[dict[str, Any]]:
    """Earlier incidents most similar to this one, with what was verified, for the AI evidence bundle."""
    _t, similar = similar_records(db, inc, limit=limit, before_only=True)
    return [s for s in similar if s["outcome"] != "active"]
