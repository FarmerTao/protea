import asyncio
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from test_evolution import EVAL

from protein_memory import AgentTools
from protein_memory.agent_tools import OPERATIONS
from protein_memory.harness import HarnessBackend

pytest_plugins = ["test_everos_extension"]


def test_contract_and_generic_adapter(native):
    connect, http = native
    registry = AgentTools(connect())
    definitions = registry.definitions()
    assert {d["function"]["name"] for d in definitions} == {"memory_" + op for op in OPERATIONS}
    response = http.get("/api/v2/memory/protein/capabilities")
    assert response.status_code == 200
    assert response.json()["data"]["tools"] == definitions
    evolve_schema = next(d["function"]["parameters"] for d in definitions if d["function"]["name"] == "memory_evolve")
    assert "evaluation" in evolve_schema["properties"]["data"]["anyOf"][0]["required"]
    assert (
        registry.call("memory_consult", dict(target="T", conditions={}, evaluation=EVAL, intervention="other"))[
            "evidence_status"
        ]
        == "unknown"
    )
    with pytest.raises(ValueError):
        registry.call("memory_status", {"project_id": "escape"})
    with pytest.raises(ValueError):
        registry.call("memory_evolve", {"action": "consolidate", "data": {"action": "observe"}})
    with pytest.raises(ValueError):
        registry.call("__dict__", {})
    assert asyncio.run(registry.acall("memory_evolve", {"action": "consolidate", "data": {}})) == {"updates": []}


def test_harness_structured_feedback(native):
    connect, _ = native
    backend = HarnessBackend(
        "unused", user_id="u", agent_id="a", project_id="p", store_factory=lambda *a, **k: connect()
    )

    async def run():
        assert not (await backend.feedback({"tool": "foldseek"}))["accepted"]
        receipt = await backend.consult(target="T", conditions={}, evaluation=EVAL, intervention="other")
        await backend.observe(
            run_id="r", target="T", conditions={}, evaluation=EVAL, scores={"score": 0.5}, experiment_group="g"
        )
        result = await backend.feedback(
            {
                "schema": "protein_memory_feedback_v1",
                "consult_id": receipt["consult_id"],
                "run_id": "r",
                "decisions": {},
            }
        )
        assert result["recorded"]

    asyncio.run(run())


def test_native_mcp_subprocess_new_tools(native):
    pytest.importorskip("mcp")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    _, http = native

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            response = http.post(self.path, json=body)
            self.send_response(response.status_code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(response.content)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    async def run():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "protein_memory", "--scope", "p", "--agent-id", "a", "mcp"],
            env={
                **os.environ,
                "PROTEIN_MEMORY_BACKEND": "native",
                "PROTEIN_MEMORY_EVEROS_URL": f"http://127.0.0.1:{server.server_port}",
            },
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                assert {t.name for t in (await session.list_tools()).tools} == {"memory_" + op for op in OPERATIONS}
                resource = await session.read_resource("protein-memory://contract")
                assert '"api_version":"1.0"' in resource.contents[0].text
                result = await session.call_tool("memory_evolve", {"action": "consolidate", "data": {}})
                assert not result.isError
                assert json.loads(result.content[0].text) == {"updates": []}
                result = await session.call_tool(
                    "memory_consult", {"target": "T", "conditions": {}, "intervention": "other", "evaluation": EVAL,
                                       "retrieval": {"mode": "sequence", "sequence": "ACDE"},
                                       "design_context": "Same target only"}
                )
                assert not result.isError
                assert json.loads(result.content[0].text)["evidence_status"] == "unknown"
                result = await session.call_tool("memory_export_skill", {"memory_id": "nonexistent"})
                assert result.isError

    try:
        asyncio.run(run())
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_protein_consult_contract_http_and_harness(native, tmp_path):
    connect, http = native
    args = dict(target="T", conditions={}, evaluation=EVAL, intervention="adjust_loop",
                retrieval={"mode": "sequence", "embedding": [1, 0], "embedding_model": "synthetic:test"},
                design_context="Same-target loop adjustment")
    registry = AgentTools(connect())
    result = registry.call("memory_consult", args)
    assert result["retrieval"]["mode"] == "sequence"
    assert result["design_context"] == args["design_context"]
    assert result["items"] == []
    backend = HarnessBackend("unused", user_id="u", agent_id="a", store_factory=lambda *a, **k: connect())
    assert asyncio.run(backend.consult(**args))["retrieval"]["mode"] == "sequence"
    outside = tmp_path / "outside.pdb"
    outside.write_text("synthetic")
    response = http.post("/api/v2/memory/protein/consult", json={
        "project_id": "p", "agent_id": "a", "app_id": "protein-design",
        "payload": args | {"retrieval": {"mode": "structure", "structure_path": str(outside)}}})
    assert response.status_code == 422
    assert "invalid protein-memory request" in response.text
