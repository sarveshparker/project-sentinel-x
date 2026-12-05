"""Deterministic rule-based diagnosis.

Used when Gemini is unavailable/misconfigured, and as an independent second opinion
that the guardrails compare the AI against. Always labelled engine="rule-based".
"""
from __future__ import annotations

from app.ai.evidence import EvidenceBundle
from app.ai.schema import CitedEvidence, Diagnosis


def _refs(bundle: EvidenceBundle, *kinds: str, metric: str | None = None, contains: tuple[str, ...] = ()) -> list[CitedEvidence]:
    out = []
    for item in bundle.items:
        if item["kind"] not in kinds:
            continue
        if metric and item["data"].get("metric") != metric:
            continue
        if contains and not any(c in item["content"].lower() for c in contains):
            continue
        out.append(CitedEvidence(evidence_id=item["ref"], observation=item["content"][:220]))
    return out


def diagnose(bundle: EvidenceBundle) -> Diagnosis:
    f = bundle.features
    svc = bundle.incident["service"]
    peak = f.get("peak", {})
    metrics = set(f.get("signal_metrics", []))
    logs = f.get("log_text", "")
    failed = [a for a in f.get("attempts", []) if a["verification"] != "passed"]
    failed_actions = {a["action"] for a in failed}
    verify = [
        "Health endpoint returns 200 'ok' for 5 consecutive samples",
        "CPU, memory, p95 latency and error rate below their thresholds",
        "Service process/container is running with a fresh uptime",
    ]

    def make(summary, cause, cat, ev, sev, conf, action, rationale, risk, alts, notes=""):
        if not ev:
            ev = _refs(bundle, "signal")[:3]
        return Diagnosis(
            summary=summary, probable_root_cause=cause, root_cause_category=cat, evidence=ev[:8],
            affected_services=[svc], severity=sev, confidence=conf, recommended_action=action,
            action_rationale=rationale, risk_level=risk, verification_criteria=verify,
            alternative_actions=alts, uncertainty_notes=notes,
        )

    down = f.get("health") == "down" or (f.get("container_status") not in (None, "running"))
    config_hint = "config" in logs and "invalid" in logs

    if down:
        return make(
            f"{svc} is not serving traffic: health probes fail and the process/container is not running.",
            "The service process terminated (crash) and is no longer accepting requests.",
            "service_crash",
            _refs(bundle, "health") + _refs(bundle, "log", contains=("critical", "exiting", "exception")),
            "critical", 0.85, "restart_container",
            "A crashed process with no running replacement is restored by restarting the container.",
            "medium", ["manual_investigation"],
            "Crash cause inside the code path is not determined; investigate the logged exception after recovery.",
        )

    if config_hint and ("restart_container" in failed_actions or "error_rate" in metrics or "health" in metrics):
        return make(
            f"{svc} fails a large share of payment requests after a runtime configuration change.",
            "An invalid runtime configuration value (payments provider URL) makes outbound payment calls fail. "
            "The configuration is persisted, so a restart alone does not clear it.",
            "configuration_fault",
            _refs(bundle, "log", contains=("config", "payments")) + _refs(bundle, "metric", metric="error_rate")
            + _refs(bundle, "attempt"),
            "high", 0.8 if "restart_container" in failed_actions else 0.7, "rollback_config",
            "Restore the last known-good runtime configuration, then restart so it is loaded.",
            "medium", ["restart_container", "manual_investigation"],
        )

    if failed and failed_actions >= {"restart_container"}:
        return make(
            f"{svc} remains degraded after a restart.",
            "The fault survives a restart, which points to persisted state or configuration rather than a transient "
            "in-memory condition.",
            "unknown", _refs(bundle, "attempt") + _refs(bundle, "signal"),
            "high", 0.45, "manual_investigation",
            "Automated restart already failed; escalate to a human with the collected evidence.",
            "low", ["rollback_config"],
            "Evidence is insufficient to identify the persisted fault automatically.",
        )

    if "memory_percent" in metrics or peak.get("memory_percent", 0) > 70:
        return make(
            f"{svc} memory usage is growing towards its limit.",
            "Unbounded in-process cache growth (memory leak) is exhausting the memory budget.",
            "memory_exhaustion",
            _refs(bundle, "metric", metric="memory_percent") + _refs(bundle, "log", contains=("cache", "memory")),
            "high", 0.75, "restart_container",
            "Restarting releases the leaked memory immediately; a code fix (cache eviction) is still required.",
            "medium", ["monitor_only"],
            "Restart is a mitigation, not a fix: memory will grow again if the leaking feature stays enabled.",
        )

    if "cpu_percent" in metrics or peak.get("cpu_percent", 0) > 80:
        lat = "latency_p95_ms" in metrics
        return make(
            f"{svc} CPU is saturated{' and API latency has degraded' if lat else ''}.",
            "Excessive resource consumption by a runaway background workload is starving request-handling threads, "
            "causing application performance degradation.",
            "cpu_saturation",
            _refs(bundle, "metric", metric="cpu_percent") + _refs(bundle, "metric", metric="latency_p95_ms")
            + _refs(bundle, "log", contains=("batch", "watchdog", "slow request", "lag")),
            "high" if lat else "medium", 0.75, "restart_container",
            "Restarting the container terminates the runaway workload and restores normal CPU headroom.",
            "medium", ["monitor_only"],
        )

    if "error_rate" in metrics:
        return make(
            f"{svc} is returning elevated HTTP 5xx errors.",
            "Calls to an upstream dependency (payments) are timing out, and the service propagates them as 5xx errors.",
            "dependency_failure",
            _refs(bundle, "metric", metric="error_rate") + _refs(bundle, "log", contains=("upstream", "timeout")),
            "high", 0.6, "restart_container",
            "Restarting resets the service's connection pools and in-flight state; if the upstream itself is down, "
            "errors will return.",
            "medium", ["monitor_only", "manual_investigation"],
            "Cannot see the upstream dependency directly; root cause may lie outside this service.",
        )

    return make(
        f"Anomalous behaviour on {svc}; evidence is insufficient for a confident root cause.",
        "Undetermined — the collected signals do not match a known failure pattern.",
        "unknown", _refs(bundle, "signal"), "medium", 0.3, "manual_investigation",
        "No automated action is justified by the available evidence.", "low", ["monitor_only"],
        "Insufficient evidence.",
    )
