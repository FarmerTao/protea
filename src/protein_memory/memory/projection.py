"""Project raw evolution evidence into structured judgment input.

This module converts statistical outputs from aggregate() into a compact,
semantically clear representation suitable for Laya judgment. The projection
is deterministic (arithmetic only) and designed to fit in ~350 tokens.

Design principle: code calculates, model judges. Statistics, direction,
independence metrics are computed here; the downstream judgment model
only needs to assess validity and sufficiency.
"""

from __future__ import annotations

import statistics
from typing import Any


def _gate_status(record: dict[str, Any]) -> bool | None:
    """Extract gate_passed from structured field or return None if unavailable."""
    metadata = record.get("metadata") or {}
    if "gate_passed" in metadata:
        return bool(metadata["gate_passed"])
    return None


def _format_delta(value: float, *, precision: int = 3) -> str:
    """Format delta with explicit sign and fixed precision."""
    sign = "+" if value >= 0 else ""
    return f"{sign}{value:.{precision}f}"


def project_evolution_evidence(
    group: dict[str, Any],
    evidence_records: list[dict[str, Any]],
    *,
    noise_tolerance: float = 0.01,
) -> dict[str, Any]:
    """Project evolution evidence into structured judgment input.

    Args:
        group: Output from Evolution.aggregate() for one intervention
        evidence_records: List of design records (with scores, metadata)
        noise_tolerance: Changes within this magnitude are neutral

    Returns:
        Structured dict suitable for Laya judgment (~350 tokens):
        - target, binder_type, intervention, evaluator
        - evidence: counts, rates, ranges, independence metrics
        - exclusions: why attempts were filtered out
        - examples: best improvements and worst regressions
        - prior: existing lesson status
    """
    target = group.get("target", "unknown")
    evaluation = group.get("evaluation", {})
    intervention = group.get("intervention", "other")

    # Determine direction (minimize or maximize)
    # Engine uses "lower" or "higher", not "lower_better"/"higher_better"
    direction = evaluation.get("direction", "lower")
    minimize = direction in ("lower", "lower_better")
    metric_name = evaluation.get("metric", "objective")

    # Extract scored records
    scored_records = []
    for rec in evidence_records:
        child_score = rec.get("evaluation", {}).get(metric_name)
        parent_score = rec.get("parent_evaluation", {}).get(metric_name)

        if child_score is not None and parent_score is not None:
            delta = (parent_score - child_score) if minimize else (child_score - parent_score)
            scored_records.append({
                "record": rec,
                "child_score": child_score,
                "parent_score": parent_score,
                "delta": delta,
            })

    if not scored_records:
        return _empty_state(
            target=target,
            intervention={"kind": intervention},
            evaluator=evaluation,
            reason="no_scored_records",
            excluded_count=0,
            exclusion_reasons={},
        )

    # Categorize by delta magnitude
    deltas = [r["delta"] for r in scored_records]
    improved = [r for r in scored_records if r["delta"] > noise_tolerance]
    worsened = [r for r in scored_records if r["delta"] < -noise_tolerance]
    neutral = [r for r in scored_records if abs(r["delta"]) <= noise_tolerance]

    improvement_rate = len(improved) / len(scored_records) if scored_records else 0.0

    # Median change description
    median_delta = statistics.median(deltas)
    if abs(median_delta) <= noise_tolerance:
        median_desc = "within noise"
    else:
        direction = "better" if median_delta > 0 else "worse"
        median_desc = f"{direction} by {abs(median_delta):.3f}"

    # Range
    best_gain = max(deltas) if deltas else 0.0
    worst_loss = min(deltas) if deltas else 0.0

    # Independence metrics
    parent_ids = {r["record"].get("parent_id") for r in scored_records if r["record"].get("parent_id")}
    root_ids = group.get("roots", set())

    distinct_parents = len(parent_ids)
    distinct_roots = len(root_ids) if root_ids else distinct_parents
    attempts_per_parent = len(scored_records) / distinct_parents if distinct_parents > 0 else 0.0

    # Gate status aggregation (if available)
    gate_passed_count = sum(1 for r in scored_records if _gate_status(r["record"]) is True)
    gate_failed_count = sum(1 for r in scored_records if _gate_status(r["record"]) is False)
    has_gate_info = (gate_passed_count + gate_failed_count) > 0

    # Best/worst examples (up to 3 each)
    best_improvements = sorted(improved, key=lambda r: r["delta"], reverse=True)[:3]
    worst_regressions = sorted(worsened, key=lambda r: r["delta"])[:3]

    # Build evidence dict
    evidence = {
        "comparable": len(scored_records),
        "improved": len(improved),
        "worsened": len(worsened),
        "neutral": len(neutral),
        "improvement_rate": improvement_rate,
        "median_change_description": median_desc,
        "range": {
            "best_gain": best_gain,
            "worst_loss": worst_loss,
        },
        "independence": {
            "distinct_roots": distinct_roots,
            "distinct_parents": distinct_parents,
            "attempts_per_parent_avg": attempts_per_parent,
        },
    }

    if has_gate_info:
        evidence["gate_passed_count"] = gate_passed_count
        evidence["gate_failed_count"] = gate_failed_count

    # Construct state
    state = {
        "target": target,
        "binder_type": "antibody",  # TODO: extract from group if available
        "intervention": {"kind": intervention},
        "evaluator": {
            "metric": metric_name,
            "direction": "lower" if minimize else "higher",
            "basis": "predicted",
        },
        "evidence": evidence,
        "exclusions": {
            "total": 0,  # Not tracked in aggregate
            "reasons": {},
            "note": "Exclusions not tracked in aggregate phase.",
        },
        "examples": {
            "best_improvements": [
                {
                    "edit": _format_edit(r["record"]),
                    "delta_description": _format_delta(r["delta"]),
                    "pose_ok": r["record"].get("pose_irmsd_A", 0) < 2.0,
                }
                for r in best_improvements
            ],
            "worst_regressions": [
                {
                    "edit": _format_edit(r["record"]),
                    "delta_description": _format_delta(r["delta"]),
                    "pose_ok": r["record"].get("pose_irmsd_A", 0) < 2.0,
                }
                for r in worst_regressions
            ],
        },
        "prior": {
            "active_lesson_exists": False,  # TODO: query from governance
            "last_decision": "hold",
        },
    }

    return state


