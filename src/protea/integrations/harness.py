"""Harness MemoryBackend over the local single-writer MV2 service."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from urllib.request import urlopen

from protea.client import call as rpc_call
from protea.client import loopback_url, native_writer_path
from protea.observations import finite as _finite
from protea.storage.mv2 import digest
from protea.utils.constants import (
    DREAM_DEFAULT_BUDGET,
    DREAM_DEFAULT_CANDIDATES,
    DREAM_DEFAULT_MAX_CALLS,
    SEARCH_TOP_K_MAX,
    SEARCH_TOP_K_MIN,
)

log = logging.getLogger(__name__)


def protocol_id(config):
    """The host owns Harness evaluator identity; never mint a fallback namespace."""
    try:
        from opendde_harness.plugin.protein_design.core.runtime import evaluation_protocol_id
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "HarnessBackend needs the opendde_harness package: the evaluator protocol identity "
            "must come from the host, and this package will not invent a second one"
        ) from exc

    return evaluation_protocol_id(config)


def evaluation_objective(config):
    return dict(
        metric=config.objective_key,
        direction="lower" if config.minimize else "higher",
        evaluator="opendde-harness",
        evaluator_version=protocol_id(config),
        cost_unit="candidate_evaluations",
    )


def _action_for(row):
    return {k: row[k] for k in ("skill_id", "mutations", "population_action") if k in row and row[k] is not None}


def normalize_harness_candidate(raw, *, objective_key="loss", minimize=True):
    """Anti-corruption layer for Harness candidate records (flat or nested)."""
    if hasattr(raw, "model_dump"):
        raw = raw.model_dump(mode="json")
    if not isinstance(raw, dict):
        raise ValueError("SchemaError: candidate must be a dict")
    cand = raw.get("candidate") if isinstance(raw.get("candidate"), dict) else raw
    meta = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else cand.get("metadata") or {}
    if not isinstance(meta, dict):
        meta = {}
    evaluation = raw.get("evaluation") if isinstance(raw.get("evaluation"), dict) else cand
    lineage = raw.get("lineage") if isinstance(raw.get("lineage"), dict) else cand
    gate = raw.get("gate") if isinstance(raw.get("gate"), dict) else (meta.get("gate_evidence") or evaluation)
    if not isinstance(gate, dict):
        gate = {}

    candidate_id = cand.get("candidate_id") or cand.get("id") or raw.get("candidate_id")
    if not isinstance(candidate_id, str) or not candidate_id.strip():
        raise ValueError("SchemaError: missing candidate_id")
    parent_id = lineage.get("parent_id", raw.get("parent_id", meta.get("parent_id")))
    if parent_id is not None and (not isinstance(parent_id, str) or not parent_id.strip()):
        raise ValueError("SchemaError: invalid parent_id")
    sequence = cand.get("sequence") or raw.get("sequence")
    metrics = evaluation.get("metrics") if isinstance(evaluation.get("metrics"), dict) else raw.get("metrics", {})
    if not isinstance(metrics, dict):
        metrics = {}
    objective = evaluation.get("objective", raw.get("objective"))
    if objective is None:
        objective = metrics.get(objective_key)
    if type(meta.get("gate_passed")) is bool:
        gate_passed = meta["gate_passed"]
    elif type(gate.get("passed")) is bool:
        gate_passed = gate["passed"]
    elif type(raw.get("gate_passed")) is bool:
        gate_passed = raw["gate_passed"]
    elif metrics.get("gate_passed") in (0, 1, 0.0, 1.0, True, False):
        gate_passed = bool(metrics["gate_passed"])
    else:
        gate_passed = None
    gate_reason = gate.get("reason") or raw.get("gate_reason") or meta.get("gate_reason")
    return dict(
        candidate_id=candidate_id,
        parent_id=parent_id,
        sequence=sequence,
        objective=objective if _finite(objective) else None,
        metrics=metrics,
        cycle=raw.get("cycle", cand.get("cycle")),
        structure_path=cand.get("structure_path") or raw.get("structure_path"),
        gate_passed=gate_passed,
        gate_reason=gate_reason,
        skill_id=raw.get("skill_id") or cand.get("skill_id") or meta.get("skill_id"),
        mutations=raw.get("mutations")
        or cand.get("mutations")
        or meta.get("actual_sequence_changes")
        or meta.get("mutations"),
        population_action=raw.get("population_action"),
        direction="lower" if minimize else "higher",
    )


class HarnessBackend:
    from protea.query import QUERY_GUIDANCE as query_instructions

    requires_llm_provider = True

    def __init__(self, ctx):
        self.settings = ctx.config
        self.project_id = self.settings["project_id"]
        self.app_id = self.settings.get("app_id", "protea")
        self.agent_id = ctx.services.agent_id
        self.user_id = ctx.services.user_id
        self.source = "opendde"
        self.url = loopback_url(self.settings["base_url"])
        self.token = Path(self.settings["token_file"]).expanduser().read_text().strip()
        self.last_error = None
        self._memory_provider = getattr(ctx.services, "provider", None)
        self._memory_model = getattr(ctx.services, "model", None)
        self._memory_store_lock = asyncio.Lock()

    def _rpc(self, op, args=None, *, owner="agent"):
        timeout = float(self.settings.get("timeout", 180))
        return rpc_call(
            self.url,
            self.token,
            self.project_id,
            owner,
            self.user_id if owner == "user" else self.agent_id,
            op,
            args,
            timeout=timeout,
            opener=urlopen,
            writer_token_file=native_writer_path(self.settings["token_file"])
            if self.settings.get("token_file")
            else None,
        )

    async def start(self):
        await asyncio.to_thread(self._rpc, "status")
        await asyncio.to_thread(self._rpc, "status", owner="user")

    async def stop(self):
        # Pending tails are committed in MV2, including tails left by a restart.
        # Failure leaves the tail intact and remains visible to the caller.
        sessions = await asyncio.to_thread(self._rpc, "memory_sessions")
        errors = []
        for session in sessions:
            try:
                await self.finalize_session(session["session_id"])
            except Exception as exc:
                errors.append(type(exc).__name__ + ": " + str(exc))
        if errors:
            self.last_error = "; ".join(errors)
            raise RuntimeError("Memory tail finalization failed: " + self.last_error)

    async def recall(self, query, *, user_id=None, agent_id=None, top_k=8):
        if (user_id is None) == (agent_id is None):
            return []
        if user_id is not None and user_id != self.user_id:
            raise ValueError("User mismatch")
        if agent_id is not None and agent_id != self.agent_id:
            raise ValueError("Agent mismatch")
        return await self._recall(query, owner="user" if user_id is not None else "agent", top_k=top_k)

    async def _recall(self, query, *, owner, top_k, target=None, protocol=None):
        from opendde_harness.memory_engine.backend import Memory

        hits = await asyncio.to_thread(
            self._rpc,
            "memory_search",
            dict(query=query, top_k=top_k, target=target, protocol=protocol),
            owner=owner,
        )
        from ..memory.unified_cases import render_case

        hits = [
            h
            for h in hits
            if not (
                h["memory_type"] == "agent_skill"
                and h["record"]["data"].get("applicability", {}).get("domain") == "protein_design"
            )
        ]
        return [
            Memory(
                text=render_case(h["record"]) if h["memory_type"] == "agent_case" else h["content"],
                score=max(0.0, min(1.0, float(h["score"]))),
                metadata=dict(
                    id=h["case_id"],
                    type=h["memory_type"],
                    owner_type=owner,
                    record=h["record"],
                ),
            )
            for h in hits
        ]

    async def search_history(self, **arguments):
        from ..query import search_history
        from .query_policy import RPCQueryStore

        return await asyncio.to_thread(search_history, RPCQueryStore(self._rpc), **arguments)

    async def get_evidence(self, **arguments):
        from ..query import get_evidence
        from .query_policy import RPCQueryStore

        return await asyncio.to_thread(get_evidence, RPCQueryStore(self._rpc), **arguments)

    async def design_evidence(self, *, context, state, max_chars=12000):
        from .query_policy import RPCQueryStore, design_evidence

        return await asyncio.to_thread(
            design_evidence, RPCQueryStore(self._rpc), context=context, state=state, max_chars=max_chars
        )

    async def recall_scoped(
        self,
        query,
        *,
        agent_id,
        top_k,
        app_id,
        project_id,
        target=None,
        include_default=False,
        **kwargs,
    ):
        if (agent_id, app_id, project_id) != (
            self.agent_id,
            self.app_id,
            self.project_id,
        ):
            raise ValueError("Memory scope mismatch")
        from opendde_harness.memory_engine.backend import Memory

        hits = await self.search_multi_modal(
            text=query,
            sequence=kwargs.get("sequence"),
            structure_path=kwargs.get("structure_path"),
            chain_roles=kwargs.get("chain_roles"),
            target=target,
            protocol=kwargs.get("protocol"),
            top_k=top_k,
            include_skills=True,
            conditions=kwargs.get("conditions"),
        )
        return [
            Memory(
                text=h["content"],
                score=h["score"],
                metadata=dict(
                    id=h["case_id"],
                    type="skill" if h.get("memory_type") == "agent_skill" else "case",
                    name=h["record"].get("data", {}).get("name"),
                    applicability=h["record"].get("data", {}).get("applicability"),
                    owner_type="agent",
                    record=h["record"],
                    matches=h.get("matches", []),
                    match_type="multi_modal",
                ),
            )
            for h in hits
        ]

    async def search_multi_modal(
        self,
        text=None,
        sequence=None,
        structure_path=None,
        top_k=10,
        *,
        chain_roles=None,
        target=None,
        protocol=None,
        include_skills=False,
        conditions=None,
    ):
        return await asyncio.to_thread(
            self._rpc,
            "memory_search",
            dict(
                query=text,
                memory_type="agent_case",
                sequence=sequence,
                structure_path=structure_path,
                top_k=top_k,
                chain_roles=chain_roles,
                target=target,
                protocol=protocol,
                include_skills=include_skills,
                conditions=conditions,
            ),
        )

    def bind_provider(self, provider, model):
        """Bind the active host model; never silently load a different default config."""
        if provider is None or not isinstance(model, str) or not model.strip():
            raise ValueError("Active host provider and model are required")
        self._memory_provider, self._memory_model = provider, model

    async def extract_conversation(self, session_id, messages, *, metadata=None, provider=None, model=None):
        from ..memory.extraction import MemoryWriter

        metadata = dict(metadata or {})
        if (
            metadata.get("project_id", self.project_id) != self.project_id
            or metadata.get("app_id", self.app_id) != self.app_id
        ):
            raise ValueError("Memory scope mismatch")
        provider = provider if provider is not None else self._memory_provider
        model = model if model is not None else self._memory_model
        if provider is None or model is None:
            raise RuntimeError("Native memory extraction needs the active host provider; call bind_provider")

        async def rpc(op, args=None, *, owner="agent"):
            return await asyncio.to_thread(self._rpc, op, args, owner=owner)

        writer = MemoryWriter(
            rpc, user_id=self.user_id, agent_id=self.agent_id, provider=provider, model=model, settings=self.settings
        )
        async with self._memory_store_lock:
            return await writer.ingest(session_id, messages, metadata=metadata)

    async def store(self, session_id, messages, *, metadata=None):
        try:
            await self.extract_conversation(session_id, messages, metadata=metadata)
            self.last_error = None
            return True
        except Exception as exc:
            self.last_error = type(exc).__name__ + ": " + str(exc)
            log.error("MV2 extraction failed (%s)", type(exc).__name__)
            if (metadata or {}).get("memory_type") == "design_case":
                raise
            return False

    async def finalize_session(self, session_id, *, provider=None, model=None):
        state = await asyncio.to_thread(self._rpc, "memory_session", dict(session_id=session_id))
        scope = state.get("tail_scope") or {}
        if not state["tail"]:
            return dict(status="no_pending_tail", session_id=session_id)
        metadata = dict(
            target=scope.get("target"),
            protocol=scope.get("protocol"),
            is_final=True,
            memory_type="design_case" if scope.get("synthetic") else "conversation",
            source_id="finalize-" + digest(state["tail"])[:24],
        )
        return await self.extract_conversation(session_id, [], metadata=metadata, provider=provider, model=model)

    async def reflect_user_memory(
        self, episode_ids, *, session_id, summary_only=False, output_language=None, provider=None, model=None
    ):
        from ..memory.extraction import MemoryWriter

        async def rpc(op, args=None, *, owner="agent"):
            return await asyncio.to_thread(self._rpc, op, args, owner=owner)

        writer = MemoryWriter(
            rpc,
            user_id=self.user_id,
            agent_id=self.agent_id,
            provider=provider if provider is not None else self._memory_provider,
            model=model if model is not None else self._memory_model,
            settings=self.settings,
        )
        async with self._memory_store_lock:
            return await writer.reflect(
                episode_ids, session_id=session_id, summary_only=summary_only, output_language=output_language
            )

    async def memory_profile(self, *, owner):
        if owner not in {"user", "agent"}:
            raise ValueError("Invalid memory owner")
        return await asyncio.to_thread(self._rpc, "memory_profile", owner=owner)

    async def record_cycle(self, *, task_id, cycle, config, parent, candidates, skill_id, **kwargs):
        from .design_recording import record_cycle

        return await record_cycle(
            self,
            task_id=task_id,
            cycle=cycle,
            config=config,
            parent=parent,
            candidates=candidates,
            skill_id=skill_id,
            protocol=protocol_id(config),
            **kwargs,
        )

    async def record_trajectory(self, *, task_id, config, records):
        """Persist recorded design lineage directly to MV2, independent of local databases."""
        if not records:
            raise ValueError("No recorded trajectory root")
        roots = [row for row in records if not row.get("parent_id")]
        if len(roots) != 1 or not _finite(roots[0].get("objective")):
            raise ValueError("Trajectory requires exactly one scored initial root")
        root = roots[0]
        if not root.get("sequence"):
            raise ValueError("Trajectory root sequence is missing")
        objective = evaluation_objective(config)
        await asyncio.to_thread(
            self._rpc,
            "trajectory_open",
            dict(
                session_id=task_id,
                target=config.target,
                objective=objective,
                protocol=protocol_id(config),
                root={"sequence": root["sequence"]},
                root_utility=root["objective"],
                root_observation=dict(candidate_id=root["candidate_id"], structure_path=root.get("structure_path")),
            ),
        )
        # The mapping is rebuilt from idempotent MV2 receipts after a process restart.
        parents = {root["candidate_id"]: "root"}
        for row in records:
            if row is root:
                continue
            parent = parents.get(row.get("parent_id"))
            if parent is None:
                raise ValueError("Trajectory parent is missing or out of order")
            completed = _finite(row.get("objective"))
            action = _action_for(row)
            receipt = await asyncio.to_thread(
                self._rpc,
                "trajectory_record",
                dict(
                    session_id=task_id,
                    step_key=row["candidate_id"],
                    tool="protein_design_candidate",
                    parent_id=parent,
                    output={"sequence": row["sequence"]} if row.get("sequence") else {},
                    status="completed" if completed else "failed",
                    utility=row["objective"] if completed else None,
                    cost=1.0,
                    params=action,
                    observation=dict(
                        candidate_id=row["candidate_id"],
                        cycle=row.get("cycle"),
                        structure_path=row.get("structure_path"),
                        gate_passed=row.get("gate_passed"),
                        gate_reason=row.get("gate_reason"),
                    ),
                ),
            )
            parents[row["candidate_id"]] = receipt["node_id"]
        config.metadata["mv2_trajectory"] = dict(session_id=task_id, steps=len(records) - 1)
        return config.metadata["mv2_trajectory"]

    async def checkpoint_distillation(self, *, task_id, cycle, config, task_dir, snapshot, is_final=False, **kwargs):
        policy = self.settings.get("evolution", {})
        if not policy.get("enabled", False):
            return None
        checkpoint_id = task_id + ("@final" if is_final else "@c" + str(cycle))

        def record(result):
            receipt = dict(checkpoint_id=checkpoint_id, cycle=cycle, **result)
            root = Path(task_dir)
            with (root / "protea-mv2-dream-checkpoints.jsonl").open("a") as stream:
                stream.write(json.dumps(receipt) + "\n")
            temporary = root / "protea-mv2-dream-status.json.tmp"
            temporary.write_text(json.dumps(receipt))
            temporary.replace(root / "protea-mv2-dream-status.json")
            return receipt

        ref = (getattr(config, "metadata", None) or {}).get("mv2_trajectory")
        if not ref or ref.get("session_id") != task_id:
            return record({"status": "unavailable", "reason": "MV2 trajectory was not recorded"})
        try:
            if is_final:
                await asyncio.to_thread(self._rpc, "trajectory_close", dict(session_id=task_id))
            result = await asyncio.to_thread(
                self._rpc,
                "trajectory_schedule",
                dict(
                    session_id=task_id,
                    expected_steps=ref["steps"],
                    min_new_steps=policy.get("min_new_steps", 40),
                    interval_seconds=policy.get("interval_seconds", 1800),
                    budget=int(policy.get("checkpoint_budget", DREAM_DEFAULT_BUDGET)),
                    candidates=int(policy.get("checkpoint_candidates", DREAM_DEFAULT_CANDIDATES)),
                    max_calls=int(policy.get("checkpoint_max_calls", DREAM_DEFAULT_MAX_CALLS)),
                ),
            )
        except Exception as exc:
            record({"status": "failed", "operation": "trajectory_schedule", "error": str(exc)})
            raise
        return record(result)

    async def record_task_distillation(self, *, snapshot, config, task_dir):
        return await self.checkpoint_distillation(
            task_id=snapshot.task_id,
            cycle=snapshot.cycle,
            snapshot=snapshot,
            config=config,
            task_dir=task_dir,
            is_final=True,
        )

    async def dream_status(self):
        return await asyncio.to_thread(self._rpc, "dream_status")


def make_backend(ctx):
    return HarnessBackend(ctx)


def make_tool(ctx, operation):
    from opendde_harness.agent.tools.base import Tool

    if not ctx.config.get("enabled", False) or operation not in {
        "recall",
        "get",
        "status",
    }:
        return None
    backend = ctx.services.memory_backend
    if not isinstance(backend, HarnessBackend):
        raise ValueError("MV2 tool requires MV2 memory backend")

    class MemoryTool(Tool):
        external_effects = True
        timeout_seconds = 390

        @property
        def name(self):
            return "memory_" + operation

        @property
        def description(self):
            return (
                "Local, agent-scoped MV2 memory. recall returns compact evidence cards, not full records. "
                "Use memory_get(id=case_id) for original evidence and omitted details. "
            )

        @property
        def parameters(self):
            fields = {
                "recall": {
                    "query": {"type": "string"},
                    "sequence": {"type": "string"},
                    "structure_path": {"type": "string"},
                    "chain_roles": {
                        "type": "object",
                        "additionalProperties": {"type": "string", "enum": ["target", "binder"]},
                    },
                    "target": {"type": "string"},
                    "protocol": {"type": "string"},
                    "top_k": {
                        "type": "integer",
                        "minimum": SEARCH_TOP_K_MIN,
                        "maximum": SEARCH_TOP_K_MAX,
                    },
                },
                "get": {"id": {"type": "string"}, "memory_type": {"type": "string"}},
                "status": {},
            }[operation]
            return {
                "type": "object",
                "properties": fields,
                "required": ["query"] if operation == "recall" else (["id"] if operation == "get" else []),
                "additionalProperties": False,
            }

        async def execute(self, **kwargs):
            if operation == "recall":
                args = dict(kwargs)
                args["text"] = args.pop("query")
                result = await backend.search_multi_modal(**args)
            elif operation == "get":
                result = await asyncio.to_thread(
                    backend._rpc, "memory_get", {"memory_id": kwargs["id"], "memory_type": kwargs.get("memory_type")}
                )
            else:
                result = await asyncio.to_thread(backend._rpc, operation, kwargs)
            return json.dumps(result, ensure_ascii=False)

    return MemoryTool()
