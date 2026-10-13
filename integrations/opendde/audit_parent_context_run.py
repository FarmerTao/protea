"""Audit frozen parent facts against evaluated parents and provider inputs."""

import argparse
import hashlib
from pathlib import Path
from types import SimpleNamespace

import audit_memory_card_run as generic
from audit_offline_pilot import read
from compile_contrast_card import context_for_parent
from memory_card_run import save
from parent_context_run import payload_sha, registered_binding, sha
from parent_context_session import CONTEXT_MARKER


def inspect_binding(experiment, task_root, report):
    manifest = read(experiment / "manifest.json", {})
    plan = read(experiment / "registration.json", {})
    card, mode = registered_binding(
        SimpleNamespace(
            task_id=manifest["task_id"],
            output=experiment / "results",
            card=experiment / "frozen_card.json",
        )
    )
    root = task_root / manifest["task_id"]
    workflow = read(root / "workflow.json", {})
    history = read(root / "search_history.json", [])
    by_id = {row["candidate_id"]: row for row in history}
    by_cycle = {row["cycle"]: row for row in history if row["cycle"] >= 0}
    binding = read(experiment / "results/binding.json", {})
    expected_binding = {
        "condition": mode,
        "card_payload_sha256": payload_sha(card),
        "card_content_sha256": card["content_sha256"],
        "action_override": False,
        "maximum_physical_folds": 11,
    }
    sources = {**plan["source_sha256"], plan["runner"]: plan["runner_sha256"]}
    changed = [p for p, expected in sources.items() if not Path(p).is_file() or sha(Path(p)) != expected]
    rows = []
    for call in report["design_calls"]:
        folder = Path(call["directory"])
        record = read(folder / "parent_context.json", {})
        phase = read(folder / "call.json", {})
        visible = read(folder / "input.json", {})
        cycle = phase.get("cycle")
        candidate = by_cycle.get(cycle, {})
        parent = by_id.get(candidate.get("parent_id"))
        row = {"call": str(folder), "cycle": cycle, "parent_verified": bool(parent)}
        if parent:
            available = context_for_parent(card, target=workflow["target"], parent_sequence=parent["sequence"])
            context = available if mode == "exact_parent" else None
            added = f"\n\n{CONTEXT_MARKER}\n{context['content']}" if context else ""
            expected = {
                "condition": mode,
                "cycle": cycle,
                "parent_id": parent["candidate_id"],
                "parent_sequence_sha256": hashlib.sha256(parent["sequence"].encode()).hexdigest(),
                "source_card_sha256": card["content_sha256"],
                "matched": context is not None,
                "context": context,
                "context_words": len(context["content"].split()) if context else 0,
                "added_words": len(added.split()),
                "added_bytes": len(added.encode()),
                "action_override": False,
            }
            prompt = visible.get("prompt", "")
            row.update(
                parent_id=parent["candidate_id"],
                opportunity_available=available is not None,
                matched=context is not None,
                record_matches_recomputed_fact=record == expected,
                fact_in_phase_input=(prompt.count(added) == 1 and prompt.count(CONTEXT_MARKER) == 1)
                if added
                else CONTEXT_MARKER not in prompt,
                actual_provider_input_verified=call["provider_coverage"]["status"] == "matched",
                added_words=expected["added_words"],
                added_bytes=expected["added_bytes"],
            )
        row["verified"] = all(
            row.get(k) is True
            for k in (
                "parent_verified",
                "record_matches_recomputed_fact",
                "fact_in_phase_input",
                "actual_provider_input_verified",
            )
        )
        rows.append(row)
    checks = {
        "full_payload_registered": True,
        "binding_manifest_matches": binding == expected_binding,
        "registered_sources_unchanged": not changed,
        "target_matches": workflow.get("target") == card.get("target"),
        "all_rounds_covered": {row["cycle"] for row in rows} == set(range(10)),
        "all_calls_verified": bool(rows) and all(row["verified"] for row in rows),
    }
    return {
        "checks": checks,
        "verified": all(checks.values()),
        "calls": rows,
        "source_files_changed": changed,
        "opportunity_calls": sum(row.get("opportunity_available", False) for row in rows),
        "opportunity_rounds": sorted({row["cycle"] for row in rows if row.get("opportunity_available")}),
        "matched_calls": sum(row.get("matched", False) for row in rows),
        "verified_injected_calls": sum(row.get("matched", False) and row["verified"] for row in rows),
        "verified_injected_rounds": sorted({row["cycle"] for row in rows if row.get("matched") and row["verified"]}),
        "added_words_all_calls": sum(row.get("added_words", 0) for row in rows),
        "added_bytes_all_calls": sum(row.get("added_bytes", 0) for row in rows),
        "limitation": "Input delivery does not establish action influence or convergence benefit.",
    }


def audit(experiment, task_root, database, traces):
    report = generic.audit(experiment, task_root, database, traces, write_audit=False)
    save(experiment / "generic_audit.json", report)
    try:
        binding = inspect_binding(experiment, task_root, report)
    except (KeyError, ValueError, TypeError, OSError) as exc:
        binding = {"verified": False, "error_type": type(exc).__name__}
    report["generic_analysis_eligible"] = report["analysis_eligible"]
    report["parent_binding"] = binding
    report["checks"]["parent_binding_verified"] = binding["verified"]
    report["analysis_eligible"] = all(report["checks"].values())
    # The existing comparator must consume the composed validity result.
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
