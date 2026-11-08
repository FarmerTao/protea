import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from protea.llm import LLMOutputError
from protea.memory.agent._replies import _call_llm_for_skill_extract


def parse(operation):
    text = json.dumps({"operations": [operation], "update_note": "example"})
    provider = AsyncMock()
    provider.achat.return_value = text
    try:
        return asyncio.run(_call_llm_for_skill_extract(provider, [])).operations[0]
    finally:
        provider.achat.assert_awaited_once()


def test_add_confidence_at_operation_level_matches_canonical_reply():
    data = {"name": "name", "description": "description", "content": "steps"}
    canonical = parse({"action": "add", "data": {**data, "confidence": 0.42}})
    assert parse({"action": "add", "confidence": 0.42, "data": data}) == canonical


@pytest.mark.parametrize(
    "extra, nested",
    [
        ({"confidence": 0.42}, {"confidence": 0.9}),
        ({"confidence": 0.42}, {"confidence": 0.42}),
        ({"confidence": "unknown"}, {}),
        ({"confidence": 0.42, "unexpected": True}, {}),
        ({}, {}),
    ],
)
def test_add_still_rejects_ambiguous_missing_or_invalid_fields(extra, nested):
    data = {"name": "name", "description": "description", "content": "steps", **nested}
    with pytest.raises(LLMOutputError):
        parse({"action": "add", "data": data, **extra})


def test_receipt_counts_relocations_once_per_reply():
    from types import SimpleNamespace

    from protea.llm import LLMMessage
    from protea.memory.model_io import FlowLLM

    data = dict(name="s", description="d", content="instructions")
    ops = [dict(action="add", data=data, confidence=0.4), dict(action="add", data={**data, "confidence": 0.5})]
    provider = AsyncMock()
    provider.chat.return_value = SimpleNamespace(
        content=json.dumps(dict(operations=ops, update_note="ok")), tool_calls=[], finish_reason="stop", usage={}
    )
    receipts = []
    asyncio.run(
        _call_llm_for_skill_extract(
            FlowLLM(provider, "test", receipts, {}), [LLMMessage(role="user", content="sample")]
        )
    )
    assert [r["confidence_relocations"] for r in receipts] == [1]
