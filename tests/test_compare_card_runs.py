"""Synthetic registered comparisons; no scientific data or external calls."""

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "compare_card_runs", Path(__file__).parents[1] / "integrations/opendde/compare_card_runs.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def fixture(tmp):
    runs = [
        {
            "directory": str(tmp / str(i)),
            "identity": f"identity-{i}",
            "condition": arm,
            "pair": i // 2 + 1,
            "card_sha256": arm,
        }
        for i, arm in enumerate(["A", "B", "B", "A", "A", "B"])
    ]
    plan = {
        "group": "synthetic",
        "runs": runs,
        "model": "test",
        "runner_sha256": "runner",
        "source_sha256": {"source": "sha"},
    }
    path = tmp / "registration.json"
    write(path, plan)
    plan_sha = hashlib.sha256(path.read_bytes()).hexdigest()
    losses = [2.0, 1.8, 1.9, 2.0, 2.0, 2.1]
    for i, expected in enumerate(runs):
        folder = Path(expected["directory"])
        write(
            folder / "manifest.json",
            {
                "task_id": f"task{i}",
                "expected_agent_id": expected["identity"],
                "registered_slot": i,
                "registered_pair": expected["pair"],
                "condition": expected["condition"],
                "card_sha256": expected["card_sha256"],
                "registration_sha256": plan_sha,
                "model": "test",
                "runner_sha256": "runner",
                "source_sha256": {"source": "sha"},
            },
        )
        write(
            folder / "audit.json",
            {
                "task_id": f"task{i}",
                "status": "completed",
                "cycle": 10,
                "analysis_eligible": True,
                "A10_observed": losses[i],
            },
        )
    return path, runs


def test_pairing_uses_conditions_even_when_B_runs_first_and_never_claims_confirmation(tmp_path):
    registration, _ = fixture(tmp_path)
    report = module.summarize(registration)
    assert [row["B_minus_A"] for row in report["pairs"]] == pytest.approx([-0.2, -0.1, 0.1])
    assert report["mean_paired_B_minus_A"] == pytest.approx(-0.2 / 3)
    assert report["pairs_favoring_B"] == 2 and report["eligible_runs"] == 6
    assert report["benefit_established"] is False


def test_parent_opportunity_and_actual_exposure_survive_comparison_without_filtering_zero(tmp_path):
    registration, runs = fixture(tmp_path)
    for i, (opportunities, injections) in enumerate([(2, 0), (2, 2), (0, 0)]):
        path = Path(runs[i]["directory"]) / "audit.json"
        audit = module.read(path)
        audit["parent_binding"] = {
            "opportunity_rounds": [0] if opportunities else [],
            "opportunity_calls": opportunities,
            "verified_injected_rounds": [0] if injections else [],
            "verified_injected_calls": injections,
            "added_words_all_calls": injections * 49,
            "added_bytes_all_calls": injections * 390,
        }
        write(path, audit)
    report = module.summarize(registration)
    a, b, zero = report["runs"][:3]
    assert a["parent_opportunity_rounds"] == b["parent_opportunity_rounds"] == 1
    assert a["parent_verified_injected_calls"] == 0 and b["parent_verified_injected_calls"] == 2
    assert b["parent_added_words"] == 98 and b["parent_added_bytes"] == 780
    assert zero["parent_opportunity_rounds"] == zero["parent_verified_injected_calls"] == 0
    assert zero["eligible"] and report["eligible_runs"] == 6
    assert report["runs"][3]["parent_opportunity_rounds"] is None
    assert report["mean_paired_B_minus_A"] == pytest.approx(-0.2 / 3)


@pytest.mark.parametrize(
    "fault", ["failed", "missing", "wrong_identity", "wrong_card", "wrong_registration", "nonfinite"]
)
def test_failed_missing_and_mismatched_runs_are_kept_not_cherry_picked(tmp_path, fault):
    registration, runs = fixture(tmp_path)
    folder = Path(runs[1]["directory"])
    audit = module.read(folder / "audit.json")
    manifest = module.read(folder / "manifest.json")
    if fault == "failed":
        audit.update(status="failed", analysis_eligible=False)
        write(folder / "audit.json", audit)
    elif fault == "missing":
        (folder / "audit.json").unlink()
    elif fault == "nonfinite":
        audit["A10_observed"] = float("nan")
        write(folder / "audit.json", audit)
    else:
        key = {
            "wrong_identity": "expected_agent_id",
            "wrong_card": "card_sha256",
            "wrong_registration": "registration_sha256",
        }[fault]
        manifest[key] = "different"
        write(folder / "manifest.json", manifest)
    report = module.summarize(registration)
    assert len(report["runs"]) == 6 and report["eligible_runs"] == 5
    assert report["runs"][1]["eligible"] is False
    assert report["mean_paired_B_minus_A"] is None
    assert not report["all_registered_runs_eligible"] and not report["benefit_established"]
    if fault == "failed":
        assert report["failed_runs"] == 1 and report["runs"][1]["A10_observed"] == 1.8
