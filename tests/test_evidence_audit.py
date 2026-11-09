import copy

import pytest

from protea.memory.evidence_audit import arithmetic_issues, audit, verify_audit
from protea.memory.mv2_dream import execute
from tests.test_mv2_dream import rpc, service, tree  # noqa: F401
from tests.test_replay_discrimination import BranchAgent as Agent
from tests.test_replay_discrimination import winning_inputs


def skill(text):
    return dict(
        id="s",
        title="Trial",
        when_to_use="Only this target",
        steps=[text],
        evidence_ids=["run@c4:a"],
        counterexamples=["Not causal evidence"],
        limitations="Hypothesis only",
    )


@pytest.mark.parametrize(
    "text",
    [
        "D114E alone improved on paper (1.7563->1.9951) yet failed cdr3_hotspot_gate_failed.",
        "A cycle-2 child improved numerically from 1.7563 to 2.0212 yet failed cdr_contact_fraction_below_threshold.",
    ],
)
def test_real_r5_inverted_comparisons_rejected_without_model(text):
    class NoCalls:
        def ask(self, *args):
            raise AssertionError("Known arithmetic violation must not spend a model call")

    result = audit([skill(text)], "A trial", [tree()], NoCalls())
    assert not result["passed"] and result["deterministic_issues"]


def test_direction_and_negation():
    rows = [dict(id="s", text="Utility improved from 1.0 to 2.0.")]
    assert arithmetic_issues(rows, "lower")
    assert not arithmetic_issues(rows, "higher")
    assert not arithmetic_issues([dict(id="s", text="Loss did not improve from 1.0 to 2.0.")], "lower")


def test_missing_or_altered_audit_cannot_publish(service):  # noqa: F811
    dev, val = winning_inputs()
    q = rpc(service, "dream_submit", dict(development=dev, validation=val, budget=7))
    outcome = execute(rpc(service, "dream_claim"), Agent())
    del outcome["report"]["evidence_audit"]
    assert rpc(service, "dream_finish", dict(job_id=q["job_id"], outcome=outcome))["status"] == "failed"
    assert service.extracted.records("agent", memory_type="agent_skill", protocol="p") == []


def test_binding_rejects_text_or_evidence_tampering():
    skills = [skill("Compare observed loss before selecting parents")]
    receipt = audit(skills, "Bounded trial", [tree()], Agent())
    verify_audit(receipt, skills, "Bounded trial", [tree()])
    modified = copy.deepcopy(skills)
    modified[0]["steps"][0] = "All mutations are proven beneficial"
    with pytest.raises(ValueError, match="bind"):
        verify_audit(receipt, modified, "Bounded trial", [tree()])
    t = tree()
    t["nodes"][0]["utility"] = 2.5
    with pytest.raises(ValueError, match="bind"):
        verify_audit(receipt, skills, "Bounded trial", [t])


def test_review_must_cover_every_statement():
    class Omit(Agent):
        def ask(self, phase, payload, contract):
            value = super().ask(phase, payload, contract)
            if phase == "evidence_audit":
                value["reviews"].pop()
            return value

    with pytest.raises(ValueError, match="omitted"):
        audit([skill("Compare parents")], "Trial", [tree()], Omit())


def test_rejected_prose_retains_incumbent_and_records_reason(service):  # noqa: F811
    class Reject(Agent):
        def ask(self, phase, payload, contract):
            value = super().ask(phase, payload, contract)
            if phase == "evidence_audit":
                value["reviews"][0].update(verdict="reject", reason="Unjustified claim")
            return value

    dev, val = winning_inputs()
    q = rpc(service, "dream_submit", dict(development=dev, validation=val, budget=7))
    outcome = execute(rpc(service, "dream_claim"), Reject())
    report = outcome["report"]
    assert report["selected"]["id"] == "incumbent"
    assert report["rejected_candidate"]["selected"]["id"] == "trial"
    assert not report["evidence_audit"]["passed"]
    assert rpc(service, "dream_finish", dict(job_id=q["job_id"], outcome=outcome))["status"] == "completed"
    assert service.extracted.records("agent", memory_type="agent_skill", protocol="p") == []


@pytest.mark.parametrize(
    "text,count",
    [
        ("stall rounds from 1 to 2, population from 7 to 9, variant improved", 0),
        ("Loss improved from 7 to 6 and population from 7 to 9.", 0),
        ("Loss improved from 6 to 7 and population from 7 to 9.", 1),
        ("Population improved from 7 to 9.", 0),
        ("Population improved numerically from 7 to 9.", 0),
        ("Loss from 6 to 7, but the variant improved.", 1),
        ("Loss improved from 7 to 6 and score worsened from 8 to 9.", 0),
    ],
)
def test_counter_transitions_are_not_objective_changes(text, count):
    assert len(arithmetic_issues([dict(id="s", text=text)], "lower")) == count
