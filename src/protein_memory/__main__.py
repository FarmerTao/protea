"""JSON over stdin/stdout is the universal tool adapter; MCP is optional."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys

from . import MemoryStore


def configured_store(
    path: str,
    scope: str,
    *,
    base_url: str | None = None,
    agent_id: str | None = None,
    app_id: str | None = None,
    method: str | None = None,
) -> MemoryStore:
    backend = os.environ.get("PROTEIN_MEMORY_BACKEND", "native")
    if backend not in {"native", "legacy"}:
        raise ValueError("PROTEIN_MEMORY_BACKEND must be native or legacy")
    if backend == "native":
        from .remote import RemoteMemoryStore

        url = base_url or os.environ.get("PROTEIN_MEMORY_EVEROS_URL")
        if not url:
            raise ValueError("Set PROTEIN_MEMORY_EVEROS_URL to EverOS with the protein extension")
        return RemoteMemoryStore(
            base_url=url,
            scope=scope,
            app_id=app_id or os.getenv("PROTEIN_MEMORY_APP_ID", "protein-design"),
            agent_id=agent_id or os.getenv("PROTEIN_MEMORY_AGENT_ID", "protein-agent"),
            method=method or os.getenv("PROTEIN_MEMORY_SEARCH_METHOD", "keyword"),
            api_key=os.getenv("PROTEIN_MEMORY_EVEROS_API_KEY"),
            timeout=float(os.getenv("PROTEIN_MEMORY_TIMEOUT", "360")),
        )
    from .protein import ESMEmbedder, FoldseekSearch

    embedder = None
    model = os.environ.get("PROTEIN_MEMORY_ESM_MODEL")
    if model:
        revision = os.environ.get("PROTEIN_MEMORY_ESM_REVISION")
        if not revision:
            raise ValueError("Set PROTEIN_MEMORY_ESM_REVISION to the immutable checkpoint revision")
        embedder = ESMEmbedder(model, model_id=revision, device=os.environ.get("PROTEIN_MEMORY_DEVICE", "cpu"))
    base_url = base_url or os.environ.get("PROTEIN_MEMORY_EVEROS_URL")
    if not base_url:
        raise ValueError("Set PROTEIN_MEMORY_EVEROS_URL (no automatic SQLite text fallback)")
    return MemoryStore(
        path,
        scope=scope,
        base_url=base_url,
        agent_id=agent_id or os.environ.get("PROTEIN_MEMORY_AGENT_ID", "protein-agent"),
        app_id=app_id or os.environ.get("PROTEIN_MEMORY_APP_ID", "protein-design"),
        api_key=os.environ.get("PROTEIN_MEMORY_EVEROS_API_KEY"),
        method=method or os.environ.get("PROTEIN_MEMORY_SEARCH_METHOD", "keyword"),
        timeout=float(os.environ.get("PROTEIN_MEMORY_TIMEOUT", "360")),
        embedder=embedder,
        foldseek=FoldseekSearch(os.environ.get("PROTEIN_MEMORY_FOLDSEEK", "foldseek")),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="EverOS protein memory: evidence-preserving agent adapter")
    parser.add_argument(
        "--db",
        default=os.environ.get("PROTEIN_MEMORY_DB"),
        help="Evidence attachment/queue SQLite file; EverOS owns text memory",
    )
    parser.add_argument(
        "--scope", default=os.environ.get("PROTEIN_MEMORY_SCOPE"), help="Project scope or PROTEIN_MEMORY_SCOPE"
    )
    parser.add_argument("--everos-url", help="EverOS server URL (or PROTEIN_MEMORY_EVEROS_URL)")
    parser.add_argument("--agent-id", help="Existing EverOS agent identity")
    parser.add_argument("--app-id", help="Existing EverOS app identity")
    parser.add_argument("--method", choices=["keyword", "vector", "hybrid", "agentic"])
    parser.add_argument(
        "command",
        choices=[
            "remember",
            "recall",
            "get",
            "sync",
            "status",
            "manage",
            "checkpoint",
            "context",
            "maintain",
            "evolve",
            "consult",
            "export_skill",
            "mcp",
        ],
    )
    args = parser.parse_args()
    if not args.scope or (os.getenv("PROTEIN_MEMORY_BACKEND") == "legacy" and not args.db):
        parser.error("--scope is required; legacy mode also requires --db")
    try:
        store = configured_store(
            args.db,
            args.scope,
            base_url=args.everos_url,
            agent_id=args.agent_id,
            app_id=args.app_id,
            method=args.method,
        )
        if args.command == "mcp":
            from .server import create_server

            create_server(store).run(transport="stdio")
        else:
            payload = {} if args.command == "maintain" else json.load(sys.stdin)
            if not isinstance(payload, dict):
                raise ValueError("Expected a JSON object on stdin")
            result = getattr(store, args.command)(**payload)
            print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, ImportError, sqlite3.Error) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
