import copy
import json

import pytest

from protein_memory.memory.mv2_dream import execute
from protein_memory.memory.replay_verifier import verify_replay, verify_report
from protein_memory.memory.trajectory_dream import normalize_for_replay, replay
from tests.test_mv2_dream import (
    Agent,
    rpc,
    service,  # noqa: F401  (pytest fixture)
    tree,
)


def first_parent(skills, view):
    return dict(action="continue", parent_id=view["available_parents"][0], reason="prefix only")


def run(budget=3, choose=first_parent, t=None):
    t = t or tree()
    return t, replay(normalize_for_replay(t), [], choose, budget=budget)


def checks(violations):
    return {v["check"] for v in violations}


def test_clean_replay_passes():
    t, report = run()
    assert verify_replay(t, report, [], 3) == []


def test_history_exhausted_and_stop_pass():
    t, report = run(budget=10)
    assert report["status"] == "history_exhausted"
    assert verify_replay(t, report, [], 10) == []

    def stop(skills, view):
        return dict(action="stop", parent_id=None, reason="enough")

    t, report = run(choose=stop)
    assert report["status"] == "stopped"
    assert verify_replay(t, report, [], 3) == []


@pytest.mark.parametrize(
    "tamper, expected",
    [
        (lambda r: r["trace"][0]["revealed"].update(utility=0.1), "revealed"),
        (lambda r: r.update(final_best=0.1), "final_best"),
        (lambda r: r.update(mean_best_so_far=0.5), "mean_best_so_far"),
        (lambda r: r.update(recorded_cost=0.0), "recorded_cost"),
        (lambda r: r.update(choice_points=0), "choice_points"),
        (lambda r: r["trace"][1].update(best_so_far=-5.0), "best_so_far"),
        (lambda r: r["trace"][0]["available_parents"].append("c"), "legal_actions"),
        (lambda r: r["trace"][0].update(view_sha256="0" * 64), "view_sha256"),
        (lambda r: r.update(status="history_exhausted"), "stopped_before_budget"),
        (lambda r: r.update(new_fold_calls=1), "new_fold_calls"),
    ],
)
def test_tampered_replay_is_caught(tamper, expected):
    t, report = run()
    bad = copy.deepcopy(report)
    tamper(bad)
    assert expected in checks(verify_replay(t, bad, [], 3))


def test_changed_tree_is_caught():
    t, report = run()
    other = copy.deepcopy(t)
    other["nodes"][1]["utility"] = 0.5
    assert {"tree_sha256", "revealed"} & checks(verify_replay(other, report, [], 3))


def test_view_with_future_outcome_is_caught():
    # A decision agent that was shown an unrevealed node: the recorded view hash differs.
    t = tree()
    report = replay(normalize_for_replay(t), [], first_parent, budget=3)
    leaky = normalize_for_replay(t)
    leaky["initial_observation"] = dict(sequence="AAAA", hint=t["nodes"][1]["utility"])
    forged = replay(leaky, [], first_parent, budget=3)
    report["trace"][0]["view_sha256"] = forged["trace"][0]["view_sha256"]
    assert "view_sha256" in checks(verify_replay(t, report, [], 3))


def test_unsupported_needs_illegal_decision():
    def illegal(skills, view):
        return dict(action="continue", parent_id="nope", reason="x")

    t, report = run(choose=illegal)
    assert report["status"] == "unsupported"
    assert verify_replay(t, report, [], 3) == []
    # Claiming 'unsupported' for a legal choice would hide a candidate's replay.
    report["terminal"]["decision"]["parent_id"] = report["terminal"]["available_parents"][0]
    assert "unsupported_decision_illegal" in checks(verify_replay(t, report, [], 3))


def wire(value):
    # Reports arrive over RPC as JSON, so selected and its candidate are separate objects.
    return json.loads(json.dumps(value))


def _report(service):  # noqa: F811
    rpc(service, "dream_submit", dict(development=[tree()], budget=3))
    claim = rpc(service, "dream_claim")
    return claim, wire(execute(claim, Agent())["report"])


def test_full_report_passes_and_selection_tamper_caught(service):  # noqa: F811
    claim, report = _report(service)
    kw = dict(development=claim["development"], validation=[], incumbent=[], budget=3)
    assert verify_report(report, **kw)["ok"]
    forged = wire(report)
    forged["selected"]["skills"][0]["title"] = "edited after selection"
    assert "selected_matches_candidate" in checks(verify_report(forged, **kw)["violations"])
    missing = wire(report)
    missing["replays"].pop()
    assert "replay_coverage" in checks(verify_report(missing, **kw)["violations"])


def test_validation_leak_is_caught(service):  # noqa: F811
    claim, report = _report(service)
    holdout = tree("held@final", "held")
    holdout["nodes"][1]["observation"]["sequence"] = "MKTAYIAKQR"
    leaked = wire(report)
    leaked["candidates"][1]["skills"][0]["steps"].append("Prefer MKTAYIAKQR, see held@final:b")
    leaked["selected"] = leaked["candidates"][1]
    v = verify_report(leaked, development=claim["development"], validation=[holdout], incumbent=[], budget=3)
    hits = [x for x in v["violations"] if x["check"] == "validation_leak"]
    assert hits and {"held@final:b", "MKTAYIAKQR"} <= set(hits[0]["actual"])


def test_finish_rejects_forged_report_and_keeps_skills(service):  # noqa: F811
    q = rpc(service, "dream_submit", dict(development=[tree()], budget=3))
    claim = rpc(service, "dream_claim")
    outcome = execute(claim, Agent())
    for r in outcome["report"]["replays"]:
        r["final_best"] = -100.0  # forged improvement
    result = rpc(service, "dream_finish", dict(job_id=q["job_id"], outcome=outcome))
    assert result["status"] == "failed"
    assert rpc(service, "dream_current", dict(protocol="p", target="IL6"))["revision"] == 0


def test_finish_records_verification_and_reverify(service):  # noqa: F811
    q = rpc(service, "dream_submit", dict(development=[tree()], budget=3))
    claim = rpc(service, "dream_claim")
    rpc(service, "dream_finish", dict(job_id=q["job_id"], outcome=execute(claim, Agent())))
    current = rpc(service, "dream_current", dict(protocol="p", target="IL6"))
    assert current["revision"] == 1 and current["verification"]["ok"]
    assert rpc(service, "dream_verify", dict(job_id=q["job_id"]))["ok"]
