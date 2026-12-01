"""Regression tests for functional parity with embedded OpenDDE Harness integration."""

import asyncio
import copy
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from protea.memory.agent.evidence_replies import case_summary_schema
from protea.memory.extraction import MemoryWriter
from protea.server import LocalService
from tests.backend_fixtures import Fixture, make_backend

STAMP = 1_800_000_000_000


def _make_service(tmp_path):
    return LocalService(tmp_path / "memory", project="p", user_id="u", agent_id="a", embedder=Fixture())


def test_observation_record_batch_persists_atomically_and_requires_agent_owner(tmp_path):
    service = _make_service(tmp_path)
    try:
        rows = [
            dict(id="obs-batch-1", content="first", sequence="ACDE"),
            dict(id="obs-batch-2", content="second", sequence="FGHI"),
        ]
        with pytest.raises(ValueError, match="agent-scoped"):
            service.call(
                dict(
                    project="p",
                    owner_type="user",
                    owner_id="u",
                    operation="observation_record_batch",
                    arguments=dict(observations=rows),
                )
            )
        receipts = service.call(
            dict(
                project="p",
                owner_type="agent",
                owner_id="a",
                operation="observation_record_batch",
                arguments=dict(observations=rows),
            )
        )
        assert [r["id"] for r in receipts] == ["obs-batch-1", "obs-batch-2"]
        assert receipts[0]["record"]["sequence"] == "ACDE"
        assert receipts[1]["record"]["sequence"] == "FGHI"
        # Single-write path delegates cleanly through _put_batch.
        single = service.call(
            dict(
                project="p",
                owner_type="agent",
                owner_id="a",
                operation="observation_record",
                arguments=dict(observation=dict(id="obs-single-1", content="single")),
            )
        )
        assert single["id"] == "obs-single-1"
        assert service.memories["agent"].stats()["observation_count"] == 3
    finally:
        service.close()


def test_incomplete_case_needs_attention_clears_only_on_agent_case_repair(tmp_path):
    service = _make_service(tmp_path)
    try:
        store = service.extracted
        store._put("job", "original", {"id": "original", "request": {"session_id": "s"}})
        store._put(
            "commit",
            "original",
            {
                "id": "original",
                "generation": 1,
                "records": [],
                "diagnostics": {"case_decisions": [{"reason": "case_output_incomplete"}]},
            },
        )
        assert store.jobs()[0]["needs_attention"] is True
        for kind, expected in [("agent_skill", True), ("agent_case", False)]:
            store._put(
                "commit",
                "repair-" + kind,
                {
                    "id": "repair-" + kind,
                    "generation": 2,
                    "records": [{"memory_type": kind}],
                    "diagnostics": {"repair_of_job_id": "original"},
                },
            )
            store._commit_cache = None
            assert store.jobs()[0]["needs_attention"] is expected
    finally:
        service.close()


def test_case_summary_schema_allows_extended_bounds():
    schema = case_summary_schema({"parent_0", "child_1"})
    valid = schema.model_validate(
        {
            "problem": {"text": "p" * 260, "evidence_ids": ["parent_0"]},
            "actions": {"text": "a" * 220, "evidence_ids": ["child_1"]},
            "outcomes": {"text": "o" * 420, "evidence_ids": ["parent_0", "child_1"]},
            "structural_insight": {"text": "s" * 350, "evidence_ids": ["child_1"]},
            "design_advice": {"text": "d" * 350, "evidence_ids": ["child_1"]},
            "applicability": {"text": "k" * 240, "evidence_ids": ["parent_0"]},
            "limitations": {"text": "l" * 450, "evidence_ids": ["child_1"]},
        }
    )
    assert len(valid.outcomes.text) == 420
    assert len(valid.limitations.text) == 450
    with pytest.raises(ValidationError):
        schema.model_validate({**valid.model_dump(), "limitations": {"text": "l" * 501, "evidence_ids": ["child_1"]}})


def test_memory_writer_retry_and_repair_metadata_contracts(tmp_path):
    service = _make_service(tmp_path)
    try:
        recorded_requests = []

        async def rpc(op, args=None, *, owner="agent"):
            if op == "memory_begin":
                recorded_requests.append(copy.deepcopy(args["request"]))
            return service.call(
                dict(
                    project="p",
                    owner_type=owner,
                    owner_id="u" if owner == "user" else "a",
                    operation=op,
                    arguments=args or {},
                )
            )

        writer = MemoryWriter(
            rpc, user_id="u", agent_id="a", provider=SimpleNamespace(chat=AsyncMock()), model="fixture"
        )
        msg = [dict(role="user", content="No protein attachment here.", timestamp=STAMP)]

        with pytest.raises(ValueError, match="Protein attachment repair must be final"):
            asyncio.run(writer.ingest("s1", msg, metadata=dict(repair_of_job_id="job-1", is_final=False)))

        # Seed a committed original ingestion matching the exact session, messages, and scope.
        store = service.extracted
        store._put(
            "job",
            "orig-job",
            {
                "id": "orig-job",
                "request": {
                    "action": "ingest",
                    "session_id": "s1",
                    "messages": msg,
                    "scope": {"target": None, "protocol": None, "synthetic": False},
                },
            },
        )
        store._put(
            "commit",
            "orig-job",
            {
                "id": "orig-job",
                "session_id": "s1",
                "action": "ingest",
                "generation": 1,
                "records": [],
                "tail": [],
                "diagnostics": {"case_decisions": [{"reason": "case_output_incomplete"}]},
            },
        )
        store._commit_cache = None

        with pytest.raises(ValueError, match="No explicit chat protein attachments to repair"):
            asyncio.run(writer.ingest("s1", msg, metadata=dict(repair_of_job_id="orig-job", is_final=True)))
        assert recorded_requests[-1]["repair_of_job_id"] == "orig-job"

        with pytest.raises(ValueError, match="Retry requires the exact original ingestion"):
            asyncio.run(writer.ingest("s2", msg, metadata=dict(retry_of_job_id="missing-job", is_final=True)))
        assert recorded_requests[-1]["retry_of_job_id"] == "missing-job"
    finally:
        service.close()


