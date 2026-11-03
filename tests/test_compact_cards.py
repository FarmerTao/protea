import copy
import json

import pytest

from protein_memory.storage.evidence_cards import MAX_CARD_CHARS, render_case_card
from tests.test_mv2_dream import rpc, service  # noqa: F401


def design(**outcome):
    return dict(
        id="case-1",
        case_kind="protein_design",
        target="IL6",
        protocol="p",
        parent_sequence="ASSA",
        child_sequence="AAAA",
        outcome=dict(
            objective=0.0, parent_objective=1.0, direction="lower", objective_key="loss", gate_passed=False, **outcome
        ),
    )


def test_joint_edits_zero_score_and_failed_gate():
    record = design()
    before = copy.deepcopy(record)
    text = render_case_card(record)
    assert "S2A, S3A" in text
    assert "1 -> 0; delta=-1" in text
    assert "improved" in text and "Gate: failed" in text
    assert "no single-site attribution" in text
    assert "Computational prediction" in text
    assert record == before


@pytest.mark.parametrize("bad", [None, float("nan"), float("inf"), True, "1"])
def test_missing_or_invalid_score_not_inferred(bad):
    record = design()
    record["outcome"]["objective"] = bad
    assert "Score: unavailable" in render_case_card(record)
    assert "improved" not in render_case_card(record)


@pytest.mark.parametrize("protocol", [None, "different"])
def test_generic_delta_requires_comparable_protocol(protocol):
    record = dict(
        id="generic",
        action=dict(kind="llm", name="generate", parameters={"raw": "secret"}),
        evaluation=dict(
            metric="quality", score=5, baseline_score=2, direction="higher", protocol="p", baseline_protocol=protocol
        ),
    )
    text = render_case_card(record)
    assert "kind=llm" in text and "secret" not in text
    assert "delta withheld" in text and "improved" not in text
    record["evaluation"]["baseline_protocol"] = "p"
    assert "delta=+3" in render_case_card(record)


def test_bounded_and_no_raw_transcript_or_sequence():
    r = design()
    r.update(
        description="x " * 10000,
        action={"summary": "y " * 10000},
        content="RAW_SECRET",
        metadata={"transcript": "RAW_SECRET"},
        _artifacts={"raw": "RAW_SECRET"},
    )
    text = render_case_card(r)
    assert len(text) <= MAX_CARD_CHARS
    assert "RAW_SECRET" not in text and "get(case ID)" in text
    r["child_sequence"] = "A" * 45
    assert "alignment not inferred" in render_case_card(r)
    r["description"] = "A" * 1000
    assert "A" * 30 not in render_case_card(r)


def test_agent_case_steps_and_checks():
    r = dict(
        id="agent",
        schema="agent_case_v2",
        goal={"summary": "Design binder"},
        context={},
        steps=[dict(id="s1", action={"kind": "tool", "name": "designer"}, observed={"raw": "RAW_SECRET"})],
        result={"goal_state": "unknown", "evaluation": {"metric": "quality", "score": 2}},
        checks=[dict(id="check1", basis="prediction", status="failed")],
        evidence_refs=[],
        evidence={"limits": "No experimental validation"},
    )
    text = render_case_card(r)
    assert "name=designer" in text and "prediction/failed=1" in text
    assert "RAW_SECRET" not in text and "No experimental validation" in text


@pytest.mark.parametrize("operation", ["recall", "search_multi_modal"])
def test_rpc_hides_raw_side_channels_and_get_retains_original(service, monkeypatch, operation):  # noqa: F811
    memory = service.memories["agent"]
    record = design()
    record.update(content="RAW_SECRET", metadata={"large": "RAW_SECRET"})
    ident = memory.add_case(record)
    raw = memory.get_case(ident)
    hit = dict(case_id=ident, score=1, record=raw, metadata=raw["metadata"], match_type="text")
    method = "search_by_text" if operation == "recall" else "search_multi_modal"
    monkeypatch.setattr(memory, method, lambda **kw: [hit])
    response = rpc(service, operation, {})
    assert "RAW_SECRET" not in json.dumps(response)
    assert "delta=-1" in response[0]["content"]
    assert memory.get_case(ident) == raw
