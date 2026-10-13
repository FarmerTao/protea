"""Synthetic records and provider traces; no protein or model experiment."""

import hashlib
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_memory_card_audit import experiment_fixture, write

pytest.importorskip("opendde_harness.plugin.protein_design.core.contracts")
integration = Path(__file__).parents[1] / "integrations/opendde"
sys.path.insert(0, str(integration))
spec = importlib.util.spec_from_file_location("pool_audit", integration / "audit_parent_pool_run.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
runner = importlib.import_module("parent_pool_run")
ParentPoolSession = importlib.import_module("parent_pool_session").ParentPoolSession
sys.path.remove(str(integration))


class Session:
    _model = "fixture-model"

    def _system_message(self, profile):
        return "fixture-system"

    def _user_message(self, prompt, skills):
        return prompt

    def _definitions(self, profile, skills):
        return []

    async def run(self, *args, **kwargs):
        return {"synthetic": True}


def rewrite_input_and_trace(folder, trace, prompt):
    visible = json.loads((folder / "input.json").read_text())
    before = (folder / "input.json").stat().st_mtime
    after = (folder / "call.json").stat().st_mtime
    visible["prompt"] = prompt
    write(folder / "input.json", visible)
    os.utime(folder / "input.json", (before, before))
    write(trace, {"model": "fixture-model", "messages": [prompt, "fixture-system"]})
    os.utime(trace, ((before + after) / 2, (before + after) / 2))


async def fixture(tmp_path, mode="exact_parent", *, matching_parent=True):
    args = experiment_fixture(tmp_path)
    experiment, task_root, database, traces = args
    root = task_root / "fixture-task"
    history = json.loads((root / "search_history.json").read_text())
    pool = []
    for i, delta in enumerate([-0.1, 0.2]):
        parent, child = history[i : i + 2]
        parent_sequence = parent["sequence"] if matching_parent else "D" * 12
        child_sequence = child["sequence"] if matching_parent else "D" * i + "C" + "D" * (11 - i)
        pool.append(
            {
                "target": "fixture-target",
                "source_task_id": "historical-fixture",
                "source_round": i + 1,
                "parent_sequence_sha256": hashlib.sha256(parent_sequence.encode()).hexdigest(),
                "child_sequence_sha256": hashlib.sha256(child_sequence.encode()).hexdigest(),
                "structure_sha256": "a" * 64,
                "edit": [i + 1, "A" if matching_parent else "D", "C"],
                "parent_loss": parent["objective"],
                "child_loss": parent["objective"] + delta,
                "loss_delta": delta,
            }
        )
    packet = {
        "target": "fixture-target",
        "pool": pool,
        "pool_sha256": runner.parent_experience_pool.digest_pool(pool),
        "source_physical_fold_jobs": 3,
    }
    card = {
        "content": "generic advice",
        "content_sha256": hashlib.sha256(b"generic advice").hexdigest(),
        "experience_pool": packet,
    }
    ledger_path = experiment / "results/fold_ledger.json"
    ledger = json.loads(ledger_path.read_text())
    for i, row in enumerate(ledger):
        row["index"] = i
    write(ledger_path, ledger)
    write(experiment / "frozen_card.json", card)
    workflow_path = root / "workflow.json"
    workflow = json.loads(workflow_path.read_text())
    workflow["target"] = "fixture-target"
    workflow["reflection_interval"] = 1
    write(workflow_path, workflow)
    manifest = json.loads((experiment / "manifest.json").read_text())
    manifest.update(
        card_sha256=card["content_sha256"],
        registered_slot=0,
        condition="A" if mode == "control" else "B",
        workflow_sha256=runner.sha(workflow_path),
    )
    plan = {
        "runs": [
            {
                "directory": str(experiment),
                "identity": "fixture-agent",
                "condition": manifest["condition"],
                "parent_pool_mode": mode,
                "card_sha256": card["content_sha256"],
                "card_payload_sha256": runner.payload_sha(card),
            }
        ],
        "runner": str(Path(runner.__file__).resolve()),
        "runner_sha256": runner.sha(Path(runner.__file__)),
        "source_sha256": {
            str(Path(m.__file__).resolve()): runner.sha(Path(m.__file__))
            for m in [runner.base, runner.parent_experience_pool, runner.parent_pool_session]
        },
    }
    write(experiment / "registration.json", plan)
    manifest["registration_sha256"] = runner.sha(experiment / "registration.json")
    write(experiment / "manifest.json", manifest)
    write(
        experiment / "results/binding.json",
        {
            "condition": mode,
            "card_payload_sha256": runner.payload_sha(card),
            "card_content_sha256": card["content_sha256"],
            "source_pool_sha256": packet["pool_sha256"],
            "history_reader": "completed_task_fold_ledger_prefix",
            "action_override": False,
            "maximum_physical_folds": 11,
        },
    )
    session = ParentPoolSession(
        Session(),
        directory=experiment / "results",
        card=card,
        mode=mode,
        frozen_pool=packet,
        seen_child_sha256=lambda cycle: runner.parent_pool_session.seen_from_fold_ledger(ledger_path, cycle),
    )
    for i in range(10):
        await session.run(
            SimpleNamespace(role="design", max_tokens=100),
            f"fixture-prompt-{i}",
            tool_context=SimpleNamespace(metadata={"target": "fixture-target", "cycle": i, "parent": history[i]}),
        )
        folder = experiment / f"results/design_calls/{i:03d}"
        prompt = json.loads((folder / "input.json").read_text())["prompt"]
        rewrite_input_and_trace(folder, traces / f"date/trace-{i}.json", prompt)
    return args


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["control", "exact_parent"])
async def test_both_arms_recomputed_from_evaluated_parents_and_actual_trace(tmp_path, mode):
    args = await fixture(tmp_path, mode)
    result = module.audit(*args)
    assert result["analysis_eligible"] and result["generic_analysis_eligible"]
    assert result["A10_observed"] == pytest.approx(1.95)
    assert result["pool_binding"]["action_overlap_rounds"] == [0, 1]
    assert result["pool_binding"]["historical_sequence_replay_rounds"] == [0, 1]
    second = result["pool_binding"]["calls"][1]
    assert second["observed_loss_delta"] == pytest.approx(-0.1)
    assert second["overlapping_source_observations"][0]["loss_delta"] == 0.2
    assert result["pool_binding"]["source_physical_fold_jobs_declared"] == 3
    assert result["pool_binding"]["opportunity_calls"] == 2
    assert result["pool_binding"]["opportunity_rounds"] == [0, 1]
    assert result["pool_binding"]["verified_injected_calls"] == (0 if mode == "control" else 2)
    assert result["pool_binding"]["verified_injected_rounds"] == ([] if mode == "control" else [0, 1])


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["control", "exact_parent"])
async def test_zero_opportunity_keeps_valid_trajectory_and_A10(tmp_path, mode):
    result = module.audit(*await fixture(tmp_path, mode, matching_parent=False))
    assert result["analysis_eligible"] and result["A10_observed"] == pytest.approx(1.95)
    binding = result["pool_binding"]
    assert binding["opportunity_calls"] == binding["verified_injected_calls"] == 0
    assert binding["opportunity_rounds"] == binding["verified_injected_rounds"] == []
    assert binding["added_words_all_calls"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["control", "exact_parent"])
