import asyncio
import json
from types import SimpleNamespace

import pytest

from protein_memory.memory.procedure_skills import CompactProcedure, error_receipt, validate_proposal


def test_native_display_contract_and_complete_evidence():
    fields = dict(
        action="revise",
        title="x" * 80,
        when_to_use=["x" * 100],
        steps=["x" * 100] * 3,
        preserve=["x" * 80],
        stop_or_revise=["x" * 100],
        limitations=["x" * 80] * 2,
        scope="exact_parents",
        supporting_ids=["good"],
        counterexample_ids=["bad"],
        considered_evidence_ids=["good", "bad"],
        reason="bounded",
    )
    p = CompactProcedure.model_validate(fields).model_dump()
    assert validate_proposal(p, [dict(evidence_id="good", delta=-1), dict(evidence_id="bad", delta=1)]) == p
    p["counterexample_ids"] = []
    with pytest.raises(ValueError):
        validate_proposal(p, [dict(evidence_id="good", delta=-1), dict(evidence_id="bad", delta=1)])


def test_error_receipt_redacts_credential_and_preserves_cause():
    try:
        try:
            raise RuntimeError("HTTP 422 https://private.invalid/path?token=secret Bearer abcdef sk-123456")
        except RuntimeError as cause:
            raise ValueError("generation refused") from cause
    except ValueError as exc:
        r = error_receipt(exc)
    text = json.dumps(r)
    assert "422" in text and "generation refused" in text
    assert "abcdef" not in text and "sk-123456" not in text and "private.invalid" not in text


def test_false_laya_support_preserved_but_not_injected(tmp_path, monkeypatch):
    import sys

    sys.path.insert(0, "/data/tyy/dev/protein_memory/benchmarks/agent_memory")
    import history_session as h

    row = dict(
        record_id="old",
        parent_sequence="AAA",
        sequence="ABA",
        edit="A2B",
        parent_loss=2.0,
        loss=2.2,
        delta=0.2,
        gate_passed=False,
        admission="quality_rejected",
        hypothesis="claim",
        source_run="past:1",
    )

    class Base:
        async def run(self, p, prompt, **kw):
            return prompt

    class Store:
        def recall(self, *a, **kw):
            return [{"id": "old"}]

    class Judge:
        def __init__(self, **kw):
            pass

        def judge(self, *a):
            return {"provider": "laya", "context_complete": True, "answers": {"transfer": {"choice": "supported"}}}

    monkeypatch.setattr(h, "LayaJudgment", Judge)
    x = object.__new__(h.HistoricalSession)
    x.original = Base()
    x.history_store = Store()
    x.by_id = {"old": row}
    x.plan = {"task_id": "test", "condition": "protein", "history_sha256": "fixed"}
    x.directory = tmp_path
    answer = asyncio.run(
        x.run(
            SimpleNamespace(role="design"),
            "STATE",
            tool_context=SimpleNamespace(metadata={"task_id": "test", "cycle": 0, "parent": {"sequence": "AAA"}}),
        )
    )
    event = json.loads((tmp_path / "history-offers.jsonl").read_text())
    assert event["judgment"]["raw_choice"] == "supported" and event["judgment"]["contract_violation"]
    assert event["judgment"]["effective_choice"] == "caution"
    assert "assessment: caution" in answer and "assessment: supported" not in answer


def test_generation_deduplicates_receipts_not_evidence():
    from protein_memory.memory.procedure_skills import generation_input
    rows=[{"evidence_id":"failed", "delta":1.0}, {"evidence_id":"improved", "delta":-0.1}]
    payload={"observations":rows,"episode_grouping":{"episodes":[{"cases":[1,2]}],"observations":rows,"judgments":[{"large":"receipt"}],"status":"completed"}}
    view=generation_input(payload)
    assert view["observations"] == rows
    assert view["episode_grouping"] == {"episodes":[{"cases":[1,2]}],"status":"completed"}
    assert "judgments" in payload["episode_grouping"]
