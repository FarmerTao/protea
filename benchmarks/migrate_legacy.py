"""Read-only preview or explicit import of 0.1 SQLite records into an EverOS-backed bank."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from protein_memory.__main__ import configured_store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-db", type=Path, required=True)
    parser.add_argument("--source-scope", required=True)
    parser.add_argument("--destination-db", type=Path)
    parser.add_argument("--scope", help="Existing/new EverOS project ID")
    parser.add_argument("--execute", action="store_true", help="Without this flag only preview record count")
    parser.add_argument("--mapping", type=Path)
    args = parser.parse_args()
    with sqlite3.connect(args.source_db.resolve().as_uri() + "?mode=ro", uri=True) as db:
        rows = db.execute(
            "SELECT id, available_at, payload, embedding, embedding_model FROM memories WHERE scope=?",
            (args.source_scope,),
        ).fetchall()
    if not args.execute:
        print(json.dumps({"records": len(rows), "mode": "preview", "source_modified": False}))
        return 0
    if not args.destination_db or not args.scope or not args.mapping:
        parser.error("--execute requires --destination-db, --scope and --mapping")
    if args.mapping.exists() or args.destination_db.resolve() == args.source_db.resolve():
        parser.error("Use a new mapping file and a separate destination database")
    store = configured_store(str(args.destination_db), args.scope)
    with args.mapping.open("x") as report:
        for old_id, available_at, encoded, vector, model in rows:
            record = json.loads(encoded)
            structure = record.pop("structure", None)
            if structure:
                record["structure_path"] = structure["path"]
                import hashlib

                if hashlib.sha256(Path(structure["path"]).read_bytes()).hexdigest() != structure["sha256"]:
                    raise ValueError("Original structure changed; migration stopped")
            record["metadata"] = {
                **record.get("metadata", {}),
                "migration": {"legacy_id": old_id, "original_available_at": available_at},
            }
            if vector:
                record.update(embedding=json.loads(vector), embedding_model=model)
            migrated = store.remember(**record)
            report.write(
                json.dumps({"old_id": old_id, "new_id": migrated["id"], "delivery": migrated["everos_sync"]}) + "\n"
            )
            report.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
