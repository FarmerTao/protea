"""Design cards preserve evidence boundaries while reducing prompt duplication."""

import copy

import pytest
from pydantic import ValidationError

from protea.memory.agent.evidence_replies import CaseSummary, case_summary_schema
from protea.memory.unified_cases import render_case
from tests.test_native_memory_flow import rpc
from tests.test_native_memory_flow import service as service
from tests.test_unified_agent_case import ingest, sequence_candidate


def summary():
    text = {
        "problem": "Improve the supplied VHH under the same protocol.",
        "actions": "Compare isolated and combined H3 edits.",
        "outcomes": "The combined edit improved loss versus its parent and passed the gate; a single edit failed the gate.",
        "structural_insight": "Aromatic substitutions change the H3 chemical surface. Better packing is only a hypothesis; distance contacts do not prove it.",
        "design_advice": "Keep the fixed scaffold as a control, not as a proven optimal motif. Try isolated aromatic edits; avoid attributing a combined result to one residue.",
        "applicability": "Same target and evaluation protocol; confirm mutable positions before editing.",
        "limitations": "One computational batch; no validated affinity gain or causal mechanism.",
    }
    return {k: {"text": v, "evidence_ids": ["candidate-parent", "candidate-edit"]} for k, v in text.items()}


def test_dynamic_schema_enforces_context_budget_and_citations():
    schema = case_summary_schema(["candidate-parent", "candidate-edit"])
    value = summary()
    assert schema.model_validate(value).structural_insight.text == value["structural_insight"]["text"]
    for key, limit in [("problem", 300), ("outcomes", 500), ("structural_insight", 500), ("design_advice", 500)]:
        bad = copy.deepcopy(value)
        bad[key]["text"] = "x" * (limit + 1)
        with pytest.raises(ValidationError):
            schema.model_validate(bad)
    bad = copy.deepcopy(value)
    bad["design_advice"]["evidence_ids"] = ["invented"]
    with pytest.raises(ValidationError):
        schema.model_validate(bad)
    del bad["structural_insight"]
    with pytest.raises(ValidationError):
        CaseSummary.model_validate(bad)


def test_projection_keeps_reasons_and_limits_without_scope_or_citation_repetition():
    narrative = summary()
    protein = {
        "target": "T",
        "protocol": "P",
        "conditions": {"fixed_residues": list(range(1000))},
        "candidates": [{"candidate_id": "candidate-parent"}, {"candidate_id": "candidate-edit"}],
    }
    row = {"logical_id": "case-1", "data": {"case_kind": "protein_design", "narrative": narrative, "protein": protein}}
    original = copy.deepcopy(row)
    text = render_case(row)
    assert row == original
    assert text.count("candidate-parent") == text.count("candidate-edit") == 1
    assert "fixed_residues" not in text
    for field in narrative.values():
        assert text.count(field["text"]) == 1
    assert "gate" in text and "hypothesis" in text and "Limits:" in text
    assert len(text) < 1800


def test_real_extraction_pipeline_uses_insight_for_skill_source(service):
    ingest(service, [sequence_candidate()])
    data = rpc(service, "memory_records", {"memory_type": "agent_case"})[0]["data"]
    assert data["key_insight"] == data["narrative"]["structural_insight"]["text"]
    assert data["key_insight"] != data["narrative"]["outcomes"]["text"]
    assert data["evidence_review"]["passed"]
    reviewed = {r["statement_id"] for r in data["evidence_review"]["reviews"]}
    assert {"structural_insight", "design_advice"} <= reviewed


def test_nonprotein_case_unchanged():
    text = render_case(
        {
            "logical_id": "general-1",
            "data": {"task_intent": "Debug", "approach": "Inspect", "key_insight": "Check inputs"},
        }
    )
    assert text == "Case general-1 (general)\nGoal: Debug\nApproach: Inspect\nInsight: Check inputs"
