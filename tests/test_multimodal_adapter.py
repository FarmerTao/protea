import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from protea.integrations.harness import HarnessBackend, make_tool


def test_scoped_recall_and_tool_route_existing_multimodal():
    # recall_scoped and make_tool need the harness; this repo has no pytest-asyncio plugin.
    pytest.importorskip("opendde_harness")
    asyncio.run(_scoped_recall_and_tool_route())


async def _scoped_recall_and_tool_route():
    backend = object.__new__(HarnessBackend)
    backend.agent_id = "a"
    backend.app_id = "protea"
    backend.project_id = "p"
    hits = [
        dict(
            case_id="c",
            content="actual_edits_1based: A4C; gate_passed: false",
            score=0.03,
            record=dict(target="IL6"),
            matches=[dict(lane="structure")],
        )
    ]
    backend.search_multi_modal = AsyncMock(return_value=hits)
    args = dict(
        sequence="AAAA",
        structure_path="/parent.cif",
        chain_roles={"D": "binder", "A": "target"},
        target="IL6",
        protocol="evaluation",
    )
    records = await backend.recall_scoped("query", agent_id="a", app_id="protea", project_id="p", top_k=10, **args)
    assert records[0].text == hits[0]["content"] and records[0].metadata["matches"] == hits[0]["matches"]
    assert backend.search_multi_modal.call_args.kwargs == dict(
        text="query", top_k=10, conditions=None, include_skills=True, **args
    )
    with pytest.raises(ValueError, match="scope mismatch"):
        await backend.recall_scoped("q", agent_id="a", app_id="protea", project_id="wrong", top_k=10)
    tool = make_tool(
        SimpleNamespace(config={"enabled": True}, services=SimpleNamespace(memory_backend=backend)), "recall"
    )
    assert tool.parameters["properties"]["top_k"] == {"type": "integer", "minimum": 1, "maximum": 50}
    assert "query" not in tool.parameters["required"]
    assert {"structure_path", "chain_roles", "sequence", "target", "protocol"} <= set(tool.parameters["properties"])
    assert json.loads(await tool.execute(query="q", top_k=10, **args)) == hits
    assert backend.search_multi_modal.call_args.kwargs == dict(text="q", top_k=10, **args)
    await tool.execute(query="text only")
    assert backend.search_multi_modal.call_args.kwargs == dict(text="text only")
    await tool.execute(sequence="ACDEFGHIK")
    assert backend.search_multi_modal.call_args.kwargs == dict(text=None, sequence="ACDEFGHIK")
    with pytest.raises(ValueError, match="Provide"):
        await tool.execute()
