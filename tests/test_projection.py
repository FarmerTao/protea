"""Test projection-based evolution judgment."""

import pytest

from protein_memory.memory.projection import project_evolution_evidence


def test_project_evolution_evidence_basic():
    """Test basic projection with simple improvement case."""
    group = {
        "target": "CRLF2",
        "evaluation": {
            "metric": "loss",
            "direction": "lower_better",
        },
        "intervention": "adjust_loop",
        "roots": {"parent_0", "parent_1", "parent_2"},
    }

    evidence_records = [
        {
            "run_id": f"child_{i}",
            "parent_id": f"parent_{i % 3}",
            "evaluation": {"loss": 1.0 - 0.05 * (i + 1)},  # +1 to avoid delta=0
            "parent_evaluation": {"loss": 1.0},
            "mutations": [{"chain_id": "H", "position": 100 + i, "from_aa": "D", "to_aa": "F"}],
            "pose_irmsd_A": 1.2,
            "metadata": {"single_change": True},
        }
        for i in range(12)
    ]

    state = project_evolution_evidence(group, evidence_records)

    # Check structure
    assert "target" in state
    assert "evidence" in state
    assert "examples" in state

    # Check evidence
    evidence = state["evidence"]
    assert evidence["comparable"] == 12
    assert evidence["improved"] == 12  # All improved (delta > 0.01)
    assert evidence["worsened"] == 0
    assert evidence["improvement_rate"] == 1.0

    # Check independence
    independence = evidence["independence"]
    assert independence["distinct_roots"] == 3
    assert independence["distinct_parents"] == 3
    assert independence["attempts_per_parent_avg"] == 4.0

    # Check examples
    examples = state["examples"]
    assert len(examples["best_improvements"]) > 0
    assert len(examples["worst_regressions"]) == 0


def test_project_evolution_evidence_mixed():
    """Test projection with mixed results."""
    group = {
        "target": "CRLF2",
        "evaluation": {
            "metric": "objective",
            "direction": "lower_better",
        },
        "intervention": "adjust_loop",
        "roots": {"parent_0"},
    }

    evidence_records = [
        # 3 improvements
        {"run_id": "c1", "parent_id": "p0", "evaluation": {"objective": 0.90}, "parent_evaluation": {"objective": 1.0}, "mutations": [], "metadata": {}},
        {"run_id": "c2", "parent_id": "p0", "evaluation": {"objective": 0.92}, "parent_evaluation": {"objective": 1.0}, "mutations": [], "metadata": {}},
        {"run_id": "c3", "parent_id": "p0", "evaluation": {"objective": 0.88}, "parent_evaluation": {"objective": 1.0}, "mutations": [], "metadata": {}},
        # 2 regressions
        {"run_id": "c4", "parent_id": "p0", "evaluation": {"objective": 1.05}, "parent_evaluation": {"objective": 1.0}, "mutations": [], "metadata": {}},
        {"run_id": "c5", "parent_id": "p0", "evaluation": {"objective": 1.10}, "parent_evaluation": {"objective": 1.0}, "mutations": [], "metadata": {}},
    ]

    state = project_evolution_evidence(group, evidence_records)

    evidence = state["evidence"]
    assert evidence["comparable"] == 5
    assert evidence["improved"] == 3
    assert evidence["worsened"] == 2
    assert 0.5 < evidence["improvement_rate"] < 0.7


def test_project_evolution_evidence_empty():
    """Test projection with no scored records."""
    group = {
        "target": "CRLF2",
        "evaluation": {"metric": "loss", "direction": "lower_better"},
        "intervention": "adjust_loop",
        "roots": set(),
    }

    evidence_records = []

    state = project_evolution_evidence(group, evidence_records)

    assert state["evidence"]["comparable"] == 0
    assert state["evidence"]["improved"] == 0
    assert "no data" in state["evidence"]["median_change_description"]


def test_token_budget():
    """Verify projected state is within token budget (~350 tokens)."""
    import json

    group = {
        "target": "CRLF2",
        "evaluation": {"metric": "loss", "direction": "lower_better"},
        "intervention": "adjust_loop",
        "roots": {f"parent_{i}" for i in range(10)},
    }

    # Large evidence set (50 records)
    evidence_records = [
        {
            "run_id": f"child_{i}",
            "parent_id": f"parent_{i % 10}",
            "evaluation": {"loss": 1.0 - 0.01 * i},
            "parent_evaluation": {"loss": 1.0},
            "mutations": [{"chain_id": "H", "position": 100 + i, "from_aa": "D", "to_aa": "F"}],
            "pose_irmsd_A": 1.2,
            "metadata": {"single_change": True},
        }
        for i in range(50)
    ]

    state = project_evolution_evidence(group, evidence_records)

    # Estimate token count (chars / 4)
    serialized = json.dumps(state, ensure_ascii=False)
    estimated_tokens = len(serialized) // 4

    # Should be well under 2000 token budget
    assert estimated_tokens < 2000
    # Ideally under 500 for typical case
    assert estimated_tokens < 500


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
