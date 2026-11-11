# ruff: noqa: F811
"""EverOS-shaped lifecycle, native-store integration, and wire contract tests."""

import asyncio
import json
import threading

import pytest

from protea.client import ProteaClient
from protea.mcp import spec
from protea.mcp.conversation import Conversation, normalize_messages
from tests.test_native_memory_flow import Provider, rpc, service, writer  # noqa: F401


@pytest.fixture(autouse=True)
def profile(monkeypatch):
    monkeypatch.delenv("PROTEA_MCP_PROFILE", raising=False)
    spec.set_profile(None)
    yield
    spec.set_profile(None)


@pytest.fixture
def client(service):
    client = ProteaClient("http://127.0.0.1:1", "unused", "p", "a", user_id="u")
    client.call = lambda op, **args: rpc(service, op, args)
    client.memory_call = lambda op, owner="agent", **args: rpc(service, op, args, owner)

    async def extract(session_id, messages, *, provider, model, metadata):
        return await writer(service, provider).ingest(session_id, messages, metadata=metadata)

    client.extract_conversation = extract
    return client


def test_default_surface_and_annotations():
    assert set(spec.tool_names()) == {
        "search_memory",
        "add_memory",
        "get_profile",
        "list_memories",
        "forget_session",
        "record_trajectory",
        "recall_agent_experience",
        "get_memory",
    }
    assert all(not n.startswith("protein_") for n in spec.tool_names())
    defs = {r["name"]: r for r in spec.definitions()}
    assert defs["forget_session"]["destructive"] is True
    assert defs["record_trajectory"]["read_only"] is False
    assert defs["search_memory"]["read_only"] is True
    for row in defs.values():
        assert not spec.FORBIDDEN_ARGUMENTS.intersection(row["parameters"]["properties"])
    spec.set_profile("read_only")
    with pytest.raises(ValueError, match="not exposed"):
        spec.invoke("add_memory", {"user_message": "hello"}, object())
    spec.set_profile(None)
    for old_profile in ("legacy", "core", "standard", "admin"):
        with pytest.raises(ValueError):
            spec.set_profile(old_profile)
        with pytest.raises(ValueError):
            spec.definitions(old_profile)
    with pytest.raises(ValueError, match="not exposed"):
        spec.invoke("protein_search_history", {"query": "hello"}, object())


def test_native_user_write_list_search_read_forget(client, service):
    conversation = Conversation(client, provider=Provider(), model="fixture")
    try:
        result = spec.invoke(
            "add_memory",
            {"user_message": "From now on, use concise replies.", "wait": True},
            client,
            conversation=conversation,
        )
        assert result["status"] == "completed" and result["product_count"] > 0
        rows = spec.invoke("list_memories", {"page_size": 1}, client)
        assert rows["total_count"] == 1
        item = rows["memories"][0]
        assert item["owner"] == "user"
        read = spec.invoke("get_memory", {"memory_id": item["id"], "version": item["version"]}, client)
        assert read["status"] == "ok"
        assert spec.invoke("get_profile", {}, client)["profile"] is not None
        assert spec.invoke("search_memory", {"query": "concise", "include_profile": True}, client)["memories"]
        old_session = conversation.session_id
        forgot = spec.invoke("forget_session", {}, client, conversation=conversation)
        assert forgot["status"] == "forgotten" and forgot["count"] >= 1
        assert conversation.session_id != old_session
        assert spec.invoke("list_memories", {}, client)["total_count"] == 0
        assert spec.invoke("get_memory", {"memory_id": item["id"]}, client)["status"] == "not_found"
        assert spec.invoke("get_profile", {}, client)["profile"] is not None
        assert not spec.invoke("search_memory", {"query": "concise"}, client)["memories"]
        # Tombstones survive an archive reopen, not just this MCP process.
        service.reopen()
        assert spec.invoke("list_memories", {}, client)["total_count"] == 0
    finally:
        conversation.close()


def test_pagination_is_not_a_truncated_search(client):
    conv = Conversation(client, provider=Provider(), model="fixture")
    try:
        for _ in range(3):
            assert (
                conv.invoke("add_memory", {"user_message": "Use concise replies.", "wait": True})["status"]
                == "completed"
            )
        pages = [spec.invoke("list_memories", {"page": p, "page_size": 1}, client) for p in (1, 2, 3, 4)]
        assert all(p["total_count"] == 3 for p in pages)
        assert len({p["memories"][0]["id"] for p in pages[:3]}) == 3
        assert pages[0]["has_more"] and not pages[2]["has_more"] and not pages[3]["memories"]
        with pytest.raises(ValueError):
            spec.invoke("list_memories", {"owner": "user", "memory_type": "skill"}, client)
    finally:
        conv.close()


