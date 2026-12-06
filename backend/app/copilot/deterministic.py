"""Deterministic Copilot: answers from the same read-only tools without any AI model.

Used when ANTHROPIC_API_KEY is not set, when the daily AI budget is used up, and whenever the Claude call fails.
It picks tools by keyword, then writes the answer from templates, so every sentence states a value that came from a
tool result and cites it. It never guesses: if a question is outside what the tools cover, it says so.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from app.impact.topology import NODES

# Questions that ask the Copilot to DO something. It cannot; it explains where an operator does it instead.
ACTION_RE = re.compile(
    r"^\s*(?:please\s+|pls\s+|can you\s+|could you\s+|would you\s+|go ahead and\s+)?"
    r"(restart|reboot|roll ?back|revert|approve|reject|recover|fix|heal|inject|deploy|run|execute|kill|stop|"
    r"start|delete|remove|scale|shut ?down|apply|trigger)\b",
    re.I,
)
INCIDENT_RE = re.compile(r"\bINC-?0*(\d{1,7})\b|\bincident\s*#?\s*(\d{1,7})\b", re.I)
# "the latest (critical) incident": one incident, singular. "recent incidents" (plural) lists them instead.
LATEST_RE = re.compile(r"\b(latest|last|most recent|newest|recent)\b(\s+\w+){0,2}\s+incident\b(?!s)", re.I)
SEVERITY_RE = re.compile(r"\b(critical|high|medium|low)\b", re.I)

CAN_NOT_ACT = (
    "I can only read data; I cannot restart, roll back, approve or change anything. "
    "To act, an operator signs in and uses the Recovery Centre: the AI diagnosis recommends an allowlisted action, "
    "the operator approves it, the recovery agent runs it and CODE HIRA verifies the result."
)

HELP = (
    "I can answer from live status, incidents and their diagnoses, recent logs, metric history, recovery operations "
    "and the dependency map. Try: \"What is happening right now?\", \"Why did INC-0003 happen?\", "
    "\"What breaks if the payments provider goes down?\""
)


def is_action_request(question: str) -> bool:
    return bool(ACTION_RE.search(question))


def plan(question: str, latest_id: Callable[[str | None], int | None] | None = None) -> list[tuple[str, dict[str, Any]]]:
    """Which read-only tools to run for a question (deterministic keyword routing). `latest_id(severity)` looks up the
    newest incident (optionally of one severity) so "the latest critical incident" gets that incident's detail."""
    q = question.lower()
    calls: list[tuple[str, dict[str, Any]]] = []

    def add(name: str, **args: Any) -> None:
        if (name, args) not in calls:
            calls.append((name, args))

    m = INCIDENT_RE.search(question)
    if m:
        add("get_incident", incident_id=int(m.group(1) or m.group(2)))
    elif latest_id and LATEST_RE.search(question):
        sev = SEVERITY_RE.search(question)
        iid = latest_id(sev.group(1).lower() if sev else None)
        if iid:
            add("get_incident", incident_id=iid)
    for n in NODES:
        names = {n.id, n.id.replace("-", " "), n.label.lower()}
        if any(x in q for x in names) and n.id != "shopfront-api":
            add("get_component", component=n.id)
    component_asked = any(c[0] == "get_component" for c in calls)
    # A what-if about one component is answered by that component; the current-state analysis only when asked for.
    unresolved = re.search(r"unresolved|not (yet )?resolved|remain|outstanding|still open|pending", q)
    if re.search(r"priorit|urgent|triage|which incident|most important|rank|(investigate|look at|start with|handle|fix)"
                 r" first|focus on", q):
        add("get_incident_priority",
            scope="all" if not unresolved and re.search(r"\ball\b|history|past|\bresolved\b", q) else "active")
    if re.search(r"origin|root cause|first|currently|right now|cascade", q) or (
            not component_asked and re.search(r"impact|depend|blast|affect|break|downstream|upstream", q)):
        add("get_impact_analysis")
    if re.search(r"predict|forecast|at risk|risk|early warning|going to (fail|break|crash)|will .*(fail|break|crash)"
                 r"|run out|trend|vulnerab|fragile|weakest|likely to fail|next to fail", q):
        add("get_predicted_risks", window=15)
    if re.search(r"similar|seen (this|it|that) before|happened before|before\?|last time|runbook|procedure|playbook"
                 r"|what (worked|fixed)|worked before|fixed (it|this|that) before|knowledge|past (fix|solution)", q):
        if m:
            add("get_similar_incidents", incident_id=int(m.group(1) or m.group(2)))
        else:
            add("search_knowledge", query=question[:200])
    if re.search(r"optimi[sz]|over-?provision|right-?siz|waste|wasting|idle|saving|cost|cheaper|too much (memory|cpu)"
                 r"|resource|allocation|spend", q):
        add("get_optimization", window=1440)
    if re.search(r"\blogs?\b|exception|stack ?trace|traceback", q):
        add("get_recent_logs", limit=25)
    if re.search(r"cpu|memory|latency|slow|error rate|metric|trend|spike|p95|throughput|load", q):
        add("get_metric_history", minutes=15)
    if re.search(r"recover|restart|roll ?back|operation|verif|attempt|action", q):
        add("list_recovery_operations", limit=5)
    if re.search(r"incident|alert|outage|happen|history|resolved|open|active|mttr", q) and not m:
        status = "active" if unresolved or re.search(r"active|open|current|now|ongoing", q) else "all"
        add("list_incidents", status=status, limit=8)
    if not calls or re.search(r"status|health|happening|going on|overview|summary|right now", q):
        calls.insert(0, ("get_system_status", {}))
        if not any(c[0] == "list_incidents" for c in calls):
            add("list_incidents", status="active", limit=5)
    return calls[:5]


