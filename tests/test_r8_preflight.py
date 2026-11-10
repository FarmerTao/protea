"""R8 Pre-flight Checklist: 4 mandatory gate tests before launching a live campaign."""

from __future__ import annotations

import json
import time

import pytest

from protea.integrations.harness import normalize_harness_candidate
from protea.memory.watchdog import StallWatchdog


def test_1_harness_candidate_ingestion_contract():
    """Gate 1 (Anti-R6): Nested Harness Candidate JSON parses parent_id, gate, direction, and objective."""
    nested = {
        "cycle": 3,
        "skill_id": "cdr3-loop-repack",
        "candidate": {
            "id": "cand_15",
            "sequence": "EVQLVESGGGLVQPGGSLRLSCAASGFTFS",
            "structure_path": "/tmp/cand_15.pdb",
            "mutations": [{"chain_id": "H", "position": 42, "from_aa": "A", "to_aa": "V"}],
        },
        "lineage": {"parent_id": "cand_12", "root_id": "seed_0"},
        "evaluation": {"metrics": {"loss": 1.842, "iptm": 0.78}},
        "gate": {"passed": False, "reason": "cdr_contact_fraction_below_threshold"},
    }
    norm = normalize_harness_candidate(nested, objective_key="loss", minimize=True)
    assert norm["candidate_id"] == "cand_15"
    assert norm["parent_id"] == "cand_12"
    assert norm["objective"] == 1.842
    assert norm["direction"] == "lower"
    assert norm["gate_passed"] is False
    assert norm["gate_reason"] == "cdr_contact_fraction_below_threshold"
    assert norm["mutations"][0]["position"] == 42

    with pytest.raises(ValueError, match="SchemaError"):
        normalize_harness_candidate({"lineage": {"parent_id": "cand_12"}})


def test_3_stall_watchdog_dumps_exact_stack(tmp_path):
    """Capture the exact blocking line without discarding completed work."""
    with StallWatchdog(
        tmp_path,
        stage="STAGE_1_CTX_PREP",
        timeout=0.15,
        flight_info={"request_id": "req-42", "phase": "context_prep"},
    ) as monitor:
        time.sleep(0.5)

    assert monitor._stalled_dir.is_dir()
    stacks = (monitor._stalled_dir / "python_stacks.txt").read_text()
    inflight = json.loads((monitor._stalled_dir / "inflight.json").read_text())
    assert "test_3_stall_watchdog_dumps_exact_stack" in stacks
    assert "time.sleep(0.5)" in stacks
    assert inflight["flight_info"]["request_id"] == "req-42"
