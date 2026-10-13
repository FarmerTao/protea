"""Real EverOS DTO/service boundary; only costly extraction/search is stubbed."""

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import pytest


def test_real_everos_service_contract():
    pytest.importorskip("everos")
    from everos import service
    from everos.memory.get import GetRequest
    from everos.memory.search import SearchRequest

    from protein_memory.everos_extension import NativeServices

    seen = []

    async def memorize(payload, **kwargs):
        seen.append(("memorize", payload, kwargs))
        return SimpleNamespace(message_count=len(payload["messages"]), status="extracted")

    async def search(req):
        assert isinstance(req, SearchRequest)
        seen.append(("search", req))
        return SimpleNamespace(model_dump=lambda **_: {"data": {"episodes": []}})

    async def get(req):
        assert isinstance(req, GetRequest)
        seen.append(("get", req))
        return SimpleNamespace(model_dump=lambda **_: {"data": {"episodes": []}})

    async def run():
        client = NativeServices()
        await client.memory(
            "add",
            {
                "app_id": "p",
                "project_id": "p",
                "session_id": "s",
                "messages": [{"sender_id": "a", "role": "user", "timestamp": 1700000000000, "content": "observation"}],
            },
        )
        await client.memory("flush", {"app_id": "p", "project_id": "p", "session_id": "s"})
        await client.memory("search", {"agent_id": "a", "query": "observation", "method": "keyword"})
        await client.memory("get", {"user_id": "u", "memory_type": "episode", "page": 1, "page_size": 10})

    with (
        patch.object(service, "memorize", memorize),
        patch.object(service, "search", search),
        patch.object(service, "get", get),
    ):
        asyncio.run(run())
    assert [row[0] for row in seen] == ["memorize", "memorize", "search", "get"]
    assert seen[1][2] == {"is_final": True}
