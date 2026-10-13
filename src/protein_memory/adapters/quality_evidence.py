"""Opt-in Harness integration: carry completed admission facts into observations."""

import json
from pathlib import Path

from protein_memory.remote import RemoteMemoryStore


class QualityRemoteStore(RemoteMemoryStore):
    def evolve(self, operation, **kwargs):
        if operation == "observe":
            task, separator, candidate = kwargs.get("run_id", "").partition(":")
            if not separator or not task.isalnum():
                raise ValueError("Invalid task-bound observation")
            path = Path.home() / ".opendde_harness/protein_design" / task / "search_history.json"
            history = json.loads(path.read_text())
            hits = [x for x in history if x["candidate_id"] == candidate]
            if len(hits) != 1:
                raise ValueError("Observation must match completed search history")
            row = hits[0]
            if row["sequence"] != kwargs["sequence"] or row["objective"] != kwargs["scores"]["loss"]:
                raise ValueError("Admission sequence or score binding mismatch")
            metadata = row.get("metadata", {})
            context = {
                "hypothesis": metadata.get("hypothesis"),
                "strategy": metadata.get("strategy"),
                "expected_outcome": next(
                    (
                        metadata[k]
                        for k in (
                            "expected_effect",
                            "expected_mechanism",
                            "expected_gate_effect",
                            "expected_effect_on_gates",
                        )
                        if isinstance(metadata.get(k), str)
                    ),
                    None,
                ),
                "gate_reason": row.get("gate_reason"),
            }
            # Agent claims are recorded verbatim as claims, never as measured mechanisms.
            kwargs["decision_context"] = {k: v for k, v in context.items() if isinstance(v, str)}
            kwargs["admission"] = {
                "population_action": row.get("population_action", "unknown"),
                "gate_passed": row.get("metadata", {}).get("gate_passed"),
            }
        return super().__getattr__("evolve")(operation, **kwargs)
