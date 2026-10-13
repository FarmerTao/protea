from protein_memory.dream import dream_actions


def history():
    return [
        dict(candidate_id="root", parent_id=None, cycle=-1, sequence="AAAAAAAAAA", objective=3.0),
        dict(candidate_id="left", parent_id="root", cycle=0, sequence="CAAAAAAAAA", objective=2.0),
        dict(candidate_id="right", parent_id="root", cycle=1, sequence="AAAAAAAAAC", objective=2.5),
    ]


def test_novel_branch_and_no_future_leak():
    rows = history()
    assert dream_actions(rows, mutable_positions={0, 9}, before_cycle=1) == []
    actions = dream_actions(rows, mutable_positions={0, 9}, before_cycle=2)
    assert len(actions) == 1
    assert actions[0]["sequence"] == "CAAAAAAAAC"
    assert "predicted_loss" not in actions[0]
    assert actions[0]["status"] == "untested"


def test_tested_child_and_fixed_positions_excluded():
    rows = history()
    assert dream_actions(rows, mutable_positions=set(), before_cycle=2) == []
    rows.append(dict(candidate_id="combo", parent_id="left", cycle=2, sequence="CAAAAAAAAC", objective=1.8))
    assert dream_actions(rows, mutable_positions={0, 9}, before_cycle=3) == []


def test_failed_edits_and_incompatible_patch_excluded():
    rows = history()
    rows[1]["objective"] = 4.0
    rows[2]["objective"] = 4.0
    assert dream_actions(rows, mutable_positions={0, 9}, before_cycle=2) == []
    rows = history()
    rows[2]["sequence"] = "ACAAAAAAAA"
    assert dream_actions(rows, mutable_positions={0, 1}, before_cycle=2) == []
