import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def configure_everos(monkeypatch, everos_server):
    monkeypatch.setenv("PROTEIN_MEMORY_BACKEND", "legacy")
    monkeypatch.setenv("PROTEIN_MEMORY_EVEROS_URL", everos_server["url"])
    monkeypatch.setenv("PROTEIN_MEMORY_APP_ID", "protein-design")


def test_cli_roundtrip_and_errors(tmp_path):
    command = [sys.executable, "-m", "protein_memory", "--db", str(tmp_path / "memory.db"), "--scope", "test"]

    def call(op, data):
        return subprocess.run(command + [op], input=json.dumps(data), text=True, capture_output=True)

    write = call("remember", {"content": "expression failure", "outcome": {"status": "failed"}})
    assert write.returncode == 0, write.stderr
    record = json.loads(write.stdout)
    hits = call("recall", {"query": "expression"})
    assert json.loads(hits.stdout)[0]["id"] == record["id"]
    assert json.loads(call("get", {"memory_id": record["id"]}).stdout) == record
    error = call("recall", {"mode": "bad"})
    assert error.returncode != 0 and "error" in json.loads(error.stderr)
    assert error.stdout == ""


def test_mcp_real_stdio_roundtrip(tmp_path):
    pytest.importorskip("mcp")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def run():
        params = StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "protein_memory",
                "--db",
                str(tmp_path / "mcp.db"),
                "--scope",
                "mcp-test",
                "mcp",
            ],
            env={**os.environ},
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                names = {t.name for t in (await session.list_tools()).tools}
                assert names == {
                    "memory_remember",
                    "memory_recall",
                    "memory_get",
                    "memory_sync",
                    "memory_status",
                    "memory_manage",
                    "memory_checkpoint",
                    "memory_context",
                    "memory_maintain",
                    "memory_evolve",
                    "memory_consult",
                    "memory_export_skill",
                }
                result = await session.call_tool(
                    "memory_remember",
                    {
                        "content": "expression failed",
                        "sources": ["run:1"],
                        "conditions": {"assay": "BLI"},
                    },
                )
                assert not result.isError
                item = json.loads(result.content[0].text)
                found = await session.call_tool("memory_recall", {"query": "expression"})
                assert not found.isError and item["id"] in str(found.content)
                full = await session.call_tool("memory_get", {"memory_id": item["id"]})
                assert not full.isError and "BLI" in str(full.content)
                saved = await session.call_tool(
                    "memory_checkpoint",
                    {
                        "task_id": "mcp-task",
                        "expected_revision": 0,
                        "state": {
                            "goal": "Review expression",
                            "constraints": ["BLI"],
                            "progress": "Observed failure",
                            "next_step": "Review evidence",
                            "evidence_ids": [item["id"]],
                        },
                    },
                )
                assert not saved.isError
                packed = await session.call_tool("memory_context", {"task_id": "mcp-task", "max_bytes": 2000})
                assert not packed.isError and "Review expression" in str(packed.content)
                withdrawn = await session.call_tool(
                    "memory_manage",
                    {
                        "action": "retract",
                        "data": {"memory_id": item["id"], "reason": "Synthetic withdrawal"},
                    },
                )
                assert not withdrawn.isError
                after = await session.call_tool("memory_recall", {"query": "expression"})
                assert not after.isError and item["id"] not in str(after.content)
                swept = await session.call_tool("memory_maintain", {})
                assert not swept.isError
                missing = await session.call_tool("memory_get", {"memory_id": "missing"})
                assert missing.isError

    asyncio.run(asyncio.wait_for(run(), timeout=30))


def test_harness_domain_roundtrip_and_plugin_discovery(tmp_path):
    pytest.importorskip("opendde_harness")
    from opendde_harness.memory_engine.backend import MemoryBackend
    from opendde_harness.plugin.bootstrap import assemble_plugin_registry
    from opendde_harness.plugin.protein_design.core.memory import DesignMemory

    from protein_memory.harness import HarnessBackend

    backend = HarnessBackend(tmp_path / "harness.db", user_id="u", agent_id="a")
    assert isinstance(backend, MemoryBackend)
    registry = assemble_plugin_registry(
        project_dir=Path(__file__).parents[1] / "integrations/harness", entry_points_group=None
    )
    assert "protein-memory" in registry.activated_ids()

    async def run():
        await backend.start()
        design = DesignMemory(backend, agent_id="a")
        case = {
            "memory_schema": "protein_design_case_v2",
            "evidence": {"artifact": "original.json"},
            "lesson": {"summary": "expression failed"},
            "outcome": {"status": "failed"},
        }
        assert await design.record("run-1", 1, "T1", case, ["expression failed"])
        hits = await design.retrieve("T1", "expression")
        assert hits and "harness:session:run-1" in hits[0]
        assert await design.retrieve("T2", "expression") == []
        recalled = await backend.recall_scoped(
            "expression", agent_id="a", top_k=5, app_id="protein-design", project_id="T1"
        )
        assert "original.json" in json.dumps(recalled[0].metadata["record"])
        assert await backend.recall("expression", user_id="other") == []
        assert await backend.recall("expression", user_id="u", agent_id="a") == []
        assert await design.retrieve_skills("T1", "expression") == []
        await backend.stop()

    asyncio.run(run())
