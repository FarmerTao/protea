import pytest
from tool_budget import ToolBudget


def test_out_of_order_failure_settles_own_call_only():
    b = ToolBudget(backbone_limit=2)
    b.reserve("generate_backbone", "a")
    b.reserve("generate_backbone", "b")
    b.finish("b", True)
    assert b.fail_if_reserved("a")
    assert b.status("a") == "failed" and b.status("b") == "completed"
    assert set(b.artifacts) == {"b"}
    assert not b.fail_if_reserved("b")
    with pytest.raises(ValueError):
        b.reserve("generate_backbone", "replacement")


def test_empty_run_keeps_all_slots_in_denominator():
    b = ToolBudget()
    out = b.finalize()
    assert out["sequence_slot_denominator"] == 16
    assert out["counts"]["design_sequence"]["not_attempted"] == 16
    assert out["counts"]["refold_sequence"]["not_attempted"] == 16
    assert out["counts"]["generate_backbone"]["not_attempted"] == 8
    assert out["execution_completed_is_not_evaluation_success"]


def test_finalize_marks_cancelled_reservation_failed_and_is_idempotent():
    b = ToolBudget(backbone_limit=2)
    b.reserve("generate_backbone", "cancelled")
    out = b.finalize()
    assert out["slots"]["generate_backbone"][0]["failure_reason"] == "unfinished_at_run_end"
    assert out["counts"]["generate_backbone"] == dict(completed=0, failed=1, reserved=0, not_attempted=1)
    assert b.finalize() == out
    with pytest.raises(ValueError):
        b.reserve("generate_backbone", "later")
    with pytest.raises(ValueError):
        b.finish("cancelled", True)


def test_partial_chain_and_failed_refold_keep_fixed_denominator():
    b = ToolBudget(backbone_limit=1, sequence_limit=2, refold_limit=2)
    for tool, cid, parent, ok in [
        ("generate_backbone", "g", None, True),
        ("design_sequence", "s1", "g", True),
        ("design_sequence", "s2", "g", False),
        ("refold_sequence", "r", "s1", False),
    ]:
        b.reserve(tool, cid, parent)
        b.finish(cid, ok)
    out = b.finalize()
    assert out["sequence_slot_denominator"] == 2
    assert out["counts"]["design_sequence"]["failed"] == 1
    assert out["counts"]["refold_sequence"]["failed"] == 1
    assert out["counts"]["refold_sequence"]["not_attempted"] == 1


def test_snapshot_is_detached_and_unknown_call_not_silently_settled():
    b = ToolBudget()
    b.reserve("generate_backbone", "g")
    snap = b.snapshot()
    snap["slots"]["generate_backbone"][0]["status"] = "completed"
    assert b.status("g") == "reserved"
    with pytest.raises(ValueError):
        b.fail_if_reserved("foreign-call")


@pytest.mark.parametrize("limit", [0, -1, True, 1.5])
def test_invalid_limits_rejected(limit):
    with pytest.raises(ValueError):
        ToolBudget(sequence_limit=limit)
