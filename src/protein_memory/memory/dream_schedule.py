"""Experimental event timing; requesting a review never guarantees a Skill."""

import math


def review_event(
    history,
    completed,
    *,
    last_review=0,
    attempts=0,
    pending=False,
    first_review=10,
    fresh_min=5,
    stalled_for=5,
    max_online=2,
):
    if completed < first_review or pending or attempts >= max_online or completed - last_review < fresh_min:
        return None
    evaluated = sorted((r for r in history if 0 <= r["cycle"] < completed), key=lambda r: r["cycle"])
    if [r["cycle"] for r in evaluated] != list(range(completed)):
        return None
    roots = [r for r in history if r["cycle"] < 0]
    if not roots:
        return None

    def loss(r):
        v = float(r["metrics"]["loss"])
        if not math.isfinite(v):
            raise ValueError("Nonfinite evaluation")
        return v

    best = min(loss(r) for r in roots)
    stagnant = 0
    for row in evaluated:
        value = loss(row)
        admission = row.get("population_action", "unknown")
        rejected = (
            admission == "quality_rejected"
            or str(admission).startswith("gate_rejected")
            or row.get("metadata", {}).get("gate_passed") is False
            or row.get("gate_passed") is False
        )
        if rejected:
            stagnant += 1
            continue
        stagnant = 0 if value < best else stagnant + 1
        best = min(best, value)
    reason = "stagnation" if stagnant >= stalled_for else None
    return (
        dict(cutoff=completed, reason=reason, fresh=completed - last_review, stagnant=stagnant, best_loss=best)
        if reason
        else None
    )