def _format_edit(record: dict[str, Any]) -> str:
    """Format edit description from record."""
    # Try to extract mutation info
    mutations = record.get("mutations", [])
    if mutations and isinstance(mutations, list) and len(mutations) > 0:
        mut = mutations[0]
        if isinstance(mut, dict):
            chain = mut.get("chain_id", "?")
            pos = mut.get("position", "?")
            from_aa = mut.get("from_aa", "?")
            to_aa = mut.get("to_aa", "?")
            return f"{chain}:{from_aa}{pos}{to_aa}"

    # Fallback: use intervention or run_id
    intervention = record.get("intervention", "")
    if intervention:
        return intervention

    run_id = record.get("run_id", "unknown")
    return f"edit_{run_id[:8]}"


def _empty_state(
    target: str,
    intervention: dict[str, Any],
    evaluator: dict[str, Any],
    *,
    reason: str,
    excluded_count: int,
    exclusion_reasons: dict[str, int],
) -> dict[str, Any]:
    """Return a minimal state when no comparable attempts exist."""
    return {
        "target": target,
        "binder_type": "antibody",
        "intervention": intervention,
        "evaluator": evaluator,
        "evidence": {
            "comparable": 0,
            "improved": 0,
            "worsened": 0,
            "neutral": 0,
            "improvement_rate": 0.0,
            "median_change_description": "no data",
            "range": {"best_gain": 0.0, "worst_loss": 0.0},
            "independence": {
                "distinct_roots": 0,
                "distinct_parents": 0,
                "attempts_per_parent_avg": 0.0,
            },
        },
        "exclusions": {
            "total": excluded_count,
            "reasons": exclusion_reasons,
            "note": f"No comparable attempts ({reason}).",
        },
        "examples": {
            "best_improvements": [],
            "worst_regressions": [],
        },
        "prior": {
            "active_lesson_exists": False,
            "last_decision": "hold",
        },
    }


__all__ = ["project_evolution_evidence"]
