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
    # Only actions that actually ran count as failed; a job that was never dispatched proves nothing.
    failed = [a for a in f.get("attempts", []) if a.get("executed", True) and a["verification"] != "passed"]
    failed_actions = {a["action"] for a in failed}

    def has(*words: str) -> bool:  # is a specific cause corroborated by the collected logs?
        return any(w in logs for w in words)

    no_logs = "No application log line corroborates a specific cause; the diagnosis rests on metrics alone."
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
    dep = f.get("deployment") or {}

    if down:
        exited = f.get("container_status") not in (None, "running")
        return make(
            f"{svc} is not serving traffic: health probes fail"
            + (" and the process/container is not running." if exited else " although the process reports running."),
            "The service process terminated (crash) and is no longer accepting requests." if exited else
            "The service stopped answering health checks while its process is still running (hung or unreachable).",
            "service_crash",
            _refs(bundle, "health") + _refs(bundle, "log", contains=("critical", "exiting", "exception")),
            "critical", 0.85 if exited else 0.6, "restart_container",
            "A crashed or hung process is restored by restarting the container.",
            "medium", ["manual_investigation"],
            "Crash cause inside the code path is not determined; investigate the logged exception after recovery."
            if exited else "The process is running but unresponsive; the reason it stopped answering is not determined.",
        )

    # A recorded release change shortly before the anomaly, with a known previous release, and no sign of a resource
    # or configuration fault: the new release is the prime suspect. A deploy whose check came back clean is not.
    if dep.get("rollback_target") and dep.get("check_status") != "clean" and not config_hint \
            and metrics & {"deployment", "error_rate", "latency_p95_ms", "health"} \
            and not metrics & {"cpu_percent", "memory_percent"}:
        v, prev, target = dep["version"], dep["previous_version"], dep["rollback_target"]
        in_logs = has(f"release {v}")
        regressed = dep.get("check_status") == "regressed"
        d = make(
            f"{svc} degraded {dep['seconds_before_detection']}s after release {v} was deployed.",
            f"Release {v} (deployment #{dep['id']}) introduced a regression"
            + (": requests fail in code that only runs in this release (see the cited log lines)" if in_logs else "")
            + (f"; the before/after comparison shows it is worse than {prev}." if regressed else
               f"; the anomaly began {dep['seconds_before_detection']}s after the deploy."),
            "deployment_regression",
            _refs(bundle, "deployment") + _refs(bundle, "metric", metric="error_rate")
            + _refs(bundle, "metric", metric="latency_p95_ms") + _refs(bundle, "log", contains=(f"release {v}",)),
            "high", 0.85 if (in_logs and regressed) else 0.75 if (in_logs or regressed) else 0.6,
            "rollback_deployment",
            f"Roll back to {target}, the release that ran before this deployment. A restart alone would keep the "
            f"faulty release {v} running.",
            "medium", ["restart_container", "manual_investigation"],
            "" if in_logs else "No log line names the new release; the link rests on timing and the metrics.",
        )
        return d.model_copy(update={"verification_criteria": [
            f"The app reports release {target}", *verify]})

    if config_hint and ("restart_container" in failed_actions or "error_rate" in metrics or "health" in metrics):
        payments = has("payments_provider_url", "payments provider")
        return make(
            f"{svc} fails a large share of requests after a runtime configuration change.",
            "An invalid runtime configuration value"
            + (" (the payments provider URL)" if payments else "")
            + ", reported in the application logs, makes requests fail."
            + (" A restart did not clear it, so the configuration is persisted." if "restart_container" in failed_actions
               else ""),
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

    # The app's own readiness check reporting memory pressure is observed evidence too (cited as the health item).
    app_reports_memory = "memory" in f.get("health_text", "")
    if "memory_percent" in metrics or peak.get("memory_percent", 0) > 70 or app_reports_memory:
        cache = has("cache")
        measured = "memory_percent" in metrics or peak.get("memory_percent", 0) > 70
        return make(
            f"{svc} memory usage is growing towards its limit.",
            "Unbounded in-process cache growth (memory leak) is exhausting the memory budget." if cache else
            "Process memory is growing towards its budget (a leak or unbounded allocation); the allocating component "
            "is not identified by the collected evidence.",
            "memory_exhaustion",
            _refs(bundle, "metric", metric="memory_percent") + _refs(bundle, "health", contains=("memory",))
            + _refs(bundle, "log", contains=("cache", "memory")),
            "high", (0.75 if cache else 0.6) if measured else 0.55, "restart_container",
            "Restarting releases the leaked memory immediately; the leaking code path still needs a fix.",
            "medium", ["monitor_only"],
            "Restart is a mitigation, not a fix: memory will grow again if the leak is not removed."
            + ("" if cache else " " + no_logs)
            + ("" if measured else " Measured process memory has not crossed its threshold; this rests on the "
               "application's own health report."),
        )

    if "cpu_percent" in metrics or peak.get("cpu_percent", 0) > 80:
        lat = "latency_p95_ms" in metrics
        workload = has("batch", "worker", "recompute", "job")
        starved = has("watchdog", "scheduler lag", "starved", "slow request")
        cause = ("A runaway background workload is consuming the CPU" if workload
                 else "CPU is saturated by work inside the service (the consuming workload is not identified)")
        cause += ", starving request handling and degrading latency." if (lat or starved) else "."
        return make(
            f"{svc} CPU is saturated{' and API latency has degraded' if lat else ''}.",
            cause,
            "cpu_saturation",
            _refs(bundle, "metric", metric="cpu_percent") + _refs(bundle, "metric", metric="latency_p95_ms")
            + _refs(bundle, "log", contains=("batch", "watchdog", "slow request", "lag")),
            "high" if lat else "medium", 0.75 if workload else 0.65, "restart_container",
            "Restarting the container terminates the runaway workload and restores normal CPU headroom.",
            "medium", ["monitor_only"],
            "" if workload else no_logs,
        )

    # Latency without CPU pressure: only named when the logs show requests waiting on a shared resource.
    if "latency_p95_ms" in metrics and "error_rate" not in metrics and has("connection pool", "pool exhausted", "lock wait"):
        return make(
            f"{svc} API latency has degraded while CPU and memory stay within limits.",
            "Requests are waiting for a database connection: the connection pool is exhausted (connections held by a "
            "long-running job are not returned), so each order queues before it is processed.",
            "latency_degradation",
            _refs(bundle, "metric", metric="latency_p95_ms") + _refs(bundle, "log", contains=("pool", "connection"))
            + _refs(bundle, "health", contains=("latency",)),
            "high", 0.7, "restart_container",
            "Restarting the container closes the leaked connections and gives the service a fresh pool.",
            "medium", ["monitor_only", "manual_investigation"],
            "The job that leaked the connections is named only by the logs; it should be fixed after recovery.",
        )

    if "error_rate" in metrics:
        upstream =has("upstream", "timeout", "timed out", "connection refused")
        if upstream:
            return make(
                f"{svc} is returning elevated HTTP 5xx errors.",
                "Calls to an upstream dependency are failing or timing out (see the cited log lines), and the service "
                "propagates them as 5xx errors.",
                "dependency_failure",
                _refs(bundle, "metric", metric="error_rate") + _refs(bundle, "log", contains=("upstream", "timeout")),
                "high", 0.6, "restart_container",
                "Restarting resets the service's connection pools and in-flight state; if the upstream itself is "
                "down, errors will return.",
                "medium", ["monitor_only", "manual_investigation"],
                "Cannot see the upstream dependency directly; root cause may lie outside this service.",
            )
        return make(
            f"{svc} is returning elevated HTTP 5xx errors.",
            "Undetermined: the error rate is elevated but no log line or other signal identifies the failing component.",
            "unknown",
            _refs(bundle, "metric", metric="error_rate") + _refs(bundle, "log"),
            "high", 0.4, "manual_investigation",
            "The cause is not identified, so no automated action is recommended; a restart is available if an "
            "engineer judges it safe.",
            "low", ["restart_container", "monitor_only"],
            no_logs,
        )

    return make(
        f"Anomalous behaviour on {svc}; evidence is insufficient for a confident root cause.",
        "Undetermined — the collected signals do not match a known failure pattern.",
        "unknown", _refs(bundle, "signal"), "medium", 0.3, "manual_investigation",
        "No automated action is justified by the available evidence.", "low", ["monitor_only"],
        "Insufficient evidence.",
    )
