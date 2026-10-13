"""Read-only audit for a fixed-ten memory-card experiment; never hides failed runs."""

import argparse
import csv
import hashlib
import json
import math
import sqlite3
from collections import Counter
from pathlib import Path

from audit_offline_pilot import provider_coverage, read


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path and path.is_file() else None


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def trajectory(history):
    """Require one initial candidate and exactly one candidate in each round."""
    issues = []
    initial = [row for row in history if row.get("cycle") == -1]
    rounds = Counter(row.get("cycle") for row in history if row.get("cycle") != -1)
    if len(initial) != 1:
        issues.append("expected_one_initial_candidate")
    if rounds != Counter(range(10)):
        issues.append("expected_exact_rounds_0_to_9_once_each")
    ids = [row.get("candidate_id") for row in history]
    if len(set(ids)) != len(ids) or any(not x for x in ids):
        issues.append("candidate_ids_missing_or_duplicated")
    if any(not finite(row.get("objective")) for row in history):
        issues.append("nonfinite_or_missing_loss")
    # Partial curves remain visible, but malformed/incomplete trajectories get no A10.
    best = initial[0].get("objective") if len(initial) == 1 else None
    best = best if finite(best) else None
    curve = []
    for row in sorted(history, key=lambda r: r.get("cycle", -2)):
        cycle, value = row.get("cycle"), row.get("objective")
        if not isinstance(cycle, int) or cycle < 0 or not finite(value):
            continue
        best = value if best is None else min(best, value)
        curve.append({"round": cycle + 1, "candidate_id": row.get("candidate_id"), "loss": value, "best_so_far": best})
    return {
        "issues": issues,
        "curve": curve,
        "A10_observed": sum(row["best_so_far"] for row in curve) / 10 if not issues else None,
        "best_observed": best,
        "threshold_rounds": {
            str(v): 0
            if len(initial) == 1 and finite(initial[0].get("objective")) and initial[0]["objective"] <= v
            else next((row["round"] for row in curve if row["best_so_far"] <= v), None)
            for v in (2.0, 1.8, 1.6)
        },
    }


