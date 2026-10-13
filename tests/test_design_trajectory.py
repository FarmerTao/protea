import copy

import pytest
from test_benchmark import load_script


def document():
    base = dict(
        run_id="baseline",
        task_id="demo",
        family="synthetic",
        seed=42,
        arm="none",
        status="budget_exhausted",
        split="dev",
        agent_digest="a",
        tool_digest="t",
        initial_state_digest="i",
        events=[
            dict(
                event_id=f"e{r}",
                candidate_id=f"c{r}",
                round=r,
                status="ok",
                oracle_calls=2,
                wall_seconds=10,
                llm_tokens=100,
                metrics={"iptm": score},
                gates={"clash_free": True},
            )
            for r, score in enumerate([0.5, 0.7, 0.9], 1)
        ],
    )
    mem = copy.deepcopy(base)
    mem.update(run_id="memory", arm="dual")
    mem["events"][1]["metrics"]["iptm"] = 0.95
    return {
        "protocol": dict(schema_version=1, round_budget=3, metric="iptm", threshold=0.9, required_gates=["clash_free"]),
        "runs": [base, mem],
    }


def test_first_hit_costs_and_paired_gain():
    report = load_script("design_trajectory").score_document(document())
    assert report["paired"][0]["rounds_saved_when_both_hit"] == 1
    assert report["paired"][0]["oracle_calls_saved_when_both_hit"] == 2
    assert report["runs"][0]["first_hit"]["oracle_calls"] == 6
    assert report["runs"][0]["round_auc"] == pytest.approx(0.7)


def test_failure_costs_and_missing_gates_do_not_disappear():
    doc = document()
    run = doc["runs"][1]
    run["events"][1]["status"] = "error"
    run["events"][2]["gates"] = {}
    result = load_script("design_trajectory").score_document(doc)["runs"][1]
    assert result["censored"] and result["first_hit"] is None
    assert result["oracle_calls"] == 6
    assert result["best_eligible_score"] == 0.5


def test_incomplete_run_does_not_impute_full_horizon():
    doc = document()
    doc["runs"][1]["status"] = "running"
    doc["runs"][1]["events"] = doc["runs"][1]["events"][:1]
    report = load_script("design_trajectory").score_document(doc)
    assert report["runs"][1]["round_auc"] is None
    assert report["paired"][0]["rounds_saved_when_both_hit"] is None


@pytest.mark.parametrize("mutation", ["nan", "duplicate", "mismatch", "false_exhaustion"])
def test_invalid_comparison_rejected(mutation):
    doc = document()
    run = doc["runs"][1]
    if mutation == "nan":
        run["events"][0]["metrics"]["iptm"] = float("nan")
    elif mutation == "duplicate":
        run["events"][1]["event_id"] = "e1"
    elif mutation == "mismatch":
        run["tool_digest"] = "different-oracle"
    else:
        run["events"].pop()
    with pytest.raises(ValueError):
        load_script("design_trajectory").score_document(doc)
