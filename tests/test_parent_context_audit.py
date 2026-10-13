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
spec = importlib.util.spec_from_file_location("parent_audit", integration / "audit_parent_context_run.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
runner = importlib.import_module("parent_context_run")
ParentContextSession = importlib.import_module("parent_context_session").ParentContextSession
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
    parent, child = history[:2]
    card = {
        "target": "fixture-target",
        "evidence_ref": "synthetic",
        "content": "generic advice",
        "content_sha256": hashlib.sha256(b"generic advice").hexdigest(),
        "observations": [
            {
                "parent_sequence_sha256": hashlib.sha256(
                    (parent["sequence"] if matching_parent else "unseen historical parent").encode()
                ).hexdigest(),
                "child_sequence_sha256": hashlib.sha256(child["sequence"].encode()).hexdigest(),
                "parent_id": parent["candidate_id"],
                "child_id": child["candidate_id"],
                "edit": {"position_1based": 1, "from": "A", "to": "C"},
                "parent_loss": 2.5,
                "child_loss": 2.4,
                "loss_delta": -0.1,
            }
        ],
    }
    write(experiment / "frozen_card.json", card)
    workflow_path = root / "workflow.json"
    workflow = json.loads(workflow_path.read_text())
    workflow["target"] = "fixture-target"
    write(workflow_path, workflow)
    manifest = json.loads((experiment / "manifest.json").read_text())
    manifest.update(
        card_sha256=card["content_sha256"],
        registered_slot=0,
        condition="A" if mode == "static" else "B",
        workflow_sha256=runner.sha(workflow_path),
    )
    plan = {
        "runs": [
            {
                "directory": str(experiment),
                "identity": "fixture-agent",
                "condition": manifest["condition"],
                "parent_context_mode": mode,
                "card_sha256": card["content_sha256"],
                "card_payload_sha256": runner.payload_sha(card),
            }
        ],
        "runner": str(Path(runner.__file__).resolve()),
        "runner_sha256": runner.sha(Path(runner.__file__)),
        "source_sha256": {
            str(Path(m.__file__).resolve()): runner.sha(Path(m.__file__))
            for m in [runner.base, runner.compile_contrast_card, runner.parent_context_session]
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
            "action_override": False,
            "maximum_physical_folds": 11,
        },
    )
    session = ParentContextSession(Session(), directory=experiment / "results", card=card, mode=mode)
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
@pytest.mark.parametrize("mode", ["static", "exact_parent"])
async def test_both_arms_recomputed_from_evaluated_parents_and_actual_trace(tmp_path, mode):
    args = await fixture(tmp_path, mode)
    result = module.audit(*args)
    assert result["analysis_eligible"] and result["generic_analysis_eligible"]
    assert result["A10_observed"] == pytest.approx(1.95)
    assert result["parent_binding"]["matched_calls"] == (0 if mode == "static" else 1)
    assert result["parent_binding"]["opportunity_calls"] == 1
    assert result["parent_binding"]["opportunity_rounds"] == [0]
    assert result["parent_binding"]["verified_injected_calls"] == (0 if mode == "static" else 1)
    assert result["parent_binding"]["verified_injected_rounds"] == ([] if mode == "static" else [0])


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["static", "exact_parent"])
async def test_zero_opportunity_keeps_valid_trajectory_and_A10(tmp_path, mode):
    result = module.audit(*await fixture(tmp_path, mode, matching_parent=False))
    assert result["analysis_eligible"] and result["A10_observed"] == pytest.approx(1.95)
    binding = result["parent_binding"]
    assert binding["opportunity_calls"] == binding["verified_injected_calls"] == 0
    assert binding["opportunity_rounds"] == binding["verified_injected_rounds"] == []
    assert binding["added_words_all_calls"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["static", "exact_parent"])
async def test_repair_counts_calls_but_does_not_duplicate_round_opportunity(tmp_path, mode):
    args = await fixture(tmp_path, mode)
    folder = args[0] / "results/design_calls/010"
    shutil.copytree(args[0] / "results/design_calls/000", folder, copy_function=shutil.copy2)
    prompt = json.loads((folder / "input.json").read_text())["prompt"]
    rewrite_input_and_trace(folder, args[3] / "date/trace-repair.json", prompt)
    result = module.audit(*args)
    assert result["analysis_eligible"]
    binding = result["parent_binding"]
    assert binding["opportunity_calls"] == 2 and binding["opportunity_rounds"] == [0]
    assert binding["verified_injected_calls"] == (0 if mode == "static" else 2)
    assert binding["verified_injected_rounds"] == ([] if mode == "static" else [0])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault",
    ["payload", "wrong_parent", "omitted_fact", "wrong_sign", "missing_trace", "missing_record", "wrong_target"],
)
async def test_incorrect_parent_fact_or_missing_evidence_never_gets_green_audit(tmp_path, fault):
    args = await fixture(tmp_path)
    experiment, task_root, _, traces = args
    folder = experiment / "results/design_calls/000"
    record_path = folder / "parent_context.json"
    if fault == "payload":
        p = experiment / "frozen_card.json"
        card = json.loads(p.read_text())
        card["observations"][0]["loss_delta"] = 0.1
        write(p, card)
    elif fault == "wrong_parent":
        record = json.loads(record_path.read_text())
        record["parent_id"] = "c5"
        write(record_path, record)
    elif fault in {"omitted_fact", "wrong_sign"}:
        prompt = json.loads((folder / "input.json").read_text())["prompt"]
        record = json.loads(record_path.read_text())
        if fault == "omitted_fact":
            prompt = prompt.replace("\n\n" + module.CONTEXT_MARKER + "\n" + record["context"]["content"], "")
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
    assert not result["analysis_eligible"] and not result["checks"]["parent_binding_verified"]
    assert result["A10_observed"] == pytest.approx(1.95)
    assert not json.loads((experiment / "audit.json").read_text())["analysis_eligible"]
    if fault != "missing_trace":
        assert result["generic_analysis_eligible"]


def test_plain_generic_run_cannot_be_claimed_as_parent_binding_validation(tmp_path):
    result = module.audit(*experiment_fixture(tmp_path))
    assert result["generic_analysis_eligible"] and not result["analysis_eligible"]


@pytest.mark.asyncio
async def test_correct_delivery_does_not_erase_terminal_failure(tmp_path):
    args = await fixture(tmp_path)
    write(args[1] / "fixture-task/snapshot.json", {"status": "failed", "cycle": 10, "target": "fixture-target"})
    result = module.audit(*args)
    assert result["parent_binding"]["verified"]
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
    assert json.loads(published.read_text())["checks"]["parent_binding_verified"]
