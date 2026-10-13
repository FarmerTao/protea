import pytest
from test_method_identity import Audit, method

from protein_memory.memory.dream_gate import publication_gate
from protein_memory.memory.semantic_decisions import applicability, decide, method_relation


@pytest.mark.parametrize(
    "previous,allowed",
    [
        (None, {"publish", "hold"}),
        ({"procedural_dream": {"procedure": method()}}, {"publish", "hold", "retain", "archive"}),
    ],
)
def test_options_follow_actual_previous_state(previous, allowed):
    a = Audit(["hold"])
    publication_gate(a, [], previous, {**method(), "action": "revise", "reason": "test"})
    assert set(a.calls[0][2]["decision"]["criteria"]) == allowed


@pytest.mark.parametrize("action", ["hold", "retain", "archive"])
def test_generator_abstention_never_exposes_publish(action):
    a = Audit(["publish"])
    r = publication_gate(a, [], None, {**method(), "action": action, "reason": "test"})
    assert "publish" not in a.calls[0][2]["decision"]["criteria"]
    assert r["status"] == "judgment_error" and r["decision"] == "hold"


@pytest.mark.parametrize("choice", ["retain", "archive", "invented", None, []])
def test_illegal_previous_null_answer_is_error_not_successful_hold(choice):
    a = Audit([choice])
    r = publication_gate(a, [], None, {**method(), "action": "revise", "reason": "test"})
    assert r["status"] == "judgment_error" and r["judgment"]["fallback"] == "invalid_choice_contract"


@pytest.mark.parametrize("gate", ["family", "applicability", "review"])
def test_adjacent_choice_contracts_fail_explicitly(gate):
    a = Audit(["invented"])
    if gate == "family":
        r = method_relation(a, [], method(), [])
    elif gate == "applicability":
        r = applicability(a, {}, method(), [])
    else:
        r = decide(a, "other", {}, {"yes": "yes"}, "test", "no")
    assert r["status"] == "judgment_error"
