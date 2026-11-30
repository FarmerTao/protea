"""Regression at the real Harness Candidate boundary, including a failed-run snapshot."""

import asyncio
import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.backend_fixtures import make_backend
from tests.test_structure_io import write_cif

try:
    from opendde_harness.plugin.protein_design.core.contracts import Candidate
except ModuleNotFoundError:

    class Candidate:
        def __init__(self, **kw):
            self._data = kw

        @classmethod
        def model_validate(cls, data):
            return cls(**data)

        def model_dump(self, mode="json"):
            return copy.deepcopy(self._data)


def ingest(tmp_path, monkeypatch, parent, children):
    try:
        import opendde_harness.plugin.protein_design.core.runtime as runtime

        if hasattr(runtime, "evaluation_protocol_id"):
            monkeypatch.setattr(runtime, "evaluation_protocol_id", lambda cfg: "fixture")
        else:
            import protea.integrations.harness as h_mod

            monkeypatch.setattr(h_mod, "protocol_id", lambda cfg: "fixture")
    except ModuleNotFoundError:
        import protea.integrations.harness as h_mod

        monkeypatch.setattr(h_mod, "protocol_id", lambda cfg: "fixture")
    b, _, _ = make_backend(tmp_path)
    from unittest.mock import AsyncMock

    b.extract_conversation = AsyncMock(return_value={"status": "completed"})
    saved = {}

    def rpc(op, args=None, **kw):
        if op == "observation_get":
            return saved.get(args["id"])
        if op == "observation_record":
            saved[args["observation"]["id"]] = copy.deepcopy(args["observation"])
            return dict(id=args["observation"]["id"])
        if op == "observation_record_batch":
            out = []
            for obs in args["observations"]:
                saved[obs["id"]] = copy.deepcopy(obs)
                out.append(dict(id=obs["id"]))
            return out
        raise AssertionError(op)

    b._rpc = rpc
    cfg = SimpleNamespace(
        target="IL6_EPI05",
        minimize=True,
        objective_key="loss",
        design_type="antibody",
        hotspots=[],
        fixed_residues={},
        target_chain_ids=["A"],
        binder_chains=["D"],
    )

    def run(p, c, cycle=1):
        return asyncio.run(
            b.record_cycle(
                task_id="actual-boundary",
                cycle=cycle,
                config=cfg,
                parent=p,
                candidates=c,
                skill_id="cdr-point-mutation",
            )
        )

    run(parent, children, cycle=0 if parent is None else 1)
    return list(saved.values()), run, saved


@pytest.mark.parametrize("objects", [False, True])
def test_real_snapshot_preserves_parent_gate_and_actual_edits(tmp_path, monkeypatch, objects):
    fixture = json.loads((Path(__file__).parent / "fixtures/il6_r6_candidate.json").read_text())
    parent, child = fixture["parent"], fixture["candidate"]
    if objects:
        parent, child = Candidate.model_validate(parent), Candidate.model_validate(child)
    rows, run, saved = ingest(tmp_path, monkeypatch, parent, [child])
    case = rows[1]
    assert case["parent_sequence"] == fixture["parent"]["sequence"]
    assert case["outcome"] == dict(
        objective=1.8530245605408253,
        scoring_status="recorded",
        direction="lower",
        objective_key="loss",
        parent_objective=2.0019339747328404,
        gate_passed=True,
        gate_reason="contacted_hotspot",
    )
    edits = [f"{a}{i}{b}" for i, (a, b) in enumerate(zip(case["parent_sequence"], case["sequence"]), 1) if a != b]
    assert edits == ["I51V", "S54T", "D57N", "T58S"]
    run(child, [], 2)
    assert len(saved) == 2
    assert list(saved.values())[1] == case


