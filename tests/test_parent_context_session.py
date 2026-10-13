"""Input-path checks only; no protein efficacy claim or external calls."""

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
spec = importlib.util.spec_from_file_location("parent_context_session", integration / "parent_context_session.py")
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
        return {"candidate": "unchanged output"}


def card():
    content = "Both measured signs remain in this frozen generic card."
    return {
        "target": "target",
        "evidence_ref": "E1",
        "content": content,
        "content_sha256": hashlib.sha256(content.encode()).hexdigest(),
        "observations": [
            {
                "parent_sequence_sha256": hashlib.sha256(b"NP").hexdigest(),
                "edit": {"position_1based": 2, "from": "P", "to": "T"},
                "loss_delta": 0.25,
                "parent_loss": 2.0,
                "child_loss": 2.25,
            }
        ],
    }


def context(sequence="NP", cycle=0):
    return SimpleNamespace(
        metadata={
            "parent": {"candidate_id": "selected", "sequence": sequence},
            "target": "target",
            "cycle": cycle,
        }
    )


@pytest.mark.asyncio
async def test_official_selected_parent_not_prompt_controls_fact_and_original_settings(tmp_path):
    originals = [Session(), Session()]
    profile = SimpleNamespace(role="design", max_tokens=24576)
    kwargs = {"tool_context": context(), "skills": ("one-skill",)}
    for mode, original in zip(["static", "exact_parent"], originals):
        wrapper = module.ParentContextSession(original, directory=tmp_path / mode, card=card(), mode=mode)
        result = await wrapper.run(profile, "This prompt misleadingly mentions parent QP", **kwargs)
        assert result == {"candidate": "unchanged output"}
        assert len(original.calls) == 1 and original.calls[0][2] == kwargs
        assert card()["content"] in original.calls[0][1]
    assert module.CONTEXT_MARKER not in originals[0].calls[0][1]
    assert "+0.250000000" in originals[1].calls[0][1]
    delivered = json.loads((tmp_path / "exact_parent/design_calls/000/input.json").read_text())
    proof = json.loads((tmp_path / "exact_parent/design_calls/000/parent_context.json").read_text())
    assert proof["context"]["content"] in delivered["prompt"] == originals[1].calls[0][1]
    assert proof["parent_id"] == "selected" and not proof["action_override"]
    assert proof["added_bytes"] == len(originals[1].calls[0][1].encode()) - len(originals[0].calls[0][1].encode())


@pytest.mark.asyncio
async def test_repair_keeps_parent_context_but_new_parent_and_reflection_do_not(tmp_path):
    original = Session()
    wrapper = module.ParentContextSession(original, directory=tmp_path, card=card(), mode="exact_parent")
    design = SimpleNamespace(role="design", max_tokens=100)
    await wrapper.run(design, "first", tool_context=context())
    await wrapper.run(design, "repair", tool_context=context())
    await wrapper.run(design, "new child", tool_context=context("NT", 1))
    await wrapper.run(SimpleNamespace(role="reflection"), "reflection unchanged")
    assert [module.CONTEXT_MARKER in x[1] for x in original.calls] == [True, True, False, False]
    assert original.calls[-1][1] == "reflection unchanged"
    assert not json.loads((tmp_path / "design_calls/002/parent_context.json").read_text())["matched"]


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", ["missing_parent", "target"])
async def test_missing_or_cross_target_context_stops_before_model_call(tmp_path, fault):
    original = Session()
    wrapper = module.ParentContextSession(original, directory=tmp_path, card=card(), mode="exact_parent")
    tool_context = context()
    if fault == "missing_parent":
        tool_context.metadata.pop("parent")
    else:
        tool_context.metadata["target"] = "another-target"
    with pytest.raises(ValueError):
        await wrapper.run(SimpleNamespace(role="design", max_tokens=100), "input", tool_context=tool_context)
    assert not original.calls


@pytest.mark.asyncio
async def test_failed_provider_is_recorded_and_not_retried_by_binding(tmp_path):
    class Failed(Session):
        async def run(self, *args, **kwargs):
            self.calls.append(None)
            raise RuntimeError("provider failed")

    original = Failed()
    wrapper = module.ParentContextSession(original, directory=tmp_path, card=card(), mode="exact_parent")
    with pytest.raises(RuntimeError):
        await wrapper.run(SimpleNamespace(role="design", max_tokens=100), "input", tool_context=context())
    assert len(original.calls) == 1
    assert json.loads((tmp_path / "design_calls/000/call.json").read_text())["status"] == "failed"
