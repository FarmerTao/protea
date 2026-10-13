"""Offline, recorded-tree policy diagnostics. No folding, network, or publication.

A replay can reveal only recorded children of an already visited parent. This
is a conditional test on a fixed historical tree, not an unbiased estimate of
what a context-dependent protein agent would generate under another policy.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

POLICIES = ("chronological", "best_parent", "breadth_first")


def replay(rows: list[dict], policy: str, budget: int = 10) -> dict:
    if policy not in POLICIES or budget < 1:
        raise ValueError("Unsupported policy or non-positive budget")
    ordered = sorted(rows, key=lambda row: row["cycle"])
    if not ordered:
        raise ValueError("Empty recorded tree")
    by_id, depth = {}, {}
    for row in ordered:
        cid, pid = row["candidate_id"], row.get("parent_id")
        if cid in by_id or not math.isfinite(row["objective"]):
            raise ValueError("Duplicate candidate or nonfinite loss")
        if pid is not None and pid not in by_id:
            raise ValueError("A recorded parent must precede its child")
        depth[cid] = 0 if pid is None else depth[pid] + 1
        by_id[cid] = row
    roots = [r for r in ordered if r.get("parent_id") is None]
    if len(roots) != 1:
        raise ValueError("Exactly one initial evaluated parent required")
    root = roots[0]
    # The initial fold is common overhead, not one of the ten new designs.
    observed = {root["candidate_id"]: root["objective"]}
    initial_best = best = root["objective"]
    remaining = [r for r in ordered if r is not root]
    trace = []
    for step in range(budget):
        # View contains no unvisited child losses or sequences.
        frontier = [{"id": r["candidate_id"], "parent_id": r["parent_id"],
                     "original_order": i, "depth": depth[r["candidate_id"]]}
                    for i, r in enumerate(remaining) if r["parent_id"] in observed]
        if not frontier:
            break
        def key(item):
            if policy == "best_parent":
                return observed[item["parent_id"]], item["original_order"]
            if policy == "breadth_first":
                return item["depth"], item["original_order"]
            return item["original_order"]
        chosen = min(frontier, key=key)
        row = by_id[chosen["id"]]
        prior_best = best
        best = min(best, row["objective"])
        trace.append(dict(step=step + 1, candidate_id=chosen["id"], parent_id=row["parent_id"],
                          loss=row["objective"], parent_delta=row["objective"]-observed[row["parent_id"]],
                          incumbent_delta=row["objective"]-prior_best, best_so_far=best,
                          frontier_size=len(frontier)))
        observed[chosen["id"]] = row["objective"]
        remaining.remove(row)
    return dict(policy=policy, requested_budget=budget, observed_calls=len(trace),
                mean_best_so_far=sum(r["best_so_far"] for r in trace)/budget if len(trace) == budget else None,
                initial_best=initial_best, final_best=best, trace=trace,
                frontier_exhausted=len(trace) < budget, evidence_type="recorded_tree_diagnostic",
                online_benefit_established=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("histories", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    histories = json.loads(args.histories.read_text())
    results = []
    for history in histories:
        # Equal recorded support: only the initial fold plus original first ten.
        rows = [r for r in history["rows"] if r["cycle"] < 10]
        results.append(dict(task_id=history["task_id"], policies=[replay(rows, policy) for policy in POLICIES]))
    report = dict(results=results, gpu_hours=0, new_fold_calls=0,
                  limitations=["Retrospective, previously inspected histories; no untouched holdout.",
                               "Historical child availability is supplied by the recorded tree.",
                               "LLM context would change under reordered exploration; this is not causal OPE.",
                               "Equal ten-node support makes final best identical; A10 tests only recorded ordering.",
                               "Novel actions have no replay outcome; require separate prospective evaluation."],
                  publication=dict(status="unvalidated_candidate", automatic_promotion=False))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
