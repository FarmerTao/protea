"""Score auditable design trajectories; never infer missing scores or failed-run success.

Input is a JSON object with protocol and runs, as documented in DESIGN-BENCHMARK.md.
This scorer does not execute an agent or establish causality from historical traces.
"""

import argparse
import hashlib
import json
import math
from pathlib import Path


def number(value, name, minimum=0, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be finite numeric")
    if value < minimum or (maximum is not None and value > maximum):
        raise ValueError(f"{name} out of range")
    return value


def evaluate_run(run, protocol):
    budget = protocol["round_budget"]
    threshold = protocol["threshold"]
    metric = protocol["metric"]
    required = protocol["required_gates"]
    if run["status"] not in {"completed", "budget_exhausted", "error", "running"}:
        raise ValueError("Invalid run status")
    events = run["events"]
    seen = set()
    last_round = 0
    calls = elapsed = tokens = 0
    first = None
    best = None
    curve = []
    eligible = []
    for event in events:
        event_id = event["event_id"]
        if event_id in seen:
            raise ValueError("Duplicate event_id")
        seen.add(event_id)
        round_id = event["round"]
        if type(round_id) is not int or not 1 <= round_id <= budget or round_id < last_round:
            raise ValueError("Rounds must be ordered integers within budget")
        last_round = round_id
        # Per-event deltas include failed evaluations and retries; no fabricated zero cost.
        for key in ("oracle_calls", "wall_seconds", "llm_tokens"):
            number(event[key], key)
        if type(event["oracle_calls"]) is not int or type(event["llm_tokens"]) is not int:
            raise ValueError("Counts must be integers")
        calls += event["oracle_calls"]
        elapsed += event["wall_seconds"]
        tokens += event["llm_tokens"]
        if event["status"] not in {"ok", "error"}:
            raise ValueError("Invalid event status")
        score = event.get("metrics", {}).get(metric)
        if score is not None:
            number(score, metric, maximum=1)
        gates = event.get("gates", {})
        passed = all(gates.get(gate) is True for gate in required)
        if event["status"] == "ok" and score is not None and passed:
            best = score if best is None else max(best, score)
            eligible.append((round_id, best))
            if score >= threshold and first is None:
                first = {
                    "round": round_id,
                    "oracle_calls": calls,
                    "wall_seconds": elapsed,
                    "llm_tokens": tokens,
                    "candidate_id": event["candidate_id"],
                }
        curve.append({"event_id": event_id, "round": round_id, "oracle_calls": calls, "best_eligible_score": best})
    # Only a known complete budget is eligible for a full-horizon AUC.
    terminal = run["status"] != "running"
    exhausted = run["status"] == "budget_exhausted"
    if exhausted and last_round != budget:
        raise ValueError("budget_exhausted must include the final round")
    auc = None
    if terminal and (last_round == budget or first is not None):
        best_at = 0.0
        points = iter(eligible)
        current = next(points, None)
        total = 0.0
        for r in range(1, budget + 1):
            while current is not None and current[0] <= r:
                best_at = current[1]
                current = next(points, None)
            total += best_at
        auc = total / budget
    return {
        "run_id": run["run_id"],
        "task_id": run["task_id"],
        "family": run["family"],
        "seed": run["seed"],
        "arm": run["arm"],
        "status": run["status"],
        "success": first is not None,
        "first_hit": first,
        "observed_rounds": last_round,
        "censored": first is None,
        "oracle_calls": calls,
        "wall_seconds": elapsed,
        "llm_tokens": tokens,
        "best_eligible_score": best,
        "round_auc": auc,
        "curve": curve,
    }


def score_document(document):
    protocol = document["protocol"]
    if protocol["schema_version"] != 1:
        raise ValueError("Unsupported schema")
    if type(protocol["round_budget"]) is not int or protocol["round_budget"] < 1:
        raise ValueError("Invalid round budget")
    number(protocol["threshold"], "threshold", maximum=1)
    if not isinstance(protocol["required_gates"], list) or not protocol["metric"]:
        raise ValueError("Invalid metric/gates")
    # Pair only under an explicit matching experimental configuration.
    runs = document["runs"]
    ids = [r["run_id"] for r in runs]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate run_id")
    results = [evaluate_run(run, protocol) for run in runs]
    groups = {}
    for run, result in zip(runs, results):
        key = (run["task_id"], run["seed"])
        group = groups.setdefault(key, {})
        if run["arm"] in group:
            raise ValueError("Duplicate paired arm")
        group[run["arm"]] = (run, result)
    comparisons = []
    for (task, seed), group in groups.items():
        baseline = group.get("none")
        if baseline is None:
            continue
        base_run, base = baseline
        for arm, (run, result) in group.items():
            if arm == "none":
                continue
            for field in ("agent_digest", "tool_digest", "initial_state_digest", "family", "split"):
                if not run.get(field) or run[field] != base_run.get(field):
                    raise ValueError(f"Unmatched paired configuration: {field}")
            both = base["success"] and result["success"]
            comparisons.append(
                {
                    "task_id": task,
                    "seed": seed,
                    "arm": arm,
                    "baseline_success": base["success"],
                    "memory_success": result["success"],
                    "rounds_saved_when_both_hit": base["first_hit"]["round"] - result["first_hit"]["round"]
                    if both
                    else None,
                    "oracle_calls_saved_when_both_hit": base["first_hit"]["oracle_calls"]
                    - result["first_hit"]["oracle_calls"]
                    if both
                    else None,
                }
            )
    return {
        "protocol": protocol,
        "runs": results,
        "paired": comparisons,
        "interpretation": "Threshold is a computational endpoint, not binding validation. "
        "No causal claim without controlled runs; running/error traces remain visible.",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        raise ValueError("Output already exists")
    data = args.input.read_bytes()
    result = score_document(json.loads(data))
    result["input_sha256"] = hashlib.sha256(data).hexdigest()
    result["scorer_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    args.out.mkdir(parents=True)
    (args.out / "report.json").write_text(json.dumps(result, indent=2, allow_nan=False))
    print(json.dumps({"runs": len(result["runs"]), "pairs": len(result["paired"])}))


if __name__ == "__main__":
    main()
