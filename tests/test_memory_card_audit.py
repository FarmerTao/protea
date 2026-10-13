"""Synthetic audit fixtures, not folding results or efficacy measurements."""

import hashlib
import importlib.util
import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest

integration = Path(__file__).parents[1] / "integrations/opendde"
sys.path.insert(0, str(integration))
spec = importlib.util.spec_from_file_location("memory_card_audit", integration / "audit_memory_card_run.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
sys.path.remove(str(integration))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def full_history():
    return [
        {
            "candidate_id": f"c{i}",
            "cycle": i - 1,
            "objective": 2.5 - i / 10,
            "sequence": "C" * i + "A" * (12 - i),
            "parent_id": f"c{i - 1}" if i else None,
        }
        for i in range(11)
    ]


def test_exact_ten_metric_keeps_initial_best_and_threshold_round_zero():
    history = full_history()
    report = module.trajectory(history)
    assert report["A10_observed"] == pytest.approx(1.95)
    assert report["threshold_rounds"] == {"2.0": 5, "1.8": 7, "1.6": 9}
    history[0]["objective"] = 1.0
    report = module.trajectory(history)
    assert report["A10_observed"] == 1.0
    assert report["threshold_rounds"] == {"2.0": 0, "1.8": 0, "1.6": 0}


@pytest.mark.parametrize(
    "corruption", ["missing_initial", "missing_round", "duplicate_round", "duplicate_id", "extra_round", "nan"]
)
def test_invalid_or_incomplete_trajectory_cannot_get_a10(corruption):
    history = full_history()
    if corruption == "missing_initial":
        history.pop(0)
    elif corruption == "missing_round":
        history.pop(5)
    elif corruption == "duplicate_round":
        history[-1]["cycle"] = 8
    elif corruption == "duplicate_id":
        history[-1]["candidate_id"] = "c1"
    elif corruption == "extra_round":
        history.append({"candidate_id": "extra", "cycle": 10, "objective": 0.0})
    else:
        history[-1]["objective"] = float("nan")
    report = module.trajectory(history)
    assert report["A10_observed"] is None and report["issues"]


def experiment_fixture(tmp):
    experiment, task_root, traces = tmp / "experiment", tmp / "tasks", tmp / "traces"
    root = task_root / "fixture-task"
    history, ledger, observations = full_history(), [], []
    for i, row in enumerate(history):
        structure = root / f"structure-{i}.cif"
        structure.parent.mkdir(parents=True, exist_ok=True)
        structure.write_text(f"synthetic-test-content-{i}")
        row["structure_path"] = str(structure)
        structure_sha = module.sha(structure)
        sequence_sha = hashlib.sha256(row["sequence"].encode()).hexdigest()
        ledger.append(
            {
                "candidate_id": row["candidate_id"],
                "status": "completed",
                "structure_sha256": structure_sha,
                "requested_sequence_sha256": sequence_sha,
                "evaluated_sequence_sha256": sequence_sha,
                "loss": row["objective"],
            }
        )
        observations.append(
            {
                "candidate_id": row["candidate_id"],
                "structure_sha256": structure_sha,
                "evolution": {"updates": [{"skill_id": "skill-fixture"}]},
            }
        )
        write(root / f"fold/batch_run_{i}/meta.json", {"dry_run": False})
    write(root / "search_history.json", history)
    (root / "protea-evolution.jsonl").write_text("\n".join(json.dumps(x) for x in observations))
    write(root / "snapshot.json", {"status": "completed", "cycle": 10, "target": "fixture-target", "failed_cycles": []})
    write(root / "workflow.json", {"cycles": 10, "candidates_per_cycle": 1, "post_filter_enabled": False})
    write(
        experiment / "manifest.json",
        {
            "task_id": "fixture-task",
            "expected_agent_id": "fixture-agent",
            "card_sha256": None,
            "model": "fixture-model",
            "workflow_sha256": module.sha(root / "workflow.json"),
        },
    )
    write(experiment / "results/run_status.json", {"status": "completed", "started_at": 100, "finished_at": 900})
    write(experiment / "results/fold_ledger.json", ledger)
    for i in range(10):
        folder = experiment / f"results/design_calls/{i:03d}"
        write(folder / "input.json", {"prompt": f"fixture-prompt-{i}", "system_prompt": "fixture-system"})
        write(folder / "call.json", {"status": "completed", "card_sha256": None})
        trace = traces / f"date/trace-{i}.json"
        write(trace, {"model": "fixture-model", "messages": [f"fixture-prompt-{i}", "fixture-system"]})
        for path, stamp in [
            (folder / "input.json", 100 + i * 10),
            (folder / "call.json", 105 + i * 10),
            (trace, 103 + i * 10),
        ]:
            os.utime(path, (stamp, stamp))
    database = tmp / "evidence.sqlite3"
    scope = json.dumps(
        ["http://everos-in-process", "protein-design", "fixture-target", "fixture-agent"], separators=(",", ":")
    )
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE memories(scope TEXT,payload TEXT)")
        db.execute("INSERT INTO memories VALUES(?,?)", (scope, '{"task_id":"fixture-task"}'))
        db.execute("CREATE TABLE pm_policy(id TEXT,scope TEXT,state TEXT)")
        db.execute("INSERT INTO pm_policy VALUES(?,?,?)", ("skill-fixture", scope, "candidate"))
        db.execute("INSERT INTO pm_policy VALUES(?,?,?)", ("skill-fixture", "other-scope", "active"))
    return experiment, task_root, database, traces


def test_complete_fixture_audits_evidence_and_only_own_skill_scope(tmp_path):
    result = module.audit(*experiment_fixture(tmp_path))
    assert result["analysis_eligible"]
    assert result["A10_observed"] == pytest.approx(1.95)
    assert result["skills_created_this_run"] == [{"id": "skill-fixture", "states_in_expected_scope": ["candidate"]}]


@pytest.mark.parametrize(
    "fault", ["extra_fold", "bad_hash", "wrong_scope", "missing_trace", "failed_status", "changed_card", "wrong_model"]
)
def test_evidence_failures_remain_visible_and_ineligible(tmp_path, fault):
    args = experiment_fixture(tmp_path)
    experiment, task_root, database, traces = args
    if fault == "extra_fold":
        write(task_root / "fixture-task/fold/batch_run_extra/meta.json", {"dry_run": False})
    elif fault == "bad_hash":
        (task_root / "fixture-task/structure-1.cif").write_text("tampered")
    elif fault == "wrong_scope":
        with sqlite3.connect(database) as db:
            db.execute(
                "UPDATE memories SET scope=?",
                ('["http://everos-in-process","other-app","fixture-target","fixture-agent"]',),
            )
    elif fault == "missing_trace":
        (traces / "date/trace-1.json").unlink()
    elif fault == "failed_status":
        write(experiment / "results/run_status.json", {"status": "failed"})
    elif fault == "wrong_model":
        path = traces / "date/trace-1.json"
        stamp = path.stat().st_mtime
        value = json.loads(path.read_text())
        value["model"] = "different-model"
        write(path, value)
        os.utime(path, (stamp, stamp))
    else:
        write(experiment / "frozen_card.json", {"content": "unregistered treatment", "content_sha256": "bad"})
    result = module.audit(*args)
    assert not result["analysis_eligible"]
    assert result["A10_observed"] == pytest.approx(1.95)  # retained, not discarded or called valid
    assert result["checks"] and not all(result["checks"].values())
