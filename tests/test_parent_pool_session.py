"""Input binding checks; no provider or protein evaluation is performed."""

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
spec = importlib.util.spec_from_file_location("parent_pool_session", integration / "parent_pool_session.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
sys.path.remove(str(integration))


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
        return {"candidate": "original output"}


def frozen_pool():
    rows = []
    for child, loss in [("AED", 1.8), ("AFD", 2.2)]:
        rows.append(
            {
                "target": "CRLF2",
                "parent_sequence_sha256": hashlib.sha256(b"ACD").hexdigest(),
                "child_sequence_sha256": hashlib.sha256(child.encode()).hexdigest(),
                "structure_sha256": "a" * 64,
                "edit": [2, "C", child[1]],
                "parent_loss": 2.0,
                "child_loss": loss,
                "loss_delta": loss - 2.0,
            }
        )
    return {"target": "CRLF2", "pool": rows, "pool_sha256": module.digest_pool(rows)}


def context(parent="ACD", cycle=0):
    return SimpleNamespace(
        metadata={"parent": {"id": "selected", "sequence": parent}, "target": "CRLF2", "cycle": cycle}
    )


def test_fold_ledger_reader_uses_only_completed_past_prefix(tmp_path):
    path = tmp_path / "ledger.json"
    rows = [
        {
            "index": i,
            "status": "completed",
            "requested_sequence_sha256": hashlib.sha256(seq.encode()).hexdigest(),
            "evaluated_sequence_sha256": hashlib.sha256(seq.encode()).hexdigest(),
        }
        for i, seq in enumerate(("ACD", "AED", "AFD"))
    ]
    path.write_text(json.dumps(rows))
    assert module.seen_from_fold_ledger(path, 0) == [rows[0]["evaluated_sequence_sha256"]]
    assert module.seen_from_fold_ledger(path, 1) == sorted(r["evaluated_sequence_sha256"] for r in rows[:2])
    rows[2]["status"] = "submitted"
    path.write_text(json.dumps(rows))
    assert len(module.seen_from_fold_ledger(path, 1)) == 2
    with pytest.raises(ValueError, match="incomplete"):
        module.seen_from_fold_ledger(path, 2)


@pytest.mark.parametrize("fault", ["missing", "duplicate", "mismatch", "invalid_hash", "invalid_cycle"])
def test_fold_ledger_reader_rejects_invalid_prior_evidence(tmp_path, fault):
    row = {
        "index": 0,
        "status": "completed",
        "requested_sequence_sha256": "a" * 64,
        "evaluated_sequence_sha256": "a" * 64,
    }
    rows = [row]
    if fault == "missing":
        rows = []
    elif fault == "duplicate":
        rows.append(dict(row))
    elif fault == "mismatch":
        row["requested_sequence_sha256"] = "b" * 64
    elif fault == "invalid_hash":
        row["requested_sequence_sha256"] = row["evaluated_sequence_sha256"] = "invalid"
    path = tmp_path / "ledger.json"
    path.write_text(json.dumps(rows))
    with pytest.raises(ValueError):
        module.seen_from_fold_ledger(path, True if fault == "invalid_cycle" else 0)


@pytest.mark.asyncio
async def test_both_arms_record_opportunity_only_treatment_adds_all_signs(tmp_path):
    card = {"content": "Common generic card", "content_sha256": hashlib.sha256(b"Common generic card").hexdigest()}
    kwargs = {"tool_context": context(), "skills": ("original-skill",)}
    for mode in ("control", "exact_parent"):
        original = Session()
        wrapper = module.ParentPoolSession(
            original,
            directory=tmp_path / mode,
            frozen_pool=frozen_pool(),
            mode=mode,
            seen_child_sha256=lambda cycle: (),
            card=card,
        )
        result = await wrapper.run(SimpleNamespace(role="design", max_tokens=24576), "Misleading parent QCD", **kwargs)
        assert result == {"candidate": "original output"}
        assert len(original.calls) == 1 and original.calls[0][2] == kwargs
        sent = original.calls[0][1]
        record = json.loads((tmp_path / mode / "design_calls/000/parent_pool.json").read_text())
        assert record["opportunity_observations"] == 2 and record["parent_id"] == "selected"
        assert record["added_to_phase_prompt"] == (mode == "exact_parent")
        assert not record["action_override"] and card["content"] in sent
        assert ("delta=-0.200000000" in sent) == (mode == "exact_parent")
        assert ("delta=+0.200000000" in sent) == (mode == "exact_parent")
        assert json.loads((tmp_path / mode / "design_calls/000/input.json").read_text())["prompt"] == sent
        assert record["added_bytes"] == len(record["added_text"].encode())


@pytest.mark.asyncio
async def test_repair_seen_child_new_parent_and_reflection(tmp_path):
    seen, read_cycles = set(), []

    def history(cycle):
        read_cycles.append(cycle)
        return seen

    original = Session()
    wrapper = module.ParentPoolSession(
        original, directory=tmp_path, frozen_pool=frozen_pool(), mode="exact_parent", seen_child_sha256=history
    )
    design = SimpleNamespace(role="design", max_tokens=100)
    await wrapper.run(design, "first", tool_context=context())
    await wrapper.run(design, "repair", tool_context=context())
    seen.add(hashlib.sha256(b"AED").hexdigest())
    await wrapper.run(design, "evaluated before next call", tool_context=context(cycle=1))
    await wrapper.run(design, "new parent", tool_context=context("AED", 2))
    await wrapper.run(SimpleNamespace(role="reflection"), "reflection unchanged")
    assert read_cycles == [0, 0, 1, 2]
    assert "delta=-0.200000000" not in original.calls[2][1]
    assert "delta=+0.200000000" in original.calls[2][1]
    assert module.CONTEXT_MARKER not in original.calls[3][1]
    assert original.calls[4][1] == "reflection unchanged"
    assert json.loads((tmp_path / "design_calls/003/parent_pool.json").read_text())["opportunity_observations"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["parent", "target", "cycle"])
async def test_invalid_official_metadata_rejected_before_model(tmp_path, fault):
    original = Session()
    wrapper = module.ParentPoolSession(
        original, directory=tmp_path, frozen_pool=frozen_pool(), mode="exact_parent", seen_child_sha256=lambda c: ()
    )
    ctx = context()
    ctx.metadata.pop(fault)
    with pytest.raises(ValueError):
        await wrapper.run(SimpleNamespace(role="design", max_tokens=100), "input", tool_context=ctx)
    assert not original.calls


@pytest.mark.asyncio
async def test_snapshot_is_frozen_and_oversize_is_not_silently_truncated(tmp_path, monkeypatch):
    frozen = frozen_pool()
    original = Session()
    wrapper = module.ParentPoolSession(
        original, directory=tmp_path, frozen_pool=frozen, mode="exact_parent", seen_child_sha256=lambda c: ()
    )
    frozen["pool"][0]["loss_delta"] = -99
    await wrapper.run(SimpleNamespace(role="design", max_tokens=100), "input", tool_context=context())
    assert "-99" not in original.calls[0][1]
    monkeypatch.setattr(module, "MAX_CONTEXT_BYTES", 1)
    with pytest.raises(ValueError, match="byte budget"):
        await wrapper.run(SimpleNamespace(role="design", max_tokens=100), "input", tool_context=context())
    assert len(original.calls) == 1


@pytest.mark.asyncio
async def test_provider_failure_is_recorded_without_binding_retry(tmp_path):
    class Failed(Session):
        async def run(self, *args, **kwargs):
            self.calls.append(None)
            raise RuntimeError("provider failed")

    original = Failed()
    wrapper = module.ParentPoolSession(
        original, directory=tmp_path, frozen_pool=frozen_pool(), mode="exact_parent", seen_child_sha256=lambda c: ()
    )
    with pytest.raises(RuntimeError):
        await wrapper.run(SimpleNamespace(role="design", max_tokens=100), "input", tool_context=context())
    assert len(original.calls) == 1
    assert json.loads((tmp_path / "design_calls/000/call.json").read_text())["status"] == "failed"
