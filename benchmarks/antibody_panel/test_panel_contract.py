"""Synthetic contract check using a real frozen target, with zero model calls."""
from pathlib import Path
import json
import tempfile

from benchmarks.antibody_panel.panel_agent import (PanelTools, live_context,
                                                     native_query_sequence, observe_receipt)
from benchmarks.antibody_panel.panel_backend import PanelBackend
from benchmarks.antibody_panel.panel_memory import dream_evidence_window
from protein_memory.memory.context_dream import validate_episode


class FakeMemory:
    identity = "contract-fixture-only"


def main():
    with tempfile.TemporaryDirectory(prefix="panel-contract-") as tmp:
        root = Path(tmp)
        backend = PanelBackend(target="PDL1", output=root / "tools",
            gpu_uuid="GPU-1ff44b4a-0ada-17dc-f50a-c30a2300d596")
        memory = FakeMemory()
        for paradigm in ("llm_cdr_edit", "diffusion_cdr_generation"):
            path = root / paradigm
            path.mkdir()
            tools = PanelTools(backend, memory, path, paradigm, "fixture-" + paradigm, 101)
            for rnd in range(1, 11):
                tools.round = rnd
                tools.round_counts = {}
                tools.close_round()
            assert len(tools.slots) == 40
            assert [x["slot"] for x in tools.slots] == list(range(1, 41))
            assert all(x["status"] == "not_attempted" for x in tools.slots)
            parent = path / "source-sequence.json"
            parent.write_text(json.dumps(backend.original_sequences, sort_keys=True))
            c = live_context(backend, paradigm, parent if paradigm == "llm_cdr_edit" else None)
            assert bool(c["parent"]) == (paradigm == "llm_cdr_edit")
            assert len(c["consumed_inputs"]) == (2 if paradigm == "llm_cdr_edit" else 1)
            assert c["mode"] == ("sequence_edit" if paradigm == "llm_cdr_edit" else "constrained_generation")
            assert c["fixed_regions"] and c["redesign_regions"]
            assert c["consumed_inputs"][0]["role"] == "fixed_constraint"
            if paradigm == "diffusion_cdr_generation":
                assert c["initial_state"] is None and c["parent"] is None
                try:
                    live_context(backend, paradigm, parent)
                except ValueError as exc:
                    assert "cannot invent" in str(exc)
                else:
                    raise AssertionError("Constrained generation accepted a fabricated parent")
            else:
                try:
                    live_context(backend, paradigm, None)
                except ValueError as exc:
                    assert "actually consumed" in str(exc)
                else:
                    raise AssertionError("Sequence editing accepted a missing input")
            row = {"slot": 1, "status": "failed", "operation": paradigm,
                   "parent_path": str(parent) if paradigm == "llm_cdr_edit" else None,
                   "error_type": "SyntheticFixture"}
            episode = observe_receipt(path, backend, memory, row,
                                      {"status": "failed", "artifact_id": "fixture"})
            protocol = {"schema_version": 2, "operation": "context_conditioned_design_batch",
                "evaluation_protocol": "antibody-pair-iptm-best40-v1",
                "allowed_parameters": {"operation": [paradigm]}, "samples_per_batch": 1,
                "artifact_roots": [str(path), str(backend.cropped_path)]}
            assert validate_episode(episode, protocol)["classification"] == "adverse"
        # Multi-chain native retrieval must consume one real heavy sequence,
        # including when the chosen input is an evaluated descendant.
        for target in ("PDL1", "HER2", "EGFR", "IL7RA", "TNF"):
            b = PanelBackend(target=target, output=root / target,
                gpu_uuid="GPU-1ff44b4a-0ada-17dc-f50a-c30a2300d596")
            chain, sequence = native_query_sequence(b, b.original_sequences)
            assert b.history_prep["roles"][chain] == "H"
            assert sequence == b.original_sequences[chain] and "/" not in sequence
            if target == "HER2":
                selected = dict(b.original_sequences)
                selected[chain] = sequence[:101] + ("A" if sequence[101] != "A" else "C") + sequence[102:]
                assert native_query_sequence(b, selected) == (chain, selected[chain])
                assert selected[chain] != sequence
        assert dream_evidence_window([f"id-{i}" for i in range(36)]) == [
            f"id-{i}" for i in range(6, 36)]
        print("panel_contract_passed: 2 contexts, 80 fixed slots, 2 failed receipts, 0 model calls")


if __name__ == "__main__":
    main()
