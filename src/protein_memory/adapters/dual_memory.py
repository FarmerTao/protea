"""Compose native conversational EverOS with the protein evidence backend."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace

from protein_memory.harness import design_payload
from protein_memory.harness import make_backend as make_protein_backend


class DualMemoryBackend:
    def __init__(self, native, protein, *, user_id, agent_id, app_id, project_id):
        self.native, self.protein = native, protein
        self.user_id, self.agent_id = user_id, agent_id
        self.app_id, self.project_id = app_id, project_id

    async def start(self):
        try:
            await self.native.start()
            await self.protein.start()
        except BaseException:
            await self.stop()
            raise

    async def stop(self):
        results = await asyncio.gather(self.native.stop(), self.protein.stop(), return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                raise result

    async def recall(self, query, *, user_id=None, agent_id=None, top_k=5):
        return await self.recall_scoped(
            query, user_id=user_id, agent_id=agent_id, top_k=top_k, app_id=self.app_id, project_id=self.project_id
        )

    async def recall_scoped(self, query, *, app_id, project_id, user_id=None, agent_id=None, top_k=5):
        if (user_id is None) == (agent_id is None):
            return []
        if user_id is not None and user_id != self.user_id:
            return []
        if agent_id is not None and agent_id != self.agent_id:
            return []
        if isinstance(top_k, bool) or not isinstance(top_k, int) or not 1 <= top_k <= 50:
            raise ValueError("top_k must be 1..50")
        args = dict(app_id=app_id, project_id=project_id, user_id=user_id, agent_id=agent_id, top_k=top_k)
        if user_id is not None:
            # User preferences remain user-owned; never relabel agent evidence as a user fact.
            return await self.native.recall_scoped(query, **args)
        # Protein recall already includes native agent cases/skills. Query it once:
        # a second native query would bypass inactive/withdrawn skill filtering.
        return await self.protein.recall_scoped(query, **args)

    async def store(self, session_id, messages, *, metadata=None):
        meta = dict(metadata or {})
        try:
            payload = design_payload(messages, meta, session_id)
            is_design = bool(
                payload
                and (
                    payload["metadata"]["design_case"]
                    or meta.get("target")
                    or meta.get("memory_domain") == "protein-design"
                )
            )
            calls = [self.native.store(session_id, messages, metadata=meta)]
            if is_design:
                calls.append(self.protein.store(session_id, messages, metadata=meta))
            results = await asyncio.gather(*calls, return_exceptions=True)
            # A partial write is not reported as success. Existing transports own retry semantics.
            return all(result is True for result in results)
        except Exception:
            logging.getLogger(__name__).warning("Dual memory write failed; delivery not confirmed")
            return False

    async def feedback(self, signals):
        backend = self.protein if signals.get("schema") == "protein_memory_feedback_v1" else self.native
        return await backend.feedback(signals)

    async def consult(self, **kwargs):
        return await self.protein.consult(**kwargs)

    async def observe(self, **kwargs):
        return await self.protein.observe(**kwargs)


def make_backend(ctx):
    from opendde_harness.plugin.memory.longterm.backend import LongTermMemoryBackend

    config = dict(ctx.config)
    url = config.get("everos_url") or config.get("base_url")
    if not url:
        raise ValueError("Set everos_url to the EverOS service hosting the protein extension")
    config.update(everos_url=url, base_url=url)
    config.setdefault("app_id", "protein-design")
    config.setdefault("project_id", "general")
    shared = replace(ctx, config=config)
    return DualMemoryBackend(
        LongTermMemoryBackend(shared),
        make_protein_backend(shared),
        user_id=ctx.services.user_id,
        agent_id=ctx.services.agent_id,
        app_id=config["app_id"],
        project_id=config["project_id"],
    )
