"""Dream proposal uses the source-fork extractor; replay keeps its own contract."""

import json
from types import SimpleNamespace

import pytest

from protein_memory.llm import LLMOutputError
from protein_memory.memory.agent import AgentSkillExtractor
from protein_memory.memory.trajectory_dream import NativeAgent

CONTRACT = dict(
    candidates=[
        dict(
            id="candidate",
            skills=[
                dict(
                    id="policy",
                    hypothesis="test",
                    applicability="condition",
                    test_steps=["action"],
                    evidence_ids=["run:node"],
                    limitation="uncertain",
                )
            ],
        )
    ]
)


class Provider:
    def __init__(self, value):
        self.value = value
        self.calls = []

    async def chat(self, **kw):
        self.calls.append(kw)
        if isinstance(self.value, Exception):
            raise self.value
        return SimpleNamespace(content=json.dumps(self.value), tool_calls=[], finish_reason="stop", usage={})


def agent(tmp_path, value):
    a = NativeAgent(tmp_path / "receipts.jsonl")
    a.provider, a.model, a.runtime_config = Provider(value), "fixture", "explicit-host-runtime"
    return a


def test_proposal_calls_actual_everalgo_extractor_and_preserves_evidence(tmp_path, monkeypatch):
    calls = []
    original = AgentSkillExtractor.aextract_evidence

    async def spy(self, **kw):
        calls.append(kw)
        return await original(self, **kw)

    monkeypatch.setattr(AgentSkillExtractor, "aextract_evidence", spy)
    a = agent(tmp_path, CONTRACT)
    payload = dict(
        candidate_limit=2,
        policies_per_candidate=1,
        verified_evidence_facts={"run:node": dict(gate_passed=False)},
        current_skills=[],
        evidence_audit_feedback=["retain adverse evidence"],
    )
    try:
        assert a.ask("propose", payload, CONTRACT) == CONTRACT
        assert len(calls) == len(a.provider.calls) == 1
        request = a.provider.calls[0]
        assert "What makes a GOOD skill" in request["messages"][0]["content"]
        assert "cannot promote a hypothesis to validated biological benefit" in request["messages"][0]["content"]
        assert json.loads(request["messages"][1]["content"]) == payload
        schema = request["tools"][0]["function"]["parameters"]
        assert schema["properties"]["candidates"]["maxItems"] == 2
        rows = [json.loads(r) for r in a.receipt_path.read_text().splitlines()]
        response = next(r for r in rows if r["event"] == "response")
        assert response["extraction_path"] == "everalgo-dream-evidence-v1"
        assert response["output_schema"] == schema
    finally:
        a.loop.close()


@pytest.mark.parametrize(
    "value", [dict(candidates=[]), dict(candidates=[dict(id="bad", skills=[{}])]), TimeoutError("fixture")]
)
def test_empty_invalid_and_transport_failure_are_not_reissued(tmp_path, value):
    a = agent(tmp_path, value)
    try:
        if value == dict(candidates=[]):
            assert a.ask("propose", dict(candidate_limit=1), CONTRACT) == value
        else:
            with pytest.raises((LLMOutputError, TimeoutError)):
                a.ask("propose", dict(candidate_limit=1), CONTRACT)
        assert len(a.provider.calls) == 1
    finally:
        a.loop.close()
