"""Recovery procedures (runbooks), one per failure category (FIXORA phase 9).

This file is the procedure store: it is reviewed and versioned with the code (git history is its change log), and
RUNBOOK_VERSION is shown with every runbook so a reader knows which revision they followed.

Rules for editing (a test enforces the first two):
  * actions name only values of app.ai.schema.ALL_ACTIONS. A runbook never contains shell commands, container names
    or anything an operator could paste into a terminal: every executable step goes through the approval workflow.
  * every category in app.ai.schema.Category has a runbook.
  * steps describe what to look at in CODE HIRA itself (pages, evidence, verification), not on a server.
"""
from __future__ import annotations

from typing import Any

RUNBOOK_VERSION = "2026-12-06.1"

_VERIFY_COMMON = [
    "The health endpoint answers healthy for the configured number of consecutive samples.",
    "CPU, memory, p95 latency and error rate are back under their thresholds.",
]

RUNBOOKS: dict[str, dict[str, Any]] = {
    "cpu_saturation": {
        "title": "CPU saturation",
        "symptoms": ["CPU above its threshold for several samples", "p95 latency often rises with it",
                     "log lines about background work, watchdog warnings or slow requests"],
        "checks": [
            "Live Monitoring: is CPU flat at the top or climbing? A short spike that falls back may resolve by itself.",
            "AI Investigation: do the cited log lines name a workload (batch, worker, recompute)?",
            "Deployments: was a release deployed shortly before? If so, read the deployment-regression runbook.",
        ],
        "actions": [
            {"action": "restart_container", "when": "CPU stays saturated and the diagnosis proposes a restart.",
             "why": "A restart ends a runaway workload inside the process."},
            {"action": "monitor_only", "when": "CPU is already falling and latency is normal.",
             "why": "A transient burst does not need an action; watch it."},
        ],
        "verification": [*_VERIFY_COMMON, "The process has a fresh uptime after the restart."],
        "cautions": ["A restart is a mitigation. If the same workload starts again, CPU will saturate again."],
    },
    "memory_exhaustion": {
        "title": "Memory exhaustion",
        "symptoms": ["memory rising steadily towards its threshold", "the app's readiness check reports memory pressure",
                     "log lines about cache growth"],
        "checks": [
            "Predict: is memory rising in a straight line (a leak) or did it jump once?",
            "AI Investigation: do the cited logs name the component that allocates (for example a cache)?",
            "Incident History: how often has this happened in the last 7 days? Repeats mean the leak is not fixed.",
        ],
        "actions": [
            {"action": "restart_container", "when": "Memory is over or close to its threshold.",
             "why": "A restart releases the leaked memory immediately."},
            {"action": "monitor_only", "when": "Memory is high but flat and well under the threshold.",
             "why": "Not every high value is a leak."},
        ],
        "verification": [*_VERIFY_COMMON, "Memory starts again from a low value after the restart."],
        "cautions": ["The leak is still in the code after a restart; memory will grow again. Record it for a fix."],
    },
    "dependency_failure": {
        "title": "Dependency failure",
        "symptoms": ["HTTP 5xx errors rise", "log lines about upstream timeouts or refused connections",
                     "CPU and memory stay normal"],
        "checks": [
            "Impact: which component is the likely origin, and is it inside or outside the monitored service?",
            "AI Investigation: do the logs name the failing upstream?",
        ],
        "actions": [
            {"action": "restart_container", "when": "The diagnosis proposes it and the upstream may have recovered.",
             "why": "Resets connection pools and in-flight state."},
            {"action": "manual_investigation", "when": "The upstream itself is down.",
             "why": "Restarting this service cannot fix a dependency outside it."},
        ],
        "verification": [*_VERIFY_COMMON],
        "cautions": ["If the dependency is still failing, errors return after a restart; verification will fail."],
    },
    "service_crash": {
        "title": "Service crash or hang",
        "symptoms": ["health checks fail", "the process is not running, or it runs but does not answer",
                     "a fatal log line before it stopped"],
        "checks": [
            "Command Centre: is the agent online? Without it no recovery job can run.",
            "AI Investigation: read the last logged exception; it explains why the process stopped.",
        ],
        "actions": [
            {"action": "restart_container", "when": "The service is down or not answering.",
             "why": "Brings the process back."},
            {"action": "manual_investigation", "when": "It crashes again right after a restart.",
             "why": "A crash loop needs a code or configuration fix."},
        ],
        "verification": [*_VERIFY_COMMON, "The process has a fresh uptime after the restart."],
        "cautions": ["A restart does not fix the crash cause; look at the logged exception afterwards."],
    },
    "configuration_fault": {
        "title": "Bad runtime configuration",
        "symptoms": ["many requests fail", "log lines report an invalid configuration value",
                     "a restart did not help"],
        "checks": [
            "AI Investigation: which setting do the logs name?",
            "Recovery Centre: did an earlier restart on this incident fail verification? That points at persisted "
            "configuration.",
        ],
        "actions": [
            {"action": "rollback_config", "when": "The logs report an invalid configuration value.",
             "why": "Restores the last known-good configuration and restarts so it is loaded."},
            {"action": "restart_container", "when": "Only if the diagnosis proposes it as an alternative.",
             "why": "A restart reloads the same configuration, so it rarely helps here."},
        ],
        "verification": [*_VERIFY_COMMON],
        "cautions": ["Find out who or what changed the configuration, or it will be changed again."],
    },
    "latency_degradation": {
        "title": "Latency degradation",
        "symptoms": ["p95 latency above its threshold", "CPU and memory normal",
                     "log lines about an exhausted connection pool or lock waits"],
        "checks": [
            "Live Monitoring: is error rate also up? Then read the dependency-failure runbook too.",
            "AI Investigation: do the logs show requests waiting on a shared resource?",
        ],
        "actions": [
            {"action": "restart_container", "when": "The logs show leaked connections and the diagnosis proposes it.",
             "why": "A fresh process gets a fresh connection pool."},
            {"action": "monitor_only", "when": "Latency is falling back by itself.",
             "why": "Short slowdowns can clear without action."},
        ],
        "verification": [*_VERIFY_COMMON],
        "cautions": ["The job that leaked connections still needs a fix after recovery."],
    },
    "deployment_regression": {
        "title": "Bad deployment",
        "symptoms": ["errors or latency rise shortly after a release change",
                     "the regression check compares before and after the deploy"],
        "checks": [
            "Deployments: which release was deployed, when, and what did the before/after comparison show?",
            "Deployments: is there a known previous release to roll back to?",
        ],
        "actions": [
            {"action": "rollback_deployment", "when": "A recorded deploy precedes the degradation and a previous "
             "release is known.", "why": "A restart keeps the faulty release running; a rollback removes it."},
            {"action": "manual_investigation", "when": "No previous release is recorded.",
             "why": "Without a known-good release there is nothing to roll back to."},
        ],
        "verification": [*_VERIFY_COMMON, "The app reports the previous release."],
        "cautions": ["Do not deploy the faulty release again until it is fixed."],
    },
    "unknown": {
        "title": "Unknown cause",
        "symptoms": ["signals that do not match a known failure pattern", "low diagnosis confidence"],
        "checks": [
            "Impact: which component is unhealthy first?",
            "Knowledge: search for the error text or the metric to see if it happened before.",
        ],
        "actions": [
            {"action": "manual_investigation", "when": "Always, until the cause is known.",
             "why": "No automated action is justified without a cause."},
            {"action": "restart_container", "when": "Only if an engineer judges it safe and the diagnosis lists it.",
             "why": "A restart can buy time but may hide the evidence."},
        ],
        "verification": [*_VERIFY_COMMON],
        "cautions": ["Record what was found, so next time this category is not unknown."],
    },
}


def runbook(category: str | None) -> dict[str, Any] | None:
    rb = RUNBOOKS.get(category or "")
    if rb is None:
        return None
    return {"category": category, "version": RUNBOOK_VERSION, **rb}


def all_runbooks() -> list[dict[str, Any]]:
    return [runbook(c) for c in RUNBOOKS]  # type: ignore[misc]
