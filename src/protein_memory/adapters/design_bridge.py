"""Small synchronous bridge to an iterative design agent; EverOS remains the engine."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, is_dataclass
from pathlib import Path


def plain(value):
    """Preserve JSON model fields without interpreting scientific scores."""
    if hasattr(value, "model_dump"):
        return plain(value.model_dump(mode="json"))
    if is_dataclass(value) and not isinstance(value, type):
        return plain(asdict(value))
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f"Unsupported evidence value: {type(value).__name__}")


class DesignMemoryBridge:
    """Explicit parent context, bounded multi-channel evidence, full outcome preservation.

    No inference of chain roles and no silent concatenation of separate chains for ESM.
    This is an adapter, not a design agent or a scientific evaluator.
    """

    def __init__(self, store, *, arm="dual", audit_path, max_bytes=12000, dream_protocol=None):
        if arm not in {"text", "sequence", "structure", "dual"}:
            raise ValueError("Invalid memory arm")
        if type(max_bytes) is not int or max_bytes < 2:
            raise ValueError("Invalid context byte budget")
        self.store, self.arm = store, arm
        self.audit_path = Path(audit_path)
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        self.max_bytes = max_bytes
        self.dream_protocol = dream_protocol
        self.round_skills = {"revision": 0, "skills": []}
        self.context = None
        self.last_error = None

    def audit(self, event, **fields):
        with self.audit_path.open("a") as file:
            file.write(json.dumps({"event": event, **plain(fields)}, ensure_ascii=False, allow_nan=False) + "\n")

    def set_parent(self, *, target, parent, cycle):
        self.context = {"target": target, "parent": plain(parent), "cycle": cycle}
        if self.dream_protocol:
            self.round_skills = self.store.evolve("dream_skills", protocol=self.dream_protocol)
            self.audit("round_skills_loaded", cycle=cycle, **self.round_skills)
        self.last_error = None

    def dream(self, *, development, protocol, validation=None, budget=8, candidates=2, max_calls=100):
        self.dream_protocol = protocol
        result = self.store.evolve("dream", development=development, protocol=protocol,
            validation=validation, budget=budget, candidates=candidates, max_calls=max_calls)
        self.audit("trajectory_dream_queued", result=result)
        return result

    def begin_round(self, prompt):
        """Capture and deliver latest committed Skills; no Laya adoption gate."""
        if self.dream_protocol and self.context is None:
            self.round_skills = self.store.evolve("dream_skills", protocol=self.dream_protocol)
        self.audit("round_skill_prompt", **self.round_skills)
        return prompt + "\n\nTrajectory-derived Skills (advisory; retrospective evidence):\n" + json.dumps(self.round_skills, ensure_ascii=False)

    def complete_trajectory(self, trajectory, **budgets):
        if not self.dream_protocol:
            raise ValueError("Configure dream_protocol before recording trajectories")
        return self.dream(development=[trajectory], protocol=self.dream_protocol, **budgets)

    def with_procedural_advice(self, prompt, *, parent_id, intervention):
        """Prepare Agent input. This method neither calls the Agent nor edits its output."""
        if not isinstance(prompt, str):
            raise TypeError("prompt must be text")
        result = self.store.evolve("procedural_advice", parent_id=parent_id,
                                   intervention=intervention, max_bytes=self.max_bytes)
        text = result["text"]
        self.audit("procedural_input", parent_id=parent_id, skill_ids=[x["skill_id"] for x in result["items"]],
                   supplied_text=text, context_bytes=result["bytes"])
        return prompt + ("\n\nOptional Dream suggestions (you may reject them):\n" + text if text else "")

    def learned_skill_paths(self, *, limit=None):
        # Validated procedural memory remains managed by store.governance. Do not
        # publish arbitrary retrieved prose as executable LocalSkills directories.
        return []

    def search(self, query, *, limit=None):
        if self.context is None:
            raise RuntimeError("Set parent context before design retrieval")
        limit = 5 if limit is None else limit
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("Invalid retrieval limit")
        started = time.monotonic()
        channels, skipped = [], []
        try:
            target = self.context["target"]
            parent = self.context["parent"]
            channels.append(("text", self.store.recall(query, target=target, top_k=limit)))
            if self.arm in {"sequence", "dual"}:
                sequences = parent.get("sequence") or {}
                if isinstance(sequences, str):
                    sequences = {"unspecified": sequences}
                if not sequences:
                    skipped.append("sequence:missing_parent_sequence")
                for chain, sequence in sorted(sequences.items()):
                    if "X" in sequence.upper():
                        skipped.append(f"sequence:{chain}:masked_parent")
                        continue
                    channels.append(
                        (
                            f"sequence:{chain}",
                            self.store.recall(mode="sequence", sequence=sequence, target=target, top_k=limit),
                        )
                    )
            if self.arm in {"structure", "dual"}:
                structure = parent.get("structure_path")
                if structure:
                    channels.append(
                        (
                            "structure",
                            self.store.recall(mode="structure", structure_path=structure, target=target, top_k=limit),
                        )
                    )
                else:
                    skipped.append("structure:missing_parent_structure")
            # Round-robin channel evidence; never add incomparable native scores.
            skill_context = json.dumps({"trajectory_skills": self.round_skills}, ensure_ascii=False)
            skill_bytes = len(skill_context.encode("utf-8")) if self.dream_protocol else 0
            if skill_bytes > self.max_bytes:
                raise ValueError("Current Skills exceed prompt budget; not silently truncated")
            selected, seen, used = ([skill_context] if self.dream_protocol else []), set(), skill_bytes
            for rank in range(limit):
                for channel, hits in channels:
                    if rank >= len(hits):
                        continue
                    hit = hits[rank]
                    if hit.get("governance", {}).get("state") not in {"active", "conflict"}:
                        continue
                    identity = hit["id"]
                    if identity in seen:
                        continue
                    view = {
                        key: hit[key]
                        for key in (
                            "id",
                            "content",
                            "target",
                            "conditions",
                            "outcome",
                            "sources",
                            "governance",
                            "metric",
                            "score",
                            "interface",
                            "procedure",
                        )
                        if key in hit
                    }
                    item = json.dumps({"channel": channel, "evidence": view}, ensure_ascii=False, allow_nan=False)
                    size = len(item.encode("utf-8"))
                    if used + size > self.max_bytes:
                        continue
                    selected.append(item)
                    seen.add(identity)
                    used += size
                    if len(seen) == limit:
                        break
                if len(seen) == limit:
                    break
            self.audit(
                "retrieval",
                cycle=self.context["cycle"],
                arm=self.arm,
                channels={name: [h["id"] for h in hits] for name, hits in channels},
                skipped=skipped,
                selected=selected,
                context_bytes=used,
                seconds=time.monotonic() - started,
            )
            return selected
        except Exception as exc:
            self.last_error = str(exc)
            self.audit("retrieval_error", error=str(exc), seconds=time.monotonic() - started)
            raise

    def record_cycle(self, *, cycle, design_request, outcome):
        started = time.monotonic()
        request, outcome = plain(design_request), plain(outcome)
        # Persist original event before remote writes, including candidates rejected
        # by gates and failed evaluations. Do not replace missing metrics with zero.
        self.audit("evaluated_cycle", cycle=cycle, design_request=request, outcome=outcome)
        candidates = outcome.get("candidates") or []
        ids = []
        for index, candidate in enumerate(candidates or [None]):
            candidate = candidate or {}
            sequences = candidate.get("sequence") or {}
            if isinstance(sequences, str):
                sequences = {"unspecified": sequences}
            structures = candidate.get("structure_path") or []
            if isinstance(structures, (str, Path)):
                structures = [str(structures)]
            # One exact sequence/structure reference per evidence record. Preserve
            # the complete original candidate, including all seeds, in metadata.
            variants = list(sorted(sequences.items())) or [(None, None)]
            metrics = dict(candidate.get("metrics") or {})
            for key in (
                "iptm",
                "iptm_score",
                "ptm",
                "ptm_score",
                "plddt",
                "plddt_score",
                "ranking_score",
                "ipsae",
                "loss",
                "esm2_pll",
                "cdr_rmsd",
            ):
                if key in candidate:
                    metrics.setdefault(key, candidate[key])
            summary = {
                "target": request["target"],
                "cycle": cycle,
                "candidate_id": candidate.get("id", candidate.get("name")),
                "status": outcome.get("status"),
                "metrics": metrics,
                "mutations": candidate.get("mutations", []),
                "gates": {k: v for k, v in candidate.items() if k.endswith("_passed")},
                "error": outcome.get("design_result", {}).get("error"),
            }
            for chain, sequence in variants:
                record = self.store.remember(
                    json.dumps(
                        summary,
                        ensure_ascii=False,
                        allow_nan=False,
                    ),
                    target=request["target"],
                    sequence=sequence,
                    structure_path=structures[0] if structures else None,
                    conditions=request.get("conditions", {}),
                    outcome={"status": outcome.get("status"), "metrics": metrics},
                    sources=[f"{self.audit_path.resolve()}#cycle={cycle};candidate={index}"],
                    metadata={
                        "run_id": request["run_id"],
                        "cycle": cycle,
                        "chain": chain,
                        "design_request": request,
                        "candidate": candidate,
                        "cycle_outcome": outcome,
                    },
                )
                ids.append(record["id"])
        self.audit("memory_write", cycle=cycle, ids=ids, seconds=time.monotonic() - started)
        return ids

    def flush(self):
        # Transport synchronization is not an assertion that extraction is ready.
        result = self.store.sync()
        self.audit("delivery_status", result=result, readiness=self.store.status())

    def close(self):
        self.flush()


def design_runner_class(base_class, *, memory_factory, audit_path, run_id, telemetry_path=None):
    """Subclass the host lifecycle without patching its source or global functions.

    memory_factory=None is the no-long-term-memory control. Both arms retain the
    ordinary within-task population, feedback and tool results provided by host.
    """

    class MemoryBenchmarkRunner(base_class):
        def run(self):
            if telemetry_path is None:
                return super().run()
            import logging

            from protein_memory.diagnostics.design_telemetry import FoldMeter, HostTokenHandler, RunLedger, summarize

            ledger = RunLedger(telemetry_path)
            handler = HostTokenHandler(ledger)
            root_logger = logging.getLogger()
            root_logger.addHandler(handler)
            self.fold_predictor = FoldMeter(self.fold_predictor, ledger, lambda: self.current_cycle)
            ledger.emit("run_start", run_id=run_id)
            status = "error"
            try:
                result = super().run()
                status = "host_returned"
                return result
            finally:
                root_logger.removeHandler(handler)
                ledger.emit("run_end", status=status)
                Path(str(telemetry_path) + ".summary.json").write_text(
                    json.dumps(summarize(telemetry_path), indent=2, allow_nan=False)
                )

        def _start_long_term_memory(self):
            self.long_term_memory = memory_factory() if memory_factory else None

        def run_design(self, parent_binder, *, record_trajectory=True, cycle_num=None):
            memory = self.long_term_memory
            if memory:
                memory.set_parent(
                    target=self.target.name,
                    parent=parent_binder,
                    cycle=self.current_cycle if cycle_num is None else cycle_num,
                )
            result = super().run_design(parent_binder, record_trajectory=record_trajectory, cycle_num=cycle_num)
            # Host catches search exceptions and otherwise silently continues. A
            # benchmark must not label that degraded run a successful memory arm.
            if memory and memory.last_error:
                raise RuntimeError(f"Memory retrieval failed: {memory.last_error}")
            return result

        def _record_long_term_memory_cycle(self, *, parent, design_result, fold_results=None, status, **extra):
            request = {
                "target": self.target.name,
                "run_id": run_id,
                "parent": plain(parent),
                "cycle": self.current_cycle,
                "conditions": {"optimization_metric": self.config.design.optimization_metric},
            }
            outcome = {
                "status": status,
                "design_result": plain(design_result),
                "candidates": plain(fold_results or []),
                "details": plain(extra),
            }
            with Path(audit_path).open("a") as file:
                file.write(
                    json.dumps(
                        {"event": "host_cycle", "cycle": self.current_cycle, "request": request, "outcome": outcome},
                        ensure_ascii=False,
                        allow_nan=False,
                    )
                    + "\n"
                )
            if self.long_term_memory:
                self.long_term_memory.record_cycle(cycle=self.current_cycle, design_request=request, outcome=outcome)

        def _close_long_term_memory(self):
            if self.long_term_memory:
                self.long_term_memory.close()
                self.long_term_memory = None

    return MemoryBenchmarkRunner


class TrajectoryDesignLoop:
    """Current explicit trajectory host: automatic load → online → enqueue.

    online(prompt) owns real generation/evaluation and returns a complete recorded
    trajectory. This boundary deliberately does not infer trees from flat scores.
    A separate Dream worker operates on the queue while the online host continues.
    """
    def __init__(self, queue, online, *, replay_budget=8, candidates=2, max_calls=100):
        self.queue, self.online = queue, online
        self.budgets = dict(budget=replay_budget,candidates=candidates,max_calls=max_calls)

    def run_round(self, prompt):
        context = self.queue.prompt(prompt)
        # Exactly one snapshot at this boundary; do not reload during the action.
        trajectory = self.online(context['prompt'])
        event = self.queue.submit([trajectory], **self.budgets)
        return dict(loaded_revision=context['revision'],trajectory_id=trajectory['id'],dream=event)


class CooperativeDesignLoop:
    """One immutable Skill snapshot per online round; independent evidence worker.

    online(prompt, queries) owns execution and returns {action_id, outcome}.
    Query objects contain only pre-action identity/condition fields. A separate
    process calls worker.work_once(); run_round never waits for Dream.
    """
    def __init__(self, worker, online, *, audit_path, max_advice_bytes=12000):
        if type(max_advice_bytes) is not int or max_advice_bytes < 2:
            raise ValueError('Invalid advice byte budget')
        self.worker, self.online = worker, online
        self.audit_path = Path(audit_path)
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        self.max_advice_bytes = max_advice_bytes

    def run_round(self, prompt, queries, *, evidence_snapshot=None):
        from ..memory.cooperative_dream import retrieve
        from ..memory.evidence_dream import FEATURES, compact_advice
        allowed = {'id', 'context_id', 'group', 'scope', 'protocol', 'action_id', 'condition'}
        if not isinstance(prompt, str) or not queries:
            raise ValueError('Prompt and pre-action queries required')
        for query in queries:
            if set(query)-allowed:
                raise ValueError('Queries must contain pre-action fields only')
            if not isinstance(query.get('condition'), dict) or set(query['condition'])-set(FEATURES)-{'epitope', 'contact_positions'}:
                raise ValueError('Unknown/post-action condition fields')
            if (query['scope'], query['protocol']) != (self.worker.scope, self.worker.protocol):
                raise ValueError('Online scope/protocol mismatch')
        snapshot = self.worker.current()
        supplied, omitted, seen = [], [], set()
        for query in queries:
            for skill in retrieve(snapshot['skills'], query, snapshot['anchors']):
                if skill['id'] in seen:
                    continue
                seen.add(skill['id'])
                item = compact_advice(skill)
                proposed = json.dumps(supplied+[item], ensure_ascii=False)
                if len(proposed.encode()) <= self.max_advice_bytes:
                    supplied.append(item)
                else:
                    omitted.append(skill['id'])
        addition = '\n\nVerified retrospective Skills (advisory; host decides):\n'+json.dumps(supplied, ensure_ascii=False)
        output = self.online(prompt+addition, plain(queries))
        if not isinstance(output, dict) or not {'action_id', 'outcome'} <= set(output):
            raise ValueError('Online host must return action_id and outcome')
        if output['action_id'] is not None and output['action_id'] not in {q['action_id'] for q in queries}:
            raise ValueError('Host chose an unregistered query action')
        event = None
        if evidence_snapshot is not None:
            event = self.worker.submit(**evidence_snapshot)
        record = dict(event='cooperative_online_round', revision=snapshot['revision'],
                      supplied_skill_ids=[s['id'] for s in supplied], omitted_skill_ids=omitted,
                      queries=plain(queries), host_output=plain(output), queued_job=event)
        with self.audit_path.open('a') as stream:
            stream.write(json.dumps(record, ensure_ascii=False, allow_nan=False)+'\n')
        return record
