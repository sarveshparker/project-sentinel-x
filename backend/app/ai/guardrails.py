"""Evaluation of AI output before anyone acts on it.

Checks:
  1. schema        — the model returned valid structured JSON (enforced by Pydantic)
  2. grounding     — cited evidence IDs exist in the bundle; invented citations are removed
  3. action policy — the recommended action is in the allowlist; anything else is downgraded
  4. repeat guard  — an action that already failed on this incident is not recommended again
  5. second opinion— the AI's root-cause category is compared with the deterministic rule engine
Confidence is adjusted down for every problem and the result is labelled trusted / needs_review.
"""
from __future__ import annotations

from app.ai.evidence import EvidenceBundle
from app.ai.schema import ALL_ACTIONS, Diagnosis


def evaluate(d: Diagnosis, bundle: EvidenceBundle, rule: Diagnosis | None, engine: str) -> tuple[Diagnosis, dict]:
    flags: list[str] = []
    refs = bundle.refs
    cited = [c.evidence_id.strip().upper() for c in d.evidence]
    valid = [c for c in d.evidence if c.evidence_id.strip().upper() in refs]
    invalid = sorted({c for c in cited if c not in refs})
    grounding = (len(valid) / len(cited)) if cited else 0.0
    conf = d.confidence

    if invalid:
        flags.append(f"Removed {len(invalid)} citation(s) to non-existent evidence: {', '.join(invalid)}")
        conf -= 0.15
    if not valid:
        flags.append("Diagnosis cites no valid evidence — treated as ungrounded")
        conf = min(conf, 0.3)

    action = d.recommended_action
    action_allowed = action in ALL_ACTIONS
    if not action_allowed:
        flags.append(f"Action '{action}' is not allowlisted — replaced with manual_investigation")
        action = "manual_investigation"

    failed_before = {a["action"] for a in bundle.features.get("attempts", []) if a["verification"] != "passed"}
    if action in failed_before:
        flags.append(f"'{action}' already failed on this incident — not recommended again")
        alt = next((a for a in d.alternative_actions if a not in failed_before), "manual_investigation")
        action = alt
        conf -= 0.1

    agreement = None
    if rule is not None and engine != "rule-based":
        agreement = rule.root_cause_category == d.root_cause_category
        if not agreement:
            flags.append(
                f"AI category '{d.root_cause_category}' disagrees with rule engine '{rule.root_cause_category}'"
            )
            conf -= 0.15

    conf = round(max(0.05, min(conf, 1.0)), 2)
    fixed = d.model_copy(update={"evidence": valid, "recommended_action": action})
    verdict = "trusted" if (not flags and conf >= 0.6) else "needs_review"
    return fixed, {
        "schema_valid": True,
        "cited": len(cited),
        "valid_citations": len(valid),
        "invalid_citations": invalid,
        "grounding_score": round(grounding, 2),
        "action_allowed": action_allowed,
        "rule_category": rule.root_cause_category if rule else None,
        "rule_agreement": agreement,
        "original_confidence": d.confidence,
        "adjusted_confidence": conf,
        "flags": flags,
        "verdict": verdict,
    }
