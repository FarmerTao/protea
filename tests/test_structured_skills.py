import copy
import json

import pytest

from protea.memory.structured_skills import render_candidates, verify_rendered
from tests.test_mv2_dream import execute, rpc, service, tree  # noqa: F401
from tests.test_replay_discrimination import BranchAgent as Agent
from tests.test_replay_discrimination import winning_inputs


def proposal():
    return dict(
        candidates=[
            dict(
                id="trial",
                skills=[
                    dict(
                        id="trial",
                        hypothesis="Compare alternatives",
                        applicability="Several parents available",
                        test_steps=["Compare recorded losses before selecting a parent"],
                        evidence_ids=["run@c4:a"],
                        limitation="Require prospective testing",
                    )
                ],
            )
        ]
    )


def test_observations_render_actual_direction_edits_and_gate():
    t = tree()
    t["initial_utility"] = 1.7563
    t["nodes"][0].update(utility=2.0212)
    t["nodes"][0]["observation"].update(gate_passed=False, gate_reason="contact_gate_failed")
    skills = render_candidates(proposal(), 1, [t])["candidates"][0]["skills"]
    rendered = skills[0]["counterexamples"][0]
    facts = json.loads(rendered.split(": ", 1)[1])
    assert facts["observed_change"] == "worsened"
    assert facts["comparison_vs_parent"] == "worse"
    assert facts["edits_1based"] == ["A4C"]
    assert facts["gate_passed"] is False
    assert facts["gate_reason"] == "contact_gate_failed"
    assert facts["parent_value"] == 1.7563
    assert facts["child_value"] == 2.0212
    verify_rendered(skills, [t])
    modified = copy.deepcopy(skills)
    modified[0]["counterexamples"][0] = rendered.replace('"worsened"', '"improved"')
    with pytest.raises(ValueError, match="deterministic"):
        verify_rendered(modified, [t])


@pytest.mark.parametrize(
    "field,value",
    [
        ("hypothesis", "Loss improved from 1.7563 to 2.0212"),
        ("test_steps", ["Change A114E"]),
        ("evidence_ids", ["fabricated:a"]),
    ],
)
def test_rejects_authored_numbers_and_missing_observations(field, value):
    p = proposal()
    p["candidates"][0]["skills"][0][field] = value
    with pytest.raises(ValueError):
        render_candidates(p, 1, [tree()])


def test_failure_and_unknown_gate_are_not_success():
    p = proposal()
    p["candidates"][0]["skills"][0]["evidence_ids"] = ["run@c4:c"]
    skill = render_candidates(p, 1, [tree()])["candidates"][0]["skills"][0]
    observation = json.loads(skill["counterexamples"][0].split(": ", 1)[1])
    assert observation["observed_change"] == "unavailable"
    assert observation["status"] == "failed"
    assert observation["gate_passed"] is None


def test_only_exact_target_names_are_exempt_from_numeric_prose_guard():
    from protea.memory.structured_skills import render
    from protea.memory.trajectory_dream import evidence_facts

    facts = evidence_facts([tree()])
    for f in facts.values():
        f["target"] = "IL6_EPI05"
    p = proposal()["candidates"][0]["skills"][0]
    p["applicability"] = "Only IL6_EPI05 variants"
    assert "IL6_EPI05" in render(p, facts)["when_to_use"]
    p["test_steps"] = ["Compare 2.101 and 1.850 for IL6_EPI05"]
    with pytest.raises(ValueError, match="do not rewrite numbers"):
        render(p, facts)


def test_publisher_reconstructs_facts_even_with_rebound_semantic_audit(service):  # noqa: F811
    from protea.memory.evidence_audit import audit

    dev, val = winning_inputs()
    q = rpc(service, "dream_submit", dict(development=dev, validation=val, budget=7))
    outcome = execute(rpc(service, "dream_claim"), Agent())
    report = outcome["report"]
    # Simulate a permissive semantic reviewer approving changed observation prose.
    report["selected"]["skills"][0]["counterexamples"] = ["Invented observation"]
    report["evidence_audit"] = audit(report["selected"]["skills"], report["selection"]["reason"], dev, Agent())
    assert rpc(service, "dream_finish", dict(job_id=q["job_id"], outcome=outcome))["status"] == "failed"
    assert service.extracted.records("agent", memory_type="agent_skill", protocol="p") == []


def test_render_budget_feedback_includes_code_generated_evidence_cost():
    p = proposal()
    t = tree()
    t["nodes"][0]["observation"]["gate_reason"] = "recorded gate explanation " * 400
    with pytest.raises(ValueError, match="Per-policy byte costs") as error:
        render_candidates(p, 1, [t])
    assert "limit is 6000" in str(error.value)
    assert "retaining relevant adverse evidence" in str(error.value)
    assert "empty candidates is valid" in str(error.value)
