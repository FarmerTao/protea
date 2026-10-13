import asyncio
import json
from types import SimpleNamespace as S

import pytest

from protein_memory.adapters.exact_evidence import END, START, EvidenceSession, render


def history():
    return [
        dict(candidate_id="root", parent_id=None, cycle=-1, sequence="PPP", objective=2.0),
        dict(candidate_id="a", parent_id="root", cycle=0, sequence="PSP", objective=2.2, gate_passed=True),
        dict(candidate_id="b", parent_id="root", cycle=1, sequence="PPE", objective=1.8, gate_passed=False),
        dict(candidate_id="c", parent_id="root", cycle=2, sequence="PSP", objective=2.3, gate_passed=True),
    ]


def test_actual_edit_gate_duplicate_priority():
    text = render(history(), "root", 3)
    assert "edit=P2S" in text and "delta=+0.300000 gate=pass admission=unknown repeat=1" in text
    assert "delta=-0.200000 gate=fail" in text
    assert text.index("r3 parent=") < text.index("r2 parent=")
    assert len(text) <= 2000 and "?" not in text


@pytest.mark.parametrize(
    "change",
    [
        lambda h: h[2].update(cycle=3),
        lambda h: h[2].update(sequence="SEE"),
        lambda h: h[2].update(objective=float("nan")),
        lambda h: h[2].update(parent_id="c"),
    ],
)
def test_invalid_history(change):
    h = history()
    change(h)
    with pytest.raises(ValueError):
        render(h, "root", 3)


def test_budget_complete_rows():
    text = render(history(), "root", 3, budget=550)
    assert len(text) <= 550 and "Other edges omitted:" in text
    for line in text.splitlines():
        if line.startswith("r") and " parent=" in line:
            assert line.endswith(("repeat=0", "repeat=1"))


def test_wrapper_preserves_context_and_output(tmp_path):
    task = tmp_path / "task"
    task.mkdir()
    (task / "search_history.json").write_text(json.dumps(history()))
    result = object()

    class Inner:
        async def run(self, profile, prompt, **kw):
            self.prompt = prompt
            return result

    inner = Inner()
    wrapper = EvidenceSession(inner, task=task, directory=tmp_path / "results")
    context = S(metadata=dict(task_id="task", parent=dict(candidate_id="root"), cycle=3))
    prompt = "before" + START + "old truncated memory" + END + "after"
    assert asyncio.run(wrapper.run(S(role="design"), prompt, tool_context=context)) is result
    assert inner.prompt.startswith("before" + START) and inner.prompt.endswith(END + "after")
    assert "old truncated" not in inner.prompt
    assert "edit=P2S" in inner.prompt
    context.metadata["task_id"] = "other"
    with pytest.raises(ValueError):
        asyncio.run(wrapper.run(S(role="design"), prompt, tool_context=context))


def test_rejected_low_loss_and_reverse_repeat_are_visible():
    h = history()
    h[1]["population_action"] = "quality_rejected"
    text = render(h, "a", 3)
    assert "admission=quality_rejected" in text
    assert "S2P->r0" in text
    assert "Agent chooses" in text


def test_empty_first_prompt_stays_unchanged():
    assert render(history()[:1], "root", 0) is None
