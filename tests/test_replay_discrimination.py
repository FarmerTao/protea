import copy

from protea.memory.replay_evaluation import assess
from protea.memory.replay_verifier import verify_report
from protea.memory.trajectory_dream import improve
from tests.test_mv2_dream import Agent, tree


def informative_tree(run):
    t = tree(run + "@final", run)
    t["initial_utility"] = 10.0
    edges = [("a", "root", 11.0)] + [(f"b{i}", "root", 10.5) for i in range(8)]
    parent = "a"
    for i in range(6):
        node = f"d{i}"
        edges.append((node, parent, 1.0 if i == 5 else 11.0))
        parent = node
    t["nodes"] = [
        dict(id=n, parent_id=p, utility=u, status="completed", cost=1.0, observation={}, action={}) for n, p, u in edges
    ]
    return t


class BranchAgent(Agent):
    def ask(self, phase, payload, contract):
        if phase == "replay_action":
            self.phases.append(phase)
            return dict(
                action="continue",
                parent_id=payload["available_parents"][-1 if payload["skills"] else 0],
                reason="test recorded exploration",
            )
        return super().ask(phase, payload, contract)


def winning_inputs():
    return [informative_tree("dev")], [informative_tree(f"held{i}") for i in range(5)]


def test_informative_heldout_gain_can_promote_and_is_independently_checked():
    dev, val = winning_inputs()
    r = improve(dev, val, [], BranchAgent(), budget=7)
    assert r["evaluation"]["trial"]["status"] == "supported"
    assert r["selected"]["id"] == "trial"
    assert verify_report(r, development=dev, validation=val, incumbent=[], budget=7)["ok"]
    bad = copy.deepcopy(r)
    bad["baselines"][0]["final_best"] = -999
    assert not verify_report(bad, development=dev, validation=val, incumbent=[], budget=7)["ok"]


def test_linear_history_has_no_policy_calls_and_cannot_promote():
    t = tree()
    for i, n in enumerate(t["nodes"]):
        n["parent_id"] = t["nodes"][i - 1]["id"] if i else "root"
    a = Agent()
    r = improve([t], [], [], a, budget=3)
    assert "replay_action" not in a.phases and "select" not in a.phases
    assert r["selected"]["id"] == "incumbent"
    assert all(x["choice_points"] == 0 for x in r["replays"])
    bad = copy.deepcopy(r)
    bad["selected"] = bad["candidates"][1]
    bad["selection"]["candidate_id"] = "trial"
    assert not verify_report(bad, development=[t], validation=[], incumbent=[], budget=3)["ok"]


def test_checkpoints_do_not_count_as_independent_validation_runs():
    dev, val = winning_inputs()
    r = improve(dev, val, [], BranchAgent(), budget=7)
    for t in val:
        t["run_id"] = "same-run"
    result = assess(r["replays"], r["baselines"], val, ["trial"])["trial"]
    assert result["independent_runs"] == 1
    assert result["status"] == "not_evaluable"


def test_ties_against_no_skill_do_not_promote_even_with_validation():
    dev, val = winning_inputs()
    r = improve(dev, val, [], Agent(), budget=7)
    assert r["selected"]["id"] == "incumbent"
    assert r["evaluation"]["trial"]["status"] != "supported"
