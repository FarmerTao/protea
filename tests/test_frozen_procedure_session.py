import asyncio
import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

p = Path(__file__).parents[1] / "benchmarks/procedure_skills/session.py"
spec = importlib.util.spec_from_file_location("frozen_procedure_session", p)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class Agent:
    def __init__(self):
        self.prompts = []
        self.result = {"candidate": "unchanged"}

    async def run(self, profile, prompt, **kwargs):
        self.prompts.append(prompt)
        return self.result


def make(tmp_path):
    task = tmp_path / "task"
    task.mkdir()
    (task / "workflow.json").write_text("{}")
    evaluation = {"settings": {"workflow_sha256": hashlib.sha256(b"{}").hexdigest(), "loss": "fixed"}}
    (task / "protea-evaluation.json").write_text(json.dumps(evaluation))
    reference = {"settings": {"workflow_sha256": "donor-workflow", "loss": "fixed"}}
    text = "same frozen facts"
    card = dict(
        content=text,
        content_sha256=hashlib.sha256(text.encode()).hexdigest(),
        fact_sha256="facts",
        target="T",
        objective="loss",
        evaluation=reference,
        arm="raw",
        skill_ids=[],
    )
    a = Agent()
    s = mod.FrozenProcedureSession(
        a,
        task=task,
        directory=tmp_path / "results",
        card=card,
        workflow=SimpleNamespace(target="T", objective_key="loss", minimize=True),
    )
    kwargs = {
        "tool_context": SimpleNamespace(metadata={"task_id": "task", "cycle": 0, "parent": {"candidate_id": "parent"}})
    }
    return a, s, kwargs, task


def test_actual_input_and_unchanged_action(tmp_path):
    a, s, kw, task = make(tmp_path)
    result = asyncio.run(s.run(SimpleNamespace(role="design"), "base", **kw))
    assert result is a.result and "same frozen facts" in a.prompts[0]
    assert "you may reject" in a.prompts[0]
    assert json.loads((s.directory / "frozen-memory-decisions.jsonl").read_text())["output_unmodified"]


def test_bad_protocol_rejected_before_model(tmp_path):
    a, s, kw, task = make(tmp_path)
    d = json.loads((task / "protea-evaluation.json").read_text())
    d["settings"]["loss"] = "changed"
    (task / "protea-evaluation.json").write_text(json.dumps(d))
    with pytest.raises(ValueError):
        asyncio.run(s.run(SimpleNamespace(role="design"), "base", **kw))
    assert not a.prompts


def test_wrong_workflow_and_identity_rejected(tmp_path):
    a, s, kw, task = make(tmp_path)
    (task / "workflow.json").write_text('{"changed":true}')
    with pytest.raises(ValueError):
        asyncio.run(s.run(SimpleNamespace(role="design"), "base", **kw))
    kw["tool_context"].metadata["task_id"] = "other"
    with pytest.raises(ValueError):
        asyncio.run(s.run(SimpleNamespace(role="design"), "base", **kw))
    assert not a.prompts


def test_non_design_unmodified(tmp_path):
    a, s, kw, task = make(tmp_path)
    assert asyncio.run(s.run(SimpleNamespace(role="reflection"), "base", **kw)) is a.result
    assert a.prompts == ["base"]
