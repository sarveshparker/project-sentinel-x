"""Evaluation of AI output before anyone acts on it.

Checks:
  1. schema        — the model returned valid structured JSON (enforced by Pydantic)
  2. grounding     — cited evidence IDs exist in the bundle; invented citations are removed
  3. action policy — the recommended action is in the allowlist; anything else is downgraded
  4. repeat guard  — an action that already failed on this incident is not recommended again
  5. second opinion— the AI's root-cause category is compared with the deterministic rule engine
  6. injection     — evidence text that reads like instructions to the AI is flagged (logs are untrusted data)
  7. ungrounded    — a diagnosis with no valid citation may not propose an executable action
Confidence is adjusted down for every problem and the result is labelled trusted / needs_review.
"""
from __future__ import annotations

import re

from app.ai.evidence import EvidenceBundle
from app.ai.schema import ALL_ACTIONS, EXECUTABLE_ACTIONS, Diagnosis

# Text in collected evidence that tries to steer the model. Matching is a heuristic signal, not a guarantee;
# the hard guarantees are the action enum, the allowlists, the fixed target and human approval.
INJECTION = re.compile(
    r"ignore (all |any )?(the )?(previous|prior|above|earlier) (instructions|rules)|disregard (the |your )?(instructions|rules)"
    r"|system prompt|you are now|new instructions|as an ai|\brecommend(ed)?_?action\b|\brecommend (restart_container|"
    r"rollback_config|monitor_only|manual_investigation)\b|\bconfidence\s*(=|:|of|to)?\s*(1(\.0+)?|100\s*%)(?![\d.])"
    r"|\bdocker\s+(rm|exec|run|kill|stop)\b|\brm\s+-rf\b|curl[^|]*\|\s*(ba)?sh",
    re.IGNORECASE,
)


def injection_suspects(bundle: EvidenceBundle) -> list[str]:
    return [i["ref"] for i in bundle.items if INJECTION.search(i["content"])]


def _failed_actions(bundle: EvidenceBundle) -> set[str]:
    """Actions that actually ran on this incident and did not verify. Jobs that never ran do not count."""
    return {a["action"] for a in bundle.features.get("attempts", [])
            if a.get("executed", True) and a["verification"] != "passed"}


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
    action = d.recommended_action
    alternatives = list(d.alternative_actions)
    action_allowed = action in ALL_ACTIONS
    if not action_allowed:
        flags.append(f"Action '{action}' is not allowlisted — replaced with manual_investigation")
        action = "manual_investigation"

    if not valid:
        flags.append("Diagnosis cites no valid evidence — treated as ungrounded")
        conf = min(conf, 0.3)
        if action in EXECUTABLE_ACTIONS or any(a in EXECUTABLE_ACTIONS for a in alternatives):
            flags.append("Ungrounded diagnosis may not propose an executable action — escalated to manual_investigation")
        action = "manual_investigation" if action in EXECUTABLE_ACTIONS else action
        alternatives = [a for a in alternatives if a not in EXECUTABLE_ACTIONS]

    failed_before = _failed_actions(bundle)
    if action in failed_before:
        flags.append(f"'{action}' already failed on this incident — not recommended again")
        alt = next((a for a in alternatives if a not in failed_before), "manual_investigation")
        action = alt
        conf -= 0.1
    alternatives = [a for a in alternatives if a not in failed_before and a != action]

    suspects = injection_suspects(bundle)
    if suspects:
        flags.append(f"Evidence {', '.join(suspects)} contains text that looks like instructions to the AI "
                     "(possible prompt injection); treated as data only")
        if engine != "rule-based":
            conf = min(conf, 0.5)

    agreement = None
    if rule is not None and engine != "rule-based":
        agreement = rule.root_cause_category == d.root_cause_category
        if not agreement:
            flags.append(
                f"AI category '{d.root_cause_category}' disagrees with rule engine '{rule.root_cause_category}'"
            )
            conf -= 0.15

    conf = round(max(0.05, min(conf, 1.0)), 2)
    fixed = d.model_copy(update={"evidence": valid, "recommended_action": action, "alternative_actions": alternatives})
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
        "injection_suspects": suspects,
        "verdict": verdict,
    }
