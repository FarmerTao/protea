"""Synthetic analysis checks; no provider or folding calls."""

import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "integrations/opendde"))
import compare_parent_pool_runs as comparison


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def fixture(tmp):
    runs = [
        dict(
            directory=str(tmp / str(i)),
            identity=f"identity-{i}",
            condition=arm,
            pair=i // 2 + 1,
            card_sha256="common",
            parent_pool_mode="control" if arm == "A" else "exact_parent",
        )
        for i, arm in enumerate(["A", "B", "B", "A", "A", "B"])
    ]
    plan = dict(
        group="p5-synthetic",
        runs=runs,
        model="test",
        runner_sha256="runner",
        source_sha256={"source": "sha"},
        pool_provenance=dict(observations=30, physical_fold_jobs=33),
    )
    registration = tmp / "registration.json"
    write(registration, plan)
    digest = hashlib.sha256(registration.read_bytes()).hexdigest()
    for i, expected in enumerate(runs):
        folder = Path(expected["directory"])
        write(
            folder / "manifest.json",
            dict(
                task_id=f"task{i}",
                expected_agent_id=expected["identity"],
                registered_slot=i,
                registered_pair=expected["pair"],
                condition=expected["condition"],
                card_sha256="common",
                registration_sha256=digest,
                model="test",
                runner_sha256="runner",
                source_sha256={"source": "sha"},
            ),
        )
        injections = [0, 1] if expected["condition"] == "B" else []
        write(
            folder / "audit.json",
            dict(
                task_id=f"task{i}",
                status="completed",
                cycle=10,
                analysis_eligible=True,
                A10_observed=[2.0, 1.8, 1.9, 2.0, 2.0, 2.1][i],
                physical_fold_jobs=11,
                checks=dict(pool_binding_verified=True),
                pool_binding=dict(
                    verified=True,
                    source_observations=30,
                    source_physical_fold_jobs_declared=33,
                    opportunity_rounds=[0, 1],
                    opportunity_calls=3,
                    verified_injected_rounds=injections,
                    verified_injected_calls=len(injections) + bool(injections),
                    action_overlap_rounds=injections,
                    historical_sequence_replay_rounds=[0],
                    unevaluated_action_calls=0,
                    added_words_all_calls=20 * len(injections),
                ),
            ),
        )
    return registration, runs


def test_complete_screen_reports_cost_once_and_separates_calls_rounds_actions(tmp_path):
    registration, _ = fixture(tmp_path)
    result = comparison.summarize(registration)
    assert result["eligible_runs"] == 6
    assert result["mean_paired_B_minus_A"] == pytest.approx(-0.2 / 3)
    assert result["pool_source_cost_once"] == 33 and not result["benefit_established"]
    a, b = result["runs"][:2]
    assert a["pool_opportunity_rounds"] == b["pool_opportunity_rounds"] == 2
    assert a["pool_verified_injected_calls"] == 0
    assert b["pool_verified_injected_calls"] == 3 and b["pool_verified_injected_rounds"] == 2
    assert b["pool_action_overlap_rounds"] == 2 and b["pool_historical_sequence_replay_rounds"] == 1


@pytest.mark.parametrize(
    "fault",
    ["generic_only", "binding_false", "check_false", "source_count", "cost_missing", "cost_bool", "failed", "missing"],
)
def test_missing_or_invalid_pool_evidence_never_leaves_a_favorable_aggregate(tmp_path, fault):
    registration, runs = fixture(tmp_path)
    path = Path(runs[1]["directory"]) / "audit.json"
    audit = json.loads(path.read_text())
    if fault == "generic_only":
        del audit["pool_binding"]
    elif fault == "binding_false":
        audit["pool_binding"]["verified"] = False
    elif fault == "check_false":
        audit["checks"]["pool_binding_verified"] = False
    elif fault == "source_count":
        audit["pool_binding"]["source_observations"] = 29
    elif fault in {"cost_missing", "cost_bool"}:
        audit["pool_binding"]["source_physical_fold_jobs_declared"] = None if fault == "cost_missing" else True
    elif fault == "failed":
        audit.update(status="failed", analysis_eligible=False, cycle=1, A10_observed=None, physical_fold_jobs=3)
        audit["pool_binding"].update(verified=False, unevaluated_action_calls=1)
    write(path, audit)
    if fault == "missing":
        path.unlink()
    result = comparison.summarize(registration)
    assert len(result["runs"]) == 6 and result["eligible_runs"] == 5
    assert result["mean_paired_B_minus_A"] is None and result["pairs"][0]["B_minus_A"] is None
    assert result["pairs_favoring_B"] is None and not result["benefit_established"]
    if fault == "failed":
        row = result["runs"][1]
        assert result["failed_runs"] == 1 and row["physical_fold_jobs"] == 3
        assert row["pool_verified_injected_calls"] == 3 and row["pool_unevaluated_action_calls"] == 1


def test_zero_opportunity_is_not_excluded_from_the_primary_metric(tmp_path):
    registration, runs = fixture(tmp_path)
    path = Path(runs[2]["directory"]) / "audit.json"
    audit = json.loads(path.read_text())
    for name in ("opportunity", "verified_injected", "action_overlap", "historical_sequence_replay"):
        audit["pool_binding"][name + "_rounds"] = []
    for name in ("opportunity_calls", "verified_injected_calls", "added_words_all_calls"):
        audit["pool_binding"][name] = 0
    write(path, audit)
    result = comparison.summarize(registration)
    assert result["eligible_runs"] == 6 and result["runs"][2]["eligible"]
    assert result["runs"][2]["pool_opportunity_rounds"] == 0
    assert result["mean_paired_B_minus_A"] == pytest.approx(-0.2 / 3)
