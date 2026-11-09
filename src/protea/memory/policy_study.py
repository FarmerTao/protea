"""Offline deterministic policy selection with single-use, run-held-out validation.

Run with python -m protea.memory.policy_study --help. Never publishes Skills,
changes a running controller, or invokes a model/protein evaluator.
"""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from .exploration_policy import ExplorationPolicy, policy_grid
from .replay_evaluation import BASELINES, assess, baseline_replay
from .replay_verifier import verify_replay
from .trajectory_dream import normalize_for_replay, replay, sha256, validate_tree


def _run_id(tree):
    run = tree.get("run_id")
    if not isinstance(run, str) or not run:
        raise ValueError("Explicit run_id required; checkpoints are not independent runs")
    return run


def _check_inputs(development, validation, budget):
    if not development or not validation:
        raise ValueError("Separate nonempty development and validation histories required")
    if type(budget) is not int or budget < 1:
        raise ValueError("Positive integer evaluation budget required")
    all_trees = development + validation
    binding = tuple(all_trees[0].get(k) for k in ("scope", "protocol", "target", "direction"))
    if any(v is None or v == "" for v in binding):
        raise ValueError("Explicit scope/protocol/target/direction required")
    if len({t["id"] for t in all_trees}) != len(all_trees):
        raise ValueError("Duplicate trajectory identities")
    for t in all_trees:
        validate_tree(t, binding[0], binding[1])
        if tuple(t.get(k) for k in ("scope", "protocol", "target", "direction")) != binding:
            raise ValueError("Study requires one comparable scope/protocol/target/direction")
    if {_run_id(t) for t in development} & {_run_id(t) for t in validation}:
        raise ValueError("One run cannot cross development/validation splits")
    return binding


def _checked_replay(tree, policy, budget, split):
    result = replay(tree, [], policy, budget=budget)
    violations = verify_replay(tree, result, [], budget)
    if violations:
        raise ValueError(f"Independent replay verification failed: {violations[:1]}")
    return dict(result, candidate_id=policy.id, split=split)


def study(development, validation, *, budget, ledger, policies=None, incumbent=None):
    """Select on development only; reserve held-out runs before inspecting outcomes.

    Ledger reservations survive failure deliberately. Retrying a failed study must
    use fresh validation runs, not erase the ledger. Share one ledger per project.
    """
    binding = _check_inputs(development, validation, budget)
    incumbent = incumbent or ExplorationPolicy()
    policies = list(policy_grid() if policies is None else policies)
    if not policies or len(policies) > 128 or len({p.id for p in policies}) != len(policies):
        raise ValueError("Provide 1..128 unique parameter policies")
    development = [normalize_for_replay(t) for t in development]
    validation = [normalize_for_replay(t) for t in validation]
    dev_reports, scores = [], []
    sign = 1 if binding[-1] == "higher" else -1
    for policy in policies:
        rows = [_checked_replay(t, policy, budget, "development") for t in development]
        dev_reports.extend(rows)
        groups = defaultdict(list)
        for t, r in zip(development, rows):
            groups[_run_id(t)].append(sign * r["mean_best_so_far"])
        scores.append(
            dict(
                policy=policy.to_dict(),
                candidate_id=policy.id,
                run_mean_score=sum(sum(v) / len(v) for v in groups.values()) / len(groups),
                choice_points=sum(r["choice_points"] for r in rows),
            )
        )
    # Stable tie-break: input grid order, never held-out results.
    winner = max(range(len(policies)), key=lambda i: scores[i]["run_mean_score"])
    challenger = policies[winner]
    claim = dict(
        binding=binding,
        run_ids=sorted({_run_id(t) for t in validation}),
        challenger=challenger.to_dict(),
        budget=budget,
        development_hash=sha256(development),
    )
    ledger = Path(ledger)
    ledger.mkdir(parents=True, exist_ok=True)
    for run in claim["run_ids"]:
        # Key is run identity, not checkpoint, content, policy, or budget.
        key = sha256(dict(scope=binding[0], run_id=run))
        try:
            with (ledger / (key + ".json")).open("x") as f:
                json.dump(claim, f, sort_keys=True)
        except FileExistsError as exc:
            raise ValueError(f"Validation run already consumed/reserved: {run}") from exc
    heldout, baselines = [], []
    for t in validation:
        row = _checked_replay(t, incumbent, budget, "validation")
        heldout.append(dict(row, candidate_id="incumbent"))
        heldout.append(_checked_replay(t, challenger, budget, "validation"))
        for name in BASELINES:
            r = baseline_replay(t, name, budget)
            if verify_replay(t, r, [], budget):
                raise ValueError("Independent baseline verification failed")
            baselines.append(dict(r, candidate_id=name, split="validation"))
    evaluation = assess(heldout, baselines, validation, [challenger.id])[challenger.id]
    selected = challenger if evaluation["status"] == "supported" else incumbent
    return dict(
        schema="protea-exploration-policy-study-v1",
        binding=binding,
        budget=budget,
        incumbent=incumbent.to_dict(),
        challenger=challenger.to_dict(),
        selected=selected.to_dict(),
        evaluation=evaluation,
        development_scores=scores,
        development_replays=dev_reports,
        validation_replays=heldout,
        baselines=baselines,
        manifest=dict(claim, validation_hash=sha256(validation)),
        objective="run_mean_best_so_far_at_fixed_evaluation_count",
        cost_limitation="Recorded cost is reported, not an enforced GPU/time budget",
        online_benefit_established=False,
        model_calls=0,
        new_evaluator_calls=0,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="JSON object with development and validation tree arrays")
    parser.add_argument("--budget", type=int, required=True)
    parser.add_argument("--ledger", type=Path, required=True, help="Persistent project-wide held-out run ledger")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output already exists; reports are not overwritten")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    payload = json.loads(args.input.read_text())
    report = study(payload["development"], payload["validation"], budget=args.budget, ledger=args.ledger)
    with args.output.open("x") as f:
        json.dump(report, f, indent=2, allow_nan=False)
        f.write("\n")


if __name__ == "__main__":
    main()
