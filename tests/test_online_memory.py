import asyncio
import json
from types import SimpleNamespace

import pytest

from tests.test_native_memory_flow import rpc, writer
from tests.test_native_memory_flow import service as service
from tests.test_unified_agent_case import ProteinProvider, messages, sequence_candidate


def test_closed_protein_event_publishes_before_session_end(service):
    event = messages([sequence_candidate()])[1:3]
    provider = ProteinProvider()
    result = asyncio.run(writer(service, provider).ingest("online", event, metadata={"memory_type": "design_case"}))
    assert result["status"] == "completed"
    assert len(rpc(service, "memory_records", dict(memory_type="agent_case"))) == 1
    assert len(rpc(service, "memory_records", dict(memory_type="agent_skill"))) > 0
    assert not rpc(service, "memory_session", dict(session_id="online"))["tail"]
    summary_call = next(kwargs for name, kwargs in provider.calls if name == "CaseSummary")
    assert set(json.loads(summary_call["messages"][1]["content"])) == {"protein_evidence"}
    calls = len(provider.calls)
    assert (
        asyncio.run(writer(service, provider).ingest("online", event, metadata={"memory_type": "design_case"}))
        == result
    )
    assert len(provider.calls) == calls


def test_incomplete_protein_event_waits_for_matching_result(service):
    event = messages([sequence_candidate()])[1:3]
    provider = ProteinProvider()
    asyncio.run(writer(service, provider).ingest("partial", event[:1], metadata={"memory_type": "design_case"}))
    assert not provider.calls
    assert not rpc(service, "memory_records", dict(memory_type="agent_case"))
    asyncio.run(writer(service, provider).ingest("partial", event[1:], metadata={"memory_type": "design_case"}))
    assert len(rpc(service, "memory_records", dict(memory_type="agent_case"))) == 1


def test_all_dream_phases_use_provider_compatible_transport(tmp_path, monkeypatch):
    _helpers = pytest.importorskip("opendde_harness.cli._helpers")

    from protein_memory.memory.trajectory_dream import NativeAgent

    class Provider:
        def __init__(self):
            self.calls = []

        async def chat(self, **kwargs):
            self.calls.append(kwargs)
            return SimpleNamespace(content="{}", tool_calls=[], finish_reason="stop", usage={}, truncated=False)

    provider = Provider()
    config = SimpleNamespace(agents=SimpleNamespace(defaults=SimpleNamespace(model="deepseek/test")))
    monkeypatch.setattr(_helpers, "load_runtime_config", lambda *args: config)
    monkeypatch.setattr(_helpers, "make_provider", lambda *args: provider)
    agent = NativeAgent(tmp_path / "calls.jsonl", max_tokens=16384)
    agent.runtime_config = "fixture"
    try:
        for phase, payload, contract in [
            ("replay_action", {"available_parents": ["root"]}, {"action": "continue", "parent_id": "root"}),
            ("evidence_audit", {}, {}),
            ("select", {"eligible_ids": ["incumbent"]}, {"candidate_id": "incumbent"}),
        ]:
            assert agent.ask(phase, payload, contract) == {}
    finally:
        agent.loop.close()
    assert len(provider.calls) == 3
    assert all(not c.get("tools") and "tool_choice" not in c and c["max_tokens"] == 16384 for c in provider.calls)
    rows = [json.loads(line) for line in (tmp_path / "calls.jsonl").read_text().splitlines()]
    assert len([r for r in rows if r["event"] == "request"]) == 3
    assert len([r for r in rows if r["event"] == "response"]) == 3


def test_summary_schema_excludes_cluster_ids_and_oversized_text():
    import pytest
    from pydantic import ValidationError

    from protein_memory.memory.agent.evidence_replies import case_summary_schema

    schema = case_summary_schema(["candidate-one"])
    valid = {key: {"text": "Observed evidence", "evidence_ids": ["candidate-one"]} for key in schema.model_fields}
    assert schema.model_validate(valid)
    invalid = {**valid, "outcomes": {"text": "Observed evidence", "evidence_ids": ["interface-cluster"]}}
    with pytest.raises(ValidationError):
        schema.model_validate(invalid)
    invalid["outcomes"] = {"text": "x" * 501, "evidence_ids": ["candidate-one"]}
    with pytest.raises(ValidationError):
        schema.model_validate(invalid)
