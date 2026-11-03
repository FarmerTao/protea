import json
from pathlib import Path

from protein_memory.storage.case_analysis import capture_candidate_evidence
from protein_memory.storage.evidence_cards import MAX_CARD_CHARS, render_case_card
from tests.test_candidate_ingestion import ingest


def test_ingestion_preserves_real_hypothesis_metrics_and_gate(tmp_path, monkeypatch):
    fixture = json.loads((Path(__file__).parent / "fixtures/il6_r6_candidate.json").read_text())
    records, _, _ = ingest(tmp_path, monkeypatch, fixture["parent"], [fixture["candidate"]])
    record = records[1]
    evidence = record["biological_evidence"]
    assert evidence["hypothesis"] == fixture["candidate"]["metadata"]["hypothesis"]
    assert evidence["gate_evidence"] == fixture["candidate"]["metadata"]["gate_evidence"]
    assert evidence["metrics"] == fixture["candidate"]["metrics"]
    card = render_case_card(record)
    assert "agent hypothesis, unverified" in card
    assert "93.5% of binder interface residues lie in CDRs" in card
    assert "6 contacted target hotspots" in card
    assert "Score:" in card and "Gate: passed" in card
    assert len(card) <= MAX_CARD_CHARS


def test_capture_copies_explicit_evidence_not_hidden_transcript():
    raw = {
        "metadata": {"hypothesis": "test polarity", "messages": "DO_NOT_COPY", "loss": {"loss": 1}},
        "metrics": {"iptm": 0.6},
    }
    result = capture_candidate_evidence(raw)
    assert "messages" not in result
    raw["metrics"]["iptm"] = 0
    assert result["metrics"]["iptm"] == 0.6


def test_generic_tool_agent_result_analysis_has_attribution():
    record = dict(
        id="general",
        action={"kind": "tool", "name": "structure_analysis"},
        result={
            "analysis": {"summary": "Predicted interface misses the requested epitope.", "source": "analysis-tool"}
        },
    )
    card = render_case_card(record)
    assert "analysis-tool; not independently verified" in card
    assert "misses the requested epitope" in card
    assert "Score: unavailable" in card


def test_sequence_property_does_not_assert_improved_binding():
    card = render_case_card(dict(id="seq", parent_sequence="ASSA", child_sequence="AAAA"))
    assert "uncharged polar to nonpolar" in card
    assert "packing/contact effects remain untested" in card
    assert "improved" not in card


def test_weighted_loss_contributions_are_not_causal_claims():
    record = dict(
        id="loss",
        biological_evidence={
            "loss": {
                "loss": 3,
                "components": {
                    "i_con": {"raw": 1, "weight": 2, "contribution": 2},
                    "i_ptm": {"raw": 1, "weight": 1, "contribution": 1},
                },
            }
        },
    )
    card = render_case_card(record)
    assert "i_con=2" in card and "not causal mechanisms" in card


def test_explanation_budget_preserves_scores_and_limits():
    record = dict(
        id="large",
        description="x " * 1000,
        action={"summary": "y " * 1000},
        evaluation={"score": 1, "baseline_score": 2, "metric": "loss", "direction": "lower", "comparable": True},
        analysis="z " * 1000,
        biological_evidence={
            "hypothesis": "h " * 1000,
            "structure_analysis": "s " * 1000,
            "metrics": {"iptm": 0.8, "ipsae": 0.5},
        },
    )
    card = render_case_card(record)
    assert len(card) <= MAX_CARD_CHARS
    assert "delta=-1" in card and "Limits:" in card and "Recorded interpretation" in card
