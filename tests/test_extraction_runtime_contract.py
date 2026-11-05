import json
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from protein_memory.memory.model_io import ExtractionProvider
from protein_memory.memory.protein_case import snapshot


def sources(second):
    raw = dict(candidate_id="c1", role="evaluated", sequences={"D": "ACDE"}, evaluation={"objective": 1.0})
    return [
        dict(source_tool_call_id="cycle0", manifest=dict(target="T", protocol="p", candidates=[raw])),
        dict(source_tool_call_id="cycle1", manifest=dict(target="T", protocol="p", candidates=[{**raw, **second}])),
    ]


def test_parent_role_transition_preserves_identity_and_both_sources():
    product = snapshot(None, sources({"role": "input"}), target="T", protocol="p")
    assert len(product["candidates"]) == 1
    assert product["candidates"][0]["occurrences"] == [
        {"role": "evaluated", "source_tool_call_id": "cycle0"},
        {"role": "input", "source_tool_call_id": "cycle1"},
    ]


@pytest.mark.parametrize(
    "change", [{"sequences": {"D": "ACDF"}}, {"evaluation": {"objective": 2.0}}, {"parent_id": "different"}]
)
def test_role_transition_does_not_allow_changed_biological_evidence(change):
    with pytest.raises(ValueError, match="identity changed"):
        snapshot(None, sources({"role": "input", **change}), target="T", protocol="p")


@pytest.mark.asyncio
@pytest.mark.parametrize("model,choice", [("deepseek/deepseek-v4-flash", None), ("other-model", "required")])
async def test_extraction_tool_choice_respects_deepseek_contract(model, choice):
    class Reply(BaseModel):
        value: str

    class Provider:
        async def chat(self, **kwargs):
            self.kwargs = kwargs
            return SimpleNamespace(content='{"value":"ok"}', tool_calls=[], finish_reason="stop", usage={})

    provider = Provider()
    receipt = {}
    client = ExtractionProvider(
        provider, model, receipt, timeout=1, max_tokens=128, effort="low", emit_name="emit_memory"
    )
    text = await client.achat([SimpleNamespace(role="user", content="evidence")], response_format=Reply)
    assert provider.kwargs.get("tool_choice") == choice
    if choice is None:
        assert provider.kwargs["tools"] == [] and "JSON text only" in provider.kwargs["messages"][0]["content"]
    assert Reply.model_validate_json(text).value == "ok"


@pytest.mark.asyncio
async def test_one_completed_schema_correction_is_budgeted_and_auditable():
    from protein_memory.llm import LLMMessage
    from protein_memory.memory.model_io import FlowLLM

    class Reply(BaseModel):
        value: str

    class Provider:
        def __init__(self):
            self.calls = []

        async def chat(self, **kwargs):
            self.calls.append(kwargs)
            return SimpleNamespace(
                content="{}" if len(self.calls) == 1 else '{"value":"ok"}',
                tool_calls=[],
                finish_reason="stop",
                usage={},
            )

    p = Provider()
    receipts = []
    llm = FlowLLM(p, "deepseek/test", receipts, {"memory_format_repairs": 1, "memory_max_calls": 2})
    text = await llm.achat([LLMMessage(role="user", content="evidence")], response_format=Reply)
    assert Reply.model_validate_json(text).value == "ok"
    assert len(p.calls) == len(receipts) == 2
    assert receipts[1]["format_repair_of"] == 0 and receipts[0]["schema_error"]
    assert "unvalidated model output" in p.calls[1]["messages"][-1]["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize("finish_reason", ["error", "length"])
async def test_optional_format_correction_never_reissues_transport_or_truncation(finish_reason):
    from protein_memory.llm import LLMMessage
    from protein_memory.memory.model_io import FlowLLM

    class Reply(BaseModel):
        value: str

    class Provider:
        calls = 0

        async def chat(self, **kwargs):
            self.calls += 1
            return SimpleNamespace(content="{}", tool_calls=[], finish_reason=finish_reason, usage={})

    p = Provider()
    receipts = []
    with pytest.raises(RuntimeError, match="Incomplete extraction"):
        await FlowLLM(p, "test", receipts, {"memory_format_repairs": 1}).achat(
            [LLMMessage(role="user", content="evidence")], response_format=Reply
        )
    assert p.calls == len(receipts) == 1


def test_verified_mutations_ignore_declared_action_positions():
    from protein_memory.memory.protein_case import manifests

    event = {
        "protein_artifacts": {
            "schema": "protein-artifacts-v1",
            "target": "T",
            "protocol": "p",
            "candidates": [
                {"candidate_id": "p", "role": "input", "sequences": {"D": "ACDE"}},
                {"candidate_id": "c", "parent_id": "p", "role": "evaluated", "sequences": {"D": "ACDF"}},
            ],
        },
        "action": {"primary_skill": "mutate", "mutations": [{"position": 99, "to": "W"}], "learned_skills": []},
        "identity": {"target": "T", "cycle": 0, "objective_key": "loss", "minimize": True},
    }
    event["outcome"] = {"no_improvement_streak": 2, "proposed_count": 4, "invented": "ignored"}
    items = [
        {"tool_calls": [{"id": "call", "function": {"name": "mutate", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "call", "content": json.dumps(event)},
    ]
    product = snapshot(None, manifests(items), target="T", protocol="p")
    actual = product["candidates"][1]["analysis"]["sequence_changes"]
    assert actual["mutations"] == [{"chain": "D", "position": 4, "from": "E", "to": "F"}]
    assert product["events"][0]["tool_name"] == "mutate"
    assert product["events"][0]["recorded_outcome"] == {"no_improvement_streak": 2, "proposed_count": 4}
    assert "mutations" not in product["events"][0]
    event["action"]["primary_skill"] = "different"
    items[-1]["content"] = json.dumps(event)
    with pytest.raises(ValueError, match="source tool call"):
        manifests(items)


@pytest.mark.asyncio
async def test_narrative_audit_receives_scope_and_recorded_events():
    from protein_memory.memory.protein_case import audit_narrative

    class LLM:
        async def achat(self, messages, **kwargs):
            self.facts = json.loads(messages[1].content)["facts"]
            schema = kwargs["response_format"].model_json_schema()
            refs = schema["$defs"]["ProteinStatementReview"]["properties"]["evidence_ids"]["items"]
            assert refs.get("const") == "c1" or refs.get("enum") == ["c1"]
            return json.dumps(
                {
                    "reviews": [
                        {
                            "statement_id": "problem",
                            "verdict": "supported",
                            "reason": "matches scope",
                            "evidence_ids": ["c1"],
                        }
                    ]
                }
            )

    protein = snapshot(None, sources({"role": "input"}), target="T", protocol="p")
    protein["clusters"] = [{"id": "cluster1", "transfer_validated": False}]
    protein["events"] = [{"source_tool_call_id": "cycle0", "tool_name": "mutate"}]
    llm = LLM()
    await audit_narrative(
        llm, {"narrative": {"problem": {"text": "Target T was used.", "evidence_ids": ["c1"]}}}, protein
    )
    assert llm.facts["c1"]["scope"]["target"] == "T"
    assert llm.facts["c1"]["recorded_events"][0]["tool_name"] == "mutate"

    assert llm.facts["c1"]["scope"]["clusters"] == protein["clusters"]
