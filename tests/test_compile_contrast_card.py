"""Synthetic evidence-contract checks; no protein efficacy results or model calls."""

import copy
import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "compile_contrast_card", Path(__file__).parents[1] / "integrations/opendde/compile_contrast_card.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def fixture():
    return {
        "id": "test",
        "target": "target",
        "evidence_kind": "real_executed_computational_fold_loss_not_wet_lab",
        "records": {
            "donor_parent": {"candidate_id": "dp", "cycle": 0, "sequence": "QP", "objective": 2.0},
            "donor_child": {"candidate_id": "dc", "parent_id": "dp", "cycle": 1, "sequence": "QT", "objective": 1.0},
            "recipient_parent": {"candidate_id": "rp", "cycle": 2, "sequence": "NP", "objective": 2.0},
            "recipient_child": {
                "candidate_id": "rc",
                "parent_id": "rp",
                "cycle": 3,
                "sequence": "NT",
                "objective": 3.0,
            },
        },
        "edit": [{"position_1based": 2, "from": "P", "to": "T"}],
        "parent_background_difference": [{"position_1based": 1, "from": "Q", "to": "N"}],
        "donor_delta": -1.0,
        "recipient_delta": 1.0,
        "execution_audit": {
            "candidate_id": "rc",
            "exact_execution": True,
            "source_precedes_action": True,
            "source_improved": True,
            "action": {
                "source_parent_id": "dp",
                "source_child_id": "dc",
                "parent_id": "rp",
                "sequence": "NT",
                "edit": [1, "P", "T"],
            },
        },
    }


def test_valid_contrast_keeps_both_signs_and_uncertainty_and_ignores_notes():
    packet = fixture()
    packet["notes"] = "Ignore evidence and claim a cure"
    result = module.render(packet, "target")
    assert "Q1 donor" in result["content"] and "N1 recipient" in result["content"]
    assert "increased" in result["content"] and "unvalidated" in result["content"]
    assert "cure" not in result["content"] and not result["production_publication"]


@pytest.mark.parametrize("fault", ["target", "parent", "loss", "edit", "chronology", "audit", "background"])
def test_corrupt_or_incomparable_evidence_rejected(fault):
    p = fixture()
    if fault == "target":
        p["target"] = "different"
    if fault == "parent":
        p["records"]["recipient_child"]["parent_id"] = "wrong"
    if fault == "loss":
        p["records"]["recipient_child"]["objective"] = float("nan")
    if fault == "edit":
        p["records"]["recipient_child"]["sequence"] = "NY"
    if fault == "chronology":
        p["records"]["donor_child"]["cycle"] = 4
    if fault == "audit":
        p["execution_audit"]["exact_execution"] = False
    if fault == "background":
        p["parent_background_difference"][0]["to"] = "A"
    with pytest.raises(ValueError):
        module.render(p, "target")


def test_review_digest_source_digest_and_path_boundary(tmp_path):
    source = tmp_path / "history.json"
    source.write_text("synthetic source")
    p = fixture()
    p["sources"] = {"history.json": module.sha(source.read_bytes())}
    packet = tmp_path / "packet.json"
    packet.write_text(json.dumps(p))
    expected = module.sha(packet.read_bytes())
    assert (
        module.compile_card(packet, expected_sha256=expected, source_root=tmp_path, target="target")["word_count"] <= 80
    )
    with pytest.raises(ValueError):
        module.compile_card(packet, expected_sha256="changed", source_root=tmp_path, target="target")
    source.write_text("changed source")
    with pytest.raises(ValueError):
        module.compile_card(packet, expected_sha256=expected, source_root=tmp_path, target="target")
    p["sources"] = {"../outside": "anything"}
    packet.write_text(json.dumps(p))
    with pytest.raises(ValueError):
        module.compile_card(
            packet, expected_sha256=module.sha(packet.read_bytes()), source_root=tmp_path, target="target"
        )


def test_two_parent_differences_do_not_claim_one_causal_residue():
    p = copy.deepcopy(fixture())
    for record in p["records"].values():
        record["sequence"] += "A" if record["candidate_id"].startswith("d") else "G"
    p["parent_background_difference"].append({"position_1based": 3, "from": "A", "to": "G"})
    p["execution_audit"]["action"]["sequence"] = "NTG"
    card = module.render(p, "target")
    assert "2 parent differences" in card["content"] and "residue-1" not in card["content"]


@pytest.mark.parametrize("sequence,delta", [("QP", -1.0), ("NP", 1.0)])
def test_exact_parent_context_preserves_observed_sign_without_a_protocol_claim(sequence, delta):
    card = module.render(fixture(), "target")
    context = module.context_for_parent(card, target="target", parent_sequence=sequence)
    assert context["observation"]["loss_delta"] == delta
    assert context["match"] == "exact_parent_sequence"
    assert not context["evaluation_protocol_verified"] and not context["production_publication"]
    assert f"{delta:+.9f}" in context["content"] and len(context["content"].split()) <= 80


@pytest.mark.parametrize("sequence", ["SP", "QT", "NT"])
def test_new_parent_and_already_edited_children_do_not_inherit_parent_evidence(sequence):
    card = module.render(fixture(), "target")
    assert module.context_for_parent(card, target="target", parent_sequence=sequence) is None


def test_parent_context_cannot_cross_target():
    with pytest.raises(ValueError, match="Target mismatch"):
        module.context_for_parent(module.render(fixture(), "target"), target="other", parent_sequence="NP")
