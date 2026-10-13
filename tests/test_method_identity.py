from protein_memory.memory.dream_gate import publication_gate
from protein_memory.memory.procedure_skills import DISPLAY_FIELDS
from protein_memory.memory.semantic_decisions import method_relation


class Audit:
    def __init__(self, choices, complete=True):
        self.choices = iter(choices)
        self.calls = []
        self.complete = complete

    def audit(self, point, state, questions):
        self.calls.append((point, state, questions))
        choice = next(self.choices)
        if choice == "error":
            raise RuntimeError("offline")
        return {"provider": "laya", "context_complete": self.complete, "answers": {"decision": {"choice": choice}}}


def method():
    return {k: "bounded procedure" for k in DISPLAY_FIELDS}


def test_empty_pool_compares_complete_method_once_despite_twenty_facts():
    a = Audit(["new_method"])
    p = method()
    r = method_relation(a, [{"case": i} for i in range(20)], p, [])
    assert r["decision"] == "new_method" and len(a.calls) == 1
    assert a.calls[0][1]["proposed_method"] == p
    assert "observations" not in a.calls[0][1]


def test_same_and_different_family():
    for choice, ident in [("existing_a", "a"), ("new_method", None)]:
        a = Audit([choice])
        r = method_relation(a, [], method(), [{"id": "a", "method": method()}])
        assert r["method_id"] == ident and r["decision"] == choice


def test_multiple_matches_or_uncertainty_cannot_overwrite():
    existing = [{"id": k, "method": method()} for k in ["a", "b"]]
    for choices in [["existing_a", "existing_b"], ["existing_a", "hold"]]:
        r = method_relation(Audit(choices), [], method(), existing)
        assert r["decision"] == "hold" and r["method_id"] is None


def test_error_and_incomplete_context_fail_closed():
    for a in [Audit(["error"]), Audit(["new_method"], False)]:
        r = method_relation(a, [], method(), [])
        assert r["status"] == "judgment_error" and r["decision"] == "hold"


def test_oversize_complete_method_not_truncated_or_called():
    a = Audit([])
    p = method()
    p["steps"] = "x" * 1201
    assert method_relation(a, [], p, [])["decision"] == "hold"
    assert not a.calls


def test_counterexamples_remain_in_independent_publication():
    rows = [
        dict(
            parent_sequence_sha256="p",
            child_sequence_sha256=str(i),
            position_1based=i + 1,
            old="A",
            new="V",
            parent_loss=2.0,
            child_loss=2.0 + d,
            delta=d,
            gate_passed=d < 0,
            population_action="accepted" if d < 0 else "quality_rejected",
        )
        for i, d in enumerate([-0.1, 0.2, 0.3, 0.4, 0.5])
    ]
    p = {**method(), "action": "revise", "reason": "bounded observations"}
    a = Audit(["new_method", "publish", "hold", "publish"])
    assert method_relation(a, rows, p, [])["decision"] == "new_method"
    r = publication_gate(a, rows, None, p)
    assert r["decision"] == "hold"
    supplied = [row for _, state, _ in a.calls[1:] for row in state["observations"]["rows"]]
    assert len(supplied) == 5 and sum(row[8] > 0 for row in supplied) == 4
