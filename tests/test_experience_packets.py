"""Regression coverage for actual trajectory diagnosis; no Fold or remote model."""

from test_procedural_dream import now
from test_procedural_dream import setup as setup
from test_semantic_decisions import Audit

from protein_memory.memory.dream_gate import facts
from protein_memory.memory.dream_schedule import review_event
from protein_memory.memory.experience_packets import review_packets
from protein_memory.memory.semantic_decisions import group_evidence


def test_cross_batch_success_and_followup_share_packet():
    rows = [dict(case=i, parent="p", child=str(i), position=i) for i in range(1, 17)]
    rows[10].update(child="new_parent", position=115)
    rows[15].update(parent="new_parent", position=115)
    packets = review_packets(rows)
    assert [11, 16] in [[r["case"] for r in p] for p in packets]
    assert {r["case"] for p in packets for r in p} == set(range(1, 17))
    assert max(map(len, packets)) <= 2


def test_no_transitive_episode_merging():
    class PairAudit(Audit):
        def audit(self, point, state, questions):
            key = next(iter(questions))
            options = questions[key]["criteria"]
            choice = "new_episode"
            if key == "case_2":
                choice = "case_1"
            if key == "case_3" and "case_2" in options:
                choice = "case_2"
            self.choices[key] = choice
            return super().audit(point, state, questions)

    out = group_evidence(PairAudit(), [dict(case=i, parent="p") for i in [1, 2, 3]])
    assert out["episodes"][0]["cases"] == [1, 2]
    assert out["unassigned"] == [3]


def test_quality_rejected_low_loss_does_not_reset_stall():
    rows = [dict(cycle=i - 1, metrics={"loss": 2.0 if i == 0 else 2.1}) for i in range(11)]
    rows[-1].update(metrics={"loss": 1.0}, population_action="quality_rejected")
    event = review_event(rows, 10)
    assert event["stagnant"] == 10 and event["best_loss"] == 2.0


def test_context_persists_into_dream_and_parent_labels_stable(setup):
    from protein_memory.memory.procedural import collect

    m, obs, root, good, bad, _ = setup
    text = "I predict a new contact; this is NOT a measured contact. " * 6
    child = obs("context", "AWYS", 1.5, good, decision_context={"hypothesis": text, "strategy": "check local context"})
    rows, _ = collect(m.evolution, "task", [child], now())
    assert rows[0]["decision_context"]["hypothesis"] == text
    view = facts(rows)[0]
    assert view["agent_claims"]["hypothesis"]["excerpt"] is True
    assert len(view["agent_claims"]["hypothesis"]["text"]) == 180
    more, _ = collect(m.evolution, "task", [good, bad, child], now())
    assert view["parent"] == next(r["parent"] for r in facts(more) if r["child"] == view["child"])


def test_context_invalid_values_rejected(setup):
    import pytest

    m, obs, root, *_ = setup
    with pytest.raises(ValueError, match="decision context"):
        obs("badcontext", "AWYA", 1.6, root, decision_context={"hypothesis": {"invented": "object"}})


def test_uncertain_first_case_does_not_hide_it_from_later_comparison():
    audit = Audit(dict(case_1="unassigned", case_2="case_1"))
    result = group_evidence(audit, [dict(case=1), dict(case=2)])
    assert result["episodes"][0]["cases"] == [1, 2]
    assert not result["unassigned"]
