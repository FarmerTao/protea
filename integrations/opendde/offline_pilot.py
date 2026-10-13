"""Isolated prospective A1/A2/B diagnostic using the unchanged Harness worker.

Only this process wraps the worker classes. No production memory policy changes.
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import hashlib
import json
import time
from dataclasses import replace
from pathlib import Path

from opendde_harness.plugin.protein_design.agents.phases import ProteinDesignPhases
from opendde_harness.plugin.protein_design.agents.policy import POINT_MUTATION_SKILL
from opendde_harness.plugin.protein_design.agents.proposals import ProposalExecutor
from opendde_harness.plugin.protein_design.core.contracts import DesignAgentOutput
from opendde_harness.plugin.protein_design.core.orchestrator import DesignOrchestrator
from pydantic import ConfigDict, PrivateAttr

ORDERS = {3: ("A1", "B", "A2"), 6: ("B", "A2", "A1")}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n")
    temporary.replace(path)


def substitutions(parent, child):
    if len(parent) != len(child):
        raise ValueError("Single-substitution diagnostic cannot change length")
    return [[i + 1, a, b] for i, (a, b) in enumerate(zip(parent, child)) if a != b]


# Ignore only the observed non-operative note, without changing an action.
# A class docstring would alter the JSON schema advertised to the model.
class DiagnosticDesignOutput(DesignAgentOutput):
    model_config = ConfigDict(title="DesignAgentOutput")
    _ignored_annotations: dict = PrivateAttr(default_factory=dict)

    @classmethod
    def model_validate(cls, value, **kwargs):
        ignored = {}
        if isinstance(value, dict) and isinstance(value.get("applied_learned_skill_ids_note"), str):
            value = dict(value)
            ignored["applied_learned_skill_ids_note"] = value.pop("applied_learned_skill_ids_note")
        result = super().model_validate(value, **kwargs)
        result._ignored_annotations = ignored
        return result


class RecordedExecutor(ProposalExecutor):
    async def execute(self, output, route, context):
        self.recorded = (route, context)
        return await super().execute(output, route, context)


class ProbeSession:
    def __init__(self, original, directory, card):
        self.original = original
        self.directory = directory
        self.card = card
        self.outputs = {}
        self.attempted = set()
        self.current_cycle = None

    async def run(self, profile, prompt, **kwargs):
        cycle = self.current_cycle
        if str(profile.role) != "design" or cycle not in ORDERS:
            return await self.original.run(profile, prompt, **kwargs)
        if cycle in self.attempted:
            raise ValueError("Diagnostic proposal repair/retry is not permitted")
        self.attempted.add(cycle)
        # The advertised schema stays identical; no model repair or new draw.
        profile = replace(profile, output_schema=DiagnosticDesignOutput)
        outputs = self.outputs[cycle] = {}
        old_attempts = self.original._max_attempts
        self.original._max_attempts = 1
        try:
            for arm in ORDERS[cycle]:
                arm_prompt = prompt
                if arm == "B":
                    arm_prompt += "\n\nOffline memory candidate (unvalidated advice):\n" + self.card["content"]
                context = copy.copy(kwargs["tool_context"])
                context.metadata = copy.deepcopy(context.metadata)
                # Identical output limit for all arms, avoiding truncation resampling.
                context.metadata["llm_max_tokens"] = 32768
                skills = kwargs.get("skills", ())
                visible = {
                    "system_prompt": self.original._system_message(profile),
                    "prompt": self.original._user_message(arm_prompt, skills),
                    "tools": self.original._definitions(profile, bool(skills)),
                    "max_tokens": 32768,
                    "model": self.original._model,
                }
                path = self.directory / f"prefix-{cycle}" / arm
                save(path / "input.json", visible)
                started = time.monotonic()
                try:
                    result = await self.original.run(profile, arm_prompt, **{**kwargs, "tool_context": context})
                    result = DesignAgentOutput.model_validate(result)
                    if result.skill_id != POINT_MUTATION_SKILL or len(result.candidates) != 1:
                        raise ValueError("Diagnostic requires exactly one point-mutation proposal")
                    outputs[arm] = result
                    save(
                        path / "proposal.json",
                        {
                            "output": result.model_dump(mode="json"),
                            "seconds": time.monotonic() - started,
                            "ignored_annotations": getattr(result, "_ignored_annotations", {}),
                        },
                    )
                except Exception as exc:
                    outputs[arm] = None
                    save(
                        path / "proposal.json",
                        {
                            "failed": True,
                            "error_type": type(exc).__name__,
                            "seconds": time.monotonic() - started,
                            "schema_extra_field_error": "Extra inputs are not permitted" in str(exc),
                            "missing_skill_load": "was not loaded" in str(exc),
                        },
                    )
            a1 = json.loads((self.directory / f"prefix-{cycle}/A1/input.json").read_text())
            a2 = json.loads((self.directory / f"prefix-{cycle}/A2/input.json").read_text())
            if a1 != a2:
                raise ValueError("A1/A2 initial visible inputs differ")
            if outputs["A1"] is None:
                raise ValueError("Preselected A1 failed; no replacement allowed")
            return outputs["A1"]
        finally:
            self.original._max_attempts = old_attempts


class PilotPhases(ProteinDesignPhases):
    def __init__(self, session, compute, memory, *, directory, card, **kwargs):
        self.probe = ProbeSession(session, directory, card)
        super().__init__(self.probe, compute, memory, **kwargs)
        self._executor = RecordedExecutor(compute)
        self.directory = directory
        self.pairs = {}
        self.fold_branch = None

    async def design_cycle(self, config, cycle, analysis, parents, best):
        self.probe.current_cycle = cycle
        result = await super().design_cycle(config, cycle, analysis, parents, best)
        parent = parents[0]
        parent_sequence = "".join(self._parent_chains(parent).values())
        if len(result.fold_candidates) != 1:
            raise ValueError("One candidate per baseline step required")
        a1 = result.fold_candidates[0]
        if len(substitutions(parent_sequence, a1["sequence"])) != 1:
            raise ValueError("Actual baseline edit is not a single substitution")
        if cycle not in ORDERS:
            return result
        route, context = self._executor.recorded
        pair = {
            "prefix_rounds": cycle,
            "parent_id": context.parent_id,
            "parent_sequence": parent_sequence,
            "parent_loss": parent.get("objective"),
            "incumbent_loss": best.objective if best else None,
            "order": ORDERS[cycle],
            "arms": {"A1": {"candidate": a1}},
            "card_sha256": self.probe.card["content_sha256"],
        }
        self.pairs[cycle] = pair
        for arm in ("A2", "B"):
            output = self.probe.outputs[cycle][arm]
            if output is None:
                pair["arms"][arm] = {"failed": True, "stage": "proposal"}
                continue
            try:
                materialized = await ProposalExecutor(self._compute).execute(output, route, context)
                if len(materialized) != 1:
                    raise ValueError("Expected one materialized candidate")
                proposal = materialized[0]
                sequence = "".join(proposal.chains.values())
                edits = substitutions(parent_sequence, sequence)
                if len(edits) != 1:
                    raise ValueError("Actual branch edit is not a single substitution")
                candidate = {
                    "candidate_id": f"pilot_{cycle}_{arm}_{proposal.candidate_id}",
                    "sequence": sequence,
                    "chains": {**config.target_chains, **proposal.chains},
                    "metadata": {
                        **proposal.metadata,
                        "parent_id": context.parent_id,
                        "skill_id": output.skill_id,
                        "pilot_arm": arm,
                        "mutations": [m.model_dump() for m in proposal.mutations],
                    },
                }
                pair["arms"][arm] = {"candidate": candidate, "edit_1based": edits}
            except Exception as exc:
                pair["arms"][arm] = {"failed": True, "stage": "materialization", "error_type": type(exc).__name__}
        for arm in ("A2", "B"):
            candidate = pair["arms"][arm].get("candidate")
            pair[f"A1_{arm}_sequence_disagreement"] = candidate["sequence"] != a1["sequence"] if candidate else None
        self.write_pair(cycle)
        b = pair["arms"]["B"]
        if b.get("candidate") and pair["A1_B_sequence_disagreement"]:
            if self.fold_branch is None:
                raise RuntimeError("Branch fold callback missing")
            measured = await self.fold_branch(config, b["candidate"], cycle)
            b["evaluation"] = measured.model_dump(mode="json")
        elif b.get("candidate"):
            b["shared_evaluation_with"] = "A1"
        self.write_pair(cycle)
        return result

    def write_pair(self, cycle):
        save(self.directory / f"prefix-{cycle}" / "pair.json", self.pairs[cycle])

    def receive_baseline_fold(self, candidates):
        for cycle, pair in self.pairs.items():
            a = pair["arms"]["A1"]
            for candidate in candidates:
                if candidate.candidate_id != a["candidate"]["candidate_id"]:
                    continue
                a["evaluation"] = candidate.model_dump(mode="json")
                b = pair["arms"]["B"]
                if b.get("shared_evaluation_with"):
                    b["evaluation"] = copy.deepcopy(a["evaluation"])
                if b.get("evaluation"):
                    pair["loss_B_minus_A1"] = b["evaluation"]["objective"] - candidate.objective
                for arm in ("A1", "B"):
                    item = pair["arms"][arm]
                    if item.get("evaluation"):
                        loss = item["evaluation"]["objective"]
                        item["delta_parent"] = loss - pair["parent_loss"] if pair["parent_loss"] is not None else None
                        item["delta_incumbent"] = (
                            loss - pair["incumbent_loss"] if pair["incumbent_loss"] is not None else None
                        )
                self.write_pair(cycle)


class PilotOrchestrator(DesignOrchestrator):
    def __init__(self, *args, directory, **kwargs):
        super().__init__(*args, **kwargs)
        self.directory = directory
        self.fold_count = 0
        self.fold_records = []
        self._phases.fold_branch = self.branch_fold

    def _start_design_speculation(self, **kwargs):
        return None

    async def branch_fold(self, config, candidate, cycle):
        result = await self._fold_cycle(config.metadata["task_id"], config, [candidate], label=f"B-prefix-{cycle}")
        return result[0]

    async def _fold_cycle(self, task_id, config, candidates, *, stop_event=None, label="baseline"):
        if len(candidates) != 1 or self.fold_count >= 10:
            raise ValueError("Physical fold budget exceeded (one initial + seven A1 + at most two B)")
        self.fold_count += 1
        record = {
            "index": self.fold_count,
            "label": label,
            "candidate_id": candidates[0]["candidate_id"],
            "sequence_sha256": hashlib.sha256(candidates[0]["sequence"].encode()).hexdigest(),
            "status": "submitted",
        }
        self.fold_records.append(record)
        save(self.directory / "fold_ledger.json", self.fold_records)
        result = await super()._fold_cycle(task_id, config, candidates, stop_event=stop_event)
        evidence = []
        for candidate in result:
            path = Path(candidate.structure_path) if candidate.structure_path else None
            evidence.append(
                {
                    "candidate_id": candidate.candidate_id,
                    "loss": candidate.objective,
                    "structure_path": str(path) if path else None,
                    "structure_sha256": hashlib.sha256(path.read_bytes()).hexdigest()
                    if path and path.is_file()
                    else None,
                }
            )
        record.update(status="completed", evidence=evidence)
        save(self.directory / "fold_ledger.json", self.fold_records)
        if label == "baseline":
            self._phases.receive_baseline_fold(result)
        return result


async def run(args):
    from opendde_harness.plugin.protein_design.servers import worker

    directory = args.output.resolve()
    if (directory / "run_status.json").exists():
        raise ValueError("Existing pilot must be inspected, never blindly restarted")
    card = json.loads(args.card.read_text())
    if hashlib.sha256(card["content"].encode()).hexdigest() != card["content_sha256"]:
        raise ValueError("Frozen card hash mismatch")
    from opendde_harness.plugin.protein_design.core.detached import TaskFileStore

    workflow = TaskFileStore(args.task_root).read_workflow(args.task_id)
    if (
        workflow.cycles != 7
        or workflow.candidates_per_cycle != 1
        or workflow.cycle_retry_limit != 0
        or workflow.skip_failed_cycles
    ):
        raise ValueError("Pilot requires seven baseline steps, one candidate, no cycle retries/skipping")
    if workflow.objective_key != "loss" or not workflow.minimize or workflow.post_filter_enabled:
        raise ValueError("Unexpected objective or extra post-filter")
    save(
        directory / "run_status.json",
        {
            "status": "running",
            "task_id": args.task_id,
            "started_at": time.time(),
            "card_sha256": card["content_sha256"],
        },
    )
    worker.ProteinDesignPhases = lambda *a, **kw: PilotPhases(*a, directory=directory, card=card, **kw)
    worker.DesignOrchestrator = lambda *a, **kw: PilotOrchestrator(*a, directory=directory, **kw)
    try:
        snapshot = await worker.run_task(args.task_id, args.task_root, args.config)
        save(
            directory / "run_status.json",
            {
                "status": str(snapshot.status),
                "task_id": args.task_id,
                "finished_at": time.time(),
                "cycle": snapshot.cycle,
                "error": bool(snapshot.error),
                "card_sha256": card["content_sha256"],
            },
        )
        if str(snapshot.status) != "completed":
            raise RuntimeError("Pilot worker did not complete; inspect saved task logs")
    except BaseException as exc:
        if (
            not (directory / "run_status.json").exists()
            or json.loads((directory / "run_status.json").read_text()).get("status") == "running"
        ):
            save(
                directory / "run_status.json",
                {"status": "failed", "task_id": args.task_id, "error_type": type(exc).__name__},
            )
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--task-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--card", type=Path, required=True)
    asyncio.run(run(parser.parse_args()))