def _pct(v: Any) -> str:
    return "n/a" if v is None else f"{v * 100:.1f}%"


def _num(v: Any, unit: str = "") -> str:
    return "n/a" if v is None else f"{v:.0f}{unit}" if isinstance(v, (int, float)) else str(v)


def _status(d: dict, ref: str) -> list[str]:
    t, s = d["target"], d["target"]["latest_sample"]
    agent = "online" if d["agent"]["online"] else "offline (no fresh telemetry)"
    return [
        f"Overall status is **{d['overall']['status']}**: {d['overall']['reason']} [{ref}].",
        f"{t['service']} is {t['status']} ({t['reason']}); p95 latency {_num(s.get('latency_p95_ms'), ' ms')}, "
        f"error rate {_pct(s.get('error_rate'))}, CPU {_num(s.get('cpu_percent'), '%')}, memory "
        f"{_num(s.get('memory_percent'), '%')} [{ref}].",
        f"The recovery agent is {agent}; {d['incidents']['active']} active incident(s), "
        f"{d['incidents']['recovered']} recovered so far [{ref}].",
    ]


def _incidents(d: dict, ref: str) -> list[str]:
    if not d["incidents"]:
        return [f"There are no {'active ' if d['status_filter'] == 'active' else ''}incidents [{ref}]."]
    lines = [f"{'Active' if d['status_filter'] == 'active' else 'Recent'} incidents [{ref}]:"]
    for i in d["incidents"][:6]:
        lines.append(f"- {i['code']} · {i['severity']} · {i['status']}: {i['title']}")
    return lines


def _incident(d: dict, ref: str) -> list[str]:
    out = [f"{d['code']} ({d['title']}) is **{d['status']}**, severity {d['severity']} [{ref}]."]
    diag = d.get("diagnosis")
    if diag:
        conf = f", confidence {diag['confidence']:.0%}" if isinstance(diag.get("confidence"), (int, float)) else ""
        out.append(f"Diagnosis ({diag['engine']}): {diag.get('probable_root_cause') or diag.get('summary')} "
                   f"Recommended action: {diag.get('recommended_action')}{conf} [{ref}].")
    elif d.get("root_cause"):
        out.append(f"Root cause: {d['root_cause']} [{ref}].")
    else:
        out.append(f"It has not been diagnosed yet [{ref}].")
    if d["operations"]:
        o = d["operations"][-1]
        out.append(f"Latest recovery operation: {o['action']} → {o['status']}" + (f" ({o['error']})" if o.get("error") else "") + f" [{ref}].")
    if d["verifications"]:
        v = d["verifications"][-1]
        out.append(f"Verification {v['status']}" + (f": {v['reason']}" if v.get("reason") else "") + f" [{ref}].")
    return out


