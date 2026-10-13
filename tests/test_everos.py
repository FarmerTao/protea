import json

import pytest

from protein_memory import EverOSError, MemoryStore
from protein_memory.harness import design_payload


def store(tmp_path, server, **kwargs):
    return MemoryStore(tmp_path / "evidence.db", scope="project-a", base_url=server["url"], **kwargs)


def test_lossless_roundtrip_and_native_fields(tmp_path, everos_server):
    m = store(tmp_path, everos_server)
    fields = dict(
        target="T-A",
        conditions={"assay": "BLI", "pH": 7},
        outcome={"binding": None},
        sources=["run:result.json"],
        metadata={"tool_result": {"arbitrary": [1, 2]}},
    )
    record = m.remember("expression failed", **fields)
    m.remember("expression failed", **fields)
    assert [op for op, _ in everos_server["requests"]].count("add") == 1
    restarted = store(tmp_path, everos_server)
    hit = restarted.recall("expression", target="T-A", conditions={"assay": "BLI"})[0]
    assert hit["id"] == record["id"] and hit["outcome"]["binding"] is None
    assert hit["everos"]["approach"] == "original approach"
    assert hit["everos"]["quality_score"] == 0.2
    assert restarted.get(hit["id"])["metadata"] == fields["metadata"]
    assert hit["retrieval"]["complete_filtered_recall"] is False
    assert restarted.recall("expression", conditions={"pH": True}) == []
    assert restarted.recall("expression", target="T-B") == []


def test_pending_retry_resumes_flush_and_readiness_is_separate(tmp_path, everos_server):
    m = store(tmp_path, everos_server)
    everos_server["fail"] = "flush"
    with pytest.raises(EverOSError, match="delivery=added"):
        m.remember("failure", sources=["run:1"])
    assert m.status()["delivery_counts"] == {"added": 1}
    everos_server["fail"] = None
    result = m.sync()[0]
    assert result["delivery"] == "submitted" and result["indexed"] == "not_checked"
    assert [op for op, _ in everos_server["requests"]].count("add") == 1
    everos_server["indexed"] = False
    assert m.status(result["id"])["record"]["indexed"] is False
    everos_server["indexed"] = True
    assert m.status(result["id"])["record"]["indexed"] is True


def test_no_silent_fallback_and_explicit_method(tmp_path, everos_server):
    m = store(tmp_path, everos_server, method="hybrid")
    m.remember("binding")
    everos_server["fail"] = "search"
    with pytest.raises(EverOSError, match="no local text fallback"):
        m.recall("binding")
    op, body = everos_server["requests"][-1]
    assert op == "search" and body["method"] == "hybrid" and body["top_k"] == 100
    with pytest.raises(ValueError, match="isolated"):
        m.recall("binding", before="2000-01-01T00:00:00Z")


def test_legacy_skills_preserved_and_not_given_invented_conditions(tmp_path, everos_server):
    m = store(tmp_path, everos_server)
    native = {
        **m.identity,
        "id": "old-skill",
        "name": "design-method",
        "content": "A" * 1800,
        "description": "legacy skill",
        "confidence": 0.4,
        "maturity_score": 0.2,
        "source_case_ids": ["old-case"],
        "score": 0.8,
    }
    everos_server["skills"] = [native]
    hit = m.recall("design")[0]
    assert hit["kind"] == "skill" and hit["evidence_status"] == "legacy_unlinked"
    assert hit["sources"] == [] and hit["truncated"]
    assert m.get(hit["id"])["everos"] == native
    assert m.recall("design", conditions={"assay": "BLI"}) == []
    other = MemoryStore(m.path, scope="other", base_url=everos_server["url"])
    with pytest.raises(KeyError):
        other.get(hit["id"])
    native["project_id"] = "wrong-project"
    with pytest.raises(EverOSError, match="outside"):
        m.recall("design")


def test_design_case_fields_extracted_without_guessing():
    case = {
        "memory_schema": "protein_design_case_v2",
        "identity": {"target": "T-A", "construct_id": "v1"},
        "conditions": {"assay": "BLI"},
        "outcome": {"status": "failed", "binding": None},
        "evidence": {"artifact": "result.json"},
        "lesson": {"summary": "failure"},
    }
    messages = [{"role": "toolResult", "content": [{"type": "text", "text": json.dumps(case)}]}]
    payload = design_payload(messages, {"target": "T-A"}, "session")
    assert payload["conditions"] == {"construct_id": "v1", "assay": "BLI"}
    assert payload["outcome"] == case["outcome"]
    assert payload["metadata"]["design_case"] == case
    assert payload["metadata"]["messages"] == messages
    with pytest.raises(ValueError, match="Conflicting"):
        design_payload(messages, {"conditions": {"assay": "SPR"}}, "session")


def test_explicit_protein_index_is_not_everos_text(tmp_path, everos_server):
    m = store(tmp_path, everos_server)
    r = m.remember("sequence evidence", sequence="ACDE", embedding=[1, 0], embedding_model="test-v1")
    hits = m.recall(mode="sequence", embedding=[1, 0], embedding_model="test-v1")
    assert hits[0]["id"] == r["id"] and hits[0]["backend"] == "protein_index"
    assert all(op != "search" for op, _ in everos_server["requests"])


def test_short_observation_can_recall_through_everos_episode(tmp_path, everos_server):
    m = store(tmp_path, everos_server)
    r = m.remember("expression failed", target="T-A", conditions={"assay": "BLI"})
    everos_server["rows"].clear()  # Model's case gate skipped this short trajectory.
    assert m.status(r["id"])["record"]["indexed"] is True
    hits = m.recall("expression", target="T-A", conditions={"assay": "BLI"})
    assert len(hits) == 1 and hits[0]["kind"] == "episode"
    assert hits[0]["id"] == r["id"] and hits[0]["metric"] == "everos_rank_fusion"


def test_actual_host_tool_rounds_are_not_invented(tmp_path, everos_server):
    m = store(tmp_path, everos_server)
    messages = [
        {"role": "user", "content": "Design a binder"},
        {
            "role": "assistant",
            "content": [{"type": "toolCall", "id": "call1", "name": "evaluate", "arguments": {"x": 1}}],
        },
        {"role": "toolResult", "toolCallId": "call1", "content": [{"type": "text", "text": "failed"}]},
    ]
    converted = m._trajectory(messages, 1000)
    assert len(converted) == 3
    assert converted[1]["tool_calls"][0]["function"]["name"] == "evaluate"
    assert converted[2]["tool_call_id"] == "call1"
    assert converted[0]["sender_id"] == m.evidence_owner


def test_sync_recovers_evidence_without_delivery_row(tmp_path, everos_server):
    m = store(tmp_path, everos_server)
    r = m.evidence.remember("saved before a simulated process crash")
    assert m.get(r["id"])["everos_sync"]["delivery"] == "not_submitted"
    assert m.sync()[0]["delivery"] == "submitted"
    assert m.recall("crash")[0]["id"] == r["id"]
