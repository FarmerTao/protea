"""Checks for fixed-budget frozen-card comparisons, with no external calls."""

import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

contracts = pytest.importorskip("opendde_harness.plugin.protein_design.core.contracts")
spec = importlib.util.spec_from_file_location(
    "memory_card_run", Path(__file__).parents[1] / "integrations/opendde/memory_card_run.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class Session:
    _model = "test-model"

    def __init__(self):
        self.calls = []

    def _system_message(self, profile):
        return "system"

    def _user_message(self, prompt, skills):
        return prompt

    def _definitions(self, profile, skills):
        return []

    async def run(self, profile, prompt, **kwargs):
        self.calls.append((profile.role, prompt, kwargs))
        return {"candidate_id": "example"}


def card():
    return {"content": "A frozen note", "content_sha256": hashlib.sha256(b"A frozen note").hexdigest()}


@pytest.mark.asyncio
async def test_only_design_receives_frozen_note_control_and_settings_preserved(tmp_path):
    original_a, original_b = Session(), Session()
    a = module.CardSession(original_a, directory=tmp_path / "A", card=None)
    b = module.CardSession(original_b, directory=tmp_path / "B", card=card())
    profile = SimpleNamespace(role="design", max_tokens=24576)
    kwargs = {"tool_context": SimpleNamespace(metadata={"cycle": 0}), "skills": ()}
    await a.run(profile, "base prompt", **kwargs)
    await b.run(profile, "base prompt", **kwargs)
    assert original_a.calls[0][1] == "base prompt"
    assert original_b.calls[0][1] == "base prompt\n\nOffline memory candidate (unvalidated advice):\nA frozen note"
    assert original_a.calls[0][2] == original_b.calls[0][2] == kwargs
    inputs_a = json.loads((tmp_path / "A/design_calls/000/input.json").read_text())
    inputs_b = json.loads((tmp_path / "B/design_calls/000/input.json").read_text())
    assert {k: v for k, v in inputs_a.items() if k != "prompt"} == {k: v for k, v in inputs_b.items() if k != "prompt"}
    await b.run(SimpleNamespace(role="reflection"), "reflection prompt")
    assert original_b.calls[1][1] == "reflection prompt"
    assert b.calls == 1


@pytest.mark.asyncio
async def test_failed_design_call_is_preserved_not_retried_by_wrapper(tmp_path):
    class Failed(Session):
        async def run(self, *args, **kwargs):
            self.calls.append(None)
            raise RuntimeError("failure")

    original = Failed()
    wrapped = module.CardSession(original, directory=tmp_path, card=None)
    with pytest.raises(RuntimeError):
        await wrapped.run(SimpleNamespace(role="design", max_tokens=24576), "input")
    assert len(original.calls) == 1
    assert json.loads((tmp_path / "design_calls/000/call.json").read_text())["status"] == "failed"


def test_modified_or_empty_card_cannot_silently_become_treatment(tmp_path):
    path = tmp_path / "card.json"
    value = card()
    path.write_text(json.dumps(value))
    assert module.load_card(path) == value
    value["content"] = "changed"
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="hash"):
        module.load_card(path)
    value["content"] = ""
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="Empty"):
        module.load_card(path)
    assert module.load_card(None) is None


@pytest.mark.asyncio
async def test_initial_plus_ten_physical_folds_and_no_extra_budget(tmp_path, monkeypatch):
    count = []

    async def fold(self, task_id, config, candidates, **kwargs):
        count.append(candidates)
        c = candidates[0]
        return [contracts.Candidate(candidate_id=c["candidate_id"], sequence=c["sequence"], objective=2.0)]

    monkeypatch.setattr(module.DesignOrchestrator, "_fold_cycle", fold)
    orchestrator = object.__new__(module.BudgetOrchestrator)
    orchestrator.directory = tmp_path
    orchestrator.ledger = []
    for i in range(11):
        await orchestrator._fold_cycle("task", None, [{"candidate_id": str(i), "sequence": "AAAA"}])
    with pytest.raises(ValueError, match="Budget"):
        await orchestrator._fold_cycle("task", None, [{"candidate_id": "extra", "sequence": "AAAA"}])
    assert len(count) == 11
    assert all(r["requested_sequence_sha256"] == r["evaluated_sequence_sha256"] for r in orchestrator.ledger)


@pytest.mark.asyncio
async def test_response_sequence_mismatch_is_failure_and_consumes_fold(tmp_path, monkeypatch):
    async def fold(*args, **kwargs):
        return [contracts.Candidate(candidate_id="id", sequence="CCCC", objective=1.0)]

    monkeypatch.setattr(module.DesignOrchestrator, "_fold_cycle", fold)
    orchestrator = object.__new__(module.BudgetOrchestrator)
    orchestrator.directory = tmp_path
    orchestrator.ledger = []
    with pytest.raises(ValueError, match="differs"):
        await orchestrator._fold_cycle("task", None, [{"candidate_id": "id", "sequence": "AAAA"}])
    assert len(orchestrator.ledger) == 1 and orchestrator.ledger[0]["status"] == "failed"