@pytest.mark.parametrize("value,expected", [(0.0, False), (1.0, True), (None, None)])
def test_metrics_gate_and_unlinked_parent_remain_honest(tmp_path, monkeypatch, value, expected):
    parent = Candidate(candidate_id="p", sequence="AAAA", objective=2.0)
    child = Candidate(
        candidate_id="c",
        sequence="AAAC",
        objective=1.5,
        metrics={} if value is None else {"gate_passed": value},
        metadata={"parent_id": "not-p", "parent_objective": 999},
    )
    with pytest.raises(ValueError, match="verified parent sequence"):
        ingest(tmp_path, monkeypatch, parent, [child])


def test_metadata_failed_gate_overrides_metrics_pass(tmp_path, monkeypatch):
    child = Candidate(
        candidate_id="c",
        sequence="AAAA",
        metrics={"gate_passed": 1},
        metadata={"gate_passed": False, "gate_evidence": {"reason": "no_contact"}},
    )
    rows, _, _ = ingest(tmp_path, monkeypatch, None, [child])
    assert rows[0]["outcome"]["gate_passed"] is False
    assert rows[0]["outcome"]["gate_reason"] == "no_contact"
    assert rows[0]["outcome"]["scoring_status"] == "unavailable"


def test_mutation_positions_and_from_are_derived_not_trusted(tmp_path, monkeypatch):
    fixture = json.loads((Path(__file__).parent / "fixtures/il6_r6_candidate.json").read_text())
    rows, run, saved = ingest(tmp_path, monkeypatch, fixture["parent"], [fixture["candidate"]])
    case = rows[1]
    assert all(m["from"] == case["parent_sequence"][m["position"] - 1] for m in case["action"]["mutations"])
    assert case["action"]["mutations"][0]["position"] == 51
    assert case["lineage_status"] == "verified_parent"
    assert case["position_semantics"]["action.mutations.position"] == "one_based_candidate_sequence_position"
    orphan = copy.deepcopy(fixture["candidate"])
    orphan["candidate_id"] = "unlinked"
    orphan["metadata"]["parent_id"] = "missing"
    before = copy.deepcopy(saved)
    with pytest.raises(ValueError, match="verified parent sequence"):
        run(fixture["parent"], [orphan])
    assert saved == before


def _structure_case(tmp_path):
    """One recorded observation plus the manifest that binds it into a case."""
    from protea import ProteaMemory
    from tests.backend_fixtures import Fixture

    cif = tmp_path / "complex.cif"
    write_cif(cif, [dict(auth_asym_id="A", label_asym_id="A", auth_seq_id="1")])
    memory = ProteaMemory(tmp_path / "memory", embedder=Fixture(), artifact_roots=[tmp_path])
    observed = memory.record_observation(
        dict(id="obs-1", structure_path=str(cif), chain_roles={"A": "target"}, sequence="A")
    )

    def supplied(observation_id=observed):
        return [
            dict(
                source_tool_call_id="call-1",
                manifest=dict(
                    schema="protein-artifacts-v1",
                    target="T",
                    protocol="p",
                    conditions={},
                    candidates=[
                        dict(
                            candidate_id="c1",
                            structure_path=str(cif),
                            chain_roles={"A": "target"},
                            source_observation_id=observation_id,
                        )
                    ],
                ),
            )
        ]

    return memory, cif, supplied


def test_structure_rewritten_after_the_observation_is_rejected(tmp_path):
    from protea.memory.protein_case import snapshot

    memory, cif, supplied = _structure_case(tmp_path)
    try:
        assert snapshot(memory, supplied(), target="T", protocol="p") is not None
        write_cif(
            cif,
            [
                dict(auth_asym_id="A", label_asym_id="A", auth_seq_id="1"),
                dict(auth_asym_id="A", label_asym_id="A", auth_seq_id="2"),
            ],
        )
        with pytest.raises(ValueError, match="changed since the observation"):
            snapshot(memory, supplied(), target="T", protocol="p")
    finally:
        memory.close()


def test_missing_source_observation_is_rejected(tmp_path):
    from protea.memory.protein_case import snapshot

    memory, _, supplied = _structure_case(tmp_path)
    try:
        with pytest.raises(ValueError, match="no longer exists"):
            snapshot(memory, supplied(observation_id="obs-missing"), target="T", protocol="p")
    finally:
        memory.close()
