"""OpenDDE MemoryBackend adapter retaining EverOS cases, skills and original design evidence."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

from protein_memory.storage.evidence import canonical


def design_payload(messages: list[dict], metadata: dict, session_id: str) -> dict | None:
    """Extract explicit fields only. Never infer assay, labels, units or confidence from prose."""
    texts, cases = [], []
    for message in messages:
        content = message.get("content", "")
        blocks = (
            [content]
            if isinstance(content, str)
            else [b["text"] for b in content if isinstance(b, dict) and isinstance(b.get("text"), str)]
            if isinstance(content, list)
            else []
        )
        for text in blocks:
            if text.strip():
                texts.append(text)
            try:
                value = json.loads(text)
            except (ValueError, TypeError):
                continue
            if isinstance(value, dict) and value.get("memory_schema") in {"design_case_v2", "protein_design_case_v2"}:
                cases.append(value)
    if not texts:
        return None
    if len(cases) > 1:
        raise ValueError("Write one design_case_v2 per store call so evidence conditions remain unambiguous")
    case = cases[0] if cases else {}
    identity = case.get("identity", {})
    conditions = dict(case.get("conditions") or {})
    for key in ("construct", "construct_id", "assay", "protocol_version", "binder_type"):
        if key in identity:
            if key in conditions and canonical(conditions[key]) != canonical(identity[key]):
                raise ValueError(f"Conflicting explicit condition {key}")
            conditions[key] = identity[key]
    for key, value in (metadata.get("conditions") or {}).items():
        if key in conditions and canonical(conditions[key]) != canonical(value):
            raise ValueError(f"Conflicting explicit condition {key}")
        conditions[key] = value
    target = identity.get("target") or case.get("target") or metadata.get("target", "")
    if metadata.get("target") and target != metadata["target"]:
        raise ValueError("Conflicting target in case and metadata")
    sources = [f"harness:session:{session_id}"]
    sources.extend(x for x in case.get("sources", []) if isinstance(x, str))
    evidence = case.get("evidence") or {}
    for key in ("source", "file", "artifact", "structure_path", "parent_structure_path"):
        ref = evidence.get(key)
        if isinstance(ref, str) and ref and ref not in sources:
            sources.append(ref)
    return dict(
        content="\n".join(texts),
        kind="case",
        target=target,
        conditions=conditions,
        outcome=case.get("outcome") or metadata.get("outcome") or {},
        sources=sources,
        metadata={"session_id": session_id, "messages": messages, "context": metadata, "design_case": case},
    )


def configured_store(*args, **kwargs):
    # Keep legacy import aliases from preloading the CLI's __main__ module.
    from protein_memory.__main__ import configured_store as factory

    return factory(*args, **kwargs)


class HarnessBackend:
    def __init__(
        self,
        path: str | Path,
        *,
        user_id: str,
        agent_id: str,
        app_id: str = "protein-design",
        project_id: str = "general",
        base_url: str | None = None,
        method: str | None = None,
        store_factory=None,
        conversation_backend=None,
        conversation_app_id: str = "protea",
        workflow_app_id: str = "protea-workflow",
    ):
        self.path, self.user_id, self.agent_id = path, user_id, agent_id
        self.app_id, self.project_id = app_id, project_id
        self.base_url, self.method = base_url, method
        self.store_factory = store_factory or configured_store
        self.conversation_backend = conversation_backend
        self.conversation_app_id = conversation_app_id
        self.workflow_app_id = workflow_app_id

    def _store(self, app_id, project_id):
        return self.store_factory(
            str(self.path),
            project_id,
            base_url=self.base_url,
            agent_id=self.agent_id,
            app_id=app_id,
            method=self.method,
        )

    async def start(self):
        await asyncio.to_thread(self._store, self.app_id, self.project_id)

    async def stop(self):
        pass

    async def feedback(self, signals: dict):
        # Generic tool-selection signals are not scientific evidence.
        if signals.get("schema") != "protein_memory_feedback_v1":
            return {"accepted": False, "reason": "not_protein_feedback"}
        payload = {key: signals[key] for key in ("consult_id", "run_id", "decisions")}
        store = self._store(self.app_id, self.project_id)
        return await asyncio.to_thread(store.evolve, "feedback", **payload)

    async def consult(self, *, target, conditions, intervention, evaluation, top_k=5, retrieval=None, design_context=""):
        store = self._store(self.app_id, self.project_id)
        return await asyncio.to_thread(
            store.consult,
            target=target,
            conditions=conditions,
            intervention=intervention,
            evaluation=evaluation,
            top_k=top_k,
            retrieval=retrieval,
            design_context=design_context,
        )

    async def observe(self, **run):
        return await asyncio.to_thread(self._store(self.app_id, self.project_id).evolve, "observe", **run)

    async def recall(self, query, *, user_id=None, agent_id=None, top_k=5):
        return await self.recall_scoped(
            query, user_id=user_id, agent_id=agent_id, top_k=top_k, app_id=self.app_id, project_id=self.project_id
        )

    async def recall_scoped(self, query, *, app_id, project_id, user_id=None, agent_id=None, top_k=5):
        from opendde_harness.memory_engine.backend import Memory

        # This protein adapter is explicitly agent-owned. Do not conflate personal user memory with design evidence.
        if user_id is not None or agent_id != self.agent_id:
            return []

        def search():
            store = self._store(app_id, project_id)
            # The host's target= prefix is useful query context. Project scope remains authoritative;
            # don't filter out old unlinked cases/skills merely because they lack the new attachment.
            hits = store.recall(query, top_k=top_k)
            results = []
            for hit in hits:
                if hit["kind"] == "skill" and hit["governance"]["state"] != "active":
                    continue
                native = hit.get("everos", {})
                is_skill = hit["kind"] == "skill"
                results.append(
                    Memory(
                        text=native.get("content", hit["content"]) if is_skill else canonical(hit),
                        score=hit["score"],
                        metadata={
                            "id": native.get("id", hit["id"]),
                            "type": "skill" if is_skill else "case",
                            "name": native.get("name"),
                            "confidence": native.get("confidence"),
                            "maturity_score": native.get("maturity_score"),
                            "source_case_ids": native.get("source_case_ids", []),
                            "record": store.get(hit["id"]),
                            "evidence_status": hit.get("evidence_status"),
                        },
                    )
                )
            return results

        return await asyncio.to_thread(search)

    async def store(self, session_id, messages, *, metadata=None):
        meta = dict(metadata or {})
        try:
            payload = design_payload(messages, meta, session_id)
            if payload is None:
                return True
            store = self._store(meta.get("app_id") or self.app_id, meta.get("project_id") or self.project_id)
            await asyncio.to_thread(store.remember, **payload)
            return True
        except Exception:
            logging.getLogger(__name__).exception("Protein EverOS delivery failed; inspect/retry the evidence ledger")
            return False


def make_backend(ctx):
    return HarnessBackend(
        ctx.config.get("db", str(ctx.services.workspace / "protein-evidence.sqlite3")),
        user_id=ctx.services.user_id,
        agent_id=ctx.services.agent_id,
        app_id=ctx.config.get("app_id", "protein-design"),
        project_id=ctx.config.get("project_id", "general"),
        base_url=ctx.config.get("everos_url"),
        method=ctx.config.get("method"),
    )
def conversation_backend(ctx, base_url, project_id):
    """Reuse native EverOS User/Agent extraction without starting another server."""
    from opendde_harness.plugin.context import PluginContext
    from opendde_harness.plugin.memory.longterm.backend import LongTermMemoryBackend, _HttpMemoryAdapter

    app = ctx.config.get("conversation_app_id", "protea")
    design_app = ctx.config.get("app_id", "protein-design")
    if not isinstance(app, str) or not app.strip():
        raise ValueError("conversation_app_id must be a non-empty string")
    if app == design_app:
        raise ValueError("Conversation and Design app IDs must differ")
    config = {
        "base_url": base_url,
        "app_id": app,
        "project_id": project_id,
        "flush_every_turns": ctx.config.get("flush_every_turns", 1),
    }
    context = PluginContext(config=config, services=ctx.services, logger=ctx.logger)
    backend = LongTermMemoryBackend(
        context,
        adapter=_HttpMemoryAdapter(
            base_url,
            timeout_s=float(ctx.config.get("timeout", 360)),
        ),
    )
    backend._validate_identity()
    return backend

