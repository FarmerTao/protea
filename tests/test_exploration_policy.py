import copy
import json
import subprocess
import sys

import pytest

from protea.memory.exploration_policy import ExplorationPolicy
from protea.memory.policy_study import study
from protea.memory.trajectory_dream import replay
from tests.test_replay_discrimination import informative_tree


def inputs():
    return [informative_tree("dev")], [informative_tree(f"held{i}") for i in range(5)]


def test_live_decision_and_replay_choose_same_parent_without_hidden_scores():
    tree = informative_tree("dev")
    policy = ExplorationPolicy("deep")
    views = []

    def choose(skills, view):
        views.append(copy.deepcopy(view))
        return policy.decide(view)

    report = replay(tree, [], choose, budget=7)
    assert report["final_best"] == 1
    assert all(policy.decide(v) == step["decision"] for v, step in zip(views, report["trace"]))
    # Change every unrevealed outcome; first decision's inputs and result stay identical.
    altered = copy.deepcopy(tree)
    for node in altered["nodes"]:
        node["utility"] = -1000
    other = replay(altered, [], policy, budget=7)
    assert other["trace"][0]["view_sha256"] == report["trace"][0]["view_sha256"]
    assert other["trace"][0]["decision"] == report["trace"][0]["decision"]


def test_study_selects_on_development_and_checks_independent_holdout(tmp_path):
    dev, val = inputs()
    report = study(dev, val, budget=7, ledger=tmp_path)
    assert report["challenger"]["rule"] == "deep"
    assert report["evaluation"]["status"] == "supported"
    assert report["selected"]["rule"] == "deep"
    assert report["model_calls"] == report["new_evaluator_calls"] == 0
    assert report["online_benefit_established"] is False
    assert len(report["baselines"]) == 50
    assert len(report["development_scores"]) == 12


def test_heldout_cannot_change_challenger_or_be_reused(tmp_path):
    dev, val = inputs()
    good = study(dev, val, budget=7, ledger=tmp_path / "a")
    for tree in val:
        for node in tree["nodes"]:
            node["utility"] = 10
    flat = study(dev, val, budget=7, ledger=tmp_path / "b")
    assert good["challenger"] == flat["challenger"]
    assert flat["selected"] == flat["incumbent"]
    with pytest.raises(ValueError, match="consumed/reserved"):
        study(dev, val, budget=3, ledger=tmp_path / "a")


def test_checkpoints_cannot_cross_split_or_inflate_sample_size(tmp_path):
    dev, val = inputs()
    val[0]["run_id"] = "dev"
    with pytest.raises(ValueError, match="cross"):
        study(dev, val, budget=7, ledger=tmp_path)
    assert not list(tmp_path.iterdir())
    for t in val:
        t["run_id"] = "one-run"
    report = study(dev, val, budget=7, ledger=tmp_path)
    assert report["evaluation"]["independent_runs"] == 1
    assert report["evaluation"]["status"] == "not_evaluable"


def test_linear_histories_do_not_establish_allocation_benefit(tmp_path):
    dev, val = inputs()
    for tree in dev + val:
        for i, node in enumerate(tree["nodes"]):
            node["parent_id"] = "root" if not i else tree["nodes"][i - 1]["id"]
    report = study(dev, val, budget=7, ledger=tmp_path)
    assert report["evaluation"]["status"] == "not_evaluable"
    assert report["selected"] == report["incumbent"]


def test_direction_and_invalid_configuration():
    view = dict(
        observed=[dict(id="root", utility=0), dict(id="a", parent_id="root", utility=2)],
        available_parents=["root", "a"],
        direction="higher",
        remaining_budget=1,
    )
    assert ExplorationPolicy("greedy").decide(view)["parent_id"] == "a"
    view["direction"] = "lower"
    assert ExplorationPolicy("greedy").decide(view)["parent_id"] == "root"
    view["available_parents"] = ["hidden"]
    with pytest.raises(ValueError, match="revealed"):
        ExplorationPolicy().decide(view)
    with pytest.raises(ValueError):
        ExplorationPolicy(explore_every=True)


def test_cli_produces_report_without_model(tmp_path):
    dev, val = inputs()
    source, output = tmp_path / "input.json", tmp_path / "report.json"
    source.write_text(json.dumps(dict(development=dev, validation=val)))
    command = [
        sys.executable,
        "-m",
        "protea.memory.policy_study",
        str(source),
        "--budget",
        "7",
        "--ledger",
        str(tmp_path / "ledger"),
        "--output",
        str(output),
    ]
    subprocess.run(command, check=True, capture_output=True)
    assert json.loads(output.read_text())["evaluation"]["status"] == "supported"
    assert subprocess.run(command, capture_output=True).returncode != 0
