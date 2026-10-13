"""Compare every frozen pool run, requiring the pool-specific delivery audit."""

import argparse
import csv
import json
import statistics
from pathlib import Path

import compare_card_runs as generic


def summarize(registration):
    plan = generic.read(registration)
    report = generic.summarize(registration)
    provenance = plan["pool_provenance"]
    for row, expected in zip(report["runs"], plan["runs"]):
        audit = generic.read(Path(expected["directory"]) / "audit.json") or {}
        binding = audit.get("pool_binding", {})
        checks = {
            "pool_specific_audit": binding.get("verified") is True
            and audit.get("checks", {}).get("pool_binding_verified") is True,
            "pool_condition": expected.get("parent_pool_mode")
            == {"A": "control", "B": "exact_parent"}.get(expected["condition"]),
            "pool_source_count": binding.get("source_observations") == provenance["observations"],
            "pool_cost_declared": type(binding.get("source_physical_fold_jobs_declared")) is int
            and binding["source_physical_fold_jobs_declared"] == provenance["physical_fold_jobs"]
            and provenance["physical_fold_jobs"] > 0,
        }
        row["issues"].extend(key for key, passed in checks.items() if not passed)
        row["eligible"] = row["eligible"] and all(checks.values())
        for key in ("opportunity", "verified_injected", "action_overlap", "historical_sequence_replay"):
            rounds = binding.get(key + "_rounds")
            row["pool_" + key + "_rounds"] = len(rounds) if rounds is not None else None
        for key in (
            "opportunity_calls",
            "verified_injected_calls",
            "unevaluated_action_calls",
            "added_words_all_calls",
        ):
            row["pool_" + key] = binding.get(key)
        row["pool_source_fold_jobs"] = binding.get("source_physical_fold_jobs_declared")
        row["physical_fold_jobs"] = audit.get("physical_fold_jobs")
        row["best_observed"] = audit.get("best_observed")
        row["threshold_rounds"] = audit.get("threshold_rounds")

    # Recompute after stricter eligibility: a generic-only audit cannot leave a
    # favorable aggregate behind. Failed/zero-opportunity slots stay in place.
    for pair in report["pairs"]:
        members = [row for row in report["runs"] if row["pair"] == pair["pair"]]
        pair["eligible"] = pair["eligible"] and all(row["eligible"] for row in members)
        if not pair["eligible"]:
            pair["B_minus_A"] = None
    complete = bool(report["runs"]) and all(row["eligible"] for row in report["runs"])
    complete = complete and all(pair["eligible"] for pair in report["pairs"])
    differences = [pair["B_minus_A"] for pair in report["pairs"]] if complete else []
    report.update(
        eligible_runs=sum(row["eligible"] for row in report["runs"]),
        all_registered_runs_eligible=complete,
        mean_paired_B_minus_A=statistics.mean(differences) if differences else None,
        sample_sd_paired_difference=statistics.stdev(differences) if len(differences) > 1 else None,
        pairs_favoring_B=sum(value < 0 for value in differences) if differences else None,
        pool_source_cost_once=provenance["physical_fold_jobs"],
        pool_provenance=provenance,
        benefit_established=False,
    )
    report["limitations"] = [
        "All registered slots are retained; incomplete or invalid pairs have no aggregate winner.",
        "A valid zero-opportunity run remains eligible; failed-call delivery is retained separately from evaluated actions.",
        "This is historical-pool access versus no pool exposure, with the same common card; not an equal-information comparison.",
        "Observed action overlap and historical-sequence replay do not prove causal adoption or novel-sequence benefit.",
        "Pool acquisition cost is counted once, separately from each run's actual fold submissions; older common-card acquisition cost is not included.",
        "Fixed order, provider sampling, shared hardware and incomplete protocol equivalence limit inference; independent confirmation is required.",
    ]
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registration", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = summarize(args.registration)
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "comparison.json").write_text(json.dumps(result, indent=2) + "\n")
    with (args.out / "runs.csv").open("w") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(result["runs"][0]))
        writer.writeheader()
        writer.writerows(result["runs"])
    print(
        json.dumps(
            {k: result[k] for k in ("registered_runs", "eligible_runs", "mean_paired_B_minus_A", "benefit_established")}
        )
    )
