"""Request/response models. `frontend/lib/types.ts` mirrors the response shapes."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

HealthState = Literal["healthy", "degraded", "down", "unknown"]


# ---------------------------------------------------------------- agent → backend
class LogLine(BaseModel):
    ts: str
    line: str = Field(max_length=2000)


class ComponentTelemetry(BaseModel):
    """Health of one internal part of a monitored service, as measured by that service (impact analysis)."""
    name: str = Field(max_length=60, pattern=r"^[a-z0-9][a-z0-9-]*$")
    status: HealthState = "unknown"
    detail: str = Field(default="", max_length=300)
    metrics: dict[str, float | None] = Field(default_factory=dict, max_length=10)


class ServiceTelemetry(BaseModel):
    service: str = Field(max_length=80)
    cpu_percent: float | None = None
    memory_mb: float | None = None
    memory_percent: float | None = None
    latency_p50_ms: float | None = None
    latency_p95_ms: float | None = None
    error_rate: float | None = Field(default=None, ge=0, le=1)
    request_rate: float | None = None
    availability: float | None = Field(default=None, ge=0, le=1)
    health: HealthState = "unknown"
    health_detail: list[str] = Field(default_factory=list)
    health_latency_ms: float | None = None
    container_status: str | None = None
    restart_count: int | None = None
    uptime_s: float | None = None
    pid: int | None = None
    version: str | None = Field(default=None, max_length=20, pattern=r"^v[0-9]{1,3}$")  # release the app reports
    prometheus: dict[str, float | None] = Field(default_factory=dict)
    sources: dict[str, str] = Field(default_factory=dict)
    logs: list[LogLine] = Field(default_factory=list, max_length=200)
    components: list[ComponentTelemetry] = Field(default_factory=list, max_length=20)


class TelemetryPush(BaseModel):
    agent_id: str = Field(max_length=80)
    executor: Literal["docker", "process"]
    prometheus_status: str = "not_configured"
    services: list[ServiceTelemetry] = Field(max_length=10)


class JobResult(BaseModel):
    status: Literal["succeeded", "failed"]
    output: str | None = Field(default=None, max_length=4000)
    error: str | None = Field(default=None, max_length=4000)


# ---------------------------------------------------------------- operator → backend
Scenario = Literal["cpu_hog", "memory_leak", "gradual_leak", "latency_spike", "error_storm", "crash", "bad_config"]


class InjectFailureRequest(BaseModel):
    scenario: Scenario = "cpu_hog"


class DeployRequest(BaseModel):
    """Deploy one of the releases built into the demo app (FIXORA phase 5; a demo control)."""
    version: Literal["v1", "v2"]
    note: str | None = Field(default=None, max_length=300)


class ApproveRequest(BaseModel):
    action: str = Field(max_length=40)
    operator: str = Field(min_length=2, max_length=80)
    comment: str | None = Field(default=None, max_length=500)


class RejectRequest(BaseModel):
    operator: str = Field(min_length=2, max_length=80)
    reason: str = Field(min_length=3, max_length=500)


class RecoverRequest(BaseModel):
    approval_id: int | None = None


class ThresholdUpdate(BaseModel):
    cpu_percent: float | None = Field(default=None, gt=0, le=100)
    memory_percent: float | None = Field(default=None, gt=0, le=100)
    latency_p95_ms: float | None = Field(default=None, gt=0, le=60000)
    error_rate: float | None = Field(default=None, gt=0, le=1)
    consecutive_samples: int | None = Field(default=None, ge=1, le=30)
    zscore: float | None = Field(default=None, ge=1, le=20)
    verify_samples: int | None = Field(default=None, ge=1, le=30)
    verify_timeout_s: int | None = Field(default=None, ge=10, le=600)


class CopilotAsk(BaseModel):
    """A Copilot question (FIXORA phase 4). Read-only: nothing in it can change system state."""
    question: str = Field(min_length=1, max_length=500)
    conversation_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
