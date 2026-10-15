"""Synthetic-only policy contracts; no science or external tools."""
import copy
import tempfile
from pathlib import Path

import pytest

from protein_memory.workflows.discovery.common import Journal, audit_journal
from protein_memory.workflows.discovery.replay import run_episode, baseline_curves, evaluate_episode

CAT = {f"a{i}": dict(temperature=.1 + (i % 3) * .1, strength=(i % 2) * .5,
                      site_scope="all_cdr" if i % 2 else "contact_cdr", mode="none") for i in range(1, 10)}
QUERY = dict(id="synthetic", group="g", context_id="c", scope="synthetic", protocol="fixture-v1",
             condition={"reference_utility": .2})
EMPTY = dict(decision="abstain", predictions={}, reasons=["synthetic"])


def observed(action, value):
    return dict(origin="evaluator", text_kind="observed", action_id=action, group="g", context_id="c",
                tier="scored", receipt_sha256="a" * 64, evidence_id=action,
                status="missing" if value is None else "measured", utility=value)


def table():
    return {a: observed(a, .1 + int(a[1:]) / 20) for a in CAT} | {"reference": observed("reference", .2)}


def execute(advice=None, arm="base", data=None):
    events, calls = [], []
    def commit(row):
        events.append(copy.deepcopy(row))
        return str(len(events))
    def measure(action, step, decision_id):
        assert events[-1]["event"] == "decision"
        assert events[-1]["action_id"] == action
        assert decision_id == str(len(events))
        calls.append(action)
        return (data or table())[action]
    result = run_episode(QUERY, CAT, advice or {"p": EMPTY, "d": EMPTY}, arm, measure, commit)
    return result, events, calls


def test_equal_eight_calls_distinct_and_commit_before_lookup():
    for arm in ("base", "p", "d", "pd"):
        result, events, calls = execute(arm=arm)
        assert len(calls) == len(set(calls)) == 8
        assert result["logical_calls"] == 8 and result["provider_calls"] == 0
        assert result["exposure_count"] == 0
        assert events[-1]["event"] == "episode_end"


def test_abstention_is_identical_to_base_and_feedback_changes_policy():
    base, _, calls = execute()
    for arm in ("p", "d", "pd"):
        assert execute(arm=arm)[2] == calls
    changed = table()
    changed["a1"] = observed("a1", .99)
    assert execute(data=changed)[2][0] == calls[0]
    assert execute(data=changed)[2][1:] != calls[1:]
    assert base["retained_utility"] >= .2


def test_missing_consumes_budget_and_does_not_erase_incumbent():
    values = {a: observed(a, None) for a in CAT} | {"reference": observed("reference", .2)}
    result, _, calls = execute(data=values)
    assert len(calls) == 8 and result["missing_count"] == 8
    assert result["retained_utility"] == .2
    score = evaluate_episode(result, values)
    assert score["oracle_utility"] is None
    assert score["curve"][0]["regret"] is None
    assert score["curve"][0]["observed_action_set_regret"] is None
    assert score["curve"][0]["retained_incumbent_observed_set_regret"] == 0


def test_failed_commit_cannot_call_evaluator():
    def commit(row):
        if row["event"] == "decision":
            raise OSError("synthetic disk failure")
    def measure(*args):
        raise AssertionError("evaluator must stay inaccessible")
    with pytest.raises(OSError):
        run_episode(QUERY, CAT, {"p": EMPTY, "d": EMPTY}, "base", measure, commit)


def test_future_changes_do_not_change_first_decision():
    first, _, calls = execute()
    changed = table()
    for action in CAT:
        if action != calls[0]:
            changed[action] = observed(action, .99)
    second, _, new_calls = execute(data=changed)
    assert new_calls[0] == calls[0]
    assert second["decisions"][0] == first["decisions"][0]


def test_p_exposure_can_change_first_action_and_d_has_reserved_steps():
    prediction = dict(decision="use", predictions={a: .6 if a == "a9" else -.1 for a in CAT},
                      ranked_actions=["a9", *[a for a in CAT if a != "a9"]])
    result, _, calls = execute({"p": prediction, "d": EMPTY}, "p")
    assert calls[0] == "a9" and result["exposure_count"] == 8
    pd, _, _ = execute({"p": prediction, "d": prediction}, "pd")
    assert [r["step"] for r in pd["decisions"] if r["exposed_lanes"] == ["d"]] == [2, 6]


def test_foreign_or_filled_missing_receipts_reject():
    bad = table()
    bad["a1"]["context_id"] = "other"
    with pytest.raises(ValueError):
        execute(data=bad)
    bad = table()
    bad["a1"]["status"] = "missing"
    with pytest.raises(ValueError):
        execute(data=bad)