def _logs(d: dict, ref: str) -> list[str]:
    lines = d["lines"]
    if not lines:
        return [f"No log lines have been received from {d['service']} [{ref}]."]
    bad = [l for l in lines if re.search(r"error|exception|fail|timeout|critical", l["line"], re.I)]
    out = [f"{len(lines)} recent log lines from {d['service']}; {len(bad)} mention an error or failure [{ref}]."]
    if bad:
        out.append(f"Most recent: `{bad[-1]['line'][:200]}` [{ref}].")
    return out


def _metrics(d: dict, ref: str) -> list[str]:
    if not d["samples"]:
        return [f"No metric samples were stored in the last {d['window_minutes']} minutes [{ref}]."]
    parts = []
    for k, label, f in (("latency_p95_ms", "p95 latency", lambda v: _num(v, " ms")), ("error_rate", "error rate", _pct),
                        ("cpu_percent", "CPU", lambda v: _num(v, "%")), ("memory_percent", "memory", lambda v: _num(v, "%"))):
        s = d.get(k)
        if s:
            parts.append(f"{label} avg {f(s['avg'])}, max {f(s['max'])}, now {f(s['last'])}")
    return [f"Over the last {d['window_minutes']} min ({d['samples']} samples): " + "; ".join(parts) + f" [{ref}]."]


def _operations(d: dict, ref: str) -> list[str]:
    ops = d["operations"]
    if not ops:
        return [f"No recovery operations have run yet [{ref}]."]
    out = [f"Recent recovery operations [{ref}]:"]
    for o in ops[:5]:
        inc = f" for INC-{o['incident_id']:04d}" if o.get("incident_id") else ""
        out.append(f"- #{o['id']} {o['action']}{inc}: {o['status']}" + (f" ({o['error']})" if o.get("error") else ""))
    return out


def _impact(d: dict, ref: str) -> list[str]:
    out = [f"{d['summary']} [{ref}]"]
    for o in d["likely_origins"][:3]:
        out.append(f"{o['rank']}. {o['recommendation']} [{ref}]")
    return out


def _component(d: dict, ref: str) -> list[str]:
    n, f = d["node"], d["if_it_failed"]
    out = [f"{n['label']} is {n['status']} ({n['detail']}) [{ref}]."]
    if f["fails"] or f["degrades"]:
        out.append(f"If it failed: {', '.join(f['fails']) or 'nothing else'} would fail"
                   + (f" and {', '.join(f['degrades'])} would degrade" if f["degrades"] else "")
                   + ("; customers would notice" if f["customer_facing"] else "") + f" [{ref}].")
    else:
        out.append(f"No other component depends on it [{ref}].")
    if f["keeps_working"]:
        out.append(f"Still working in that case: {', '.join(f['keeps_working'])} [{ref}].")
    return out


def _priority(d: dict, ref: str) -> list[str]:
    if not d["incidents"]:
        return [f"No incidents to rank right now [{ref}]."]
    out = []
    for r in d["incidents"][:5]:
        top = sorted(r["factors"], key=lambda f: -f["points"] / f["max"])[:2]
        out.append(f"{r['rank']}. {r['code']} is **{r['class']}** (score {r['score']}/100, {r['status']}): "
                   + "; ".join(f"{f['label'].lower()} {f['points']}/{f['max']} ({f['reason']})" for f in top)
                   + f". {r['recommended_response']} [{ref}]")
    return out


def _predictions(d: dict, ref: str) -> list[str]:
    out = [f"{d['disclaimer']} [{ref}]"]
    out.append(f"Confirmed incidents: {', '.join(d['confirmed_incidents']) or 'none active'}. "
               f"Detected anomalies (last 5 min): {'; '.join(d['detected_anomalies']) or 'none'} [{ref}].")
    for s in d["services"]:
        moving = [m for m in s["metrics"] if m["state"] in ("rising", "above_threshold")]
        out.append(f"{s['service']}: predicted risk **{s['risk_level']}** ({s['risk_score']}/100). "
                   + (" ".join(f"{m['label']}: {m['summary']}" for m in moving) or "No rising trend in the last "
                      f"{d['window_min']} min.") + f" [{ref}]")
    return out


