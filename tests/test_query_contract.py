import asyncio
import copy
import json

import pytest

from protea.integrations.query_policy import RPCQueryStore, design_evidence
from protea.mcp import spec
from protea.query import get_evidence, search_history
from tests.test_native_memory_flow import rpc, service  # noqa: F401
from tests.test_unified_agent_case import ingest, sequence_candidate


class Store:
    def __init__(self, rows):
        self.rows = {r["logical_id"]: r for r in rows}
        self.calls = []

    def recall(self, **kwargs):
        self.calls.append(kwargs)
        return [
            dict(
                case_id=r["logical_id"],
                record=r,
                memory_type=r["memory_type"],
                content="observed edits " * 200,
                score=0.5,
                matches=[dict(lane="text", score=0.5)],
            )
            for r in self.rows.values()
        ]

    def search_memory(self, *, owner, memory_type, query, top_k, generic_only=False):
        assert owner == "agent"
        return [h for h in self.recall(query=query) if h["memory_type"] == memory_type][:top_k]

    def get(self, memory_id):
        return self.rows.get(memory_id) or next((r for r in self.rows.values() if r["id"] == memory_id), None)

    def get_memory(self, *, owner, memory_id):
        assert owner == "agent"
        return self.get(memory_id)


def case(ident="case", **kwargs):
    return dict(
        id=ident + "-v1",
        logical_id=ident,
        memory_type="agent_case",
        protocol="p",
        data={"task_intent": "Compare edits", "approach": "Observe", "key_insight": "Uncertain"},
        **kwargs,
    )


def test_mcp_and_sdk_share_contract_and_nested_context():
    store = Store([case()])
    args = dict(
        query="What failed?",
        context={"target": "T", "protocol": "p", "sequence": ["ACDE", "EVQL"]},
        filters={"gate_passed": False},
        budget={"top_k": 2},
    )
    reply = spec.invoke(
        "recall_agent_experience",
        dict(task=args["query"], context={"protein": args["context"]}, filters=args["filters"], top_k=2),
        store,
    )
    assert reply["cases"][0]["id"] == search_history(store, **args)["results"][0]["id"]
    assert store.calls[-1]["case_filters"] == {"gate_passed": False}
    assert store.calls[-1]["mode"] == "multi_modal"
    assert store.calls[-1]["sequence"] == ["ACDE", "EVQL"]
    assert search_history(store, **args)["results"][0]["version"] == "case-v1"
    with pytest.raises(ValueError, match="Conflicting"):
        search_history(store, **args, target="other")
    with pytest.raises(ValueError):
        search_history(store, query=" ", context={})


def test_budget_deduplication_and_versions():
    store = Store([case(str(i)) for i in range(8)])
    reply = search_history(store, query="edits", budget={"max_chars": 2000})
    assert len(json.dumps(reply, ensure_ascii=False, sort_keys=True)) <= 2000
    assert reply["truncated"]
    first = reply["results"][0]
    pages, offset = [], 0
    while True:
        page = get_evidence(store, memory_id=first["id"], version=first["version"], offset=offset, max_chars=256)
        pages.append(page["content"])
        if page["next_offset"] is None:
            break
        offset = page["next_offset"]
    assert json.loads("".join(pages)) == store.get(first["id"])
    store.rows[first["id"]]["id"] = "replacement"
    assert get_evidence(store, memory_id=first["id"], version=first["version"])["status"] == "version_changed"
    store.rows[first["id"]]["retired"] = True
    assert get_evidence(store, memory_id=first["id"])["status"] == "retired"


def test_structure_reference_resolves_server_owned_record():
    row = case()
    row["data"]["protein"] = {
        "candidates": [
            {
                "candidate_id": "c",
                "structure_path": "/archive/verified.cif",
                "chain_roles": {"D": "binder", "A": "target"},
            }
        ]
    }
    store = Store([row])
    args = dict(
        query="interface edits",
        context={"structure_ref": {"memory_id": "case", "version": "case-v1", "candidate_id": "c"}},
    )
    search_history(store, **args)
    assert store.calls[-1]["structure_path"] == "/archive/verified.cif"
    args["context"]["structure_ref"]["version"] = "stale"
    with pytest.raises(ValueError, match="changed"):
        search_history(store, **args)


def test_filters_apply_before_top_k_and_to_one_candidate(service):  # noqa: F811
    positive = sequence_candidate("good")
    positive["evaluation"] = dict(objective=1.0, parent_objective=2.0, direction="lower", gate_passed=True)
    negative = sequence_candidate("bad")
    negative["evaluation"] = dict(objective=3.0, parent_objective=2.0, direction="lower", gate_passed=False)
    ingest(service, [positive], session="positive")
    ingest(service, [negative], session="negative")
    store = RPCQueryStore(lambda op, args: rpc(service, op, args))
    reply = search_history(
        store, query="protein candidates", filters={"outcome": "worsened", "gate_passed": False}, budget={"top_k": 1}
    )
    cases = [h for h in reply["results"] if h["type"] == "case"]
    assert len(cases) == 1
    row = store.get(cases[0]["id"])
    assert row["data"]["protein"]["candidates"][0]["candidate_id"] == "bad"
    assert (
        search_history(store, query="protein candidates", filters={"candidate_id": "good", "gate_passed": False})[
            "status"
        ]
        == "empty"
    )
    # Two different candidates must not jointly satisfy a conjunction of filters.
    ingest(service, [positive, negative], session="mixed")
    assert (
        search_history(store, query="protein candidates", filters={"candidate_id": "good", "gate_passed": False})[
            "status"
        ]
        == "empty"
    )


