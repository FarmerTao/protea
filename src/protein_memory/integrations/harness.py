"""Harness MemoryBackend over the local single-writer MV2 service."""

from __future__ import annotations

import asyncio
import json
import logging
import math
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from protein_memory.storage.mv2 import digest

log = logging.getLogger(__name__)


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def protocol_id(config):
    return (
        "protea-v1:"
        + digest(
            dict(
                target=getattr(config, "target", None),
                objective_key=getattr(config, "objective_key", "loss"),
                minimize=bool(getattr(config, "minimize", True)),
                fold_backend=getattr(config, "fold_backend", None),
                fold_options=getattr(config, "fold_options", None),
                design_type=getattr(config, "design_type", None),
            )
        )[:24]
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
    def __init__(self, ctx):
        self.settings = ctx.config
        self.project_id = self.settings["project_id"]
        self.app_id = self.settings.get("app_id", "protea")
        self.agent_id = ctx.services.agent_id
        self.user_id = ctx.services.user_id
        self.source = "opendde"
        self.url = self.settings["base_url"].rstrip("/")
        parsed = urlsplit(self.url)
        if parsed.scheme != "http" or parsed.hostname not in {
            "127.0.0.1",
            "localhost",
            "::1",
        }:
            raise ValueError("Local MV2 backend requires a loopback HTTP endpoint")
        self.token = Path(self.settings["token_file"]).expanduser().read_text().strip()
        self.last_error = None

    def _rpc(self, op, args=None, *, owner="agent"):
        payload = dict(
            project=self.project_id,
            owner_type=owner,
            owner_id=self.user_id if owner == "user" else self.agent_id,
            operation=op,
            arguments=args or {},
        )
        request = Request(
            self.url + "/rpc",
            data=json.dumps(payload, allow_nan=False).encode(),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self.token,
            },
        )
        timeout = float(self.settings.get("timeout", 180))
        if op in {"cluster_design_cases", "refresh_interface_cases", "create_design_family", "rebuild_structure_view"}:
            timeout = max(timeout, float(self.settings.get("interface_timeout", 600)))
        with urlopen(request, timeout=timeout) as response:
            data = json.load(response)
        return data["result"]

    async def _rpc_retry(self, operation, arguments, attempts=3):
        """An already-published skill must not look like a failed job after one lost receipt."""
        for attempt in range(attempts):
            try:
                return await asyncio.to_thread(self._rpc, operation, arguments)
            except Exception:
                if attempt + 1 == attempts:
                    raise
                await asyncio.sleep(1 + attempt)

    async def start(self):
        await asyncio.to_thread(self._rpc, "status")
        await asyncio.to_thread(self._rpc, "status", owner="user")

    async def stop(self):
        pass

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
            "recall",
            dict(query=query, top_k=top_k, target=target, protocol=protocol),
            owner=owner,
        )
        return [
            Memory(
                text=h["content"],
                score=max(0.0, min(1.0, float(h["score"]))),
                metadata=dict(
                    id=h["case_id"],
                    type="case" if owner == "agent" else "episode",
                    owner_type=owner,
                    record=h["record"],
                ),
            )
            for h in hits
        ]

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
        )
        return [
            Memory(
                text=h["content"],
                score=h["score"],
                metadata=dict(
                    id=h["case_id"],
                    type="case",
                    owner_type="agent",
                    record=h["record"],
                    matches=h.get("matches", []),
                    match_type="multi_modal",
                ),
            )
            for h in hits
        ]

    async def search_multi_modal(
        self, text=None, sequence=None, structure_path=None, top_k=10, *, chain_roles=None, target=None, protocol=None
    ):
        return await asyncio.to_thread(
            self._rpc,
            "search_multi_modal",
            dict(
                text=text,
                sequence=sequence,
                structure_path=structure_path,
                top_k=top_k,
                chain_roles=chain_roles,
                target=target,
                protocol=protocol,
            ),
        )

    async def store(self, session_id, messages, *, metadata=None):
        metadata = metadata or {}
        try:
            if (
                metadata.get("project_id", self.project_id) != self.project_id
                or metadata.get("app_id", self.app_id) != self.app_id
            ):
                raise ValueError("Memory scope mismatch")
            design = metadata.get("memory_type") == "design_case"
            # Synthetic design prompts are agent work, not user autobiographical memory.
            partitions = (
                {"agent": messages}
                if design
                else {
                    "user": [m for m in messages if m.get("role") == "user"],
                    "agent": [m for m in messages if m.get("role") != "user"],
                }
            )
            for owner, rows in partitions.items():
                if not rows:
                    continue
                case = dict(
                    session_id=session_id,
                    messages=rows,
                    metadata=metadata,
                    content=json.dumps(rows, ensure_ascii=False),
                    case_kind="protein_design" if design else "general",
                )
                if metadata.get("target"):
                    case["target"] = metadata["target"]
                case["id"] = "turn-" + digest(case)[:24]
                await asyncio.to_thread(self._rpc, "remember", {"case": case}, owner=owner)
            self.last_error = None
            return True
        except Exception as exc:
            self.last_error = type(exc).__name__ + ": " + str(exc)
            log.error("MV2 memory write failed: %s", self.last_error)
            return False

    async def feedback(self, signals):
        case = dict(case_kind="general", content="Observed skill feedback", feedback=signals)
        case["id"] = "feedback-" + digest(case)[:24]
        await asyncio.to_thread(self._rpc, "remember", {"case": case})

    async def supports_evolution(self, action):
        return False

    async def record_cycle(self, *, task_id, cycle, config, parent, candidates, skill_id, **kwargs):
        try:
            from opendde_harness.plugin.protein_design.core import runtime

            evaluation_protocol_id = getattr(runtime, "evaluation_protocol_id", protocol_id)
        except ModuleNotFoundError:
            evaluation_protocol_id = protocol_id
        try:
            from opendde_harness.plugin.protein_design.core.search_history import normalize_search_candidate
        except ModuleNotFoundError:
            normalize_search_candidate = normalize_harness_candidate

        def normalize(value):
            raw = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
            from ..storage.case_analysis import capture_candidate_evidence

            row = normalize_search_candidate(raw, objective_key=config.objective_key, minimize=config.minimize)
            row["biological_evidence"] = capture_candidate_evidence(raw)
            return row

        protocol = evaluation_protocol_id(config)
        parent = normalize(parent) if parent else None
        rows = [parent] if parent else []
        rows += [normalize(c) for c in candidates]
        receipts = []
        pending = []
        for row in rows:
            if not row:
                continue
            score = row.get("objective")
            finite = type(score) in (float, int) and math.isfinite(score)
            ident = "observation-" + digest([task_id, row["candidate_id"]])[:24]
            existing = await asyncio.to_thread(self._rpc, "get", {"id": ident})
            parent_id = row.get("parent_id")
            linked_parent = parent if parent and parent_id == parent.get("candidate_id") else None
            if parent_id and linked_parent is None:
                archived_parent = await asyncio.to_thread(self._rpc, "get", {
                    "id": "observation-" + digest([task_id, parent_id])[:24]})
                if archived_parent is not None:
                    if (archived_parent.get("task_id"), archived_parent.get("target"), archived_parent.get("protocol")) != (task_id, config.target, protocol):
                        raise ValueError("Parent observation scope mismatch")
                    linked_parent = dict(sequence=archived_parent.get("sequence"),
                        objective=(archived_parent.get("outcome") or {}).get("objective"),
                        structure_path=archived_parent.get("structure_path"),
                        biological_evidence=archived_parent.get("biological_evidence") or {})
            parent_seq = linked_parent.get("sequence") if linked_parent else None
            # Root observations legitimately have no parent. New descendants must
            # carry a resolvable producer, never a guessed sequence or residue.
            is_root = not parent_id and (row is parent or (parent is None and cycle == 0))
            if existing is None and not is_root and not parent_id:
                raise ValueError("New child observation lacks parent_id")
            if existing is None and parent_id and (not isinstance(parent_seq, str) or not parent_seq):
                raise ValueError("New child observation lacks verified parent sequence: " + str(parent_id))
            child_seq = row.get("sequence")
            mutations = None
            if isinstance(parent_seq, str) and isinstance(child_seq, str) and len(parent_seq) == len(child_seq):
                mutations = [dict(position=i, **{"from": a, "to": b})
                             for i, (a, b) in enumerate(zip(parent_seq, child_seq), 1) if a != b]
            case = dict(
                id=ident,
                case_kind="protein_design",
                candidate_id=row["candidate_id"],
                cycle=row.get("cycle"),
                task_id=task_id,
                target=config.target,
                protocol=protocol,
                sequence=row.get("sequence"),
                parent_sequence=parent_seq,
                parent_candidate_id=parent_id,
                parent_structure_path=linked_parent.get("structure_path") if linked_parent else None,
                lineage_status="root" if is_root else "verified_parent" if parent_seq else "unavailable",
                position_semantics={
                    "conditions.cdr_regions": "zero_based_chain_sequence_position",
                    "conditions.fixed_residues": "zero_based_chain_sequence_position",
                    "conditions.hotspots": "zero_based_target_chain_sequence_position",
                    "action.mutations.position": "one_based_candidate_sequence_position",
                    "structure_residue_ids": "file_author_numbering_not_sequence_position",
                },
                child_sequence=row.get("sequence"),
                outcome={
                    "objective": score if finite else None,
                    "scoring_status": "recorded" if finite else "unavailable",
                    "direction": "lower" if config.minimize else "higher",
                    "objective_key": config.objective_key,
                    "parent_objective": linked_parent.get("objective")
                    if linked_parent
                    and type(linked_parent.get("objective")) in (int, float)
                    and math.isfinite(linked_parent["objective"])
                    else None,
                    "gate_passed": row.get("gate_passed") if type(row.get("gate_passed")) is bool else None,
                    "gate_reason": row.get("gate_reason"),
                },
                biological_evidence=row["biological_evidence"],
                parent_biological_evidence=linked_parent["biological_evidence"] if linked_parent else {},
                action={"kind": "design", "name": row.get("skill_id") or "unspecified",
                        "mutations": mutations, "mutation_evidence": "actual_sequence_diff" if mutations is not None else "not_comparable"},
                description=f"Recorded predicted design result for {config.target}; no experimental binding validation",
                conditions={
                    "design_type": config.design_type,
                    "hotspots": config.hotspots,
                    "fixed_residues": config.fixed_residues,
                    "cdr_regions": getattr(config, "cdr_regions", {}),
                },
            )
            structure = row.get("structure_path")
            if structure and Path(structure).is_file():
                case["structure_path"] = structure
                case["chain_roles"] = {
                    **{c: "antigen" for c in config.target_chain_ids},
                    **{c: "binder" for c in config.binder_chains},
                }
            # Observation identity does not depend on when this candidate became a parent.
            if existing is not None:
                if (
                    existing.get("sequence") != case["sequence"]
                    or any(
                        (existing.get("outcome") or {}).get(k) != case["outcome"].get(k)
                        for k in ("objective", "scoring_status", "direction", "objective_key")
                    )
                    or any(
                        (existing.get("outcome") or {}).get(k) is not None
                        and case["outcome"].get(k) is not None
                        and existing["outcome"][k] != case["outcome"][k]
                        for k in ("parent_objective", "gate_passed", "gate_reason")
                    )
                    or (
                        existing.get("parent_sequence") is not None
                        and case["parent_sequence"] is not None
                        and existing["parent_sequence"] != case["parent_sequence"]
                    )
                    or existing.get("protocol") != protocol
                    or existing.get("target") != config.target
                ):
                    raise ValueError("Recorded candidate changed on retry")
                receipts.append({"id": case["id"]})
                continue
            pending.append(case)
        # Validate the complete batch before persisting any new observations.
        for case in pending:
            receipts.append(await asyncio.to_thread(self._rpc, "remember", {"case": case}))
        if self.settings.get("case_formation") == "native_interface_cluster":
            catalog = await asyncio.to_thread(self._rpc, "refresh_interface_cases", dict(
                task_id=task_id, target=config.target, protocol=protocol,
                interface_min=float(self.settings.get("interface_case_min", 0.5))))
            if catalog.get("status") != "ready" or not catalog.get("case_ids"):
                raise RuntimeError("Native interface case formation produced no usable cases: " + json.dumps(catalog))
            task_dir = (getattr(config, "metadata", None) or {}).get("task_dir")
            if task_dir:
                out = Path(task_dir) / "interface-case-catalogs"
                out.mkdir(parents=True, exist_ok=True)
                (out / f"cycle-{cycle:04d}.json").write_text(json.dumps(catalog, indent=2))
        return receipts

    async def record_task_completion(self, *, snapshot, config, task_dir):
        from opendde_harness.plugin.memory.protea.task_completion import (
            build_task_completion_case,
        )

        case = build_task_completion_case(snapshot=snapshot, config=config, task_dir=task_dir)
        if case is None:
            return None
        case.update(id="task-" + digest(case)[:24], case_kind="general", target=config.target)
        return await asyncio.to_thread(self._rpc, "remember", {"case": case})

    async def distilled_skills(self, *, protocol, limit=4):
        return await asyncio.to_thread(self._rpc, "skills", {"protocol": protocol, "limit": limit})

    async def record_trajectory(self, *, task_id, config, records):
        """Persist recorded design lineage directly to MV2, independent of local databases."""
        try:
            from opendde_harness.plugin.memory.protea.distillation import (
                _action_for as h_action_for,
            )
            from opendde_harness.plugin.memory.protea.distillation import (
                _finite as h_finite,
            )
            from opendde_harness.plugin.memory.protea.distillation import (
                protocol_id as h_protocol_id,
            )
        except ModuleNotFoundError:
            h_action_for, h_finite, h_protocol_id = _action_for, _finite, protocol_id

        if not records:
            raise ValueError("No recorded trajectory root")
        roots = [row for row in records if not row.get("parent_id")]
        if len(roots) != 1 or not h_finite(roots[0].get("objective")):
            raise ValueError("Trajectory requires exactly one scored initial root")
        root = roots[0]
        if not root.get("sequence"):
            raise ValueError("Trajectory root sequence is missing")
        objective = dict(
            metric=config.objective_key,
            direction="lower" if config.minimize else "higher",
            evaluator="opendde-harness",
            evaluator_version=h_protocol_id(config),
            cost_unit="candidate_evaluations",
        )
        await asyncio.to_thread(
            self._rpc,
            "trajectory_open",
            dict(
                session_id=task_id,
                target=config.target,
                objective=objective,
                protocol=h_protocol_id(config),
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
            completed = h_finite(row.get("objective"))
            action = h_action_for(row)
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
                    budget=int(policy.get("checkpoint_budget", 4)),
                    candidates=int(policy.get("checkpoint_candidates", 1)),
                    max_calls=int(policy.get("checkpoint_max_calls", 60)),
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

    async def consolidate(self, *, target=None, protocol=None, provider=None, model=None, case_ids=None):
        """Synthesize advisory skills with the Harness provider; never validates benefit."""
        arguments = {"case_ids": case_ids} if case_ids is not None else {}
        report = await asyncio.to_thread(self._rpc, "cluster", arguments)
        comparisons = report.get("biological_comparisons", [])
        unavailable = [c for c in comparisons if c.get("status") == "unavailable"]
        # An unavailable pair removes an edge, not the other groups' evidence.
        if unavailable and len(unavailable) == len(comparisons):
            raise RuntimeError("Cluster biological comparison unavailable: " + json.dumps(unavailable[:1]))
        cases = await asyncio.to_thread(self._rpc, "cases", arguments)
        rows = {r["id"]: r for r in cases}
        if provider is None:
            from opendde_harness.cli._helpers import make_provider
            from opendde_harness.config.loader import load_config

            config = load_config()
            provider = make_provider(config)
            model = str(config.agents.defaults.model)
        existing = await self.distilled_skills(protocol=protocol, limit=10000)
        known = {tuple(sorted(r["source_case_ids"])) for r in existing if r.get("source") != "dream"}
        try:
            from opendde_harness.providers import messages as msg
        except ModuleNotFoundError:
            from types import SimpleNamespace

            msg = SimpleNamespace(
                system_message=lambda c: {"role": "system", "content": c},
                user_message=lambda c: {"role": "user", "content": c},
            )

        # Reasoning tokens share the provider's output ceiling. Reserve room for
        # the JSON answer, keep synthesis effort bounded, and never retry a paid
        # call automatically after a truncated or ambiguous response.
        max_tokens = self.settings.get("synthesis_max_tokens", 8192)
        effort = self.settings.get("synthesis_reasoning_effort", "low")
        if type(max_tokens) is not int or not 2048 <= max_tokens <= 32768:
            raise ValueError("synthesis_max_tokens must be an integer in 2048..32768")
        if effort not in {"minimal", "low", "medium"}:
            raise ValueError("synthesis_reasoning_effort must be minimal, low, or medium")
        published = []
        for group in report["groups"]:
            ids = group["case_ids"]
            if len(ids) < 2 or tuple(sorted(ids)) in known:
                continue
            subset = [rows[i] for i in ids]
            if any(
                (target is not None and r.get("target") != target)
                or (protocol is not None and r.get("protocol") != protocol)
                for r in subset
            ):
                continue
            is_design = any(r.get("case_kind") == "protein_design" for r in subset)
            # Budget the actual provider payload, not unused full case metadata.
            if is_design:
                from ..memory.cluster_evidence import case_facts

                facts = case_facts(subset)
                prompt = json.dumps(
                    dict(verified_evidence_facts=facts, scope=dict(target=target, protocol=protocol))
                )
            else:
                evidence = [{k: v for k, v in r.items() if k != "_artifacts"} for r in subset]
                prompt = json.dumps(evidence, ensure_ascii=False)
            if len(prompt.encode()) > 32000:
                published.append(
                    {
                        "status": "deferred",
                        "reason": "evidence_exceeds_synthesis_budget",
                        "case_ids": ids,
                        "prompt_bytes": len(prompt.encode()),
                        "budget_bytes": 32000,
                    }
                )
                continue
            job = {
                "source_case_ids": sorted(ids),
                "model": model,
                "algorithm": "embedding-advisory-evidence-v6"
                if any(r.get("case_kind") == "protein_design" for r in subset)
                else "embedding-advisory-v2",
                "max_tokens": max_tokens,
                "reasoning_effort": effort,
            }
            job_id = "job-" + digest(job)[:24]
            job["id"] = job_id
            claim = await asyncio.to_thread(self._rpc, "claim_job", job)
            if not claim["claimed"]:
                published.append({"job_id": job_id, "status": claim["status"]})
                continue
            provider_receipt = {"max_tokens": max_tokens, "reasoning_effort": effort}
            try:
                if is_design:
                    from ..memory.trajectory_dream import output_schema

                    structured_schema = output_schema(
                        "cluster_propose",
                        {},
                        dict(
                            hypothesis="tentative strategy",
                            applicability="observable precondition",
                            test_steps=["prospective action"],
                            evidence_ids=["exact case ID"],
                            limitation="uncertainty",
                        ),
                    )
                response = await asyncio.wait_for(
                    provider.chat(
                        messages=[
                            msg.system_message(
                                (
                                    "Propose a narrow testable protein design policy from verified_evidence_facts. "
                                    "Return hypothesis, applicability, test_steps, evidence_ids, limitation. "
                                    "Select one to four exact case IDs, including relevant adverse observations. Code renders all scores, actual edits and gates. "
                                    "Never rewrite numbers, mutation coordinates or empirical comparisons in policy prose; no digits. "
                                    "At most three concise test_steps and five hundred characters per field. "
                                    "No inferred region annotations, causal claims, proven effects, optimal quotas or hard bans. "
                                    "Every strategy remains unvalidated. Return test_steps=[] if no supported lesson exists."
                                )
                                if is_design
                                else "Summarize only the supplied observations into advisory steps. Preserve failures and limitations. "
                                "Never claim causal or experimentally validated benefit. Be concise: at most 5 steps and 3 counterexamples; "
                                "keep each field focused on the supplied evidence. Return JSON with title, steps (list of strings), "
                                'when_to_use, counterexamples, limitations. Return {"steps": []} if there is no supported lesson.'
                            ),
                            msg.user_message(prompt),
                        ],
                        model=model,
                        tools=[
                            {
                                "type": "function",
                                "function": {
                                    "name": "emit_skill",
                                    "description": "Return the evidence-grounded advisory.",
                                    "parameters": structured_schema
                                    if is_design
                                    else {
                                        "type": "object",
                                        "properties": {
                                            "title": {"type": "string"},
                                            "steps": {
                                                "type": "array",
                                                "items": {"type": "string"},
                                            },
                                            "when_to_use": {"type": "string"},
                                            "counterexamples": {
                                                "type": "array",
                                                "items": {"type": "string"},
                                            },
                                            "limitations": {"type": "string"},
                                        },
                                        "required": [
                                            "title",
                                            "steps",
                                            "when_to_use",
                                            "counterexamples",
                                            "limitations",
                                        ],
                                        "additionalProperties": False,
                                    },
                                },
                            }
                        ],
                        tool_choice=("auto" if type(provider).__module__.endswith("pi_provider") else "required"),
                        max_tokens=max_tokens,
                        reasoning_effort=effort,
                    ),
                    timeout=float(self.settings.get("synthesis_timeout", 120)),
                )
                provider_receipt.update(
                    finish_reason=getattr(response, "finish_reason", None),
                    usage=getattr(response, "usage", None) or {},
                    content=getattr(response, "content", None),
                    tool_calls=[
                        dict(name=c.name, arguments=c.arguments) for c in (getattr(response, "tool_calls", None) or [])
                    ],
                )
                if provider_receipt["finish_reason"] in {"length", "max_tokens", "error"}:
                    raise RuntimeError(
                        "Incomplete synthesis response; finish_reason=" + str(provider_receipt["finish_reason"])
                    )
                calls = getattr(response, "tool_calls", None)
                if calls:
                    if len(calls) != 1 or calls[0].name != "emit_skill":
                        raise ValueError("Unexpected synthesis tool response")
                    answer = calls[0].arguments
                    if isinstance(answer, str):
                        answer = json.loads(answer)
                else:
                    content = (getattr(response, "content", None) or "").strip()
                    if content.startswith("```json") and content.endswith("```"):
                        content = content[7:-3].strip()
                    if not content:
                        raise RuntimeError(
                            "Harness returned no synthesis content; finish_reason="
                            + str(getattr(response, "finish_reason", None))
                        )
                    answer = json.loads(content)
                if not isinstance(answer, dict):
                    raise ValueError("Synthesis must return an object")
                if not answer.get("test_steps" if is_design else "steps"):
                    await self._rpc_retry(
                        "job_result",
                        {
                            "id": job_id,
                            "status": "skipped",
                            "reason": "no_supported_lesson",
                            "model_response": answer,
                            "provider_receipt": provider_receipt,
                        },
                    )
                    published.append({"job_id": job_id, "status": "skipped", "reason": "no_supported_lesson"})
                    continue
                if is_design:
                    from ..memory.cluster_evidence import render_and_review

                    skill, audit = await render_and_review(
                        provider,
                        model,
                        dict(id="cluster-" + digest([ids, answer])[:24], **answer),
                        facts,
                        provider_receipt,
                        max_tokens=max_tokens,
                        effort=effort,
                        timeout=float(self.settings.get("synthesis_timeout", 120)),
                    )
                    if not audit["passed"]:
                        from ..memory.cluster_evidence import correct_policy

                        # Preserve the completed rejection before the sole bounded revision.
                        provider_receipt["initial_rejection"] = dict(
                            model_response=answer,
                            evidence_audit=audit,
                            evidence_audit_provider=provider_receipt.pop("evidence_audit_provider", None),
                        )
                        await self._rpc_retry(
                            "job_progress",
                            dict(
                                id=job_id,
                                status="running",
                                phase="correcting_rejected_policy",
                                provider_receipt=provider_receipt,
                            ),
                        )
                        answer = await correct_policy(
                            provider,
                            model,
                            answer,
                            facts,
                            audit,
                            provider_receipt,
                            max_tokens=max_tokens,
                            effort=effort,
                            timeout=float(self.settings.get("synthesis_timeout", 120)),
                        )
                        if not answer.get("test_steps"):
                            await self._rpc_retry(
                                "job_result",
                                dict(
                                    id=job_id,
                                    status="skipped",
                                    reason="no_supported_lesson_after_correction",
                                    model_response=answer,
                                    provider_receipt=provider_receipt,
                                ),
                            )
                            published.append(
                                dict(job_id=job_id, status="skipped", reason="no_supported_lesson_after_correction")
                            )
                            continue
                        skill, audit = await render_and_review(
                            provider,
                            model,
                            dict(id="cluster-" + digest([ids, answer])[:24], **answer),
                            facts,
                            provider_receipt,
                            max_tokens=max_tokens,
                            effort=effort,
                            timeout=float(self.settings.get("synthesis_timeout", 120)),
                        )
                    if not audit["passed"]:
                        await self._rpc_retry(
                            "job_result",
                            dict(
                                id=job_id,
                                status="skipped",
                                reason="evidence_audit_rejected",
                                model_response=answer,
                                evidence_audit=audit,
                                provider_receipt=provider_receipt,
                            ),
                        )
                        published.append(dict(job_id=job_id, status="skipped", reason="evidence_audit_rejected"))
                        continue
                    skill["evidence_audit"] = audit
                    await self._rpc_retry(
                        "job_progress",
                        dict(
                            id=job_id,
                            phase="policy_audited",
                            model_response=answer,
                            evidence_audit=audit,
                            provider_receipt=provider_receipt,
                        ),
                    )
                else:
                    skill = {
                        k: answer.get(k)
                        for k in (
                            "title",
                            "steps",
                            "when_to_use",
                            "counterexamples",
                            "limitations",
                        )
                    }
                skill.update(
                    source_case_ids=ids,
                    target=subset[0].get("target"),
                    protocol=subset[0].get("protocol"),
                    lane="embedding-cluster",
                    evidence_type="recorded_observations_not_independent_validation",
                )
                receipt = await asyncio.to_thread(self._rpc, "publish_advisory", {"skill": skill})
                published.append(receipt)
                await self._rpc_retry(
                    "job_result",
                    {
                        "id": job_id,
                        "status": "completed",
                        "skill_id": receipt["id"],
                        "model_response": answer,
                        "provider_receipt": provider_receipt,
                    },
                )
            except Exception as exc:
                await self._rpc_retry(
                    "job_result",
                    {
                        "id": job_id,
                        "status": "failed",
                        "error_type": type(exc).__name__,
                        "error": str(exc),
                        "provider_receipt": provider_receipt,
                    },
                )
                raise
        return dict(clustering=report, published=published, unavailable_comparisons=unavailable)


def make_backend(ctx):
    return HarnessBackend(ctx)


def make_tool(ctx, operation):
    from opendde_harness.agent.tools.base import Tool

    if not ctx.config.get("enabled", False) or operation not in {
        "remember",
        "recall",
        "get",
        "status",
        "maintain",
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
                "When remembering an analysis, supply a concise analysis.summary with source/evidence references; "
                "keep design hypotheses separate from observed results. "
                "maintain drafts advisory skills from archived cases."
            )

        @property
        def parameters(self):
            fields = {
                "remember": {"case": {"type": "object"}},
                "recall": {
                    "query": {"type": "string"},
                    "sequence": {"type": "string"},
                    "structure_path": {"type": "string"},
                    "chain_roles": {
                        "type": "object",
                        "additionalProperties": {"type": "string", "enum": ["antigen", "binder"]},
                    },
                    "target": {"type": "string"},
                    "protocol": {"type": "string"},
                    "top_k": {"type": "integer", "minimum": 1, "maximum": 100},
                },
                "get": {"id": {"type": "string"}},
                "status": {},
                "maintain": {},
            }[operation]
            return {
                "type": "object",
                "properties": fields,
                "required": ["query"] if operation == "recall" else list(fields),
                "additionalProperties": False,
            }

        async def execute(self, **kwargs):
            if operation == "maintain":
                result = await backend.consolidate()
            elif operation == "recall":
                args = dict(kwargs)
                args["text"] = args.pop("query")
                result = await backend.search_multi_modal(**args)
            else:
                result = await asyncio.to_thread(backend._rpc, operation, kwargs)
            return json.dumps(result, ensure_ascii=False)

    return MemoryTool()
