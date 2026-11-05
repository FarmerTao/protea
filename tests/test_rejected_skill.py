import asyncio
import json

import pytest

from tests.test_native_memory_flow import rpc, writer
from tests.test_native_memory_flow import service as service
from tests.test_unified_agent_case import ProteinProvider, messages, sequence_candidate


def review(kw, *, malformed=False, reject_case=False):
    payload = json.loads(kw["messages"][1]["content"])
    skill = payload["statements"][0]["id"] == "name"
    if skill and malformed:
        return {"reviews": []}
    return {
        "reviews": [
            dict(
                statement_id=r["id"],
                verdict="reject" if skill or reject_case else "hypothesis",
                reason="Unsupported claim" if skill else "Bounded observation",
                evidence_ids=r["evidence_ids"],
            )
            for r in payload["statements"]
        ]
    }


def test_rejected_skill_preserves_verified_case_and_audit(service):
    provider = ProteinProvider({"ProteinEvidenceReview": review})
    event = messages([sequence_candidate()])[1:3]
    result = asyncio.run(writer(service, provider).ingest("rejection", event, metadata={"memory_type": "design_case"}))
    assert result["status"] == "completed"
    cases = rpc(service, "memory_records", {"memory_type": "agent_case"})
    assert len(cases) == 1 and cases[0]["data"]["evidence_review"]["passed"]
    assert not rpc(service, "memory_records", {"memory_type": "agent_skill"})
    rejected = [r for r in result["diagnostics"]["skill_decisions"] if r.get("reason") == "evidence_rejected"]
    assert len(rejected) == 1
    assert rejected[0]["proposal"]["id"] == rejected[0]["skill_id"]
    assert rejected[0]["evidence_review"]["passed"] is False
    assert all(r["verdict"] == "reject" for r in rejected[0]["evidence_review"]["reviews"])
    hits = rpc(
        service, "memory_case_search", {"text": "protein", "target": "T", "protocol": "p", "include_skills": True}
    )
    assert hits and all(h["memory_type"] == "agent_case" for h in hits)
    calls = len(provider.calls)
    assert (
        asyncio.run(writer(service, provider).ingest("rejection", event, metadata={"memory_type": "design_case"}))
        == result
    )
    assert len(provider.calls) == calls


@pytest.mark.parametrize("failure", ["malformed", "transport", "case_rejected"])
def test_only_complete_skill_rejection_is_recoverable(service, failure):
    def response(kw):
        is_skill = json.loads(kw["messages"][1]["content"])["statements"][0]["id"] == "name"
        if failure == "transport" and is_skill:
            raise RuntimeError("unknown paid request outcome")
        return review(kw, malformed=failure == "malformed", reject_case=failure == "case_rejected")

    provider = ProteinProvider({"ProteinEvidenceReview": response})
    with pytest.raises((ValueError, RuntimeError)):
        asyncio.run(
            writer(service, provider).ingest(
                "failure", messages([sequence_candidate()])[1:3], metadata={"memory_type": "design_case"}
            )
        )
    assert not rpc(service, "memory_records", {"memory_type": "agent_case"})
    assert not rpc(service, "memory_records", {"memory_type": "agent_skill"})
    assert rpc(service, "memory_jobs")[0]["status"] == "failed"