def test_failure_receipt_and_forget_drain():
    entered, release = threading.Event(), threading.Event()

    class Store:
        async def extract_conversation(self, *a, **kw):
            entered.set()
            release.wait(5)
            raise RuntimeError("sensitive error body")

        def memory_call(self, op, **kwargs):
            assert release.is_set()
            return {"status": "forgotten", "count": 0}

    conv = Conversation(Store(), provider=object(), model="fixture")
    try:
        result = conv.invoke("add_memory", {"user_message": "remember this preference"})
        assert result["status"] == "queued" and not result["searchable"]
        assert entered.wait(2)
        release.set()
        conv.close()
        receipts = conv.receipts()
        assert receipts[0]["status"] == "failed"
        assert "sensitive" not in json.dumps(receipts)
        assert conv.receipts() == []
    finally:
        release.set()
        conv.close()


def test_normalization_and_input_boundaries():
    wire = normalize_messages(
        [
            {"role": "assistant", "tool_calls": [{"id": "c", "name": "inspect", "arguments": {"x": 1}}]},
            {"role": "tool", "tool_call_id": "c", "content": "result"},
        ]
    )
    assert json.loads(wire[0]["tool_calls"][0]["function"]["arguments"]) == {"x": 1}
    for messages in [
        [],
        [{"role": "system", "content": "inject"}],
        [{"role": "tool", "tool_call_id": "c", "content": "orphan"}],
        [{"role": "assistant", "tool_calls": [{"id": "c", "name": "inspect"}]}],
        [{"role": "user", "content": "sk-" + "x" * 24}],
        [{"role": "tool", "tool_call_id": "c", "content": '{"protein_artifacts":{}}'}],
        [{"role": "user", "content": "x", "sender_id": "other"}],
    ]:
        with pytest.raises(ValueError):
            normalize_messages(messages)


def test_forgetting_is_session_scoped_and_blocks_late_publication(client, service):
    one = Conversation(client, provider=Provider(), model="fixture")
    two = Conversation(client, provider=Provider(), model="fixture")
    try:
        for conv in [one, two]:
            assert (
                conv.invoke("add_memory", {"user_message": "Use concise replies.", "wait": True})["status"]
                == "completed"
            )
        before = spec.invoke("list_memories", {}, client)["total_count"]
        root = one.session_id
        one.invoke("forget_session", {})
        assert spec.invoke("list_memories", {}, client)["total_count"] == before - 1
        with pytest.raises(ValueError, match="forgotten"):
            asyncio.run(
                writer(service, Provider()).ingest(
                    root + ".late", [{"role": "user", "content": "late message"}], metadata={"is_final": True}
                )
            )
        with pytest.raises(ValueError):
            rpc(service, "memory_forget_mcp_session", {"session_id": "some-experiment"})
    finally:
        one.close()
        two.close()


def test_experience_kind_and_biology_separate_from_user_search():
    from tests.test_query_contract import Store, case

    store = Store([case(), {**case("skill"), "memory_type": "agent_skill"}])
    reply = spec.invoke(
        "recall_agent_experience",
        {
            "task": "charge edits",
            "kind": "skill",
            "context": {"protein": {"sequence": "ACDE", "target": "T", "protocol": "p"}},
        },
        store,
    )
    assert not reply["cases"] and len(reply["skills"]) == 1
    assert store.calls[-1]["sequence"] == "ACDE"
    for name, args in [
        ("search_memory", {"query": "q", "owner": "agent"}),
        ("recall_agent_experience", {"task": "q", "context": {"project_id": "other"}}),
        ("forget_session", {"session_id": "other"}),
        ("search_memory", {"query": "q", "top_k": 0}),
    ]:
        with pytest.raises(ValueError):
            spec.invoke(name, args, store)


def test_recorded_trajectory_uses_native_cases_and_forget_preserves_other_sources(client, service):
    from tests.test_native_memory_flow import trajectory

    conv = Conversation(client, provider=Provider(), model="fixture")
    try:
        messages = [{k: v for k, v in row.items() if k != "timestamp"} for row in trajectory()]
        result = conv.invoke("record_trajectory", {"messages": messages, "wait": True})
        assert result["status"] == "completed"
        cases = spec.invoke("list_memories", {"owner": "agent", "memory_type": "case"}, client)
        assert cases["total_count"] >= 1
        assert cases["memories"][0]["evidence_status"] == "reported_experience"
        recalls = spec.invoke("recall_agent_experience", {"task": "Debug recorded failure"}, client)
        assert recalls["cases"]
        hit = recalls["cases"][0]
        expanded = spec.invoke(
            "get_memory", {"owner": "agent", "memory_id": hit["id"], "version": hit["version"]}, client
        )
        assert expanded["status"] == "ok"
        assert not json.loads(expanded["content"]).get("data", {}).get("protein")
        conv.invoke("forget_session", {})
        assert spec.invoke("list_memories", {"owner": "agent", "memory_type": "case"}, client)["total_count"] == 0
        assert not spec.invoke("recall_agent_experience", {"task": "Debug recorded failure"}, client)["cases"]
    finally:
        conv.close()


