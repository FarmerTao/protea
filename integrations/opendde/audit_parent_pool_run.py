"""Audit pool availability, actual delivery and executed edits separately.

Action overlap is an observation, not proof that memory caused the action.
Generic fold, scope and budget checks remain required for analysis eligibility.
"""

import argparse
import hashlib
from pathlib import Path
from types import SimpleNamespace

import audit_memory_card_run as generic
from audit_offline_pilot import read
from memory_card_run import save
from parent_experience_pool import context_for_parent
from parent_pool_run import payload_sha, registered_binding, sha
from parent_pool_session import CONTEXT_MARKER, MAX_CONTEXT_BYTES, render_context, seen_from_fold_ledger


def sequence_sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def inspect_binding(experiment, task_root, report):
    manifest = read(experiment / "manifest.json", {})
    plan = read(experiment / "registration.json", {})
    card, mode = registered_binding(
        SimpleNamespace(
            task_id=manifest["task_id"],
            output=experiment / "results",
            card=experiment / "frozen_card.json",
            task_root=task_root,
        )
    )
    packet = card["experience_pool"]
    root = task_root / manifest["task_id"]
    history = read(root / "search_history.json", [])
    by_id = {row["candidate_id"]: row for row in history}
    by_cycle = {row["cycle"]: row for row in history if row["cycle"] >= 0}
    expected_binding = {
        "condition": mode,
        "card_payload_sha256": payload_sha(card),
        "card_content_sha256": card["content_sha256"],
        "source_pool_sha256": packet["pool_sha256"],
        "action_override": False,
        "maximum_physical_folds": 11,
        "history_reader": "completed_task_fold_ledger_prefix",
    }
    sources = {**plan["source_sha256"], plan["runner"]: plan["runner_sha256"]}
    changed = [p for p, expected in sources.items() if not Path(p).is_file() or sha(Path(p)) != expected]
    historical_children = {row["child_sequence_sha256"] for row in packet["pool"]}
    rows = []
    for call in report["design_calls"]:
        folder = Path(call["directory"])
        record = read(folder / "parent_pool.json", {})
        cycle = read(folder / "call.json", {}).get("cycle")
        candidate = by_cycle.get(cycle, {})
        evaluated_parent = by_id.get(candidate.get("parent_id"))
        # Failed design/fold calls still have a delivered input, even when no
        # evaluated child exists. Keep that input evidence separate from action.
        parent = evaluated_parent if candidate else by_id.get(record.get("parent_id"))
        prior_parent = bool(parent and type(cycle) is int and parent["cycle"] < cycle)
        row = {
            "call": str(folder),
            "cycle": cycle,
            "parent_verified": bool(evaluated_parent),
            "recorded_parent_in_prior_history": prior_parent,
            "evaluated_action_available": bool(candidate),
            "actual_edits_1based": None,
            "observed_loss_delta": None,
            "action_overlaps_available_experience": None,
            "child_seen_in_historical_pool": None,
        }
        if prior_parent:
            seen = seen_from_fold_ledger(experiment / "results/fold_ledger.json", cycle)
            available = context_for_parent(
                packet["pool"],
                expected_sha256=packet["pool_sha256"],
                target=packet["target"],
                parent_sequence=parent["sequence"],
                seen_child_sha256=seen,
            )
            text = render_context(available)
            added = text if mode == "exact_parent" else ""
            expected = {
                "condition": mode,
                "cycle": cycle,
                "parent_id": parent["candidate_id"],
                "parent_sequence_sha256": sequence_sha(parent["sequence"]),
                "source_pool_sha256": packet["pool_sha256"],
                "seen_child_sha256": seen,
                "opportunity_observations": len(available["observations"]) if available else 0,
                "context": available,
                "added_to_phase_prompt": bool(added),
                "added_text": added,
                "added_words": len(added.split()),
                "added_bytes": len(added.encode()),
                "available_text_sha256": sequence_sha(text),
                "action_override": False,
            }
            prompt = read(folder / "input.json", {}).get("prompt", "")
            row.update(
                parent_id=parent["candidate_id"],
                candidate_id=candidate.get("candidate_id"),
                opportunity_observations=expected["opportunity_observations"],
                added_to_phase_prompt=bool(added),
                record_matches_recomputed_fact=record == expected,
                seen_matches_actual_prior_history=seen
                == sorted({sequence_sha(h["sequence"]) for h in history if h["cycle"] < cycle}),
                fact_in_phase_input=(prompt.count(added) == 1 and prompt.count(CONTEXT_MARKER) == 1)
                if added
                else CONTEXT_MARKER not in prompt,
                actual_provider_input_verified=call["provider_coverage"]["status"] == "matched",
                within_context_budget=len(added.encode()) <= MAX_CONTEXT_BYTES,
                added_words=expected["added_words"],
                added_bytes=expected["added_bytes"],
            )
            if candidate:
                child_sha = sequence_sha(candidate["sequence"])
                overlaps = (
                    [item for item in available["observations"] if item["child_sequence_sha256"] == child_sha]
                    if available
                    else []
                )
                edits = [
                    [i + 1, a, b] for i, (a, b) in enumerate(zip(parent["sequence"], candidate["sequence"])) if a != b
                ]
                row.update(
                    actual_edits_1based=edits,
                    action_overlaps_available_experience=bool(overlaps),
                    overlapping_source_observations=overlaps,
                    child_seen_in_historical_pool=child_sha in historical_children,
                    observed_loss_delta=candidate["objective"] - parent["objective"],
                )
        row["delivery_verified"] = all(
            row.get(k) is True
            for k in (
                "recorded_parent_in_prior_history",
                "record_matches_recomputed_fact",
                "seen_matches_actual_prior_history",
                "fact_in_phase_input",
                "actual_provider_input_verified",
                "within_context_budget",
            )
        )
        row["verified"] = row["delivery_verified"] and row["parent_verified"] and row["evaluated_action_available"]
        rows.append(row)
    checks = {
        "full_payload_registered": True,
        "binding_manifest_matches": read(experiment / "results/binding.json", {}) == expected_binding,
        "registered_sources_unchanged": not changed,
        "all_rounds_covered": {row["cycle"] for row in rows} == set(range(10)),
        "all_calls_verified": bool(rows) and all(row["verified"] for row in rows),
    }
    return {
        "checks": checks,
        "verified": all(checks.values()),
        "calls": rows,
        "source_files_changed": changed,
        "opportunity_calls": sum(row.get("opportunity_observations", 0) > 0 for row in rows),
        "opportunity_rounds": sorted({r["cycle"] for r in rows if r.get("opportunity_observations", 0) > 0}),
        "verified_injected_calls": sum(r.get("added_to_phase_prompt", False) and r["delivery_verified"] for r in rows),
        "verified_injected_rounds": sorted(
            {r["cycle"] for r in rows if r.get("added_to_phase_prompt") and r["delivery_verified"]}
        ),
        "unevaluated_action_calls": sum(not r["evaluated_action_available"] for r in rows),
        "action_overlap_rounds": sorted(
            {r["cycle"] for r in rows if r.get("action_overlaps_available_experience") and r["verified"]}
        ),
        "historical_sequence_replay_rounds": sorted(
            {r["cycle"] for r in rows if r.get("child_seen_in_historical_pool") and r["verified"]}
        ),
        "added_words_all_calls": sum(r.get("added_words", 0) for r in rows),
        "source_observations": len(packet["pool"]),
        "source_runs": packet.get("training_source_runs", []),
        "source_physical_fold_jobs_declared": packet.get("source_physical_fold_jobs"),
        "limitations": [
            "Observed action overlap is not causal adoption or an improvement claim.",
            "Historical source evaluation cost is additional to this run's fold budget; missing cost is unknown, not zero.",
            "No-opportunity and failed runs remain in the campaign; counts do not determine analysis inclusion.",
        ],
    }


def audit(experiment, task_root, database, traces):
    report = generic.audit(experiment, task_root, database, traces, write_audit=False)
    save(experiment / "generic_audit.json", report)
    try:
        binding = inspect_binding(experiment, task_root, report)
    except (KeyError, ValueError, TypeError, OSError) as exc:
        binding = {"verified": False, "error_type": type(exc).__name__}
    report["generic_analysis_eligible"] = report["analysis_eligible"]
    report["pool_binding"] = binding
    report["checks"]["pool_binding_verified"] = binding["verified"]
    report["analysis_eligible"] = all(report["checks"].values())
    save(experiment / "audit.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", type=Path, required=True)
    parser.add_argument("--task-root", type=Path, default=Path.home() / ".opendde_harness/protein_design")
    parser.add_argument(
        "--database", type=Path, default=Path.home() / ".opendde_harness/protea/memory/protein/evidence.sqlite3"
    )
    parser.add_argument(
        "--traces", type=Path, default=Path.home() / ".opendde_harness/traces/logs/audit-artifacts/llm.input"
    )
    args = parser.parse_args()
    result = audit(args.experiment, args.task_root, args.database, args.traces)
    print({k: result[k] for k in ("task_id", "status", "A10_observed", "analysis_eligible")})
