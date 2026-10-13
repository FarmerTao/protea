import json
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from protein_memory.design_bridge import DesignMemoryBridge, design_runner_class


class Store:
    def __init__(self):
        self.calls, self.records = [], []

    def recall(self, *args, **kwargs):
        self.calls.append(kwargs)
        mode = kwargs.get("mode", "text")
        return [{"id": mode, "content": "prior evidence", "metric": mode, "governance": {"state": "active"}}]

    def remember(self, content, **fields):
        self.records.append({"content": content, **fields})
        return {"id": str(len(self.records))}


@pytest.fixture
def bridge(tmp_path):
    return DesignMemoryBridge(Store(), audit_path=tmp_path / "audit.jsonl")


def test_dual_queries_actual_parent_chains_and_structure(bridge):
    bridge.set_parent(
        target="T", parent={"sequence": {"B": "AAAA", "C": "CCCC"}, "structure_path": "/complex.pdb"}, cycle=0
    )
    result = bridge.search("failure evidence")
    assert [q.get("sequence") for q in bridge.store.calls if q.get("mode") == "sequence"] == ["AAAA", "CCCC"]
    assert bridge.store.calls[-1]["structure_path"] == "/complex.pdb"
    assert all(q["target"] == "T" for q in bridge.store.calls)
    assert len(result) == 3  # Same evidence found in two sequence chains is not doubled.


def test_missing_modality_is_audited_not_fabricated(bridge):
    bridge.set_parent(target="T", parent={"sequence": {"B": "AXXX"}}, cycle=0)
    bridge.search("query")
    audit = json.loads(bridge.audit_path.read_text())
    assert audit["skipped"] == ["sequence:B:masked_parent", "structure:missing_parent_structure"]
    assert len(bridge.store.calls) == 1


def test_full_outcome_and_structure_preserved_per_chain(bridge):
    candidate = {
        "sequence": {"B": "AAAA", "C": "CCCC"},
        "structure_path": ["/a.pdb", "/b.pdb"],
        "iptm": 0.6,
        "hotspot_check_passed": False,
    }
    outcome = {"status": "evaluated", "candidates": [candidate]}
    bridge.record_cycle(cycle=2, design_request={"target": "T", "run_id": "r"}, outcome=outcome)
    assert len(bridge.store.records) == 2
    assert bridge.store.records[0]["metadata"]["cycle_outcome"] == outcome
    assert bridge.store.records[0]["structure_path"] == "/a.pdb"
    assert bridge.store.records[0]["sequence"] == "AAAA"


def test_evidence_not_truncated_to_fit(tmp_path):
    memory = DesignMemoryBridge(Store(), arm="text", audit_path=tmp_path / "audit", max_bytes=2)
    memory.set_parent(target="T", parent={}, cycle=0)
    assert memory.search("query") == []


@dataclass
class Result:
    success: bool
    data: dict


class Host:
    def run_design(self, parent_binder, **kwargs):
        try:
            self.long_term_memory.search("query")
        except Exception:
            pass  # Real host does the same; bridge must detect degraded arms.
        return Result(True, {})


def test_host_swallowed_retrieval_error_fails_benchmark(bridge):
    def fail(*args, **kwargs):
        raise RuntimeError("service down")

    bridge.store.recall = fail
    runner = design_runner_class(Host, memory_factory=lambda: bridge, audit_path=bridge.audit_path, run_id="r")()
    runner.target = SimpleNamespace(name="T")
    runner.current_cycle = 0
    runner._start_long_term_memory()
    with pytest.raises(RuntimeError, match="service down"):
        runner.run_design({"sequence": {"B": "AAAA"}})


def test_unverified_native_skill_not_injected(bridge):
    bridge.store.recall = lambda *a, **k: [
        {"id": "native-skill", "content": "unverified procedure", "governance": {"state": "unverified"}}
    ]
    bridge.set_parent(target="T", parent={}, cycle=0)
    assert bridge.search("query") == []


def test_prompt_budget_keeps_summary_without_repeating_full_trajectory(bridge):
    bridge.max_bytes = 700
    bridge.store.recall = lambda *a, **k: [
        {
            "id": "e",
            "content": "Candidate failed epitope gate at ipTM 0.91",
            "governance": {"state": "active"},
            "metadata": {"full_trajectory": "x" * 100000},
            "sources": ["audit#cycle=2"],
        }
    ]
    bridge.set_parent(target="T", parent={}, cycle=3)
    result = bridge.search("query")
    assert len(result) == 1
    assert "full_trajectory" not in result[0]
    assert "audit#cycle=2" in result[0]


def test_flat_host_metrics_are_preserved_in_summary(bridge):
    bridge.record_cycle(
        cycle=0,
        design_request={"target": "T", "run_id": "r"},
        outcome={"status": "evaluated", "candidates": [{"iptm": 0.0, "hotspot_check_passed": False}]},
    )
    record = bridge.store.records[0]
    assert record["outcome"]["metrics"]["iptm"] == 0.0
    assert json.loads(record["content"])["gates"]["hotspot_check_passed"] is False
