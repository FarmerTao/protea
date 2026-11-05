"""Shared arithmetic and sequence facts for recorded observations.

Values cross JSON boundaries: booleans and non-finite scores are not measurements.
Sequence positions are one-based; unequal lengths require an explicit alignment.
"""

import math
from copy import deepcopy

from .storage.serialization import digest


def finite(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def sequence_changes(parent, child):
    if not isinstance(parent, str) or not isinstance(child, str) or len(parent) != len(child):
        return None
    return [(i, a, b) for i, (a, b) in enumerate(zip(parent, child), 1) if a != b]


def sequence_edits(parent, child):
    changes = sequence_changes(parent, child)
    return None if changes is None else [f"{a}{i}{b}" for i, a, b in changes]


def observed_change(delta, direction):
    if not finite(delta) or direction not in {"lower", "higher"}:
        return "unavailable"
    if delta == 0:
        return "equal"
    return "improved" if (delta < 0) == (direction == "lower") else "worsened"


def outcome_coverage(facts, *, count_key="members"):
    facts = list(facts)
    known = sum(f["observed_change"] != "unavailable" for f in facts)
    return {
        count_key: len(facts),
        "child_value": sum(finite(f.get("child_value")) for f in facts),
        "parent_value": sum(finite(f.get("parent_value")) for f in facts),
        "gate_known": sum(f.get("gate_passed") is not None for f in facts),
        "edits_known": sum(f.get("edits_1based") is not None for f in facts),
        "outcome_direction_known": known,
        "ratio": known / len(facts) if facts else 0.0,
    }


# ---- evaluation: one identity for cases and trajectories ----

OBJECTIVE_FIELDS = {"metric", "direction", "evaluator", "evaluator_version", "cost_unit"}


def objective_protocol_id(objective):
    """Attempts are comparable only under one metric, direction, evaluator and cost unit."""
    if not isinstance(objective, dict) or set(objective) != OBJECTIVE_FIELDS:
        raise ValueError("objective needs exactly: " + ", ".join(sorted(OBJECTIVE_FIELDS)))
    if objective["direction"] not in ("higher", "lower"):
        raise ValueError("objective.direction must be higher or lower")
    for name in OBJECTIVE_FIELDS - {"direction"}:
        if not isinstance(objective[name], str) or not objective[name].strip():
            raise ValueError(f"objective.{name} must be a non-empty string")
    return "evaluation-v1:" + digest(objective)[:24]


def validate_case_evaluation(record):
    identity = record.get("evaluation")
    if identity is None:
        return
    objective_protocol_id(identity)
    outcome = record.get("outcome") or {}
    if outcome.get("direction") != identity["direction"] or outcome.get("objective_key") != identity["metric"]:
        raise ValueError("Case outcome labels differ from evaluation identity")
    if identity["evaluator"] == "opendde-harness" and record.get("protocol") != identity["evaluator_version"]:
        raise ValueError("Harness case protocol differs from evaluation identity")


def capture_candidate_evidence(raw):
    """Preserve reported evidence before Harness search normalization drops metadata."""
    cand = raw.get("candidate") if isinstance(raw.get("candidate"), dict) else raw
    meta = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else cand.get("metadata") or {}
    evaluation = raw.get("evaluation") if isinstance(raw.get("evaluation"), dict) else cand
    fields = (
        "hypothesis",
        "strategy",
        "analysis",
        "reasoning_summary",
        "structure_analysis",
        "sequence_analysis",
        "gate_evidence",
        "loss",
        "quality_check",
        "developability_evidence",
    )
    return deepcopy(
        dict(
            source="candidate_record",
            metrics=evaluation.get("metrics") or {},
            **{k: meta[k] for k in fields if k in meta},
        )
    )