def test_exact_pair_baseline_and_metric_missingness():
    values = table()
    baseline = baseline_curves(values, CAT)
    assert baseline["random_without_replacement_curve"][1]["subsets"] == 36
    assert baseline["fixed_a1_a9_utility"] == values["a9"]["utility"]
    assert baseline["oracle_utility"] == values["a9"]["utility"]
    values["a9"] = observed("a9", None)
    assert baseline_curves(values, CAT)["exact_random_pair_utility"] is None


def test_hash_journal_detects_tampering_and_forbids_restart():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "synthetic-events.jsonl"
        journal = Journal(path)
        journal({"event": "one"})
        journal({"event": "two"})
        assert len(audit_journal(path)) == 2
        with pytest.raises(FileExistsError):
            Journal(path)
        path.write_text(path.read_text().replace('"two"', '"bad"'))
        with pytest.raises(ValueError):
            audit_journal(path)


def test_prehashed_learning_events_cannot_be_rehashed_by_episode_journal():
    with tempfile.TemporaryDirectory() as tmp:
        journal = Journal(Path(tmp) / "synthetic.jsonl")
        with pytest.raises(ValueError):
            journal(dict(event="learning", event_id="a" * 64))


def test_partial_advice_abstains_without_imputation():
    partial = dict(decision="use", predictions={"a1": .5}, ranked_actions=["a1"])
    result, _, calls = execute({"p": partial, "d": EMPTY}, "p")
    assert result["exposure_count"] == 0
    assert result["advice"]["p"]["reasons"] == ["incomplete_catalog_prediction"]
    assert calls == execute()[2]


def test_scoring_rejects_changed_or_foreign_disclosures():
    result, _, calls = execute()
    changed = table()
    changed[calls[0]]["utility"] = .99
    with pytest.raises(ValueError):
        evaluate_episode(result, changed)
    changed = table()
    changed["reference"]["context_id"] = "foreign"
    with pytest.raises(ValueError):
        evaluate_episode(result, changed)


def test_ninth_step_and_outcome_contaminated_query_reject():
    with pytest.raises(ValueError):
        run_episode(QUERY, CAT, {"p": EMPTY, "d": EMPTY}, "base", lambda *a: None, lambda e: None, steps=9)
    with pytest.raises(ValueError):
        run_episode(dict(QUERY, future_outcomes=table()), CAT, {"p": EMPTY, "d": EMPTY},
                    "base", lambda *a: None, lambda e: None)


def test_primary_regret_excludes_better_original_and_retained_metric_is_secondary():
    values={a:observed(a,.05 if a=='a1' else .15) for a in CAT}|{'reference':observed('reference',.2)}
    result,_,_=execute(data=values);scores=evaluate_episode(result,values)
    assert scores['oracle_utility']==.15
    assert scores['retained_incumbent_oracle_utility']==.2
    assert scores['curve'][0]['best_selected_utility']==.05
    assert scores['curve'][0]['regret']==pytest.approx(.10)
    assert scores['curve'][0]['retained_incumbent_regret']==0.
    assert scores['primary_endpoints']['1']['regret']==pytest.approx(.10)
    assert scores['primary_endpoints']['2']['best_selected_utility']==.15
    assert scores['calls_to_threshold']['0.2']['calls'] is None
    assert scores['retained_incumbent_calls_to_threshold']['0.2']['calls']==0
    baseline=baseline_curves(values,CAT)
    assert baseline['fixed_a1_a9_utility']==.15
    assert baseline['oracle_utility']==.15
    assert baseline['retained_incumbent_oracle_utility']==.2
    assert baseline['fixed_curve'][0]['best_selected_utility']==.05
    assert baseline['random_without_replacement_curve'][0]['expected_best_selected_utility']<.2


def test_missing_selected_utility_is_not_imputed_from_original_or_later_results():
    values=table();values['a1']=observed('a1',None)
    result,_,_=execute(data=values);scores=evaluate_episode(result,values)
    assert all(r['best_selected_utility'] is None for r in scores['curve'])
    assert all(r['regret'] is None for r in scores['curve'])
    assert scores['curve'][0]['observed_best_selected_utility'] is None
    assert scores['curve'][1]['observed_best_selected_utility'] is not None
    assert all(r['retained_utility']>=.2 for r in scores['curve'])
    baseline=baseline_curves(values,CAT)
    assert baseline['fixed_curve'][0]['best_selected_utility'] is None
    assert baseline['exact_random_pair_utility'] is None


def test_missing_unselected_action_invalidates_oracle_without_changing_policy():
    original,_,chosen=execute()
    unselected=next(a for a in CAT if a not in chosen)
    values=table();values[unselected]=observed(unselected,None)
    episode,_,after=execute(data=values)
    assert after==chosen and episode['decisions']==original['decisions']
    scores=evaluate_episode(episode,values)
    assert scores['oracle_complete'] is False
    assert all(r['best_selected_utility'] is not None and r['regret'] is None for r in scores['curve'])