async def test_repair_counts_calls_but_does_not_duplicate_round_opportunity(tmp_path, mode):
    args = await fixture(tmp_path, mode)
    folder = args[0] / "results/design_calls/010"
    shutil.copytree(args[0] / "results/design_calls/000", folder, copy_function=shutil.copy2)
    prompt = json.loads((folder / "input.json").read_text())["prompt"]
    rewrite_input_and_trace(folder, args[3] / "date/trace-repair.json", prompt)
    result = module.audit(*args)
    assert result["analysis_eligible"]
    binding = result["pool_binding"]
    assert binding["opportunity_calls"] == 3 and binding["opportunity_rounds"] == [0, 1]
    assert binding["action_overlap_rounds"] == [0, 1]
    assert binding["verified_injected_calls"] == (0 if mode == "control" else 3)
    assert binding["verified_injected_rounds"] == ([] if mode == "control" else [0, 1])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault",
    ["payload", "wrong_parent", "omitted_fact", "wrong_sign", "missing_trace", "missing_record", "wrong_target"],
)
async def test_incorrect_parent_fact_or_missing_evidence_never_gets_green_audit(tmp_path, fault):
    args = await fixture(tmp_path)
    experiment, task_root, _, traces = args
    folder = experiment / "results/design_calls/000"
    record_path = folder / "parent_pool.json"
    if fault == "payload":
        p = experiment / "frozen_card.json"
        card = json.loads(p.read_text())
        card["experience_pool"]["pool"][0]["loss_delta"] = 0.1
        write(p, card)
    elif fault == "wrong_parent":
        record = json.loads(record_path.read_text())
        record["parent_id"] = "c5"
        write(record_path, record)
    elif fault in {"omitted_fact", "wrong_sign"}:
        prompt = json.loads((folder / "input.json").read_text())["prompt"]
        record = json.loads(record_path.read_text())
        if fault == "omitted_fact":
            prompt = prompt.replace(record["added_text"], "")
        else:
            prompt = prompt.replace("-0.100000000", "+0.100000000")
        # Alter the synthetic provider trace too: generic delivery still passes,
        # but the delivered treatment now disagrees with the registered fact.
        rewrite_input_and_trace(folder, traces / "date/trace-0.json", prompt)
    elif fault == "missing_trace":
        (traces / "date/trace-0.json").unlink()
    elif fault == "missing_record":
        record_path.unlink()
    else:
        p = task_root / "fixture-task/workflow.json"
        w = json.loads(p.read_text())
        w["target"] = "another-target"
        write(p, w)
        m = json.loads((experiment / "manifest.json").read_text())
        m["workflow_sha256"] = runner.sha(p)
        write(experiment / "manifest.json", m)
    result = module.audit(*args)
    assert not result["analysis_eligible"] and not result["checks"]["pool_binding_verified"]
    assert result["A10_observed"] == pytest.approx(1.95)
    assert not json.loads((experiment / "audit.json").read_text())["analysis_eligible"]
    if fault != "missing_trace":
        assert result["generic_analysis_eligible"]


