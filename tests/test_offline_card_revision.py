"""Offline candidate lifecycle tests with mock Laya, no real model/folding calls."""

import hashlib
import importlib.util
import json
from pathlib import Path
from unittest.mock import patch

import pytest

spec = importlib.util.spec_from_file_location(
    "offline_card_revision", Path(__file__).parents[1] / "integrations/opendde/offline_card_revision.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def source():
    content = "Tested benefit belongs to its measured parent."
    card = {"id": "fixture-card", "content": content, "content_sha256": hashlib.sha256(content.encode()).hexdigest()}
    audit = {
        "task_id": "fixture-task",
        "status": "completed",
        "identity_scope_verified": True,
        "all_jobs_real": True,
        "budget_ok": True,
        "B_records_in_baseline_history": [],
        "B_records_in_production_memory": 0,
        "structures": [{"ledger_hash_matches": True}],
        "card_sha256": card["content_sha256"],
        "card_manifest_hash_matches": True,
        "pairs": [],
    }
    for prefix, a, b in [(3, 2.0, 1.9), (6, 1.8, 2.0)]:
        audit["pairs"].append(
            {
                "prefix": prefix,
                "A1_A2_inputs_identical": True,
                "card_present_B": True,
                "card_absent_A1_A2": True,
                "card_hash_matches": True,
                "provider_models_match": True,
                "A1_A2_disagreement": True,
                "A1_B_disagreement": True,
                "provider_inputs": {arm: {"status": "matched"} for arm in ["A1", "A2", "B"]},
                "arms": {
                    "A1": {"single_substitution": True, "loss": a},
                    "B": {"single_substitution": True, "loss": b},
                    "A2": {"single_substitution": True, "A2_has_no_fold": True},
                },
            }
        )
    return card, audit


def fake_judge(choice, *, complete=True):
    calls = []

    def transport(payload):
        calls.append(payload)
        return {
            "model": "test-laya",
            "answers": {"operation": {"type": "choice", "choice": choice, "confidence": 0.1}},
            "context_complete": complete,
        }

    return module.RecordedLaya(transport=transport), calls


@pytest.mark.parametrize("choice", ["keep", "revise", "withdraw"])
def test_one_local_choice_records_both_loss_signs_without_publishing(choice):
    card, audit = source()
    judge, calls = fake_judge(choice)
    result = module.propose(card, audit, judge)
    assert result["operation"] == choice and len(calls) == 1
    assert result["publication"] is False and result["new_fold_calls"] == 0
    assert calls[0]["state"]["paired_tests"][0]["B_minus_A1"] == pytest.approx(-0.1)
    assert calls[0]["state"]["paired_tests"][1]["B_minus_A1"] == pytest.approx(0.2)
    assert card["content"] == "Tested benefit belongs to its measured parent."
    if choice == "revise":
        assert "-0.10000, +0.20000" in result["proposed_card"]["content"]
    elif choice == "keep":
        assert result["proposed_card"]["content_sha256"] == card["content_sha256"]
    else:
        assert result["proposed_card"] is None


@pytest.mark.parametrize("complete", [False, None])
def test_incomplete_model_context_holds_without_automatic_withdrawal(complete):
    judge, calls = fake_judge("withdraw", complete=complete)
    result = module.propose(*source(), judge)
    assert len(calls) == 1 and result["operation"] == "hold" and result["proposed_card"] is None
    assert result["judgment"]["fallback"] == "ValueError"


@pytest.mark.parametrize(
    "fault", ["running", "wrong_card", "leak", "unmatched_input", "nonfinite", "missing_pair", "bad_hash"]
)
def test_invalid_evidence_does_not_call_laya(fault):
    card, audit = source()
    if fault == "running":
        audit["status"] = "running"
    elif fault == "wrong_card":
        audit["card_sha256"] = "other"
    elif fault == "leak":
        audit["B_records_in_production_memory"] = 1
    elif fault == "unmatched_input":
        audit["pairs"][0]["provider_inputs"]["B"]["status"] = "unverified"
    elif fault == "nonfinite":
        audit["pairs"][0]["arms"]["B"]["loss"] = float("nan")
    elif fault == "missing_pair":
        audit["pairs"].pop()
    else:
        audit["structures"][0]["ledger_hash_matches"] = False
    judge, calls = fake_judge("revise")
    with pytest.raises(ValueError):
        module.propose(card, audit, judge)
    assert calls == []


def test_cli_reserves_output_and_refuses_a_second_draw(tmp_path):
    card, audit = source()
    c, a, out = tmp_path / "card.json", tmp_path / "audit.json", tmp_path / "output"
    c.write_text(json.dumps(card))
    a.write_text(json.dumps(audit))
    judge, calls = fake_judge("revise")
    with (
        patch.object(module, "RecordedLaya", return_value=judge),
        patch("sys.argv", ["revision", "--card", str(c), "--audit", str(a), "--out", str(out)]),
    ):
        module.main()
        with pytest.raises(FileExistsError):
            module.main()
    assert len(calls) == 1
    assert json.loads((out / "decision.json").read_text())["publication"] is False
    assert json.loads((out / "raw_response.json").read_text())["context_complete"] is True
