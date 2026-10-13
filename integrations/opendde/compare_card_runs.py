"""Compare every registered screening run; incomplete/failed screens have no winner."""

import argparse
import csv
import hashlib
import json
import math
import statistics
from pathlib import Path


def read(path):
    return json.loads(path.read_text()) if path.is_file() else None


def summarize(registration):
    plan = read(registration)
    plan_sha = hashlib.sha256(registration.read_bytes()).hexdigest()
    rows = []
    for slot, expected in enumerate(plan["runs"]):
        directory = Path(expected["directory"])
        manifest, audit = read(directory / "manifest.json"), read(directory / "audit.json")
        binding = (audit or {}).get("parent_binding", {})
        row = {
            "slot": slot,
            "pair": expected["pair"],
            "condition": expected["condition"],
            "identity": expected["identity"],
            "task_id": manifest.get("task_id") if manifest else None,
            "status": audit.get("status") if audit else "awaiting_audit" if manifest else "not_started",
            "A10_observed": audit.get("A10_observed") if audit else None,
            "eligible": False,
            "issues": [],
            "parent_opportunity_rounds": len(binding["opportunity_rounds"])
            if "opportunity_rounds" in binding
            else None,
            "parent_opportunity_calls": binding.get("opportunity_calls"),
            "parent_verified_injected_rounds": len(binding["verified_injected_rounds"])
            if "verified_injected_rounds" in binding
            else None,
            "parent_verified_injected_calls": binding.get("verified_injected_calls"),
            "parent_added_words": binding.get("added_words_all_calls"),
            "parent_added_bytes": binding.get("added_bytes_all_calls"),
        }
        if manifest and audit:
            checks = {
                "task": manifest.get("task_id") == audit.get("task_id"),
                "identity": manifest.get("expected_agent_id") == expected["identity"],
                "slot": manifest.get("registered_slot") == slot,
                "pair": manifest.get("registered_pair") == expected["pair"],
                "condition": manifest.get("condition") == expected["condition"],
                "card": manifest.get("card_sha256") == expected.get("card_sha256"),
                "registration": manifest.get("registration_sha256") == plan_sha,
                "model": manifest.get("model") == plan["model"],
                "runner": manifest.get("runner_sha256") == plan["runner_sha256"],
                "sources": manifest.get("source_sha256") == plan["source_sha256"],
                "completed_ten": audit.get("status") == "completed" and audit.get("cycle") == 10,
                "audited": audit.get("analysis_eligible") is True,
                "finite_A10": type(row["A10_observed"]) in (int, float) and math.isfinite(row["A10_observed"]),
            }
            row["issues"] = [key for key, passed in checks.items() if not passed]
            row["eligible"] = all(checks.values())
        rows.append(row)
    pairs = []
    for ident in sorted({row["pair"] for row in rows}):
        members = [row for row in rows if row["pair"] == ident]
        valid = (
            len(members) == 2
            and {row["condition"] for row in members} == {"A", "B"}
            and all(row["eligible"] for row in members)
        )
        values = {row["condition"]: row["A10_observed"] for row in members}
        pairs.append(
            {
                "pair": ident,
                "eligible": valid,
                "A10_A": values.get("A"),
                "A10_B": values.get("B"),
                "B_minus_A": values["B"] - values["A"] if valid else None,
            }
        )
    complete = bool(rows) and all(row["eligible"] for row in rows) and all(pair["eligible"] for pair in pairs)
    differences = [pair["B_minus_A"] for pair in pairs] if complete else []
    return {
        "registration_sha256": plan_sha,
        "group": plan.get("group"),
        "runs": rows,
        "pairs": pairs,
        "registered_runs": len(rows),
        "eligible_runs": sum(row["eligible"] for row in rows),
        "failed_runs": sum(row["status"] in {"failed", "cancelled"} for row in rows),
        "all_registered_runs_eligible": complete,
        "mean_paired_B_minus_A": statistics.mean(differences) if differences else None,
        "sample_sd_paired_difference": statistics.stdev(differences) if len(differences) > 1 else None,
        "pairs_favoring_B": sum(x < 0 for x in differences) if differences else None,
        "benefit_established": False,
        "limitations": [
            "All registered runs remain visible, including failures and missing results.",
            "Overall screening statistics are withheld until every registered run is valid; no best-run selection.",
            "A complete screen is exploratory evidence, not independent confirmation.",
            "The registered fixed order is not a randomized trial; P2 card length and information both differ.",
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registration", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = summarize(args.registration)
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "comparison.json").write_text(json.dumps(report, indent=2) + "\n")
    with (args.out / "runs.csv").open("w") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(report["runs"][0]))
        writer.writeheader()
        writer.writerows(report["runs"])
    print(
        json.dumps(
            {
                key: report[key]
                for key in [
                    "registered_runs",
                    "eligible_runs",
                    "failed_runs",
                    "mean_paired_B_minus_A",
                    "benefit_established",
                ]
            }
        )
    )
