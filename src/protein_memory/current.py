"""Current JSON CLI: python -m protein_memory.current.

The older module entry remains frozen for experiment reproduction. New package
installs select this entry. No live server or running experiment is migrated.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys

from .__main__ import configured_store
from .adapters.current_tools import OPERATIONS, AgentTools


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="PROTEA current memory API; explicit experimental Dream runners")
    parser.add_argument("--db", default=os.getenv("PROTEIN_MEMORY_DB"))
    parser.add_argument("--scope", default=os.getenv("PROTEIN_MEMORY_SCOPE"))
    parser.add_argument("--everos-url")
    parser.add_argument("--agent-id")
    parser.add_argument("--app-id")
    parser.add_argument("--method", choices=["keyword", "vector", "hybrid", "agentic"])
    parser.add_argument("command", choices=sorted(OPERATIONS) + ["tools"])
    args = parser.parse_args(argv)
    if args.command == "tools":
        print(json.dumps(AgentTools.definitions(), ensure_ascii=False))
        return 0
    if not args.scope or (os.getenv("PROTEIN_MEMORY_BACKEND") == "legacy" and not args.db):
        parser.error("--scope is required; legacy storage also requires --db")
    try:
        store = configured_store(args.db, args.scope, base_url=args.everos_url,
                                 agent_id=args.agent_id, app_id=args.app_id, method=args.method)
        payload = json.load(sys.stdin)
        result = AgentTools(store).call("memory_" + args.command, payload)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, ImportError, sqlite3.Error) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