def test_plain_generic_run_cannot_be_claimed_as_pool_binding_validation(tmp_path):
    result = module.audit(*experiment_fixture(tmp_path))
    assert result["generic_analysis_eligible"] and not result["analysis_eligible"]


@pytest.mark.asyncio
async def test_correct_delivery_does_not_erase_terminal_failure(tmp_path):
    args = await fixture(tmp_path)
    write(args[1] / "fixture-task/snapshot.json", {"status": "failed", "cycle": 10, "target": "fixture-target"})
    result = module.audit(*args)
    assert result["pool_binding"]["verified"]
    assert not result["analysis_eligible"] and result["status"] == "failed"


@pytest.mark.asyncio
async def test_generic_green_result_is_not_published_before_binding_audit(tmp_path, monkeypatch):
    args = await fixture(tmp_path)
    published = args[0] / "audit.json"
    write(published, {"analysis_eligible": False, "previous_check": True})
    inspect = module.inspect_binding

    def observe(*received):
        assert json.loads(published.read_text()) == {"analysis_eligible": False, "previous_check": True}
        return inspect(*received)

    monkeypatch.setattr(module, "inspect_binding", observe)
    assert module.audit(*args)["analysis_eligible"]
    assert json.loads(published.read_text())["checks"]["pool_binding_verified"]


@pytest.mark.asyncio
async def test_control_leak_is_not_called_an_unexposed_baseline(tmp_path):
    args = await fixture(tmp_path, "control")
    folder = args[0] / "results/design_calls/000"
    prompt = json.loads((folder / "input.json").read_text())["prompt"]
    context = json.loads((folder / "parent_pool.json").read_text())["context"]
    rewrite_input_and_trace(folder, args[3] / "date/trace-0.json", prompt + module.render_context(context))
    result = module.audit(*args)
    assert result["generic_analysis_eligible"] and not result["analysis_eligible"]


@pytest.mark.asyncio
async def test_record_cannot_include_future_evaluated_child(tmp_path):
    args = await fixture(tmp_path)
    path = args[0] / "results/design_calls/000/parent_pool.json"
    record = json.loads(path.read_text())
    record["seen_child_sha256"].append(record["context"]["observations"][0]["child_sequence_sha256"])
    write(path, record)
    result = module.audit(*args)
    assert result["generic_analysis_eligible"] and not result["analysis_eligible"]


@pytest.mark.asyncio
async def test_ledger_prefix_must_match_real_historical_order(tmp_path):
    args = await fixture(tmp_path)
    path = args[0] / "results/fold_ledger.json"
    ledger = json.loads(path.read_text())
    ledger[0]["index"], ledger[1]["index"] = ledger[1]["index"], ledger[0]["index"]
    write(path, ledger)
    result = module.audit(*args)
    assert result["generic_analysis_eligible"] and not result["analysis_eligible"]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["design", "fold"])
async def test_failed_round_preserves_delivery_without_inventing_evaluated_action(tmp_path, failure):
    args = await fixture(tmp_path)
    experiment, task_root, _, traces = args
    root = task_root / "fixture-task"
    history = json.loads((root / "search_history.json").read_text())
    write(root / "search_history.json", history[:1])
    write(root / "snapshot.json", {"status": "failed", "cycle": 0, "target": "fixture-target"})
    write(experiment / "results/run_status.json", {"status": "failed"})
    ledger_path = experiment / "results/fold_ledger.json"
    ledger = json.loads(ledger_path.read_text())[: 1 if failure == "design" else 2]
    if failure == "fold":
        ledger[1] = {"index": 1, "status": "failed", "candidate_id": "c1"}
    write(ledger_path, ledger)
    for i in range(1, 10):
        shutil.rmtree(experiment / f"results/design_calls/{i:03d}")
        (traces / f"date/trace-{i}.json").unlink()
    if failure == "design":
        p = experiment / "results/design_calls/000/call.json"
        call = json.loads(p.read_text())
        call["status"] = "failed"
        write(p, call)
    result = module.audit(*args)
    binding = result["pool_binding"]
    assert result["status"] == "failed" and result["A10_observed"] is None
    assert not result["analysis_eligible"] and not binding["verified"]
    assert binding["opportunity_rounds"] == binding["verified_injected_rounds"] == [0]
    assert binding["verified_injected_calls"] == 1 and binding["added_words_all_calls"] > 0
    assert binding["action_overlap_rounds"] == binding["historical_sequence_replay_rounds"] == []
    assert binding["unevaluated_action_calls"] == 1
    row = binding["calls"][0]
    assert row["delivery_verified"] and not row["parent_verified"]
    assert row["actual_edits_1based"] is row["observed_loss_delta"] is None