def test_fixed_policy_records_cases_once_and_distinguishes_failure(service):  # noqa: F811
    ingest(service, [sequence_candidate()], session="case")
    store = RPCQueryStore(lambda op, args: rpc(service, op, args))
    result = design_evidence(store, context={"target": "T", "protocol": "p"}, state={"parent_id": "c"})
    assert len(result["queries"]) == 2
    assert len(result["evidence"]) == len({r["id"] for r in result["evidence"]})
    assert result["status"] == "ok"
    assert len(result["prompt"]) <= 12000
    assert all(r["version"] for r in result["evidence"])
    assert "Recorded candidate comparisons" in result["prompt"]
    broken = Store([])

    def fail(**kwargs):
        raise RuntimeError("down")

    broken.recall = fail
    assert design_evidence(broken, context={"target": "T", "protocol": "p"}, state={})["status"] == "unavailable"
    assert design_evidence(Store([]), context={"target": "T", "protocol": "p"}, state={})["status"] == "empty"


def test_generic_event_recording_preserves_real_tool_evidence():
    from protea.integrations.events import record_experiment_event

    class Client:
        async def extract_conversation(self, session_id, messages, **kwargs):
            return {"session_id": session_id, "messages": messages, **kwargs}

    event = dict(
        event_id="e",
        experiment_id="run",
        timestamp=1800000000000,
        tool_name="fold",
        inputs={},
        target="T",
        protocol="p",
        conditions={},
        candidates=[
            {
                "candidate_id": "c",
                "role": "evaluated",
                "sequences": {"D": "EVQL"},
                "evaluation": {"objective": 1.2, "gate_passed": False},
            }
        ],
    )
    result = asyncio.run(record_experiment_event(Client(), event, provider=object(), model="test"))
    retry = asyncio.run(record_experiment_event(Client(), event, provider=object(), model="test"))
    assert result["session_id"] == retry["session_id"]
    assert json.loads(result["messages"][2]["content"])["protein_artifacts"]["candidates"] == event["candidates"]
    invalid = copy.deepcopy(event)
    invalid["candidates"][0]["evaluation"]["objective"] = float("nan")
    with pytest.raises(ValueError):
        asyncio.run(record_experiment_event(Client(), invalid, provider=object(), model="test"))


@pytest.mark.asyncio
async def test_mcp_wire_initialization_and_paginated_tools(monkeypatch):
    from mcp.shared.memory import create_connected_server_and_client_session

    from protea.mcp import server

    monkeypatch.setattr(server, "store", Store([case()]))
    async with create_connected_server_and_client_session(server.app) as session:
        initialized = await session.initialize()
        assert "concrete decision" in initialized.instructions
        tools = await session.list_tools()
        assert {t.name for t in tools.tools} == set(spec.CORE_TOOLS)
        response = await session.call_tool("recall_agent_experience", {"task": "edits"})
        assert not response.isError
        hit = response.structuredContent["cases"][0]
        read = await session.call_tool(
            "get_memory", {"memory_id": hit["id"], "version": hit["version"], "owner": "agent"}
        )
        assert read.structuredContent["status"] == "ok"
        invalid = await session.call_tool("recall_agent_experience", {"task": "x", "context": {"project_id": "other"}})
        assert invalid.isError


def test_immutable_experiment_retry_rejects_changed_payload(service):  # noqa: F811
    from protea.integrations.events import record_experiment_event
    from tests.test_native_memory_flow import writer
    from tests.test_unified_agent_case import ProteinProvider

    class Client:
        async def extract_conversation(self, session_id, messages, *, provider, model, metadata):
            return await writer(service, provider).ingest(session_id, messages, metadata=metadata)

    provider = ProteinProvider()
    event = dict(
        event_id="e",
        experiment_id="run",
        timestamp=1800000000000,
        tool_name="fold",
        inputs={},
        target="T",
        protocol="p",
        conditions={},
        candidates=[
            {
                "candidate_id": "c",
                "role": "evaluated",
                "sequences": {"D": "EVQL"},
                "evaluation": {"objective": 1.2, "gate_passed": False},
            }
        ],
    )
    first = asyncio.run(record_experiment_event(Client(), event, provider=provider, model="fixture"))
    calls = len(provider.calls)
    again = asyncio.run(record_experiment_event(Client(), event, provider=provider, model="fixture"))
    assert first == again
    assert len(provider.calls) == calls
    event["candidates"][0]["evaluation"]["objective"] = 3.0
    with pytest.raises(ValueError, match="changed on retry"):
        asyncio.run(record_experiment_event(Client(), event, provider=provider, model="fixture"))


def test_python_sdk_queries_real_http_service(service):  # noqa: F811
    from threading import Thread

    from protea.client import ProteaClient
    from protea.server import http_server

    ingest(service, [sequence_candidate()], session="http-case")
    token = "query-test-" * 5
    server = http_server(service, token, 0)
    thread = Thread(target=server.serve_forever)
    thread.start()
    try:
        client = ProteaClient(f"http://127.0.0.1:{server.server_port}", token, "p", "a")
        result = client.search_history(
            query="protein candidates", context={"target": "T", "protocol": "p"}, filters={"gate_passed": False}
        )
        assert result["status"] == "ok"
        hit = result["results"][0]
        assert client.get_evidence(memory_id=hit["id"], version=hit["version"])["status"] == "ok"
        with pytest.raises(ValueError, match="version"):
            client.get_evidence(memory_id=hit["id"], offset=10)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


@pytest.mark.asyncio
async def test_process_bound_mcp_identity_cannot_bind_public_http():
    from protea.mcp.server import run

    with pytest.raises(ValueError, match="loopback"):
        await run(transport="streamable-http", host="0.0.0.0")
