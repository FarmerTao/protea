"""Conservative condition gate and batch-level diffusion evidence for H5.

These functions produce optional advice. They never select a design action.
"""
from __future__ import annotations

import math
import statistics
from collections import defaultdict


CRITICAL_FIELDS = (
    "target", "evaluation_protocol", "experimental_conditions",
    "fixed_regions", "redesign_regions", "interface_constraints", "mode",
)


def gate_case(query: dict, case: dict, operation: str) -> dict:
    """Return a reasoned admit/abstain decision before semantic judgment.

    Sequence-edit lineage is separately checked: an exact parent is admitted;
    a different consumed sequence with the same constraints needs Laya review.
    Constrained generation has no lineage parent by construction.
    """
    from protein_memory.memory.conditioning import comparison_view

    q = comparison_view(query)
    c = comparison_view(case)
    mismatches = [key for key in CRITICAL_FIELDS if q[key] != c[key]]
    if mismatches:
        return {"decision": "abstain", "reasons": mismatches,
                "needs_laya": False, "operation": operation}
    expected = "llm_cdr_edit" if q["mode"] == "sequence_edit" else "diffusion_cdr_generation"
    if operation != expected:
        return {"decision": "abstain", "reasons": ["operation"],
                "needs_laya": False, "operation": operation}
    if q["mode"] == "sequence_edit" and q["initial_state"] != c["initial_state"]:
        return {"decision": "review", "reasons": ["consumed_sequence_differs"],
                "needs_laya": True, "operation": operation}
    return {"decision": "admit", "reasons": [], "needs_laya": False,
            "operation": operation}


def gate_frozen_case(case: dict, *, target: str, context_fingerprint: str,
                     paradigm: str, selected_input_id: str | None) -> dict:
    """H4/H5 frozen-history adapter using only fields present in its manifest."""
    reasons = []
    if case.get("target") != target:
        reasons.append("target")
    if case.get("conditioning_context_sha256") != context_fingerprint:
        reasons.append("fixed_framework_epitope_and_redesign_mask")
    expected = ("source_CDR_single_edit" if paradigm == "llm_cdr_edit"
                else "constrained_de_novo_diffusion" if paradigm == "diffusion_cdr_generation"
                else None)
    if case.get("operation") != expected:
        reasons.append("design_operation")
    if reasons:
        return {"decision": "abstain", "reasons": reasons, "needs_laya": False}
    if paradigm == "llm_cdr_edit" and selected_input_id != "source":
        return {"decision": "review", "reasons": ["different_consumed_sequence"],
                "needs_laya": True}
    return {"decision": "admit", "reasons": [], "needs_laya": False}


def summarize_parameter_batches(rows: list[dict], *, min_requested: int = 4) -> list[dict]:
    """Summarize all requested slots by parameter combination, including failures.

    ``rows`` are terminal evaluation slots from comparable conditions only.
    This intentionally does not treat four samples from one batch as four
    independent trials, and it never turns a single top sample into a rule.
    """
    groups: dict[tuple[int, float], list[dict]] = defaultdict(list)
    for row in rows:
        if row.get("operation") != "diffusion_cdr_generation":
            continue
        params = row.get("parameters") or {}
        steps, temperature = params.get("sampling_steps"), params.get("temperature")
        if steps not in (350, 500) or temperature not in (.1, .2, .3):
            continue
        if row.get("status") not in ("completed", "failed", "not_attempted"):
            raise ValueError("A parameter batch cannot contain a nonterminal slot")
        groups[(steps, temperature)].append(row)
    out = []
    for (steps, temperature), items in sorted(groups.items()):
        valid_scores = []
        quality_scores = []
        failures = 0
        for row in items:
            if row["status"] != "completed":
                failures += 1
                continue
            metrics = row.get("metrics") or {}
            score = metrics.get("antigen_binder_pair_iptm_mean")
            if not isinstance(score, (int, float)) or not math.isfinite(score):
                raise ValueError("Completed slot lacks finite pair score")
            valid_scores.append(float(score))
            if row.get("quality_pass") is True:
                quality_scores.append(float(score))
        n = len(items)
        # Beta(1,1) shrinkage prevents a one-off winner from dominating.
        posterior_mean_yield = (len(quality_scores) + 1) / (n + 2)
        out.append({
            "sampling_steps": steps, "mpnn_temperature": temperature,
            "requested": n, "completed": len(valid_scores), "failed_or_unattempted": failures,
            "quality_pass": len(quality_scores), "quality_yield": len(quality_scores) / n,
            "posterior_mean_yield": posterior_mean_yield,
            "score_mean_completed": statistics.mean(valid_scores) if valid_scores else None,
            "score_sd_completed": statistics.stdev(valid_scores) if len(valid_scores) > 1 else None,
            "quality_score_mean": statistics.mean(quality_scores) if quality_scores else None,
            "eligible_for_advice": n >= min_requested,
        })
    return out


def batch_advice(rows: list[dict], *, min_requested: int = 4) -> dict:
    """Return conservative, descriptive parameter advice, never an action."""
    summaries = summarize_parameter_batches(rows, min_requested=min_requested)
    unassigned = sum(row.get("operation") == "diffusion_cdr_generation"
                     and row.get("status") in ("failed", "not_attempted")
                     and not row.get("parameters") for row in rows)
    eligible = [r for r in summaries if r["eligible_for_advice"]]
    if not eligible:
        return {"status": "insufficient_evidence", "summaries": summaries,
                "unassigned_failed_or_unattempted": unassigned,
                "budget_requested": len(rows),
                "suggestion": None, "automatic_execution": False}
    ranked = sorted(eligible,
                    key=lambda r: (-r["posterior_mean_yield"],
                                   -(r["quality_score_mean"] or 0),
                                   r["sampling_steps"], r["mpnn_temperature"]))
    return {"status": "descriptive_advice", "summaries": summaries,
            "unassigned_failed_or_unattempted": unassigned,
            "budget_requested": len(rows),
            "suggestion": {"sampling_steps": ranked[0]["sampling_steps"],
                           "mpnn_temperature": ranked[0]["mpnn_temperature"],
                           "basis": "quality yield over all requested slots; not causal"},
            "automatic_execution": False}
