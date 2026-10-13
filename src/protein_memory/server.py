"""EverOS memory tools over stdio; evidence, delivery and readiness stay explicit."""

from __future__ import annotations

from . import MemoryStore


def create_server(store: MemoryStore):
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise RuntimeError("MCP requires installation with the [mcp] extra") from exc

    server = FastMCP(
        "protein-memory",
        instructions=(
            "Retrieve protein observations, cases and lessons. Scores measure retrieval similarity, not binding "
            "or confidence. Cite memory IDs and sources; check conditions before transferring a lesson. Use memory_context for bounded injection and checkpoint before compaction. Raw recall/get are inspection tools: obey governance state, flag conflicts, and never execute unverified skills."
        ),
    )

    @server.tool()
    def memory_remember(
        content: str,
        kind: str = "observation",
        target: str = "",
        conditions: dict | None = None,
        outcome: dict | None = None,
        sources: list[str] | None = None,
        sequence: str | None = None,
        structure_path: str | None = None,
        metadata: dict | None = None,
    ) -> dict:
        """Save a sourced observation/case/lesson. Include failed and untested status explicitly."""
        return store.remember(
            content,
            kind=kind,
            target=target,
            conditions=conditions,
            outcome=outcome,
            sources=sources,
            sequence=sequence,
            structure_path=structure_path,
            metadata=metadata,
        )

    @server.tool()
    def memory_recall(
        query: str = "",
        mode: str = "text",
        top_k: int = 5,
        target: str | None = None,
        conditions: dict | None = None,
        before: str | None = None,
        sequence: str | None = None,
        structure_path: str | None = None,
        candidate_k: int | None = None,
    ) -> list[dict]:
        """Search text, ESM sequence or Foldseek structure. Conditions are checked within the bounded EverOS candidate pool."""
        return store.recall(
            query,
            mode=mode,
            top_k=top_k,
            target=target,
            conditions=conditions,
            before=before,
            sequence=sequence,
            structure_path=structure_path,
            candidate_k=candidate_k,
        )

    @server.tool()
    def memory_get(memory_id: str) -> dict:
        """Expand a recalled ID into its complete record, including original metadata."""
        return store.get(memory_id)

    @server.tool()
    def memory_sync(memory_id: str | None = None, limit: int = 100) -> list[dict]:
        """Retry delivery of saved evidence. Submitted does not mean indexed."""
        return store.sync(memory_id=memory_id, limit=limit)

    @server.tool()
    def memory_status(memory_id: str | None = None) -> dict:
        """Check EverOS capabilities and optionally whether an evidence case is indexed."""
        return store.status(memory_id=memory_id)

    @server.tool()
    def memory_manage(action: str, data: dict) -> dict | list:
        """Govern facts/skills and lifecycle. Actions: fact, propose_skill, validate_skill,
        publish_skill, rollback_skill, policy, archive, retract, supersede, restore, audit.
        Consult the five-layer API guide for explicit evidence and validation schemas.
        """
        return store.manage(action, **data)

    @server.tool()
    def memory_checkpoint(task_id: str, state: dict | None = None, expected_revision: int | None = None) -> dict:
        """Read task checkpoint or save goal/constraints/progress/next_step/evidence_ids before compaction.
        Writes require expected_revision (0 for a new task) to prevent lost concurrent updates.
        """
        return store.checkpoint(task_id, state, expected_revision)

    @server.tool()
    def memory_context(
        query: str = "",
        task_id: str | None = None,
        max_bytes: int = 8000,
        target: str | None = None,
        conditions: dict | None = None,
    ) -> str:
        """Restore checkpoint and pack governed memories within a UTF-8 byte budget.
        Conflicts are flagged; unverified legacy items are excluded. Full evidence remains in get.
        """
        return store.context(query, task_id, max_bytes, target, conditions)

    @server.tool()
    def memory_maintain(review: bool = True) -> dict:
        """Sweep expiry, refresh lessons, and ask Laya about due derived advice.
        Laya review runs only on explicit maintenance, not on recall/context.
        Use review=false for deterministic maintenance only.
        """
        return store.maintain(review=review)

    @server.tool()
    def memory_evolve(action: str, data: dict) -> dict:
        """Observe structured design runs, normalize interventions, consolidate lessons,
        record consultation feedback or validate a candidate skill. Read protein-memory://contract for exact payload schemas.
        Feedback alone is never scientific evidence. No automatic scorer training.
        """
        return store.evolve(action, **data)

    @server.tool()
    def memory_consult(target: str, conditions: dict, intervention: str, evaluation: dict, top_k: int = 5,
                       retrieval: dict | None = None, design_context: str = "") -> dict:
        """Get target-local advisory lessons and published skills before design.
        Unknown means insufficient evidence, not evidence that a plan is safe.
        """
        return store.consult(
            target=target, conditions=conditions, intervention=intervention, evaluation=evaluation, top_k=top_k,
            retrieval=retrieval, design_context=design_context,
        )

    @server.tool()
    def memory_export_skill(memory_id: str) -> dict:
        """Return SKILL.md content for an active validated skill. Check live status before every use."""
        return store.export_skill(memory_id)

    @server.resource("protein-memory://contract")
    def memory_contract() -> str:
        """Versioned operation schemas, including all evolution action payloads."""
        from .agent_tools import API_VERSION, tool_definitions
        from .evidence import canonical

        return canonical({"api_version": API_VERSION, "tools": tool_definitions()})

    return server
