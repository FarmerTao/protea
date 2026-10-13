"""Matched five-target text/full memory client for antibody Agent decisions.

Both arms read the same immutable H records.  Only the full arm additionally
uses native sequence/interface retrieval and the production Laya/Dream API.
No memory response executes a design action.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from datetime import datetime, timezone

from benchmarks.antibody_panel.interface_roles import matching_interfaces
from protein_memory.protein import ESMEmbedder
from protein_memory.remote import RemoteMemoryStore


ROOT = Path("/home/zkln/.opendde_harness/protea/antibody-panel-20261004")
H_INDEX = ROOT / "H-index-v1/index.json"
INTERFACE_INDEX = ROOT / "H-interface-index-v2/index.json"
H_MANIFEST_SHA = "b9400b24afa0fcab80bd731e31cafad98557fbeebd11dff2ab25e7f92639c507"
MODEL = Path(
    "/data/tyy/cache/models--facebook--esm2_t12_35M_UR50D/"
    "snapshots/6fbf070e65b0b7291e7bbcd451118c216cff79d8"
)
ENDPOINT = "http://127.0.0.1:18827"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def append(path: Path, payload: dict):
    with path.open("a") as handle:
        handle.write(canonical(payload) + "\n")


def dream_evidence_window(observed_ids: list[str]) -> list[str]:
    """Use the prospectively registered latest-30 window accepted by procedure-v7."""
    if not observed_ids or len(set(observed_ids)) != len(observed_ids):
        raise ValueError("Dream needs unique completed observation IDs")
    return list(observed_ids[-30:])


class PanelMemory:
    def __init__(self, *, identity: str, arm: str, target: str, protocol: dict,
                 output: Path, source_pdb: str, source_structure: Path,
                 query_roles: dict[str, str], target_roles: dict[str, str],
                 scope: str = "antibody-panel-science-v1"):
        if arm not in {"strong_text", "full_laya_dream"} or not identity or identity == arm:
            raise ValueError("Unique matched arm identity required")
        self.identity, self.arm, self.target = identity, arm, target
        self.output = Path(output)
        self.output.mkdir(parents=True, exist_ok=True)
        self.protocol = protocol
        self.source_pdb = source_pdb
        self.source_structure = Path(source_structure)
        self.query_roles = query_roles
        self.target_roles = target_roles
        self.conditions = {"source_pdb": source_pdb, "protocol": "antibody-panel-v1"}
        self.history = json.loads(H_INDEX.read_text())
        if self.history["manifest_sha256"] != H_MANIFEST_SHA:
            raise ValueError("Frozen H manifest mismatch")
        self.by_id = {x["record_id"]: x for x in self.history["records"]}
        if len(self.by_id) != 5:
            raise ValueError("Five frozen H records required")
        self.expected = next(x for x in self.history["records"] if x["target"] == target)
        self.history_store = RemoteMemoryStore(
            base_url=ENDPOINT, scope="antibody-panel-H-v1", app_id="protein-design",
            agent_id="antibody-panel-history-import-20261004", timeout=240,
        )
        if arm == "full_laya_dream":
            interface_index = json.loads(INTERFACE_INDEX.read_text())
            if interface_index["history_manifest_sha256"] != H_MANIFEST_SHA or interface_index["new_outcomes"] != 0:
                raise ValueError("Interface views are not bound to frozen H")
            self.interface_rows = [x for x in interface_index["interfaces"]
                                   if x["target"] == target and x["canonical_case_id"] == self.expected["record_id"]]
            if not self.interface_rows:
                raise ValueError("Target has no role-specific frozen interface")
            self.interface_store = RemoteMemoryStore(
                base_url=ENDPOINT, scope="antibody-panel-H-interface-v2",
                app_id="protein-design", agent_id="antibody-panel-interface-import-v2-20261004",
                timeout=240,
            )
        else:
            self.interface_rows = []
            self.interface_store = None
        self.store = RemoteMemoryStore(
            base_url=ENDPOINT, scope=scope, app_id="protein-design",
            agent_id=identity, timeout=360,
        )
        self.embedder = ESMEmbedder(str(MODEL), model_id=MODEL.name, device="cpu") if arm == "full_laya_dream" else None
        self.protocol_hash = None
        self.observed_ids = []
        self.available_methods = []

    async def recall(self, round_index: int, context: dict, parameters: dict,
                     binder_sequence: str) -> dict:
        query = f"{self.target} {self.source_pdb} CDR constrained generation MPNN independent refold"
        text = await asyncio.to_thread(
            self.history_store.recall, query, mode="text", target=self.target,
            conditions=self.conditions, top_k=5,
        )
        text = [x for x in text if x["id"] == self.expected["record_id"]]
        if len(text) != 1:
            raise RuntimeError("Matched frozen text history missing")
        # The same full H content is visible in both arms, without bytes being
        # synthesized from another run or future outcomes.
        result = {"history_record_ids": [text[0]["id"]],
                  "history_text": text[0]["content"], "native_sequence": [],
                  "native_structure": [], "methods": []}
        self.available_methods = []
        if self.arm == "full_laya_dream":
            embedding = await asyncio.to_thread(self.embedder.encode, binder_sequence)
            sequence_hits = await asyncio.to_thread(
                self.history_store.recall, mode="sequence", target=self.target,
                conditions=self.conditions, sequence=binder_sequence, embedding=embedding,
                embedding_model=self.embedder.model_id, top_k=5,
            )
            sequence_hits = [x for x in sequence_hits if x["id"] == self.expected["record_id"]]
            admitted = []
            for interface in self.interface_rows:
                structure_hits = await asyncio.to_thread(
                    self.interface_store.recall, mode="structure", target=self.target,
                    conditions=self.conditions,
                    structure_path=interface["query_structure"], top_k=5,
                )
                structure_hits = [x for x in structure_hits
                                  if x["id"] == interface["auxiliary_record_id"]]
                admitted.extend(matching_interfaces(
                    structure_hits, interface["query_roles"], interface["case_roles"]
                ))
            result["native_sequence"] = [{"record_id": x["id"], "cosine": x["score"]}
                                         for x in sequence_hits]
            result["native_structure"] = [
                {"record_id": self.expected["record_id"],
                 "auxiliary_record_id": x["record_id"], "score": x["score"],
                 "query_chains": x["query_chains"], "target_chains": x["target_chains"]}
                for x in admitted
            ]
            if self.protocol_hash and self.observed_ids:
                try:
                    advice = await asyncio.to_thread(
                        self.store.evolve, "context_procedural_advice", task_id=self.identity,
                        protocol_hash=self.protocol_hash, context=context,
                        conditions=context["experimental_conditions"],
                        parameters=parameters, max_bytes=2400,
                    )
                    if advice.get("task_id") != self.identity:
                        raise ValueError("Advice task mismatch")
                    self.available_methods = list(advice.get("items", []))
                    result["methods"] = self.available_methods
                    append(self.output / "memory-receipts.jsonl", {
                        "stage": "context_advice", "round": round_index,
                        "reply": advice,
                    })
                except Exception as exc:
                    append(self.output / "memory-receipts.jsonl", {
                        "stage": "context_advice", "round": round_index,
                        "status": "failed", "error_type": type(exc).__name__,
                    })
                    result["advice_status"] = "failed"
        append(self.output / "memory-receipts.jsonl", {
            "stage": "recall", "round": round_index, "identity": self.identity,
            "arm": self.arm, "result": result,
        })
        return result

    async def observe(self, round_index: int, episode: dict):
        reply = await asyncio.to_thread(
            self.store.evolve, "observe_context", task_id=self.identity,
            target=self.target, conditions=episode["context"]["experimental_conditions"],
            protocol=self.protocol, episode=episode,
        )
        meta = reply.get("metadata", {}).get("context_evolution", {})
        if not reply.get("id") or not meta.get("protocol_hash"):
            raise RuntimeError("Typed observation lacks bound ID or protocol")
        if self.protocol_hash and self.protocol_hash != meta["protocol_hash"]:
            raise RuntimeError("Typed protocol changed within task")
        self.protocol_hash = meta["protocol_hash"]
        self.observed_ids.append(reply["id"])
        append(self.output / "memory-receipts.jsonl", {
            "stage": "observe", "round": round_index, "attempt_id": episode["attempt_id"],
            "record_id": reply["id"], "protocol_hash": self.protocol_hash,
        })
        return reply

    async def dream(self, round_index: int, *, offline: bool = False) -> dict:
        if self.arm != "full_laya_dream":
            raise ValueError("Dream is disabled for strong text")
        try:
            selected = dream_evidence_window(self.observed_ids)
            append(self.output / "memory-receipts.jsonl", {
                "stage": "dream_evidence_window", "round": round_index,
                "offline": offline, "observed_count": len(self.observed_ids),
                "submitted_count": len(selected),
                "omitted_earlier_count": len(self.observed_ids) - len(selected),
                "submitted_ids_sha256": hashlib.sha256(canonical(selected).encode()).hexdigest(),
            })
            reply = await asyncio.to_thread(
                self.store.evolve, "dream", task_id=self.identity,
                child_ids=selected,
                as_of=datetime.now(timezone.utc).isoformat(), algorithm="procedure-v7",
            )
            append(self.output / "memory-receipts.jsonl", {
                "stage": "dream", "round": round_index, "offline": offline,
                "reply": reply,
            })
            return reply
        except Exception as exc:
            result = {"status": "failed", "error_type": type(exc).__name__}
            append(self.output / "memory-receipts.jsonl", {
                "stage": "dream", "round": round_index, "offline": offline, **result,
            })
            return result

    def list_methods(self) -> list[dict]:
        append(self.output / "memory-receipts.jsonl", {
            "stage": "list_methods", "method_ids": [x.get("skill_id") for x in self.available_methods],
        })
        return self.available_methods

    def load_method(self, method_id: str) -> dict:
        for item in self.available_methods:
            if item.get("skill_id") == method_id:
                append(self.output / "memory-receipts.jsonl", {
                    "stage": "load_method", "method_id": method_id,
                    "adoption": None,
                })
                return item
        raise ValueError("Unrouted method ID")
