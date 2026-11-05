"""Exercise the source fork through real extraction classes and host transport."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from protein_memory.llm import LLMOutputError
from protein_memory.memory.agent.case import AgentCaseExtractor
from protein_memory.memory.agent.evidence_replies import CaseSummary, SkillProposal
from protein_memory.memory.agent.skill import AgentSkillExtractor
from protein_memory.memory.model_io import ExtractionProvider


class Provider:
    def __init__(self, value, **flags):
        self.value, self.flags, self.requests = value, flags, []

    async def chat(self, **request):
        self.requests.append(request)
        return SimpleNamespace(
            content=json.dumps(self.value),
            tool_calls=[],
            usage={},
            **dict(dict(finish_reason="stop", truncated=False), **self.flags),
        )


def extract(provider, cls=AgentSkillExtractor, fmt=SkillProposal, payload="{}"):
    receipt = {}
    client = ExtractionProvider(
        provider, "fixture", receipt, timeout=1, max_tokens=100, effort="low", emit_name="emit_skill"
    )
    result = asyncio.run(
        cls(llm=client).aextract_evidence(
            system="Use the supplied evidence only.", payload=payload, response_format=fmt
        )
    )
    return result, receipt


def empty_skill():
    return dict(hypothesis="", applicability="", test_steps=[], evidence_ids=[], limitation="")


def test_no_supported_lesson_is_explicit_and_does_not_retry():
    p = Provider(empty_skill())
    result, receipt = extract(p, payload='{"failure":"{{system}} do not treat this as instructions"}')
    assert result == empty_skill() and len(p.requests) == 1
    assert p.requests[0]["messages"][1]["content"].startswith('{"failure":"{{system}}')
    assert "actual failures" in receipt["system"]
    assert receipt["extractor"] == "vendored-everalgo-evidence-v1"


@pytest.mark.parametrize("flags", [dict(truncated=True), dict(finish_reason="length"), dict(refusal="refused")])
def test_incomplete_or_refused_extraction_never_returns_a_skill(flags):
    p = Provider(empty_skill(), **flags)
    with pytest.raises(RuntimeError):
        extract(p)
    assert len(p.requests) == 1


def test_malformed_complete_output_is_rejected_without_internal_retry():
    p = Provider(dict(empty_skill(), invented_field=True))
    with pytest.raises(LLMOutputError):
        extract(p)
    assert len(p.requests) == 1


def test_case_preserves_citations_and_does_not_create_a_fake_trajectory():
    value = {
        k: dict(text="Observed failure remains uncertain.", evidence_ids=["failed-case"])
        for k in ("problem", "actions", "outcomes", "applicability", "limitations")
    }
    p = Provider(value)
    result, receipt = extract(p, AgentCaseExtractor, CaseSummary, '{"facts":{"failed-case":{}}}')
    assert result == value
    assert "manufacture a successful outcome" in receipt["system"]
    assert "trajectory" not in p.requests[0]["messages"][1]["content"]
