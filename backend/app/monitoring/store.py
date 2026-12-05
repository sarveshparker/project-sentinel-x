"""In-memory live view of the monitored estate (latest samples, recent logs, agent heartbeat).

History is persisted to SQLite (MetricSample); this module keeps what the hot path needs.
"""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import psutil

from app.config import settings


@dataclass
class AgentStatus:
    agent_id: str | None = None
    executor: str | None = None
    prometheus_status: str = "unknown"
    last_seen: float = 0.0
    connected_since: float = 0.0

    @property
    def online(self) -> bool:
        return bool(self.last_seen) and time.time() - self.last_seen < settings.agent_offline_after_s


@dataclass
class LiveStore:
    lock: threading.Lock = field(default_factory=threading.Lock)
    latest: dict[str, dict[str, Any]] = field(default_factory=dict)  # service -> sample (+ "ts")
    logs: dict[str, deque] = field(default_factory=dict)  # service -> deque[{ts, line}]
    recent: dict[str, deque] = field(default_factory=dict)  # service -> deque of samples (~10 min)
    agent: AgentStatus = field(default_factory=AgentStatus)

    def record(self, service: str, sample: dict[str, Any], logs: list[dict]) -> None:
        with self.lock:
            now = time.time()
            sample = {**sample, "ts": now}
            self.latest[service] = sample
            self.recent.setdefault(service, deque(maxlen=300)).append(sample)
            ring = self.logs.setdefault(service, deque(maxlen=600))
            ring.extend({**line, "received": now} for line in logs)  # server clock, independent of the agent's

    def recent_logs(self, service: str, n: int = 50, since: float | None = None) -> list[dict]:
        with self.lock:
            lines = list(self.logs.get(service, ()))[-n:]
        return [l for l in lines if since is None or l.get("received", since) >= since]

    def recent_samples(self, service: str, seconds: float) -> list[dict]:
        cutoff = time.time() - seconds
        with self.lock:
            return [s for s in self.recent.get(service, ()) if s["ts"] >= cutoff]

    def reset(self) -> None:
        with self.lock:
            self.latest.clear()
            self.logs.clear()
            self.recent.clear()
            self.agent = AgentStatus()


live = LiveStore()

_proc = psutil.Process()
_proc.cpu_percent(None)
BOOTED_AT = time.time()


def self_metrics() -> dict[str, Any]:
    """The control plane monitors itself (real psutil numbers for the backend process)."""
    mem = _proc.memory_info().rss / (1024 * 1024)
    return {
        "service": "sentinel-control-plane",
        "cpu_percent": round(_proc.cpu_percent(None), 1),
        "memory_mb": round(mem, 1),
        "memory_percent": round(_proc.memory_percent(), 2),
        "health": "healthy",
        "uptime_s": round(time.time() - BOOTED_AT, 1),
        "pid": _proc.pid,
        "sources": {"resources": "psutil"},
    }
