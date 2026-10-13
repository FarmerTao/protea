"""Isolated H5 variant: old/text controls and conservative new full memory."""
from __future__ import annotations

import asyncio
import hashlib
from pathlib import Path

from benchmarks.antibody_panel.panel_memory import append
from benchmarks.antibody_panel.panel_memory_h4 import PanelMemoryH4
from benchmarks.antibody_panel_h5.condition_batch import batch_advice, gate_frozen_case
from protein_memory.judgment import LayaJudgment
from protein_memory.remote import RemoteMemoryStore


NEW_ENDPOINT = "http://127.0.0.1:18828"
MAX_CASES = 3
MAX_FACT_BYTES = 6000


class PanelMemoryH5(PanelMemoryH4):
    def __init__(self, *, study_arm: str, **kwargs):
        if study_arm not in {"strong_text", "old_full", "new_full"}:
            raise ValueError("Unknown registered H5 arm")
        internal_arm = "strong_text" if study_arm == "strong_text" else "full_laya_dream"
        identity = kwargs["identity"]
        scope = "antibody-panel-H5-" + identity
        super().__init__(arm=internal_arm,
                         scope=scope, **kwargs)
        self.study_arm = study_arm
        self.store = RemoteMemoryStore(base_url=NEW_ENDPOINT,
            scope=scope, app_id="protein-design",
            agent_id=self.identity, timeout=360)
        self.laya = LayaJudgment(base_url="http://127.0.0.1:8093", timeout=60)
        self.previous_slots = []

    def _review_uncertain(self, case: dict, context: dict, selected_input_id: str):
        state = {
            "target": self.target,
            "actual_context": context,
            "selected_input_id": selected_input_id,
            "historical_case_id": case["case_id"],
            "historical_operation": case["operation"],
            "historical_consumed_parent": case.get("consumed_parent"),
            "historical_fact": case["content"],
            "limitation": "A different consumed sequence is not exact-parent evidence. "
                          "Historical scores are predictive-model outcomes, not binding measurements.",
        }
        questions = {"decision": {"type": "choice", "criteria": {
            "applicable": "Prerequisites fit; transfer only as optional, uncertain advice.",
            "not_applicable": "Prerequisites do not fit this consumed input.",
            "uncertain": "Evidence does not establish the parent-specific prerequisites.",
        }, "instructions": "Check actual consumed parent and exact edit evidence. "
            "Prefer uncertain when the sequence differs and no supporting contrast exists. "
            "Never infer that a historical success is guaranteed to transfer."}}
        try:
            judgment = self.laya.judge("historical_case_transfer", state, questions)
        except Exception as exc:
            # An unavailable review must not turn an uncertain historical
            # transfer into an admitted case or abort the design trajectory.
            return False, {"provider": None, "status": "failed",
                           "error_type": type(exc).__name__}
        accepted = (judgment.get("provider") == "laya"
                    and judgment.get("status") == "completed"
                    and judgment.get("context_complete") is True
                    and judgment.get("answers", {}).get("decision", {}).get("choice") == "applicable")
        return accepted, judgment

    async def recall(self, round_index, context, parameters, binder_sequence,
                     *, structure_query_path=None):
        result = await super().recall(round_index, context, parameters, binder_sequence,
                                      structure_query_path=structure_query_path)
        if self.study_arm != "new_full":
            return result
        paradigm = parameters["operation"]
        selected_input_id = parameters.get("selected_input_id")
        gate_rows, selected, blocks = [], [], []
        used = 0
        for record_id in result["history_selection"]["ranked_ids"]:
            case = self.case_by_record[record_id]
            gate = gate_frozen_case(case, target=self.target,
                context_fingerprint=self.conditions["conditioning_context_sha256"],
                paradigm=paradigm, selected_input_id=selected_input_id)
            row = {"record_id": record_id, **gate}
            if gate["decision"] == "review":
                accepted, judgment = await asyncio.to_thread(
                    self._review_uncertain, case, context, selected_input_id)
                row["laya"] = {"provider": judgment.get("provider"),
                    "status": judgment.get("status"),
                    "error_type": judgment.get("error_type"),
                    "fallback": judgment.get("fallback"),
                    "decision": judgment.get("answers", {}).get("decision", {}).get("choice")}
                row["decision"] = "admit_after_review" if accepted else "abstain"
            if row["decision"] in {"admit", "admit_after_review"}:
                block = f"CASE_ID={record_id}\n{case['content']}"
                extra = len(block.encode()) + (5 if blocks else 0)
                if len(selected) < MAX_CASES and used + extra <= MAX_FACT_BYTES:
                    selected.append(record_id)
                    blocks.append(block)
                    used += extra
                else:
                    row["decision"] = "abstain"
                    row["reasons"] = ["fixed_case_or_fact_byte_limit"]
            gate_rows.append(row)
        facts = "\n---\n".join(blocks)
        result["history_record_ids"] = selected
        result["history_text"] = facts
        result["history_selection"] = {
            **result["history_selection"], "record_ids": selected,
            "facts": facts, "fact_bytes": used,
            "facts_sha256": hashlib.sha256(facts.encode()).hexdigest(),
            "gate_version": "context-eligibility-H5-v1"}
        result["native_sequence"] = [x for x in result["native_sequence"] if x["record_id"] in selected]
        result["native_structure"] = [x for x in result["native_structure"] if x["record_id"] in selected]
        result["condition_gate"] = gate_rows
        if paradigm == "diffusion_cdr_generation":
            result["batch_distribution_advice"] = batch_advice(self.previous_slots)
        append(self.output / "h5-gate-receipts.jsonl", {"round": round_index,
            "study_arm": self.study_arm, "selected": selected, "gates": gate_rows,
            "batch_advice": result.get("batch_distribution_advice")})
        return result

    def record_round(self, round_index: int, rows: list[dict]):
        if self.study_arm != "new_full":
            return
        for row in rows:
            item = dict(row)
            if item["status"] == "completed":
                item["quality_pass"] = item["metrics"].get(
                    "original_antigen_admission", {}).get("admitted") is True
            self.previous_slots.append(item)
        append(self.output / "h5-batch-ledger.jsonl", {"round": round_index,
            "slots": rows, "advice_after_round": batch_advice(self.previous_slots)})
