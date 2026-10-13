"""Protein projections on EverOS's own LanceDB connection and lifecycle.

No independent database connection. Model-specific tables keep incompatible vector
spaces apart. SQLite remains the authoritative evidence/governance journal.
"""

from __future__ import annotations

import hashlib
from functools import lru_cache


def quote(value):
    return "'" + str(value).replace("'", "''") + "'"


@lru_cache(maxsize=64)
def schema_for(model=None, dimension=None):
    from everos.core.persistence.lancedb import BaseLanceTable, Vector
    from pydantic import create_model

    fields = dict(id=(str, ...), scope=(str, ...))
    name = "protein_artifacts"
    if model is not None:
        name = "protein_esm_" + hashlib.sha256(model.encode()).hexdigest()[:24] + f"_{dimension}"
        fields.update(vector=(Vector(dimension), ...), model=(str, ...))
    schema = create_model(name, __base__=BaseLanceTable, **fields)
    return name, schema


class NativeProteinIndex:
    """Synchronous facade for FastAPI worker threads; async methods aid maintenance."""

    @staticmethod
    async def table(model=None, dimension=None):
        from everos.infra.persistence.lancedb.lancedb_manager import get_table

        name, schema = schema_for(model, dimension)
        return await get_table(name, schema), schema

    def upsert(self, scope, record_id, vector, model):
        import anyio

        return anyio.from_thread.run(self.aupsert, scope, record_id, vector, model)

    async def aupsert(self, scope, record_id, vector, model):
        # Idempotent merge: a failed projection can be repaired by repeating remember.
        if vector is not None:
            table, schema = await self.table(model, len(vector))
            row = schema(id=record_id, scope=scope, model=model, vector=vector).model_dump()
            await table.merge_insert("id").when_matched_update_all().when_not_matched_insert_all().execute([row])
        table, schema = await self.table()
        row = schema(id=record_id, scope=scope).model_dump()
        await table.merge_insert("id").when_matched_update_all().when_not_matched_insert_all().execute([row])

    def select(self, scope, ids, vector=None, model=None, limit=None):
        import anyio

        return anyio.from_thread.run(self.aselect, scope, ids, vector, model, limit)

    async def aselect(self, scope, ids, vector=None, model=None, limit=None):
        if not ids:
            return []
        table, _ = await self.table(model if vector is not None else None, len(vector) if vector else None)
        # Eligibility includes project/owner, TTL, retractions, conditions and cutoff.
        # Apply it BEFORE vector top-k. Chunking avoids excessively large SQL filters.
        ranked = []
        ids = sorted(ids)
        for start in range(0, len(ids), 500):
            chunk = ids[start : start + 500]
            predicate = f"scope = {quote(scope)} AND id IN ({','.join(map(quote, chunk))})"
            if vector is not None:
                query = (await table.search(vector)).distance_type("cosine").where(predicate)
                rows = await query.limit(min(limit or len(chunk), len(chunk))).to_list()
                ranked.extend((r["id"], max(-1.0, min(1.0, 1 - r["_distance"]))) for r in rows)
            else:
                rows = await table.query().where(predicate).limit(len(chunk)).to_list()
                ranked.extend((r["id"], 0.0) for r in rows)
        ranked.sort(key=lambda item: (-item[1], item[0]))
        return ranked[:limit] if limit is not None else ranked
