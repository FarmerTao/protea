"""Frozen treatment and worker-isolation checks, with no provider or fold calls."""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("opendde_harness.plugin.protein_design.core.contracts")
integration = Path(__file__).parents[1] / "integrations/opendde"
sys.path.insert(0, str(integration))
spec = importlib.util.spec_from_file_location(
    "parent_context_run", integration / "parent_context_run.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
sys.path.remove(str(integration))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def prepared(tmp_path, mode="exact_parent"):
    args = SimpleNamespace(
        task_id="task",
        task_root=tmp_path / "tasks",
        config=tmp_path / "private.json",
        output=tmp_path / "run/results",
        card=tmp_path / "run/frozen_card.json",
    )
    card = {
        "target": "T",
        "content": "generic",
        "content_sha256": hashlib.sha256(b"generic").hexdigest(),
        "observations": [{"loss_delta": -0.25}],
    }
    write(args.card, card)
    row = {
        "directory": str(args.output.parent),
        "identity": "independent",
        "condition": "B",
        "parent_context_mode": mode,
        "card_sha256": card["content_sha256"],
        "card_payload_sha256": module.payload_sha(card),
    }
    plan = {
        "runs": [row],
        "runner": str(Path(module.__file__).resolve()),
        "runner_sha256": module.sha(Path(module.__file__)),
        "source_sha256": {
            str(Path(m.__file__).resolve()): module.sha(Path(m.__file__))
            for m in [
                module.base,
                module.compile_contrast_card,
                module.parent_context_session,
            ]
        },
    }
    registration = args.output.parent / "registration.json"
    write(registration, plan)
    manifest = {
        "task_id": "task",
        "registered_slot": 0,
        "expected_agent_id": "independent",
        "condition": "B",
        "registration_sha256": module.sha(registration),
        "card_sha256": card["content_sha256"],
    }
    write(args.output.parent / "manifest.json", manifest)
    return args, card


@pytest.mark.parametrize("mode", ["static", "exact_parent"])
def test_full_payload_registration_accepts_both_conditions(tmp_path, mode):
    args, card = prepared(tmp_path, mode)
    assert module.registered_binding(args) == (card, mode)


def test_changed_observation_rejected_even_when_generic_text_hash_matches(tmp_path):
    args, card = prepared(tmp_path)
    card["observations"][0]["loss_delta"] = 0.25
    write(args.card, card)
    with pytest.raises(ValueError, match="Structured treatment"):
        module.registered_binding(args)


def test_registration_change_rejected(tmp_path):
    args, _ = prepared(tmp_path)
    p = args.output.parent / "registration.json"
    plan = json.loads(p.read_text())
    plan["runs"][0]["parent_context_mode"] = "static"
    write(p, plan)
    with pytest.raises(ValueError, match="registration mismatch"):
        module.registered_binding(args)


def test_missing_dependency_hash_rejected(tmp_path):
    args, _ = prepared(tmp_path)
    p = args.output.parent / "registration.json"
    plan = json.loads(p.read_text())
    plan["source_sha256"] = {}
    write(p, plan)
    manifest_path = args.output.parent / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["registration_sha256"] = module.sha(p)
    write(manifest_path, manifest)
    with pytest.raises(ValueError, match="source absent"):
        module.registered_binding(args)


class Store:
    def __init__(self):
        from opendde_harness.plugin.protein_design.core.contracts import TaskSnapshot

        self.snapshot = TaskSnapshot(
            task_id="task", status=module.TaskState.QUEUED, target="T", total_cycles=10
        )
        self.writes = 0

    def read_snapshot(self, task_id, *, reconcile):
        assert task_id == "task" and not reconcile
        return self.snapshot

    def write_snapshot(self, snapshot):
        self.snapshot = snapshot
        self.writes += 1


@pytest.mark.asyncio
@pytest.mark.parametrize("fail", [False, True])
async def test_only_own_worker_wrapped_and_restored_even_on_failure(
    tmp_path, monkeypatch, fail
):
    args, card = prepared(tmp_path)
    store = Store()
    monkeypatch.setattr(module.base, "TaskFileStore", lambda root: store)
    original = (
        module.base.CardSession,
        module.base.load_card,
        module.worker.ProteinDesignPhases,
        module.worker.DesignOrchestrator,
    )
    calls = []

    async def fake_run(received):
        calls.append(received)
        assert module.base.load_card(args.card) == card
        wrapped = module.base.CardSession(object(), directory=args.output, card=card)
        assert isinstance(wrapped, module.parent_context_session.ParentContextSession)
        assert wrapped.mode == "exact_parent" and isinstance(
            wrapped.wrapped, original[0]
        )
        module.worker.ProteinDesignPhases = object()
        module.worker.DesignOrchestrator = object()
        if fail:
            raise RuntimeError("synthetic worker failure")

    monkeypatch.setattr(module.base, "run", fake_run)
    if fail:
        with pytest.raises(RuntimeError):
            await module.run(args)
        assert store.snapshot.status == module.TaskState.FAILED and store.writes == 1
    else:
        await module.run(args)
        assert store.writes == 0
    assert calls == [args]
    assert original == (
        module.base.CardSession,
        module.base.load_card,
        module.worker.ProteinDesignPhases,
        module.worker.DesignOrchestrator,
    )
    proof = json.loads((args.output / "binding.json").read_text())
    assert (
        proof["card_payload_sha256"] == module.payload_sha(card)
        and not proof["action_override"]
    )


@pytest.mark.asyncio
async def test_duplicate_attempt_does_not_mark_existing_task_failed(
    tmp_path, monkeypatch
):
    args, _ = prepared(tmp_path)
    store = Store()
    monkeypatch.setattr(module.base, "TaskFileStore", lambda root: store)
    write(args.output / "binding.json", {})
    with pytest.raises(ValueError, match="cannot be restarted"):
        await module.run(args)
    assert store.writes == 0


@pytest.mark.asyncio
async def test_invalid_payload_marks_own_queued_task_failed_before_work(
    tmp_path, monkeypatch
):
    args, card = prepared(tmp_path)
    store = Store()
    monkeypatch.setattr(module.base, "TaskFileStore", lambda root: store)
    card["observations"][0]["loss_delta"] = 1.0
    write(args.card, card)
    with pytest.raises(ValueError, match="Structured treatment"):
        await module.run(args)
    assert store.snapshot.status == module.TaskState.FAILED
    assert not (args.output / "binding.json").exists()
