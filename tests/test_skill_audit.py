import asyncio
import copy
import json
from types import SimpleNamespace

import pytest

from protea.memory.skill_audit import (
    AuditIncomplete,
    audit,
    batch_rows,
    evidence_index,
    statement_rows,
)


def fixture():
    skill = SimpleNamespace(
        name="Compare",
        description="Recorded scope only.",
        content="## Steps\n1. Inspect contacts.\n2. Preserve uncertainty.",
        source_case_ids=["case"],
    )
    facts = {
        "case": {
            "case": {},
            "protein": {
                "conditions": {"pH": 7},
                "clusters": [],
                "candidates": [
                    {
                        "candidate_id": "a",
                        "evaluation": {"direction": "lower", "objective": 1},
                        "analysis": {"contacts": ["A:1", "A:2"]},
                    }
                ],
            },
        }
    }
    return skill, facts


class Reviewer:
    def __init__(self, mode="supported"):
        self.calls = []
        self.mode = mode

    async def achat(self, messages, response_format, **kw):
        p = json.loads(messages[1].content)
        self.calls.append(p)
        if self.mode == "crash":
            raise RuntimeError("unknown paid outcome")
        rows = []
        for r in p["statements"]:
            needs = self.mode == "details" and not p["evidence_details"]
            row = dict(
                statement_id=r["id"],
                verdict="needs_evidence" if needs else "supported",
                reason="Observed",
                evidence_ids=r["evidence_ids"],
                detail_ids=[p["available_evidence"][-1]["id"]] if needs else [],
            )
            rows.append(row)
        if self.mode == "duplicate":
            rows[-1] = rows[0]
        if self.mode == "long":
            rows[0]["reason"] = "x" * 201
        return json.dumps(dict(reviews=rows))


def test_spans_cover_exact_prose_and_details_roundtrip():
    skill, facts = fixture()
    original = copy.deepcopy(facts)
    rows = statement_rows(skill)
    for field in ("name", "description", "content"):
        assert "".join(r["text"] for r in rows if r["field"] == field) == getattr(skill, field)
    base, blocks, inventory = evidence_index(facts)
    assert facts == original
    candidate = base["case"]["protein"]["candidates"][0]
    assert candidate["evaluation"] == facts["case"]["protein"]["candidates"][0]["evaluation"]
    assert blocks[candidate["analysis"]["available_detail"]] == {"contacts": ["A:1", "A:2"]}
    assert inventory


def test_identical_sequence_different_conditions_not_merged():
    _, facts = fixture()
    facts["other"] = copy.deepcopy(facts["case"])
    facts["other"]["protein"]["conditions"]["pH"] = 8
    facts["other"]["protein"]["candidates"][0]["evaluation"]["objective"] = 3
    base, _, _ = evidence_index(facts)
    assert base["case"]["protein"]["conditions"] != base["other"]["protein"]["conditions"]
    assert base["case"]["protein"]["candidates"][0]["evaluation"]["objective"] == 1
    assert base["other"]["protein"]["candidates"][0]["evaluation"]["objective"] == 3


def test_detail_loading_bounded_and_complete():
    skill, facts = fixture()
    llm = Reviewer("details")
    result = asyncio.run(audit(llm, skill, facts))
    assert result["passed"] and result["status"] == "completed"
    assert len(result["reviews"]) == len(statement_rows(skill))
    assert all(len(b["rounds"]) == 2 for b in result["batches"])
    assert any(c["evidence_details"] for c in llm.calls)


@pytest.mark.parametrize("mode", ["duplicate", "long", "crash"])
def test_incomplete_never_passes_or_retries(mode):
    skill, facts = fixture()
    llm = Reviewer(mode)
    with pytest.raises(AuditIncomplete) as error:
        asyncio.run(audit(llm, skill, facts))
    assert not error.value.review["passed"]
    assert error.value.review["status"] == "incomplete"
    assert len(llm.calls) == 1


def test_oversized_base_or_span_preflight_before_calls():
    skill, facts = fixture()
    facts["case"]["protein"]["conditions"]["large"] = "x" * 50_000
    llm = Reviewer()
    with pytest.raises(AuditIncomplete):
        asyncio.run(audit(llm, skill, facts))
    assert llm.calls == []
    skill.content = "x" * 2000
    with pytest.raises(ValueError):
        batch_rows(statement_rows(skill), {}, [])


def test_arithmetic_rejection_before_model():
    from protea.memory.protein_case import EvidenceRejected

    skill, facts = fixture()
    skill.content = "Loss improved from 1.0 to 2.0."
    llm = Reviewer()
    with pytest.raises(EvidenceRejected) as error:
        asyncio.run(audit(llm, skill, facts))
    assert error.value.review["deterministic_issues"]
    assert not llm.calls


def test_completed_detail_request_survives_followup_failure():
    skill, facts = fixture()

    class BrokenFollowup(Reviewer):
        async def achat(self, messages, response_format, **kw):
            if self.calls:
                raise OSError("connection lost")
            return await super().achat(messages, response_format, **kw)

    llm = BrokenFollowup("details")
    with pytest.raises(AuditIncomplete) as error:
        asyncio.run(audit(llm, skill, facts))
    assert error.value.review["batches"][0]["rounds"][0]["reviews"][0]["verdict"] == "needs_evidence"


def test_no_infinite_detail_loop():
    skill, facts = fixture()

    class RepeatedRequest(Reviewer):
        async def achat(self, messages, response_format, **kw):
            payload = json.loads(messages[1].content)
            self.calls.append(payload)
            return json.dumps(
                dict(
                    reviews=[
                        dict(
                            statement_id=r["id"],
                            verdict="needs_evidence",
                            reason="Need more",
                            evidence_ids=r["evidence_ids"],
                            detail_ids=[payload["available_evidence"][-1]["id"]],
                        )
                        for r in payload["statements"]
                    ]
                )
            )

    llm = RepeatedRequest()
    with pytest.raises(AuditIncomplete):
        asyncio.run(audit(llm, skill, facts))
    assert len(llm.calls) == 2


def test_wire_budget_includes_schema_before_provider():
    from protea.llm import LLMMessage, StrictOutputModel
    from protea.memory.model_io import ExtractionProvider

    class Reply(StrictOutputModel):
        value: str

    class NeverCall:
        async def chat(self, **kw):
            raise AssertionError("No paid request is allowed")

    receipt = {}
    llm = ExtractionProvider(NeverCall(), "test", receipt, timeout=1, max_tokens=512, effort="low", emit_name="emit")
    with pytest.raises(ValueError, match="request exceeds budget"):
        asyncio.run(
            llm.achat([LLMMessage(role="user", content="short")], response_format=Reply, request_byte_limit=100)
        )
    assert receipt["request_bytes"] > 100
    assert receipt["error_classification"] == "request_byte_budget_exceeded"


def test_truncated_audit_keeps_receipt_and_never_retries():
    from protea.memory.model_io import FlowLLM

    class Truncated:
        calls = 0

        async def chat(self, **kw):
            self.calls += 1
            return SimpleNamespace(
                content="", tool_calls=[], finish_reason="length", usage={"completion_tokens": 16384}
            )

    skill, facts = fixture()
    provider, receipts = Truncated(), []
    llm = FlowLLM(provider, "test", receipts, {"memory_max_tokens": 16384})
    with pytest.raises(AuditIncomplete):
        asyncio.run(audit(llm, skill, facts))
    assert provider.calls == 1
    assert receipts[0]["finish_reason"] == "length"
    assert receipts[0]["usage"]["completion_tokens"] == 16384
    assert receipts[0]["content"] == ""