def audit(experiment, task_root, database, traces, *, write_audit=True):
    manifest = read(experiment / "manifest.json", {})
    task_id = manifest["task_id"]
    root, results = task_root / task_id, experiment / "results"
    snapshot = read(root / "snapshot.json", {})
    workflow = read(root / "workflow.json", {})
    history = read(root / "search_history.json", [])
    status = read(results / "run_status.json", {})
    ledger = read(results / "fold_ledger.json", [])
    journal_path = root / "protea-evolution.jsonl"
    journal = (
        [json.loads(line) for line in journal_path.read_text().splitlines() if line.strip()]
        if journal_path.exists()
        else []
    )
    by_id = {row["candidate_id"]: row for row in history}
    observations = {row["candidate_id"]: row for row in journal if row.get("candidate_id")}
    measured = trajectory(history)
    ledger_by_id = {row.get("candidate_id"): row for row in ledger}
    evidence = []
    for row in history:
        ident = row["candidate_id"]
        entry, observation = ledger_by_id.get(ident, {}), observations.get(ident, {})
        path = Path(row["structure_path"]) if row.get("structure_path") else None
        structure_sha = sha(path)
        sequence_sha = hashlib.sha256(row.get("sequence", "").encode()).hexdigest()
        parent = by_id.get(row.get("parent_id"))
        initial = row.get("cycle") == -1
        changes = (
            [[i + 1, a, b] for i, (a, b) in enumerate(zip(parent["sequence"], row["sequence"])) if a != b]
            if parent
            else []
        )
        evidence.append(
            {
                "candidate_id": ident,
                "structure_sha256": structure_sha,
                "ledger_and_journal_hash_match": bool(structure_sha)
                and structure_sha == entry.get("structure_sha256") == observation.get("structure_sha256"),
                "requested_and_evaluated_sequence_match": bool(row.get("sequence"))
                and sequence_sha == entry.get("requested_sequence_sha256") == entry.get("evaluated_sequence_sha256"),
                "loss_matches_ledger": finite(row.get("objective")) and row["objective"] == entry.get("loss"),
                "single_edit_from_earlier_parent": initial
                or bool(
                    parent
                    and parent["cycle"] < row["cycle"]
                    and len(parent["sequence"]) == len(row["sequence"])
                    and len(changes) == 1
                ),
                "edits_1based": changes,
            }
        )
    metas = [read(p, {}) for p in root.glob("fold/batch_run_*/meta.json")]
    expected_scope = [
        "http://everos-in-process",
        "protein-design",
        snapshot.get("target"),
        manifest["expected_agent_id"],
    ]
    scopes, skills = [], []
    if database and database.is_file():
        with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as db:
            scopes = db.execute(
                "SELECT scope,count(*) FROM memories WHERE instr(payload,?)>0 GROUP BY scope", (task_id,)
            ).fetchall()
            created = {
                u["skill_id"]
                for row in journal
                for u in (row.get("evolution") or {}).get("updates", [])
                if u.get("skill_id")
            }
            for ident in sorted(created):
                states = db.execute(
                    "SELECT state FROM pm_policy WHERE id=? AND scope=?",
                    (ident, json.dumps(expected_scope, separators=(",", ":"))),
                ).fetchall()
                skills.append({"id": ident, "states_in_expected_scope": [r[0] for r in states]})
    trace_paths = list(traces.glob("*/*.json")) if traces and traces.exists() else []
    card = read(experiment / "frozen_card.json", None)
    card_expected = manifest.get("card_sha256")
    calls = []
    for folder in sorted((results / "design_calls").glob("*")):
        visible, call = read(folder / "input.json", {}), read(folder / "call.json", {})
        coverage = (
            provider_coverage(folder, visible, trace_paths, end_name="call.json")
            if visible
            else {"status": "pending", "matches": []}
        )
        calls.append(
            {
                "directory": str(folder),
                "status": call.get("status"),
                "seconds": call.get("seconds"),
                "card_hash_matches": call.get("card_sha256") == card_expected,
                "card_prompt_matches": (card["content"] in visible.get("prompt", ""))
                if card
                else "Offline memory candidate (unvalidated advice):" not in visible.get("prompt", ""),
                "provider_coverage": coverage,
            }
        )
    checks = {
        "terminal_completed": snapshot.get("status") == status.get("status") == "completed"
        and snapshot.get("cycle") == 10
        and not snapshot.get("failed_cycles"),
        "workflow_fixed_ten": workflow.get("cycles") == 10
        and workflow.get("candidates_per_cycle") == 1
        and workflow.get("post_filter_enabled") is False,
        "complete_rounds": not measured["issues"],
        "exact_physical_budget": len(ledger) == len(metas) == 11
        and len(ledger_by_id) == 11
        and set(ledger_by_id) == set(by_id),
        "all_folds_completed_and_real": bool(ledger)
        and all(row.get("status") == "completed" for row in ledger)
        and bool(metas)
        and all(row.get("dry_run") is False for row in metas),
        "all_evidence_verified": bool(evidence)
        and all(
            all(
                row[k]
                for k in (
                    "ledger_and_journal_hash_match",
                    "requested_and_evaluated_sequence_match",
                    "loss_matches_ledger",
                    "single_edit_from_earlier_parent",
                )
            )
            for row in evidence
        ),
        "actual_scope_verified": bool(scopes) and all(json.loads(s) == expected_scope for s, _ in scopes),
        "frozen_card_valid": (card is None and card_expected is None)
        or bool(
            card and hashlib.sha256(card["content"].encode()).hexdigest() == card.get("content_sha256") == card_expected
        ),
        "actual_design_input_verified": len(calls) >= 10
        and all(
            row["card_hash_matches"] and row["card_prompt_matches"] and row["provider_coverage"]["status"] == "matched"
            for row in calls
        ),
        "provider_models_match": bool(manifest.get("model"))
        and bool(calls)
        and all(set(row["provider_coverage"].get("models", [])) == {manifest["model"]} for row in calls),
        "workflow_hash_matches": bool(manifest.get("workflow_sha256"))
        and sha(root / "workflow.json") == manifest["workflow_sha256"],
    }
    report = {
        "task_id": task_id,
        "status": snapshot.get("status"),
        "cycle": snapshot.get("cycle"),
        "error_present": bool(snapshot.get("error")),
        "condition": manifest.get("condition"),
        **measured,
        "checks": checks,
        "analysis_eligible": all(checks.values()),
        "physical_fold_jobs": len(metas),
        "fold_submissions": len(ledger),
        "evidence": evidence,
        "scopes": scopes,
        "skills_created_this_run": skills,
        "design_calls": calls,
        "wall_seconds": status.get("finished_at", 0) - status.get("started_at", 0)
        if status.get("finished_at") and status.get("started_at")
        else None,
        "limitations": [
            "A10 is descriptive until all validity checks and independent comparisons are available.",
            "Never omit failed or ineligible runs from the campaign record.",
            "Skill counts do not measure convergence; missing provider traces are unverified.",
            "Design call counts include native retries/speculation; provider matches may include tool continuations.",
        ],
    }
    if write_audit:
        (experiment / "audit.json").write_text(json.dumps(report, indent=2) + "\n")
    with (experiment / "curve.csv").open("w") as stream:
        writer = csv.DictWriter(stream, fieldnames=["round", "candidate_id", "loss", "best_so_far"])
        writer.writeheader()
        writer.writerows(measured["curve"])
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--experiment", type=Path, required=True)
    parser.add_argument("--task-root", type=Path, default=Path.home() / ".opendde_harness/protein_design")
    parser.add_argument(
        "--database", type=Path, default=Path.home() / ".opendde_harness/protea/memory/protein/evidence.sqlite3"
    )
    parser.add_argument(
        "--traces", type=Path, default=Path.home() / ".opendde_harness/traces/logs/audit-artifacts/llm.input"
    )
    args = parser.parse_args()
    report = audit(args.experiment, args.task_root, args.database, args.traces)
    print(
        json.dumps(
            {k: report[k] for k in ["task_id", "status", "cycle", "A10_observed", "analysis_eligible", "checks"]}
        )
    )
