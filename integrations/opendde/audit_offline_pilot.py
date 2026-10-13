"""Read-only audit of the bounded offline-card proposal diagnostic."""

import argparse
import csv
import hashlib
import json
import sqlite3
from pathlib import Path


def read(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def provider_coverage(folder, visible, trace_paths, *, end_name="proposal.json"):
    input_path = folder / "input.json"
    end_path = folder / end_name
    if visible is None or not input_path.exists() or not end_path.exists():
        return {"status": "pending", "matches": []}
    start, end = input_path.stat().st_mtime, end_path.stat().st_mtime
    matches = []
    for path in trace_paths:
        timestamp = path.stat().st_mtime
        if not start <= timestamp <= end:
            continue
        try:
            payload = read(path, {})
        except (ValueError, OSError):
            continue
        strings = list(_strings(payload))
        if not any(visible["prompt"] in text for text in strings):
            continue
        if not any(visible["system_prompt"] in text for text in strings):
            continue
        matches.append(
            {
                "path": str(path),
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "model": payload.get("model"),
                "mtime": timestamp,
            }
        )
    return {
        "status": "matched" if matches else "unverified",
        "matches": matches,
        "models": sorted({str(row["model"]) for row in matches}),
    }


def audit(experiment, task_root, database=None, traces=None):
    manifest = read(experiment / "manifest.json", {})
    task_id = manifest["task_id"]
    root = task_root / task_id
    snapshot = read(root / "snapshot.json", {})
    results = experiment / "results"
    ledger = read(results / "fold_ledger.json", [])
    history = read(root / "search_history.json", [])
    card = read(experiment / "frozen_card_v2.json", {})
    pairs = []
    b_ids = []
    trace_paths = list(traces.glob("*/*.json")) if traces and traces.exists() else []
    for prefix in (3, 6):
        folder = results / f"prefix-{prefix}"
        pair = read(folder / "pair.json", None)
        if not pair:
            continue
        inputs = {arm: read(folder / arm / "input.json", None) for arm in ("A1", "A2", "B")}
        arms = pair["arms"]
        b_id = arms.get("B", {}).get("candidate", {}).get("candidate_id")
        if b_id:
            b_ids.append(b_id)
        checked = {
            "prefix": prefix,
            "A1_A2_inputs_identical": inputs["A1"] is not None and inputs["A1"] == inputs["A2"],
            "card_present_B": card["content"] in (inputs["B"] or {}).get("prompt", ""),
            "card_absent_A1_A2": all(card["content"] not in (inputs[a] or {}).get("prompt", "") for a in ("A1", "A2")),
            "card_hash_matches": pair.get("card_sha256") == card["content_sha256"],
            "A1_A2_disagreement": pair.get("A1_A2_sequence_disagreement"),
            "A1_B_disagreement": pair.get("A1_B_sequence_disagreement"),
            "loss_B_minus_A1": pair.get("loss_B_minus_A1"),
            "arms": {},
        }
        for arm, item in arms.items():
            c = item.get("candidate", {})
            e = item.get("evaluation", {})
            sequence = c.get("sequence", "")
            parent = pair["parent_sequence"]
            changes = [[i + 1, a, b] for i, (a, b) in enumerate(zip(parent, sequence)) if a != b]
            a2_folds = [x for x in ledger if c.get("candidate_id") and x["candidate_id"] == c["candidate_id"]]
            checked["arms"][arm] = {
                "failed": item.get("failed", False),
                "candidate_id": c.get("candidate_id"),
                "sequence_sha256": hashlib.sha256(sequence.encode()).hexdigest() if sequence else None,
                "single_substitution": len(sequence) == len(parent) and len(changes) == 1 if sequence else None,
                "edits_1based": changes if sequence else None,
                "loss": e.get("objective"),
                "delta_parent": item.get("delta_parent"),
                "delta_incumbent": item.get("delta_incumbent"),
                "gate_passed": e.get("metadata", {}).get("gate_passed"),
                "shared_evaluation_with": item.get("shared_evaluation_with"),
                "A2_has_no_fold": not a2_folds if arm == "A2" else None,
            }
        checked["provider_inputs"] = {
            arm: provider_coverage(folder / arm, inputs[arm], trace_paths) for arm in ("A1", "A2", "B")
        }
        model_sets = [set(value.get("models", [])) for value in checked["provider_inputs"].values()]
        checked["provider_models_match"] = bool(model_sets[0]) and all(values == model_sets[0] for values in model_sets)
        pairs.append(checked)
    metas = [read(p, {}) for p in root.glob("fold/batch_run_*/meta.json")]
    structure_checks = []
    for row in ledger:
        for evidence in row.get("evidence", []):
            path = Path(evidence["structure_path"]) if evidence.get("structure_path") else None
            actual = hashlib.sha256(path.read_bytes()).hexdigest() if path and path.is_file() else None
            structure_checks.append(
                {
                    "candidate_id": evidence["candidate_id"],
                    "sha256": actual,
                    "ledger_hash_matches": bool(actual) and actual == evidence.get("structure_sha256"),
                }
            )
    expected_scope = [
        "http://everos-in-process",
        "protein-design",
        snapshot.get("target"),
        manifest["expected_agent_id"],
    ]
    scopes = []
    b_memory = None
    if database and database.exists():
        with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as db:
            scopes = db.execute(
                "SELECT scope,count(*) FROM memories WHERE payload LIKE ? GROUP BY scope", ("%" + task_id + "%",)
            ).fetchall()
            b_memory = sum(
                db.execute(
                    "SELECT count(*) FROM memories WHERE scope=? AND instr(payload,?)>0",
                    (json.dumps(expected_scope, separators=(",", ":")), key),
                ).fetchone()[0]
                for key in b_ids
            )
    best = None
    curve = []
    for row in sorted(history, key=lambda x: x["cycle"]):
        value = row.get("objective")
        if value is None:
            continue
        best = value if best is None else min(best, value)
        if row["cycle"] >= 0:
            curve.append({"round": row["cycle"] + 1, "loss": value, "best_so_far": best})
    report = {
        "task_id": task_id,
        "status": snapshot.get("status"),
        "cycle": snapshot.get("cycle"),
        "error_present": bool(snapshot.get("error")),
        "best_baseline_loss": best,
        "A10": None,
        "card_sha256": card.get("content_sha256"),
        "card_manifest_hash_matches": bool(card.get("content"))
        and hashlib.sha256(card["content"].encode()).hexdigest()
        == card.get("content_sha256")
        == manifest.get("card_sha256"),
        "physical_fold_submissions": len(ledger),
        "physical_fold_jobs": len(metas),
        "all_jobs_real": bool(metas) and all(m.get("dry_run") is False for m in metas),
        "budget_ok": len(ledger) <= 10 and len(metas) <= 10,
        "structures": structure_checks,
        "pairs": pairs,
        "scopes": scopes,
        "identity_scope_verified": bool(scopes) and all(json.loads(s) == expected_scope for s, _ in scopes),
        "expected_scope": expected_scope,
        "B_records_in_baseline_history": [r["candidate_id"] for r in history if r["candidate_id"] in b_ids],
        "B_records_in_production_memory": b_memory,
        "limitations": [
            "Seven baseline steps plus paired branch diagnostics; no complete A10 result.",
            "Same initial A/A input does not ensure same sampled action.",
            "Two prefixes cannot establish robust convergence benefit.",
            "Provider traces are matched within each proposal-call window using exact system/user prompt substrings.",
            "Missing trace coverage or changed provider models must not be reported as verified treatment delivery.",
        ],
    }
    (experiment / "audit.json").write_text(json.dumps(report, indent=2) + "\n")
    with (experiment / "curve.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=["round", "loss", "best_so_far"])
        writer.writeheader()
        writer.writerows(curve)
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
    result = audit(args.experiment, args.task_root, args.database, args.traces)
    print(
        json.dumps(
            {
                key: result[key]
                for key in (
                    "task_id",
                    "status",
                    "cycle",
                    "best_baseline_loss",
                    "physical_fold_jobs",
                    "budget_ok",
                    "identity_scope_verified",
                )
            }
        )
    )
