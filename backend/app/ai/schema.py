"""The structured contract between the AI (or the rule engine) and the rest of Sentinel."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Category = Literal[
    "cpu_saturation", "memory_exhaustion", "dependency_failure", "service_crash", "configuration_fault", "unknown"
]
Action = Literal["restart_container", "rollback_config", "monitor_only", "manual_investigation"]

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
}
ALL_ACTIONS = ("restart_container", "rollback_config", "monitor_only", "manual_investigation")


class CitedEvidence(BaseModel):
    evidence_id: str = Field(description="ID of an evidence item from the bundle, e.g. E3")
    observation: str = Field(description="What this evidence shows, in one sentence")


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
