"""Recorded-history baselines and conservative, run-paired promotion criteria."""

from __future__ import annotations

import random
from collections import defaultdict

from .exploration_policy import ExplorationPolicy

BASELINES = ("first", "greedy", *(f"random-{i}" for i in range(8)))
MIN_VALIDATION_RUNS = 5


def baseline_replay(tree, name, budget):
    from .trajectory_dream import replay

    rng = random.Random(int(name.split("-")[1]) if name.startswith("random-") else 0)

    def choose(skills, view):
        options = view["available_parents"]
        if name in {"first", "greedy"}:
            return ExplorationPolicy(name).decide(view)
        parent = rng.choice(options)
        return dict(action="continue", parent_id=parent, reason="recorded-only baseline: " + name)

    return replay(tree, [], choose, budget=budget)


def assess(reports, baselines, validation, candidate_ids):
    """Bootstrap independent run means, never correlated checkpoints or random draws."""
    trees = {t["id"]: t for t in validation}
    result = {}
    for candidate in candidate_ids:
        grouped = defaultdict(list)
        evaluable = True
        for tid, tree in trees.items():
            own = [
                r
                for r in reports
                if r["candidate_id"] == candidate and r["split"] == "validation" and r["trajectory_id"] == tid
            ]
            competitors = [r for r in baselines if r["split"] == "validation" and r["trajectory_id"] == tid]
            competitors += [
                r
                for r in reports
                if r["candidate_id"] == "incumbent" and r["split"] == "validation" and r["trajectory_id"] == tid
            ]
            rows = own + competitors
            if (
                len(own) != 1
                or not competitors
                or any(
                    r["status"] not in {"budget_exhausted", "history_exhausted"} or r["mean_best_so_far"] is None
                    for r in rows
                )
            ):
                evaluable = False
                continue
            if own[0]["choice_points"] == 0:
                evaluable = False
                continue
            sign = 1 if tree["direction"] == "higher" else -1
            score = sign * own[0]["mean_best_so_far"]
            strongest = max(sign * r["mean_best_so_far"] for r in competitors)
            run = tree.get("run_id") or tid.split("@")[0]
            grouped[run].append(score - strongest)
        differences = [sum(v) / len(v) for _, v in sorted(grouped.items())]
        row = dict(
            status="not_evaluable",
            independent_runs=len(differences),
            mean_improvement=None,
            lower_95=None,
            reason="Need informative held-out histories from at least five independent runs",
        )
        if evaluable and len(differences) >= MIN_VALIDATION_RUNS:
            rng = random.Random(0)
            draws = sorted(sum(rng.choices(differences, k=len(differences))) / len(differences) for _ in range(2000))
            lower = draws[49]
            row.update(
                status="supported" if lower > 1e-12 else "no_demonstrated_gain",
                mean_improvement=sum(differences) / len(differences),
                lower_95=lower,
                reason="Run-paired bootstrap against strongest baseline and incumbent; historical evidence only",
            )
        result[candidate] = row
    return result
