import json
from pathlib import Path

from protein_memory.observations import capture_candidate_evidence
from tests.test_candidate_ingestion import ingest


def test_ingestion_preserves_real_hypothesis_metrics_and_gate(tmp_path, monkeypatch):
    fixture = json.loads((Path(__file__).parent / "fixtures/il6_r6_candidate.json").read_text())
    records, _, _ = ingest(tmp_path, monkeypatch, fixture["parent"], [fixture["candidate"]])
    record = records[1]
    evidence = record["biological_evidence"]
    assert evidence["hypothesis"] == fixture["candidate"]["metadata"]["hypothesis"]
    assert evidence["gate_evidence"] == fixture["candidate"]["metadata"]["gate_evidence"]
    assert evidence["metrics"] == fixture["candidate"]["metrics"]


def test_capture_copies_explicit_evidence_not_hidden_transcript():
    raw = {
        "metadata": {"hypothesis": "test polarity", "messages": "DO_NOT_COPY", "loss": {"loss": 1}},
        "metrics": {"iptm": 0.6},
    }
    result = capture_candidate_evidence(raw)
    assert "messages" not in result
    raw["metrics"]["iptm"] = 0
    assert result["metrics"]["iptm"] == 0.6