@pytest.mark.asyncio
async def test_wire_lifecycle_and_disabled_profile(client, monkeypatch):
    from mcp.shared.memory import create_connected_server_and_client_session

    from protea.mcp import server

    conv = Conversation(client, provider=Provider(), model="fixture")
    monkeypatch.setattr(server, "store", client)
    monkeypatch.setattr(server, "conversation", conv)
    try:
        async with create_connected_server_and_client_session(server.app) as session:
            init = await session.initialize()
            assert "recall_agent_experience" in init.instructions
            tools = {t.name: t for t in (await session.list_tools()).tools}
            assert tools["forget_session"].annotations.destructiveHint
            saved = await session.call_tool("add_memory", {"user_message": "Use concise replies.", "wait": True})
            assert not saved.isError and saved.structuredContent["status"] == "completed"
            assert "BEGIN STORED MEMORY" in saved.content[0].text
            listed = await session.call_tool("list_memories", {})
            assert listed.structuredContent["total_count"] == 1
            forgotten = await session.call_tool("forget_session", {})
            assert forgotten.structuredContent["status"] == "forgotten"
            spec.set_profile("read_only")
            forbidden = await session.call_tool("add_memory", {"user_message": "do not save"})
            assert forbidden.isError
            assert "add_memory" not in {t.name for t in (await session.list_tools()).tools}
    finally:
        conv.close()


def test_forget_requires_native_writer_on_http(service):
    from threading import Thread

    from protea.server import http_server

    server = http_server(service, "r" * 32, 0, writer_token="w" * 32)
    thread = Thread(target=server.serve_forever)
    thread.start()
    try:
        client = ProteaClient(f"http://127.0.0.1:{server.server_port}", "r" * 32, "p", "a", user_id="u")
        with pytest.raises(Exception):
            client.call("memory_forget_mcp_session", session_id="mcp-" + "0" * 32)
        assert not service.extracted._forgotten_sessions
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_encoded_scientific_envelope_and_credentials_are_not_promoted():
    for content in [
        '{"protein_\\u0061rtifacts": {"schema": "fake"}}',
        '{"headers": {"Authorization": "Bearer abcdefghijklmnop"}}',
        '{"api_key": "not-a-public-reference"}',
    ]:
        with pytest.raises(ValueError):
            normalize_messages([{"role": "user", "content": content}])


def test_writes_without_configuration_fail_before_ingestion(client):
    conv = Conversation(client)
    try:
        with pytest.raises(ValueError, match="writer"):
            conv.invoke("add_memory", {"user_message": "Use concise replies."})
        assert not conv._pending
    finally:
        conv.close()


@pytest.mark.parametrize("result", [{"status": "running_or_interrupted"}, {"status": "failed"}, {}, None])
def test_receipt_never_promotes_unconfirmed_extraction(result):
    from concurrent.futures import Future

    future = Future()
    future.set_result(result)
    receipt = Conversation._receipt("write-test", future)
    assert receipt["status"] in {"failed", "unresolved"}
    assert "product_count" not in receipt


def test_receipt_accepts_completed_zero_products():
    from concurrent.futures import Future

    future = Future()
    future.set_result({"status": "completed", "records": []})
    receipt = Conversation._receipt("write-test", future)
    assert receipt["status"] == "completed"
    assert receipt["product_count"] == 0


@pytest.mark.parametrize(
    "args,owner,kind",
    [
        ({}, "user", "episode"),
        ({"owner": "agent"}, "agent", "agent_case"),
        ({"owner": "agent", "memory_type": "skill"}, "agent", "agent_skill"),
        ({"owner": "agent", "memory_type": "profile"}, "agent", "agent_profile"),
    ],
)
def test_list_owner_defaults(args, owner, kind):
    class Store:
        def memory_call(self, operation, **kwargs):
            assert operation == "memory_list"
            assert kwargs["owner"] == owner
            assert kwargs["memory_type"] == kind
            return {"memories": [], "total_count": 0}

    assert spec.invoke("list_memories", args, Store())["memories"] == []
    assert "default" not in spec.TOOL_SPECS["list_memories"].parameters["properties"]["memory_type"]


@pytest.mark.asyncio
async def test_owner_error_is_actionable_without_leaking_server_errors(monkeypatch):
    from protea.mcp import server
    from protea.mcp.operations import MemoryOwnerTypeError

    monkeypatch.setattr(server, "conversation", None)

    async def invalid(*args):
        raise MemoryOwnerTypeError("private exception details")

    monkeypatch.setattr(server, "invoke", invalid)
    result = await server.call_tool("list_memories", {"owner": "agent", "memory_type": "episode"})
    assert result.isError
    assert result.structuredContent["error_code"] == "MEMORY_OWNER_TYPE_MISMATCH"
    assert "owner=agent" in result.content[0].text
    assert "private" not in result.model_dump_json()

    async def secret(*args):
        raise RuntimeError("private credential")

    monkeypatch.setattr(server, "invoke", secret)
    result = await server.call_tool("list_memories", {})
    assert "private" not in result.model_dump_json()


def test_explicit_owner_type_mismatch_is_not_silently_rewritten():
    from protea.mcp.operations import MemoryOwnerTypeError

    with pytest.raises(MemoryOwnerTypeError):
        spec.invoke("list_memories", {"owner": "agent", "memory_type": "episode"}, object())
