"""Anomaly detection: static thresholds + rolling statistical baseline.

Design goals (from the brief: "distinguish normal variations from critical incidents"):
  * A single bad sample never opens an incident — a breach must persist for
    `consecutive_samples` samples (default 3 ≈ 6 s).
  * Health failures (service down) need only 2 samples: they are unambiguous.
  * A rolling baseline (mean/std of recent *healthy* samples) flags metrics that are
    statistically abnormal (z-score) even below the static threshold.
"""
from __future__ import annotations

import math
import threading
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any

METRICS = {
    # metric: (threshold key, unit, human label)
    "cpu_percent": ("cpu_percent", "%", "CPU utilisation"),
    "memory_percent": ("memory_percent", "%", "Memory utilisation"),
    "latency_p95_ms": ("latency_p95_ms", "ms", "p95 API latency"),
    "error_rate": ("error_rate", "", "HTTP error rate"),
}
# Statistical detection floors: ignore z-scores on tiny absolute values (noise).
STAT_FLOORS = {"cpu_percent": 40.0, "memory_percent": 40.0, "latency_p95_ms": 250.0, "error_rate": 0.05}


def fmt(metric: str, value: float) -> str:
    if metric == "error_rate":
        return f"{value * 100:.1f}%"
    unit = METRICS[metric][1]
    return f"{value:.0f}{unit}" if unit == "ms" else f"{value:.1f}{unit}"


@dataclass
class Signal:
    metric: str
    kind: str  # threshold|statistical|health
    value: float | str
    threshold: float | str | None
    message: str

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class _ServiceState:
    streak: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    baseline: dict[str, deque] = field(default_factory=lambda: defaultdict(lambda: deque(maxlen=120)))


class AnomalyDetector:
    def __init__(self) -> None:
        self._state: dict[str, _ServiceState] = defaultdict(_ServiceState)
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self._state.clear()

    @staticmethod
    def breaches(sample: dict[str, Any], th: dict[str, float]) -> list[Signal]:
        """Instantaneous threshold breaches for one sample (also used by recovery verification)."""
        out: list[Signal] = []
        health = sample.get("health", "unknown")
        if health in ("down", "degraded"):
            detail = "; ".join(sample.get("health_detail") or []) or health
            out.append(Signal("health", "health", health, "healthy", f"Health check {health}: {detail}"))
        for metric, (key, _unit, label) in METRICS.items():
            v = sample.get(metric)
            if v is None:
                continue
            limit = th[key]
            if v > limit:
                out.append(Signal(metric, "threshold", round(v, 4), limit,
                                  f"{label} {fmt(metric, v)} exceeds threshold {fmt(metric, limit)}"))
        return out

    def evaluate(self, service: str, sample: dict[str, Any], th: dict[str, float]) -> list[Signal]:
        """Returns *confirmed* signals (persisted long enough). Updates streaks and baselines."""
        with self._lock:
            st = self._state[service]
            instant = {s.metric: s for s in self.breaches(sample, th)}

            # statistical anomalies against the healthy baseline
            for metric in METRICS:
                v = sample.get(metric)
                hist = st.baseline[metric]
                if v is None or metric in instant or len(hist) < 20:
                    continue
                mean = sum(hist) / len(hist)
                std = math.sqrt(sum((x - mean) ** 2 for x in hist) / len(hist))
                std = max(std, abs(mean) * 0.05, 1e-6)
                z = (v - mean) / std
                if z >= th["zscore"] and v >= STAT_FLOORS[metric] and v > mean * 1.5:
                    instant[metric] = Signal(
                        metric, "statistical", round(v, 4), round(mean, 4),
                        f"{METRICS[metric][2]} {fmt(metric, v)} is {z:.1f}σ above its baseline {fmt(metric, mean)}",
                    )

            confirmed: list[Signal] = []
            needed = int(th["consecutive_samples"])
            for metric in list(METRICS) + ["health"]:
                if metric in instant:
                    st.streak[metric] += 1
                    sig = instant[metric]
                    req = 2 if (metric == "health" and sig.value == "down") else needed
                    if st.streak[metric] >= req:
                        confirmed.append(sig)
                else:
                    st.streak[metric] = 0

            # only learn the baseline from clean samples
            if not instant and sample.get("health") == "healthy":
                for metric in METRICS:
                    v = sample.get(metric)
                    if v is not None:
                        st.baseline[metric].append(v)
            return confirmed

    def baseline_summary(self, service: str) -> dict[str, float]:
        with self._lock:
            st = self._state.get(service)
            if not st:
                return {}
            out = {}
            for metric, hist in st.baseline.items():
                if hist:
                    s = sorted(hist)
                    out[metric] = s[len(s) // 2]
            return out


def severity_for(signals: list[dict[str, Any]]) -> str:
    kinds = {s["metric"]: s for s in signals}
    # prefer the worst health signal if an incident has seen several (degraded, then down)
    h = next((s for s in signals if s["metric"] == "health" and s["value"] == "down"), kinds.get("health"))
    err = kinds.get("error_rate")
    if (h and h["value"] == "down") or (err and isinstance(err["value"], float) and err["value"] >= 0.25):
        return "critical"
    if h or len(kinds) >= 2:
        return "high"
    if any(s["kind"] == "threshold" for s in signals):
        return "medium"
    return "low"


detector = AnomalyDetector()
