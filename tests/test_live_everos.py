"""Opt-in real service test: synthetic evidence, isolated owner/app/project, no mocked extraction."""

import json
import os
import time
import uuid
from pathlib import Path

import pytest

from protein_memory import MemoryStore


@pytest.mark.skipif(not os.environ.get("PROTEIN_MEMORY_LIVE_URL"), reason="Set PROTEIN_MEMORY_LIVE_URL for real EverOS")
def test_short_observation_without_fabricated_tool_calls(tmp_path):
    output = Path(os.environ.get("PROTEIN_MEMORY_LIVE_OUTPUT", str(tmp_path)))
    output.mkdir(parents=True, exist_ok=True)
    project = "smoke-" + uuid.uuid4().hex[:16]
    memory = MemoryStore(
        output / "evidence.db",
        scope=project,
        base_url=os.environ["PROTEIN_MEMORY_LIVE_URL"],
        api_key=os.environ.get("PROTEIN_MEMORY_EVEROS_API_KEY"),
        agent_id="protein-memory-live-test",
        app_id="protein-memory-live-test",
        timeout=180,
    )
    report = {"synthetic": True, "project_id": project, "fabricated_tool_calls": 0, "status": "running"}
    start = time.monotonic()
    try:
        record = memory.remember(
            "Protein binder expression failed. Binding was not tested; do not infer a negative binding result.",
            target="T-A",
            conditions={"assay": "BLI"},
            outcome={"status": "expression_failed", "binding": None},
            sources=["synthetic://everos-live-smoke/result.json"],
        )
        report["record_id"] = record["id"]
        report["ingest_seconds"] = time.monotonic() - start
        deadline = time.monotonic() + 240
        while True:
            state = memory.status(record["id"])
            report["readiness"] = state["record"]
            if state["record"]["indexed"]:
                break
            if time.monotonic() > deadline:
                pytest.fail("Real EverOS extraction/indexing did not produce a case or episode")
            time.sleep(2)
        hits = memory.recall("protein binder expression binding", target="T-A", conditions={"assay": "BLI"})
        report["hits"] = hits
        assert any(h["id"] == record["id"] and h["outcome"]["binding"] is None for h in hits)
        assert memory.recall("protein binder", target="T-A", conditions={"assay": "SPR"}) == []
        memory.checkpoint(
            "live-task",
            {
                "goal": "Assess binder evidence",
                "constraints": ["BLI only"],
                "progress": "Expression failed",
                "next_step": "Investigate expression",
                "evidence_ids": [record["id"]],
            },
            expected_revision=0,
        )
        packed = memory.context("protein binder expression", task_id="live-task", max_bytes=4000)
        assert len(packed.encode()) <= 4000
        assert json.loads(packed)["checkpoint"]["revision"] == 1
        memory.manage("retract", memory_id=record["id"], reason="Synthetic acceptance test: withdraw sample")
        after = memory.recall("protein binder expression binding", target="T-A", conditions={"assay": "BLI"})
        assert not after
        assert memory.get(record["id"])["governance"]["state"] == "retracted"
        assert memory.get(record["id"])["outcome"]["binding"] is None
        report["governance_checks"] = {
            "checkpoint_restore": True,
            "context_within_4000_bytes": True,
            "withdrawn_remote_episode_excluded": True,
            "original_evidence_preserved": True,
        }
        report["status"] = "passed"
    finally:
        if report["status"] != "passed":
            report["status"] = "failed"
        report["elapsed_seconds"] = time.monotonic() - start
        (output / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))