def test_design_recording_batches_observations_and_warns_on_incomplete_case(tmp_path, monkeypatch, caplog):
    import protea.integrations.harness as h_mod

    monkeypatch.setattr(h_mod, "protocol_id", lambda cfg: "fixture")
    backend, _, _ = make_backend(tmp_path)
    backend.extract_conversation = AsyncMock(
        return_value={"id": "job-incomplete", "diagnostics": {"case_decisions": [{"reason": "case_output_incomplete"}]}}
    )
    saved = {}
    batch_calls = []

    def rpc(op, args=None, **kw):
        if op == "observation_get":
            return saved.get(args["id"])
        if op == "observation_record_batch":
            batch_calls.append(len(args["observations"]))
            out = []
            for obs in args["observations"]:
                saved[obs["id"]] = copy.deepcopy(obs)
                out.append(dict(id=obs["id"]))
            return out
        raise AssertionError(op)

    backend._rpc = rpc
    cfg = SimpleNamespace(
        target="IL6",
        minimize=True,
        objective_key="loss",
        design_type="antibody",
        hotspots=[],
        fixed_residues={},
        target_chain_ids=["A"],
        binder_chains=["D"],
    )
    candidates = [
        {"candidate_id": "seed-1", "sequence": "ACDE", "objective": 1.2},
        {"candidate_id": "seed-2", "sequence": "ACDF", "objective": 1.1},
    ]
    with caplog.at_level(logging.WARNING):
        receipts = asyncio.run(
            backend.record_cycle(
                task_id="task-1",
                cycle=0,
                config=cfg,
                parent=None,
                candidates=candidates,
                skill_id="mock",
            )
        )
    assert len(receipts) == 2
    assert batch_calls == [2]
    assert "AgentCase pending repair" in caplog.text


def test_harness_recall_skills_forwards_generic_only_and_name_metadata(tmp_path, monkeypatch):
    pytest.importorskip("opendde_harness")
    backend, _, _ = make_backend(tmp_path)
    captured = {}

    def rpc(op, args=None, *, owner="agent"):
        captured["op"] = op
        captured["args"] = args
        captured["owner"] = owner
        return [
            dict(
                case_id="skill-1",
                memory_type="agent_skill",
                content="body",
                score=0.9,
                record={"data": {"name": "Reader"}},
            )
        ]

    backend._rpc = rpc
    hits = asyncio.run(backend.recall_skills("query", agent_id="a", top_k=3))
    assert captured == dict(
        op="memory_search",
        owner="agent",
        args=dict(query="query", top_k=3, target=None, protocol=None, memory_type="agent_skill", generic_only=True),
    )
    assert len(hits) == 1
    assert hits[0].metadata["name"] == "Reader"
    with pytest.raises(ValueError, match="Agent mismatch"):
        asyncio.run(backend.recall_skills("query", agent_id="wrong", top_k=1))


def test_protein_scope_bounds_hash_lists_while_preserving_source_cases_and_clusters():
    from protea.memory.protein_case import MAX_APPLICABILITY_HASHES, protein_scope

    values = [
        dict(
            target="CCL24_EPI01",
            protocol="proto",
            source_case_ids=[f"case-{i}"],
            source_case_versions={f"case-{i}": f"v-{i}"},
            sequence_sha256=[f"seq-{i:04d}"],
            structure_sha256=[f"str-{i:04d}"],
            cluster_refs=["interface-stable-1"],
            conditions=[{"design_type": "antibody"}],
        )
        for i in range(95)
    ]
    bound = protein_scope(values)
    assert len(bound["source_case_ids"]) == 95
    assert bound["cluster_refs"] == ["interface-stable-1"]
    assert len(bound["sequence_sha256"]) == MAX_APPLICABILITY_HASHES
    assert len(bound["structure_sha256"]) == MAX_APPLICABILITY_HASHES
    incremental = protein_scope([protein_scope(values[:70]), protein_scope(values[70:])])
    assert incremental == bound
    assert protein_scope(list(reversed(values))) == bound
