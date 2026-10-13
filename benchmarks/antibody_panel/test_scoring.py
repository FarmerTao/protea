import math

from benchmarks.antibody_panel.scoring import score_slots


def test_fixed_denominator_keeps_failed_and_unattempted_slots():
    rows = [{"slot": i, "status": "not_attempted", "metrics": None} for i in range(1, 41)]
    rows[0] = {"slot": 1, "status": "completed", "metrics": {
        "sequence_binding_verified": True, "has_clash": False,
        "binder_plddt_0_100": 85, "antigen_binder_pair_iptm_mean": .2,
    }}
    rows[1] = {"slot": 2, "status": "failed", "metrics": None}
    rows[2] = {"slot": 3, "status": "completed", "metrics": {
        "sequence_binding_verified": True, "has_clash": False,
        "binder_plddt_0_100": 60, "antigen_binder_pair_iptm_mean": .8,
    }}
    actual = score_slots(rows)
    assert math.isclose(actual["A40"], .2)
    assert math.isclose(actual["final_best"], .2)
    assert actual["quality_yield_per_40"] == 1 / 40
    assert actual["counts"]["failed"] == 1
    assert actual["counts"]["not_attempted"] == 37
