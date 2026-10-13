"""Bounded Agent tool loop for the prospective antibody memory comparison.

The generator consumes a fixed complex, not an invented parent.  A sequence
edit consumes an explicit parent sequence from this run's population.  Every
refold attempt occupies one of the forty prospectively numbered slots.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from pathlib import Path

from pydantic import BaseModel

from benchmarks.antibody_panel.panel_backend import sha
from benchmarks.antibody_panel_h5.backend_h5 import PanelBackendH5 as PanelBackend
from benchmarks.antibody_panel_h5.memory_h5 import PanelMemoryH5 as PanelMemoryH4
from benchmarks.antibody_panel.panel_memory import append
from benchmarks.antibody_panel.scoring import SLOTS, score_slots
from protein_memory.memory.conditioning import validate_context
from benchmarks.antibody_panel_h6.typed_parameters import bind_slot_parameters


def _artifact(path: Path) -> dict:
    return {"path": str(path), "sha256": sha(path)}


def native_query_sequence(backend: PanelBackend, sequences: dict[str, str]) -> tuple[str, str]:
    """Return the actual selected heavy chain used by the frozen H sequence index."""
    heavy = [chain for chain, role in backend.history_prep["roles"].items()
             if role == "H"]
    if len(heavy) != 1 or heavy[0] not in backend.binder_chains:
        raise ValueError("Exactly one registered heavy binder chain is required")
    chain = heavy[0]
    if chain not in sequences or not isinstance(sequences[chain], str):
        raise ValueError("Selected design lacks its registered heavy chain sequence")
    return chain, sequences[chain]


def choose_retrieval_reference(population: dict, paradigm: str, consumed_input_id: str | None) -> str:
    """Choose a query reference; only sequence edits consume a lineage parent."""
    if paradigm == "llm_cdr_edit":
        if consumed_input_id not in population:
            raise ValueError("Sequence edit has no actual consumed input")
        return consumed_input_id
    if paradigm != "diffusion_cdr_generation" or consumed_input_id is not None:
        raise ValueError("Constrained generation cannot consume a sequence parent")
    previous = [(name, row) for name, row in population.items()
                if name != "source" and row.get("quality_pass") is True]
    return max(previous, key=lambda pair: (pair[1]["score"], pair[0]))[0] if previous else "source"


class RoundDecision(BaseModel):
    rationale: str
    next_round_plan: str


class ContextChoice(BaseModel):
    input_id: str
    rationale: str


class PanelTools:
    def __init__(self, backend: PanelBackend, memory: PanelMemoryH4, output: Path,
                 paradigm: str, identity: str, seed: int,
                 evaluation_limit_per_round: int = 4):
        if paradigm not in {"llm_cdr_edit", "diffusion_cdr_generation"}:
            raise ValueError("Unknown antibody design paradigm")
        self.backend, self.memory, self.output = backend, memory, Path(output)
        self.paradigm, self.identity, self.seed = paradigm, identity, seed
        if evaluation_limit_per_round not in (1, 4):
            raise ValueError("Only the registered budget or one-candidate engineering smoke is permitted")
        self.evaluation_limit_per_round = evaluation_limit_per_round
        self.round = 0
        self.serial = 0
        self.round_counts = {}
        self.slots = []
        self.population = {"source": {"sequences": backend.original_sequences,
                                       "score": None, "quality_pass": None,
                                       "structure_path": str(backend.cropped_path),
                                       "structure_sha256": sha(backend.cropped_path)}}
        self.selected_input = None
        self.generated = {}
        self.designed = {}
        self.evaluations = {}
        self.tool_log = self.output / "tool-calls.jsonl"

    def _count(self, name: str, limit: int) -> None:
        n = self.round_counts.get(name, 0)
        if n >= limit:
            raise ValueError(f"Registered {name} round quota exhausted")
        self.round_counts[name] = n + 1

    def _id(self, name: str) -> str:
        self.serial += 1
        return f"{self.identity}:r{self.round:02d}:{name}:{self.serial:03d}"

    def _seed(self, name: str) -> int:
        # Independent deterministic stream per workflow and tool call.  A
        # failed attempt consumes its seed and is never resampled.
        # Pair stochastic tool calls across arms when their call positions
        # align. Different Agent choices still yield separately logged calls.
        tag = f"{self.seed}|{self.backend.target}|{self.paradigm}|{self.round}|{name}|{self.serial}"
        return int(hashlib.sha256(tag.encode()).hexdigest()[:8], 16)

    async def _invoke(self, name: str, arguments: dict, operation):
        call_id = self._id(name)
        append(self.tool_log, {"at": time.time(), "event": "started", "round": self.round,
                               "call_id": call_id, "name": name, "arguments": arguments})
        try:
            result = await operation(call_id)
            if result.get("status") != "completed":
                raise RuntimeError("Tool did not return completed status")
            append(self.tool_log, {"at": time.time(), "event": "completed", "round": self.round,
                                   "call_id": call_id, "name": name, "result": result})
            return {"status": "completed", "artifact_id": call_id, **result}
        except Exception as exc:
            result = {"status": "failed", "artifact_id": call_id,
                      "error_type": type(exc).__name__, "error": str(exc)[:500]}
            append(self.tool_log, {"at": time.time(), "event": "failed", "round": self.round,
                                   "call_id": call_id, "name": name, "result": result})
            return result

    async def generate_backbone(self, arguments: dict):
        if self.paradigm != "diffusion_cdr_generation":
            raise ValueError("Generation unavailable in sequence-edit arm")
        if set(arguments) != {"sampling_steps"} or arguments["sampling_steps"] not in (350, 500):
            raise ValueError("Unregistered generator parameters")
        self._count("generate_backbone", 2)
        seed = self._seed("generate_backbone")
        result = await self._invoke("generate_backbone", arguments,
            lambda call_id: self.backend.generate_backbone(call_id, steps=arguments["sampling_steps"], seed=seed))
        if result["status"] == "completed":
            self.generated[result["artifact_id"]] = result
        return result

    async def design_sequence(self, arguments: dict):
        if self.paradigm != "diffusion_cdr_generation":
            raise ValueError("MPNN unavailable in sequence-edit arm")
        if set(arguments) != {"backbone_id", "temperature"} or arguments["temperature"] not in (.1, .2, .3):
            raise ValueError("Unregistered MPNN parameters")
        if arguments["backbone_id"] not in self.generated:
            raise ValueError("MPNN requires an actually completed backbone in this arm")
        if sum(x["backbone_id"] == arguments["backbone_id"] for x in self.designed.values()) >= 2:
            raise ValueError("At most two sequences per generated backbone")
        self._count("design_sequence", 4)
        seed = self._seed("design_sequence")
        result = await self._invoke("design_sequence", arguments,
            lambda call_id: self.backend.design_sequence(call_id, backbone_id=arguments["backbone_id"],
                                                         temperature=arguments["temperature"], seed=seed))
        if result["status"] == "completed":
            self.designed[result["artifact_id"]] = result
        return result

    def _slot(self, result: dict, *, operation: str, parameters: dict,
              parent_id: str | None, design_id: str | None,
              parent_path: str | None = None):
        number = (self.round - 1) * 4 + self.round_counts["evaluate"]
        metrics = None
        if result["status"] == "completed":
            try:
                metrics = json.loads(Path(result["metrics_path"]).read_text())
            except Exception as exc:
                result = {"status": "failed", "artifact_id": result["artifact_id"],
                          "error_type": type(exc).__name__, "error": "Completed metric artifact unreadable"}
        row = {"slot": number, "status": result["status"],
               "metrics": metrics,
               "artifact_id": result["artifact_id"], "operation": operation,
               "parameters": parameters, "parent_id": parent_id, "design_id": design_id,
               "parent_path": parent_path, "error_type": result.get("error_type")}
        self.slots.append(row)
        append(self.output / "evaluation-slots.jsonl", row)
        if result["status"] == "completed":
            self.evaluations[result["artifact_id"]] = result
            self.population[result["artifact_id"]] = {
                "sequences": result["sequences"], "score": result["score"],
                "quality_pass": result["quality_pass"],
                "structure_path": result["structure_path"],
                "structure_sha256": result["structure_sha256"]}
        return row

    async def refold_sequence(self, arguments: dict):
        if self.paradigm != "diffusion_cdr_generation":
            raise ValueError("Refold tool unavailable in edit arm")
        if set(arguments) != {"design_id"} or arguments["design_id"] not in self.designed:
            raise ValueError("Refold requires a completed MPNN design in this arm")
        if any(s["design_id"] == arguments["design_id"] for s in self.slots):
            raise ValueError("An MPNN sequence cannot be refolded twice")
        self._count("evaluate", self.evaluation_limit_per_round)
        seed = self._seed("refold_sequence")
        result = await self._invoke("refold_sequence", arguments,
            lambda call_id: self.backend.refold_sequence(call_id, design_id=arguments["design_id"], seed=seed))
        design = self.designed[arguments["design_id"]]
        self._slot(result, operation="diffusion_cdr_generation",
                   parameters={"sampling_steps": self.generated[design["backbone_id"]]["parameters"]["sampling_steps"],
                               "temperature": design["temperature"]},
                   parent_id=None, design_id=arguments["design_id"])
        return result

    async def edit_and_refold(self, arguments: dict):
        if self.paradigm != "llm_cdr_edit":
            raise ValueError("Edit tool unavailable in generation arm")
        if set(arguments) != {"parent_id", "chain", "position", "amino_acid"}:
            raise ValueError("Unregistered CDR edit arguments")
        parent_id = arguments["parent_id"]
        if parent_id not in self.population:
            raise ValueError("Sequence edit requires actual source or evaluated population member")
        if parent_id != self.selected_input:
            raise ValueError("Edit must consume the selected conditioning input for this round")
        self._count("evaluate", self.evaluation_limit_per_round)
        seed = self._seed("edit_and_refold")
        parent_file = self.output / "context-inputs" / f"round-{self.round:02d}-slot-{self.round_counts['evaluate']:02d}-parent.json"
        parent_file.parent.mkdir(exist_ok=True)
        parent_file.write_text(json.dumps(self.population[parent_id]["sequences"], sort_keys=True))
        result = await self._invoke("edit_and_refold", arguments,
            lambda call_id: self.backend.edit_and_refold(call_id, parent_id=parent_id,
                parent_sequences=json.loads(parent_file.read_text()),
                chain=arguments["chain"], position=arguments["position"],
                amino_acid=arguments["amino_acid"], seed=seed))
        self._slot(result, operation="llm_cdr_edit",
                   parameters={"chain": arguments["chain"], "position": arguments["position"],
                               "amino_acid": arguments["amino_acid"]},
                   parent_id=parent_id, design_id=None, parent_path=str(parent_file))
        return result

    def close_round(self):
        while self.round_counts.get("evaluate", 0) < 4:
            self.round_counts["evaluate"] = self.round_counts.get("evaluate", 0) + 1
            row = {"slot": (self.round - 1) * 4 + self.round_counts["evaluate"],
                   "status": "not_attempted", "metrics": None,
                   "operation": self.paradigm, "parameters": None,
                   "parent_id": None, "design_id": None,
                   "parent_path": None, "error_type": None}
            self.slots.append(row)
            append(self.output / "evaluation-slots.jsonl", row)

    def registry(self):
        from opendde_harness.plugin.protein_design.tools.agent import ProteinDesignToolRegistry, ToolDefinition
        def definition(name, description, properties, required=None):
            async def call(context, arguments):
                return await getattr(self, name)(arguments)
            return ToolDefinition(name, description,
                {"type": "object", "properties": properties,
                 "required": required or list(properties), "additionalProperties": False}, call)
        if self.paradigm == "diffusion_cdr_generation":
            defs = [
                definition("generate_backbone", "Constrained CDR structure generation; fixed antigen and framework are actual input. Not parent optimization.",
                           {"sampling_steps": {"type": "integer", "enum": [350, 500]}}),
                definition("design_sequence", "CDR-only ProteinMPNN on a completed generated backbone.",
                           {"backbone_id": {"type": "string"}, "temperature": {"type": "number", "enum": [.1, .2, .3]}}),
                definition("refold_sequence", "Independent no-template antigen–binder complex evaluation; consumes one fixed evaluation slot.",
                           {"design_id": {"type": "string"}}),
            ]
        else:
            defs = [definition("edit_and_refold", "Edit one annotated binder CDR position. parent_id must be the selected_sequence_input value from this round's decision input (for example, source at round 1). The conditioning_context.initial_state.input_id is a provenance identifier, not a valid tool parent_id. Independent complex evaluation consumes one slot.",
                               {"parent_id": {"type": "string"}, "chain": {"type": "string"},
                                "position": {"type": "integer", "minimum": 1},
                                "amino_acid": {"type": "string", "minLength": 1, "maxLength": 1}})]
        if self.memory.arm == "full_laya_dream":
            async def pool(context, arguments):
                return {"methods": self.memory.list_methods()}
            async def load(context, arguments):
                return self.memory.load_method(arguments["method_id"])
            defs.extend([
                ToolDefinition("list_memory_methods", "List optional experience-derived methods.",
                    {"type": "object", "properties": {}, "additionalProperties": False}, pool),
                ToolDefinition("load_memory_method", "Load an offered method as advice; never executes it.",
                    {"type": "object", "properties": {"method_id": {"type": "string"}},
                     "required": ["method_id"], "additionalProperties": False}, load),
            ])
        return ProteinDesignToolRegistry(defs)

    def public_population(self) -> list[dict]:
        """Make valid input IDs distinct from A/H/L chain labels."""
        return [{"input_id": name,
                 "binder_sequences": {chain: row["sequences"][chain]
                                      for chain in sorted(self.backend.binder_chains)},
                 "score": row["score"], "quality_pass": row["quality_pass"],
                 "structure_sha256": row.get("structure_sha256")}
                for name, row in self.population.items()]


def live_context(backend: PanelBackend, paradigm: str, parent_file: Path | None) -> dict:
    # Derived from the actual frozen, cropped input to the tool.  Fixed
    # constraints and optional sequence ancestry are different concepts.
    if paradigm == "llm_cdr_edit" and parent_file is None:
        raise ValueError("Sequence editing requires its actually consumed input")
    if paradigm == "diffusion_cdr_generation" and parent_file is not None:
        raise ValueError("Fixed-complex generation cannot invent a sequence parent")
    if paradigm not in {"llm_cdr_edit", "diffusion_cdr_generation"}:
        raise ValueError("Unknown conditioning paradigm")
    source = backend.cropped_path
    source_sha = sha(source)
    prep = backend.history_prep
    fixed, redesign = [], []
    for chain, sequence in sorted(backend.original_sequences.items()):
        positions = sorted(backend.cdr_positions.get(chain, set()))
        unchanged = [i for i in range(1, len(sequence) + 1) if i not in positions]
        if unchanged:
            fixed.append({"chain": chain, "positions": unchanged,
                          "sequence": "".join(sequence[i - 1] for i in unchanged),
                          "backbone_reference": source_sha})
        if positions:
            redesign.append({"chain": chain, "positions": positions})
    inputs = [{"id": "configured-complex:" + backend.target,
               "role": "fixed_constraint", "sha256": source_sha}]
    initial = parent = None
    if parent_file:
        parent_sha = sha(parent_file)
        initial = {"input_id": "initial:" + parent_sha, "kind": "sequence",
                   "sha256": parent_sha, "noise_level": None}
        parent = {"input_id": initial["input_id"], "sha256": parent_sha}
        inputs.append({"id": initial["input_id"], "role": "sequence", "sha256": parent_sha})
    return validate_context({
        "schema_version": 1,
        "mode": "sequence_edit" if parent_file else "constrained_generation",
        "target": backend.target,
        "evaluation_protocol": "antibody-original-antigen-best40-H5-v1",
        "experimental_conditions": {"source_pdb": backend.pdb,
             "protocol": "antibody-panel-v1", "source_crop_rule": "source-only-contact-region-v3"},
        "fixed_regions": fixed, "redesign_regions": redesign,
        "interface_constraints": {"source_complex_sha256": source_sha,
             "binder_chains": sorted(backend.binder_chains),
             "antigen_chains": sorted(set(backend.original_sequences) - backend.binder_chains)},
        "initial_state": initial, "parent": parent, "consumed_inputs": inputs,
    })


def observe_receipt(output: Path, backend: PanelBackend, memory: PanelMemoryH4,
                    row: dict, result: dict):
    # A typed episode is one registered refold attempt.  Source-only input and
    # actual parent bytes are locally verified by the memory service.
    folder = output / "observations" / f"slot-{row['slot']:02d}"
    folder.mkdir(parents=True, exist_ok=False)
    parent_file = Path(row["parent_path"]) if row.get("parent_path") else None
    context = live_context(backend,
        "diffusion_cdr_generation" if row["status"] == "not_attempted" else row["operation"], parent_file)
    grid = {k: [v for v in values if v is not None]
            for k, values in memory.protocol["allowed_parameters"].items()
            if k not in {"operation", "parameters_present"}}
    parameters = bind_slot_parameters(row["operation"], row, grid)
    if row["status"] == "completed":
        design = json.loads(Path(result["design_path"]).read_text())
        if row["operation"] == "llm_cdr_edit":
            actual = {"chain": design["edit"]["chain"], "position": design["edit"]["position"],
                      "amino_acid": design["edit"]["to"]}
            parent_sequences = json.loads(parent_file.read_text())
            differences = [(c, i + 1, a, b) for c in parent_sequences
                for i, (a, b) in enumerate(zip(parent_sequences[c], design["sequences"][c])) if a != b]
            expected = [(actual["chain"], actual["position"], design["edit"]["from"], actual["amino_acid"])]
            if set(parent_sequences) != set(design["sequences"]) or any(
                len(parent_sequences[c]) != len(design["sequences"][c]) for c in parent_sequences
            ) or differences != expected:
                raise ValueError("Recorded edit differs from actual input/output sequences")
        else:
            backbone = backend.artifacts[design["backbone_id"]]
            actual = {"sampling_steps": backbone["parameters"]["sampling_steps"],
                      "temperature": design["temperature"]}
        if actual != row["parameters"]:
            raise ValueError("Slot parameters differ from completed tool artifacts")
    slot = {"slot_id": f"{row['slot']:02d}", "status": row["status"],
            "quality_pass": bool(result.get("quality_pass", False)),
            "score": result.get("score") if row["status"] == "completed" else None}
    if row["status"] == "failed":
        slot.update(error_type=row.get("error_type") or "UnknownFailure", stage="design_or_evaluation_unknown")
    batch = {"attempt_id": f"{memory.identity}:slot:{row['slot']:02d}",
             "context": context, "operation": "context_conditioned_design_batch",
             "parameters": parameters, "requested_count": 1, "slots": [slot]}
    inputs = [dict(_artifact(backend.cropped_path), id=context["consumed_inputs"][0]["id"],
                   role="fixed_constraint")]
    if parent_file:
        inputs.append(dict(_artifact(parent_file), id=context["consumed_inputs"][1]["id"], role="sequence"))
    samples = {}
    if row["status"] == "completed":
        samples[slot["slot_id"]] = {
            "design": _artifact(Path(result["design_path"])),
            "evaluation": _artifact(Path(result["structure_path"])),
            "evaluation_request": _artifact(Path(result["evaluation_request"])),
        }
    receipt = folder / "receipt.json"
    receipt.write_text(json.dumps({"batch": batch, "consumed_inputs": inputs,
                                   "sample_artifacts": samples,
                                   "requested_parameters": row.get("parameters"),
                                   "attempt_status": row["status"]}, sort_keys=True))
    batch["receipt"] = _artifact(receipt)
    return batch


async def run_agent(provider, model: str, *, backend: PanelBackend,
                    memory: PanelMemoryH4, output: Path, paradigm: str,
                    identity: str, seed: int, rounds: int = 10,
                    evaluation_limit_per_round: int = 4):
    from opendde_harness.plugin.protein_design.agents.profiles import AgentProfile, AgentRole
    from opendde_harness.plugin.protein_design.agents.session import OpenDDEHarnessStructuredSession
    from opendde_harness.plugin.protein_design.tools.agent import ToolContext

    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    if (rounds, evaluation_limit_per_round) not in ((10, 4), (1, 1)):
        raise ValueError("Only registered science or isolated one-round engineering smoke")
    tools = PanelTools(backend, memory, output, paradigm, identity, seed,
                       evaluation_limit_per_round=evaluation_limit_per_round)
    session = OpenDDEHarnessStructuredSession(provider, model, tool_registry=tools.registry(), max_attempts=1)
    enabled = ("generate_backbone", "design_sequence", "refold_sequence") if paradigm == "diffusion_cdr_generation" else ("edit_and_refold",)
    if memory.arm == "full_laya_dream":
        enabled += ("list_memory_methods", "load_memory_method")
    profile = AgentProfile(AgentRole.DESIGN,
        "Design an antibody on the supplied target and fixed CDR mask. Invoke registered scientific tools yourself. "
        f"Use at most {evaluation_limit_per_round} independent complex evaluations in this round; unused and failed slots count. "
        "For constrained generation, source structure is a fixed condition, not a parent. "
        "For sequence edits, set edit_and_refold.parent_id exactly to the top-level selected_sequence_input string in the current decision input. The conditioning_context.initial_state.input_id is provenance, never a tool parent_id. "
        "Use method cards only as optional advice; you may reject them. Do not change evaluator, model or constraints. "
        "Do not claim predicted structure is measured affinity. Return a short reason and next-round plan."
        + (" This isolated engineering smoke requires one complete tool chain and one evaluation; "
           "it does not enter the scientific comparison." if rounds == 1 else ""),
        RoundDecision, (), enabled, 18,
        tool_call_limits=tuple((name, 1 if rounds == 1 else (2 if name == "generate_backbone" else 4))
                               for name in enabled))
    context_profile = AgentProfile(AgentRole.DESIGN,
        "Select the consumed sequence input for this round's conditioning context. "
        "This sequence is a parent only if an edit actually consumes it. "
        "Choose an input_id from a top-level population record. Chain labels such as A, H, or L are never input IDs. "
        "At the first round, source is the only valid input_id. All edit attempts this round must use it. Do not invent IDs.",
        ContextChoice, (), (), 1)
    prior = None
    status = "failed"
    try:
        for round_index in range(1, rounds + 1):
            tools.round = round_index
            tools.round_counts = {}
            chosen = None
            if paradigm == "llm_cdr_edit":
                choice_input = {"round": round_index, "population": tools.public_population(),
                                "previous_reflection": prior}
                chosen = await session.run(context_profile, json.dumps(choice_input),
                                           tool_context=ToolContext(metadata={"task_id": identity}))
                if chosen.input_id not in tools.population:
                    raise ValueError("Agent chose a nonexistent sequence input")
                tools.selected_input = chosen.input_id
                append(output / "context-decisions.jsonl", {"round": round_index,
                        "input": choice_input, "choice": chosen.model_dump()})
            # A de novo generator does not consume a parent. It may still use
            # an already evaluated design as a reference for memory retrieval.
            # This reference is chosen by a frozen deterministic policy shared
            # by both arms and never enters live_context as a consumed input.
            reference_id = choose_retrieval_reference(tools.population, paradigm,
                chosen.input_id if chosen else None)
            if paradigm == "diffusion_cdr_generation":
                append(output / "context-decisions.jsonl", {"round": round_index,
                    "policy": "best_prior_quality_admitted_reference_only",
                    "reference_id": reference_id, "consumed_parent": None})
            reference = tools.population[reference_id]
            binder = reference["sequences"]
            native_chain, binder_sequence = native_query_sequence(backend, binder)
            query_structure = Path(reference["structure_path"])
            if sha(query_structure) != reference["structure_sha256"]:
                raise ValueError("Selected reference structure changed")
            append(output / "native-query.jsonl", {
                "round": round_index, "chain": native_chain,
                "selected_context_input": reference_id,
                "consumed_parent": chosen.input_id if chosen else None,
                "sequence_sha256": hashlib.sha256(binder_sequence.encode()).hexdigest(),
                "structure_sha256": reference["structure_sha256"],
            })
            context_input = None
            if chosen:
                context_dir = output / "context-inputs"
                context_dir.mkdir(exist_ok=True)
                context_input = context_dir / f"round-{round_index:02d}-selected-sequence.json"
                context_input.write_text(json.dumps(binder, sort_keys=True))
            context = live_context(backend, paradigm, context_input)
            recalled = await memory.recall(round_index, context,
                                           {"operation": paradigm,
                                            "selected_input_id": chosen.input_id if chosen else None}, binder_sequence,
                                           structure_query_path=query_structure)
            prompt = {"identity": identity, "target": backend.target,
                      "paradigm": paradigm, "round": round_index,
                      "conditioning_context": context,
                      "fixed_source_sha256": sha(backend.cropped_path),
                      "cdr_positions": {k: sorted(v) for k, v in backend.cdr_positions.items()},
                      "population": tools.public_population(),
                      "selected_context_input": reference_id,
                      "selected_context_reference_only": paradigm == "diffusion_cdr_generation",
                      "selected_sequence_input": chosen.input_id if chosen else None,
                      "edit_parent_id_rule": (
                          "For edit_and_refold, parent_id must equal selected_sequence_input exactly; "
                          "conditioning_context.initial_state.input_id is not a tool parent ID."
                          if paradigm == "llm_cdr_edit" else None),
                      "previous_reflection": prior, "memory": recalled,
                      "remaining_evaluations_this_round": 4}
            append(output / "agent-inputs.jsonl", {"round": round_index,
                "model": model, "prompt": prompt})
            try:
                decision = await session.run(profile, json.dumps(prompt),
                                             tool_context=ToolContext(metadata={"task_id": identity}))
                append(output / "agent-decisions.jsonl", {"round": round_index,
                    "decision": decision.model_dump()})
                prior = decision.next_round_plan
            except Exception as exc:
                append(output / "agent-decisions.jsonl", {"round": round_index,
                    "status": "failed", "error_type": type(exc).__name__})
                prior = "Previous decision failed; proceed only within remaining registered budget."
            tools.close_round()
            memory.record_round(round_index,
                [x for x in tools.slots if (round_index - 1) * 4 < x["slot"] <= round_index * 4])
            for row in [x for x in tools.slots if (round_index - 1) * 4 < x["slot"] <= round_index * 4
                        ]:
                result = tools.evaluations.get(row["artifact_id"], {}) if row["status"] == "completed" else {
                    "status": "failed", "artifact_id": row.get("artifact_id")}
                episode = observe_receipt(output, backend, memory, row, result)
                if memory.arm == "full_laya_dream":
                    try:
                        await memory.observe(round_index, episode)
                    except Exception as exc:
                        append(output / "memory-receipts.jsonl", {"stage": "observe",
                            "round": round_index, "slot": row["slot"], "status": "failed",
                            "error_type": type(exc).__name__})
                else:
                    append(output / "memory-receipts.jsonl", {"stage": "current_episode_logged",
                        "round": round_index, "slot": row["slot"],
                        "no_semantic_or_dream_write": True})
            if memory.arm == "full_laya_dream" and round_index in (5, 10):
                await memory.dream(round_index, offline=round_index == 10)
            append(output / "curve-by-round.jsonl", {"round": round_index,
                "summary": score_slots(to_scoring_slots(tools.slots)) if round_index == 10 else None})
        status = "completed"
    finally:
        await session.close()
        summary = score_slots(to_scoring_slots(tools.slots)) if len(tools.slots) == SLOTS else None
        (output / "run-status.json").write_text(json.dumps({"status": status,
            "identity": identity, "paradigm": paradigm, "arm": memory.arm,
            "rounds": tools.round, "tool_calls": tools.serial,
            "slot_count": len(tools.slots), "summary": summary}, indent=2))


def to_scoring_slots(rows: list[dict]) -> list[dict]:
    return [{"slot": x["slot"], "status": x["status"], "metrics": x["metrics"]} for x in rows]
