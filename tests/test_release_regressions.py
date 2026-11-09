"""Release blockers: permissions, applicability, responsive reads, cache validity."""

import asyncio
from threading import Event, Thread

import pytest

from protea.client import NATIVE_WRITE_OPS, ProteaClient, RPCError
from protea.mcp import spec
from protea.mcp.conversation import Conversation
from protea.server import http_server
from protea.storage.extracted_memory import VERSION
from tests.test_native_memory_flow import Provider, rpc, service, writer  # noqa: F401
from tests.test_unified_agent_case import ingest, sequence_candidate


@pytest.fixture
def client(service):  # noqa: F811
    c = ProteaClient("http://localhost:1", "unused", "p", "a")
    c.call = lambda op, **args: rpc(service, op, args)
    c.memory_call = lambda op, owner="agent", **args: rpc(service, op, args, owner)
    return c


def test_generic_recall_cannot_recommend_protein_skills(client, service, monkeypatch):  # noqa: F811
    ingest(service, [sequence_candidate()], conditions={})
    assert client.call("memory_records", memory_type="agent_skill")
    generic = spec.invoke("recall_agent_experience", {"task": "protein", "kind": "skill"}, client)
    assert not generic["skills"]
    monkeypatch.setattr(
        "protea.retrieval.mmseqs.MMseqsSearch.search_details",
        lambda self, query, seqs: [dict(id=i, bits=100, fident=1.0) for i, s in seqs.items() if s == query],
    )
    scoped = spec.invoke(
        "recall_agent_experience",
        {
            "task": "protein",
            "kind": "skill",
            "context": {"protein": {"target": "T", "protocol": "p", "conditions": {}, "sequence": "ACDEFGHIK"}},
        },
        client,
    )
    assert scoped["skills"]


def test_all_mutating_rpc_require_writer_and_failure_accounting_still_works(service, tmp_path):  # noqa: F811
    claim = rpc(
        service,
        "memory_begin",
        {
            "request": {
                "version": VERSION,
                "session_id": "audit",
                "messages": [],
                "scope": {},
                "action": "ingest",
                "model": "fixture",
            }
        },
    )
    server = http_server(service, "r" * 32, 0, writer_token="w" * 32)
    thread = Thread(target=server.serve_forever)
    thread.start()
    try:
        client = ProteaClient(f"http://127.0.0.1:{server.server_port}", "r" * 32, "p", "a")
        for op in NATIVE_WRITE_OPS:
            with pytest.raises(RPCError) as error:
                client.call(op)
            assert error.value.status == 403
        assert service.extracted._get("failure", claim["id"]) is None
        key = tmp_path / "writer"
        key.write_text("w" * 32)
        client.writer_token_file = key
        assert (
            client.call("memory_fail", job_id=claim["id"], error={"type": "expected"}, receipts=[])["status"]
            == "failed"
        )
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_foreground_write_and_forget_do_not_hold_receipt_lock():
    entered, release, read_done = Event(), Event(), Event()

    class Store:
        async def extract_conversation(self, *args, **kwargs):
            entered.set()
            release.wait(5)
            return {"status": "completed", "records": []}

        def memory_call(self, *args, **kwargs):
            return {"status": "forgotten"}

    conv = Conversation(Store(), provider=object(), model="fixture")
    worker = Thread(target=lambda: conv.invoke("add_memory", {"user_message": "preference", "wait": True}))
    worker.start()
    assert entered.wait(2)
    reader = Thread(target=lambda: (conv.receipts(), read_done.set()))
    reader.start()
    forgetter = Thread(target=lambda: conv.invoke("forget_session", {}))
    forgetter.start()
    try:
        assert read_done.wait(1), "A read response must not wait for LLM extraction"
        # Barrier has queued before extraction settles; no new write crosses it.
        import time

        deadline = time.monotonic() + 1
        while not conv._forgetting and time.monotonic() < deadline:
            time.sleep(0.001)
        assert conv._forgetting
        with pytest.raises(ValueError, match="forgetting"):
            conv.invoke("add_memory", {"user_message": "new"})
        assert conv.receipts() == []
    finally:
        release.set()
        worker.join()
        reader.join()
        forgetter.join()
        conv.close()


def test_page_cache_invalidates_on_commit_and_forget(service, monkeypatch):  # noqa: F811
    root = "mcp-" + "a" * 32
    for i in range(2):
        asyncio.run(
            writer(service, Provider()).ingest(
                root + f".{i}", [{"role": "user", "content": "Use concise replies."}], metadata={"is_final": True}
            )
        )
    calls = []
    original = service.archive.records

    def counted(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    monkeypatch.setattr(service.archive, "records", counted)
    page = service.extracted.list_page("user", memory_type="episode", page_size=1)
    assert page["total_count"] == 2
    calls.clear()
    second = service.extracted.list_page("user", memory_type="episode", page=2, page_size=1)
    assert second["memories"][0]["id"] != page["memories"][0]["id"]
    assert not calls, "Repeated paging must not reread the complete archive"
    service.extracted.forget_mcp_session(session_id=root)
    assert service.extracted.list_page("user", memory_type="episode")["total_count"] == 0
    # No full archive scan on active-ID reads after forgetting.
    service.extracted._active("user")
    calls.clear()
    service.extracted._active("user")
    assert not calls
    asyncio.run(
        writer(service, Provider()).ingest(
            "new-session", [{"role": "user", "content": "Use concise replies."}], metadata={"is_final": True}
        )
    )
    assert service.extracted.list_page("user", memory_type="episode")["total_count"] == 1


@pytest.mark.asyncio
async def test_mcp_transport_reuses_validated_client_without_retry(monkeypatch):
    import json

    import httpx

    from protea.llm.openai_compat import LLMError
    from protea.mcp.conversation import ExtractionTransport

    requests = []

    def respond(request):
        body = json.loads(request.content)
        requests.append(body)
        assert "tools" not in body and "tool_choice" not in body
        assert body["response_format"] == {"type": "json_object"}
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": '{"ok":true}'}, "finish_reason": "stop" if len(requests) < 3 else "length"}
                ],
                "usage": {"total_tokens": 12},
            },
        )

    original = httpx.AsyncClient.__init__
    instances = []

    def init(self, *args, **kwargs):
        instances.append(self)
        kwargs["transport"] = httpx.MockTransport(respond)
        original(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", init)
    monkeypatch.setenv("FIXTURE_KEY", "test-key")
    provider = ExtractionTransport(
        {"model": "fixture", "base_url": "https://example.invalid/v1", "api_key_env": "FIXTURE_KEY"}
    )
    try:
        for _ in range(2):
            result = await provider.chat(
                model="fixture", messages=[{"role": "user", "content": "Return JSON"}], tools=[]
            )
            assert json.loads(result.content) == {"ok": True} and result.usage["total_tokens"] == 12
        with pytest.raises(LLMError):
            await provider.chat(messages=[{"role": "user", "content": "Return JSON"}])
        assert len(requests) == 3 and len(instances) == 1
    finally:
        await provider.aclose()
