"""Prospectively fixed 40-slot antibody interface surrogate endpoint.

Higher is better.  Historical records never enter the incumbent.  This
module measures predictions, not binding affinity or biological validation.
"""

from __future__ import annotations

import math
from collections import Counter


SCORING_ID = "antibody-pair-iptm-best40-v1"
SLOTS = 40
MIN_BINDER_PLDDT = 70.0


def _quality(metrics: dict) -> tuple[bool, str]:
    if metrics.get("sequence_binding_verified") is not True:
        return False, "sequence_or_request_unverified"
    if metrics.get("has_clash") is not False:
        return False, "clash_or_missing_clash_result"
    confidence = metrics.get("binder_plddt_0_100")
    if type(confidence) not in (int, float) or not math.isfinite(confidence):
        return False, "invalid_binder_plddt"
    if not MIN_BINDER_PLDDT <= confidence <= 100:
        return False, "binder_plddt_below_70"
    score = metrics.get("antigen_binder_pair_iptm_mean")
    if type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 1:
        return False, "invalid_pair_iptm"
    return True, "quality_admitted"


def score_slots(slots: list[dict]) -> dict:
    """Score every registered slot, including failed and not-attempted slots."""
    if len(slots) != SLOTS or [x.get("slot") for x in slots] != list(range(1, SLOTS + 1)):
        raise ValueError("Exactly 40 ordered one-based evaluation slots required")
    best = 0.0
    curve = []
    counts = Counter()
    for row in slots:
        status = row.get("status")
        if status not in {"completed", "failed", "not_attempted"}:
            raise ValueError("Unknown evaluation status")
        counts[status] += 1
        if status == "completed":
            valid, reason = _quality(row.get("metrics", {}))
            counts[reason] += 1
            if valid:
                best = max(best, float(row["metrics"]["antigen_binder_pair_iptm_mean"]))
        elif row.get("metrics") is not None:
            raise ValueError("Failed or unattempted slot cannot carry completed metrics")
        curve.append(best)
    return {
        "scoring_id": SCORING_ID,
        "A40": sum(curve) / SLOTS,
        "final_best": best,
        "quality_yield_per_40": counts["quality_admitted"] / SLOTS,
        "counts": dict(counts),
        "best_so_far_by_slot": curve,
    }