def _knowledge_search(d: dict, ref: str) -> list[str]:
    if not d["incidents"] and not d["runbooks"]:
        return [f"No past incident or runbook matches \"{d['query']}\" ({d['searched']} incidents searched) [{ref}]."]
    out = [f"{d['matches']} past incident(s) match [{ref}]:"] if d["incidents"] else []
    for h in d["incidents"][:5]:
        tried = "; ".join(h["actions"]) or "no recovery action ran"
        out.append(f"- {h['code']} ({h['category'] or 'not diagnosed'}): {h['title']}. {h['outcome']}. {tried} [{ref}]")
    if d["runbooks"]:
        out.append(f"Runbooks: {', '.join(rb['title'] for rb in d['runbooks'])} [{ref}].")
    out.append(f"{d['note']} [{ref}]")
    return out


def _knowledge_patterns(d: dict, ref: str) -> list[str]:
    if not d["patterns"]:
        return [f"There is no incident history yet [{ref}]."]
    out = [f"{d['verified_recoveries']} of {d['incidents']} past incidents ended in a verified recovery [{ref}]. "
           "What has worked, per kind of failure:"]
    for p in d["patterns"]:
        out.append(f"- {p['category']} ({p['count']}, latest {p['last']}): "
                   + ("; ".join(p["actions"]) or "no recovery action ran") + f" [{ref}]")
    out.append(f"{d['note']} Ask about one incident (for example \"What worked for incidents like INC-0003?\") to "
               f"see suggestions checked against current conditions [{ref}].")
    return out


def _optimization(d: dict, ref: str) -> list[str]:
    out = [f"{d['disclaimer']} [{ref}]"]
    if d["findings"]:
        out.append(f"Over the last {d['window']} [{ref}]:")
        for f in d["findings"][:5]:
            sav = f["estimated_savings"] or {}
            est = (f" Estimated: {sav['memory_mb']} MB." if sav.get("memory_mb") else
                   f" Estimated: {sav['memory_mb_hours']} MB-hours." if sav.get("memory_mb_hours") else "")
            out.append(f"- {f['title']}. {f['recommendation']}{est} Risk: {f['risks'][0]} [{ref}]")
    else:
        out.append(f"No optimisation finding over the last {d['window']} [{ref}].")
        out += [f"- {c} [{ref}]" for c in d["no_finding"][:4]]
    out.append(f"Verified savings: {d['verified']['memory_mb']} MB. {d['verified']['note']} {d['pricing']} [{ref}]")
    return out


def _knowledge_similar(d: dict, ref: str) -> list[str]:
    out = [f"{d['caveat']} [{ref}]"]
    if d["similar"]:
        out.append(f"Most similar to {d['incident']} [{ref}]:")
        out += [f"- {s['code']} ({s['score']}/100, {s['level']}): {s['outcome']} [{ref}]" for s in d["similar"][:4]]
    else:
        out.append(f"No earlier incident is similar enough to {d['incident']} [{ref}].")
    for g in d["suggestions"][:4]:
        problems = [c for c in g["checks"] if c.startswith(("fail", "warn"))]
        out.append(f"- {g['action']}: **{g['state_label']}**. {g['evidence']}"
                   + (f" {problems[0].split(': ', 2)[-1]}" if problems else "") + f" [{ref}]")
    return out


WRITERS = {"status": _status, "incidents": _incidents, "incident": _incident, "logs": _logs, "metrics": _metrics,
           "operations": _operations, "impact": _impact, "component": _component,
           "priority": _priority, "predictions": _predictions,
           "knowledge_search": _knowledge_search, "optimization": _optimization, "knowledge_patterns": _knowledge_patterns, "knowledge_similar": _knowledge_similar}


def compose(question: str, items: list[dict], errors: list[str]) -> str:
    """Write the answer from evidence items ({ref, kind, data}) only."""
    parts: list[str] = []
    if is_action_request(question):
        parts.append(CAN_NOT_ACT)
    for it in items:
        w = WRITERS.get(it["kind"])
        if w:
            parts.append("\n".join(w(it["data"], it["ref"])))
    for e in errors:
        parts.append(f"I could not read that: {e}.")
    if not items and not errors:
        parts.append("I have no data that answers this.")
    parts.append(HELP if not items else "")
    return "\n\n".join(p for p in parts if p).strip()
