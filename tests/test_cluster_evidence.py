import copy

import pytest

from protein_memory.memory.cluster_evidence import case_facts
from protein_memory.memory.evidence_audit import audit_facts
from protein_memory.memory.structured_skills import render
from tests.test_mv2_dream import Agent, rpc, service  # noqa: F401


def case(ident="a"):
    return dict(
        id=ident,
        case_kind="protein_design",
        target="IL6",
        protocol="p",
        parent_sequence="AAAA",
        child_sequence="AAAC",
        sequence="AAAC",
        outcome=dict(
            direction="lower",
            objective_key="loss",
            parent_objective=1.7563,
            objective=2.0212,
            scoring_status="recorded",
            gate_passed=False,
        ),
    )


def test_case_facts_do_not_guess_direction_or_parent_score():
    c = case()
    facts = case_facts([c])["a"]
    assert facts["observed_change"] == "worsened"
    assert facts["edits_1based"] == ["A4C"]
    del c["outcome"]["parent_objective"]
    assert case_facts([c])["a"]["observed_change"] == "unavailable"
    del c["outcome"]["direction"]
    with pytest.raises(ValueError, match="explicit objective direction"):
        case_facts([c])
    b = case("b")
    b["outcome"]["direction"] = "higher"
    with pytest.raises(ValueError, match="Incomparable"):
        case_facts([case(), b])


def test_cluster_archive_requires_bound_audit_and_exact_facts(service):  # noqa: F811
    c = case()
    rpc(service, "remember", dict(case=c))
    skill = render(
        dict(
            id="s",
            hypothesis="Compare parents",
            applicability="Several parents available",
            test_steps=["Compare the recorded losses"],
            evidence_ids=["a"],
            limitation="No proven benefit",
        ),
        case_facts([c]),
    )
    skill.update(source_case_ids=["a"], target="IL6", protocol="p", lane="embedding-cluster")
    with pytest.raises(ValueError, match="Missing evidence audit"):
        rpc(service, "publish_advisory", dict(skill=skill))
    skill["evidence_audit"] = audit_facts([skill], "", case_facts([c]), Agent())
    tampered = copy.deepcopy(skill)
    tampered["counterexamples"][0] = tampered["counterexamples"][0].replace("worsened", "improved")
    with pytest.raises(ValueError, match="deterministic"):
        rpc(service, "publish_advisory", dict(skill=tampered))
    result = rpc(service, "publish_advisory", dict(skill=skill))
    assert result["id"] == "s"


def test_intermediate_and_final_job_receipts_are_distinct_immutable_records(service):  # noqa: F811
    rpc(service, "remember", dict(case=case()))
    rpc(service, "claim_job", dict(id="job", source_case_ids=["a"], model="fixture"))
    progress = dict(id="job", phase="correcting_rejected_policy", provider_receipt=dict(rejected="kept"))
    rpc(service, "job_progress", progress)
    rpc(service, "job_progress", progress)  # Identical progress is idempotent.
    result = rpc(service, "job_result", dict(id="job", status="completed", skill_id="s"))
    assert result["status"] == "completed"
    records = service.archive.records("agent", "a", "job_progress")
    assert len(records) == 1 and records[0]["provider_receipt"]["rejected"] == "kept"
    assert rpc(service, "claim_job", dict(id="job", source_case_ids=["a"], model="fixture"))["status"] == "completed"
