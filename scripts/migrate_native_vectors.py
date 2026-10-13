"""Move existing extension projections into the configured EverOS LanceDB.

Run with the native EverOS Python environment, matching EVEROS_ROOT, and stop
writers first. Scope strings and IDs are preserved, never remapped across owners.
"""

import argparse
import asyncio
import json
import sqlite3

from protein_memory.native_index import NativeProteinIndex


async def migrate(path, clear=False):
    index = NativeProteinIndex()
    db = sqlite3.connect(f"file:{path}?mode=rw", uri=True)
    db.row_factory = sqlite3.Row
    count = 0
    try:
        rows = db.execute("SELECT id, scope, embedding, embedding_model FROM memories").fetchall()
        for row in rows:
            vector = json.loads(row["embedding"]) if row["embedding"] else None
            await index.aupsert(row["scope"], row["id"], vector, row["embedding_model"])
            hits = await index.aselect(row["scope"], {row["id"]}, vector, row["embedding_model"], 1)
            if not hits or hits[0][0] != row["id"]:
                raise RuntimeError("Projection readback failed; original vector retained")
            if clear and vector is not None:
                with db:
                    db.execute(
                        "UPDATE memories SET embedding=NULL, embedding_model=NULL WHERE id=? AND embedding=?",
                        (row["id"], row["embedding"]),
                    )
            count += 1
    finally:
        db.close()
        from everos.infra.persistence.lancedb.lancedb_manager import dispose_connection

        await dispose_connection()
    return {"projected": count, "clear_sqlite_requested": clear}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", help="Existing EverOS root/protein/evidence.sqlite3")
    parser.add_argument(
        "--clear-sqlite-vectors", action="store_true", help="Clear only after successful LanceDB readback"
    )
    args = parser.parse_args()
    print(json.dumps(asyncio.run(migrate(args.database, args.clear_sqlite_vectors))))
