"""The structured contract between the AI (or the rule engine) and the rest of CODE HIRA."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

Category = Literal[
    "cpu_saturation", "memory_exhaustion", "dependency_failure", "service_crash", "configuration_fault",
    "latency_degradation", "deployment_regression", "unknown"
]
Action = Literal["restart_container", "rollback_config", "rollback_deployment", "monitor_only", "manual_investigation"]

# Only these can be executed by the recovery agent (and only after human approval).
EXECUTABLE_ACTIONS: dict[str, dict] = {
    "restart_container": {
        "label": "Restart the demo application container",
        "risk": "medium",
        "requires_approval": True,
        "description": "Gracefully restarts the fixed demo container (sentinel-demo-app). In-memory state, runaway "
                       "threads and leaked memory are cleared. ~2-5 s of downtime.",
    },
    "rollback_config": {
        "label": "Roll back runtime configuration, then restart",
        "risk": "medium",
        "requires_approval": True,
        "description": "Restores the last known-good runtime config of the demo application and restarts it.",
    },
    "rollback_deployment": {
        "label": "Roll back to the previous release, then restart",
        "risk": "medium",
        "requires_approval": True,
        "description": "Redeploys the release that ran before the most recent deployment (only the demo app's built-in "
                       "releases), restarts it, and is verified only when the app reports that release and healthy "
                       "metrics.",
    },
}
ALL_ACTIONS = ("restart_container", "rollback_config", "rollback_deployment", "monitor_only", "manual_investigation")


# Output bounds: an over-long answer is truncated rather than stored and rendered verbatim.
MAX_TEXT = {"summary": 1200, "probable_root_cause": 600, "action_rationale": 800, "uncertainty_notes": 800}
MAX_ITEMS = {"evidence": 16, "affected_services": 10, "verification_criteria": 8, "alternative_actions": 4}


def _clip(v: Any, n: int) -> Any:
    return v[:n] if isinstance(v, str) else v


class CitedEvidence(BaseModel):
    evidence_id: str = Field(description="ID of an evidence item from the bundle, e.g. E3")
    observation: str = Field(description="What this evidence shows, in one sentence")

    @model_validator(mode="before")
    @classmethod
    def _bound(cls, data: Any) -> Any:
        if isinstance(data, dict):
            data = {**data, "evidence_id": _clip(data.get("evidence_id"), 12),
                    "observation": _clip(data.get("observation"), 600)}
        return data


class Diagnosis(BaseModel):
    summary: str
    probable_root_cause: str
    root_cause_category: Category
    evidence: list[CitedEvidence]
    affected_services: list[str]
    severity: Literal["low", "medium", "high", "critical"]
    confidence: float = Field(ge=0, le=1)
    recommended_action: Action
    action_rationale: str
    risk_level: Literal["low", "medium", "high"]
    verification_criteria: list[str]
    alternative_actions: list[Action] = Field(default_factory=list)
    uncertainty_notes: str = ""

    @model_validator(mode="before")
    @classmethod
    def _bound(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        for k, n in MAX_TEXT.items():
            if k in data:
                data[k] = _clip(data[k], n)
        for k, n in MAX_ITEMS.items():
            items = data.get(k)
            if not isinstance(items, list):
                continue
            if k == "alternative_actions":
                items = list(dict.fromkeys(i for i in items if isinstance(i, str)))
            elif k in ("affected_services", "verification_criteria"):
                items = [_clip(i, 300) for i in items]
            data[k] = items[:n]
        return data


# Gemini `responseSchema` (OpenAPI subset) for constrained JSON decoding.
GEMINI_RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "summary": {"type": "STRING"},
        "probable_root_cause": {"type": "STRING"},
        "root_cause_category": {"type": "STRING", "enum": list(Category.__args__)},
        "evidence": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {"evidence_id": {"type": "STRING"}, "observation": {"type": "STRING"}},
                "required": ["evidence_id", "observation"],
            },
        },
        "affected_services": {"type": "ARRAY", "items": {"type": "STRING"}},
        "severity": {"type": "STRING", "enum": ["low", "medium", "high", "critical"]},
        "confidence": {"type": "NUMBER"},
        "recommended_action": {"type": "STRING", "enum": list(ALL_ACTIONS)},
        "action_rationale": {"type": "STRING"},
        "risk_level": {"type": "STRING", "enum": ["low", "medium", "high"]},
        "verification_criteria": {"type": "ARRAY", "items": {"type": "STRING"}},
        "alternative_actions": {"type": "ARRAY", "items": {"type": "STRING", "enum": list(ALL_ACTIONS)}},
        "uncertainty_notes": {"type": "STRING"},
    },
    "required": [
        "summary", "probable_root_cause", "root_cause_category", "evidence", "affected_services", "severity",
        "confidence", "recommended_action", "action_rationale", "risk_level", "verification_criteria",
        "alternative_actions", "uncertainty_notes",
    ],
    "propertyOrdering": [
        "summary", "probable_root_cause", "root_cause_category", "evidence", "affected_services", "severity",
        "confidence", "recommended_action", "action_rationale", "risk_level", "verification_criteria",
        "alternative_actions", "uncertainty_notes",
    ],
}
