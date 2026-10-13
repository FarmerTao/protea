"""Actual EverOS LanceDB integration, without starting LLM extraction services."""

import asyncio
import sqlite3

import pytest

pytest.importorskip("everos")

from protein_memory.evidence import EvidenceStore
from protein_memory.native_index import NativeProteinIndex


def test_shared_connection_vectors_and_hierarchy(tmp_path, monkeypatch):
    monkeypatch.setenv("EVEROS_ROOT", str(tmp_path / "native"))
    from everos.config import load_settings
    from everos.infra.persistence.lancedb import lancedb_manager as manager

    load_settings.cache_clear()

    async def run():
        import anyio

        index = NativeProteinIndex()
        seen = []

        class Foldseek:
            def search_details(self, path, candidates):
                seen.append(set(candidates))
                return [{"id": key, "score": 0.9} for key in candidates]

        def exercise():
            pdb = tmp_path / "test.pdb"
            pdb.write_text("END\n")
            store = EvidenceStore(tmp_path / "evidence.sqlite3", scope="one", protein_index=index, foldseek=Foldseek())
            a = store.remember("a", embedding=[1, 0], embedding_model="esm:test", structure_path=str(pdb))
            b = store.remember("b", embedding=[0, 1], embedding_model="esm:test", structure_path=str(pdb))
            # Repeating a write is idempotent; vectors never enter the SQLite journal.
            store.remember("a", embedding=[1, 0], embedding_model="esm:test", structure_path=str(pdb))
            with sqlite3.connect(store.path) as db:
                assert db.execute("SELECT count(*) FROM memories WHERE embedding IS NOT NULL").fetchone()[0] == 0
            assert store.recall(mode="sequence", embedding=[1, 0], embedding_model="esm:test")[0]["id"] == a["id"]
            assert index.select("other", {a["id"]}, [1, 0], "esm:test", 1) == []
            query = dict(
                mode="structure",
                structure_path=str(pdb),
                embedding=[1, 0],
                embedding_model="esm:test",
                top_k=1,
                candidate_k=1,
            )
            hits = store.recall(**query)
            assert seen[-1] == {a["id"]}
            assert hits[0]["retrieval_stages"]["first"] == "everos_lancedb"
            # Inactive nearest neighbour cannot consume the first-stage budget.
            assert store.recall(**query, eligible_ids={b["id"]})[0]["id"] == b["id"]
            store.recall(mode="structure", structure_path=str(pdb))
            assert seen[-1] == {a["id"], b["id"]}
            assert store.recall(mode="sequence", embedding=[1, 0], embedding_model="other") == []

        try:
            await anyio.to_thread.run_sync(exercise)
            conn = await manager.get_connection()
            table, _ = await index.table("esm:test", 2)
            assert table is manager._tables[table.name]
            assert await table.count_rows() == 2
            assert "protein_artifacts" in (await conn.list_tables()).tables
        finally:
            await manager.dispose_connection()
            load_settings.cache_clear()

    asyncio.run(run())


def test_migrate_existing_vectors_readback(tmp_path, monkeypatch):
    import importlib.util
    from pathlib import Path

    from everos.config import load_settings

    monkeypatch.setenv("EVEROS_ROOT", str(tmp_path / "native"))
    load_settings.cache_clear()
    path = tmp_path / "legacy.sqlite3"
    legacy = EvidenceStore(path, scope="original-scope")
    row = legacy.remember("old", embedding=[1, 0], embedding_model="esm:test")
    spec = importlib.util.spec_from_file_location(
        "migration", Path(__file__).parents[1] / "scripts/migrate_native_vectors.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    try:
        result = asyncio.run(module.migrate(str(path), clear=True))
        assert result["projected"] == 1
        assert legacy.get(row["id"])["content"] == "old"
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT embedding FROM memories").fetchone()[0] is None
        # A repeat also succeeds after the SQLite vector has been removed.
        assert asyncio.run(module.migrate(str(path), clear=True))["projected"] == 1
    finally:
        load_settings.cache_clear()


def test_evolution_keeps_using_native_lancedb(tmp_path, monkeypatch):
    from everos.config import load_settings
    from everos.infra.persistence.lancedb import lancedb_manager as manager
    from test_evolution import items, pair, scripted_judgment

    from protein_memory import MemoryStore

    monkeypatch.setenv("EVEROS_ROOT", str(tmp_path / "native"))
    load_settings.cache_clear()

    class Sink:
        def memory(self, operation, body):
            return {"status": "test-double"}

    async def run():
        import anyio

        index = NativeProteinIndex()

        def exercise():
            m = MemoryStore(
                tmp_path / "evidence.db",
                scope="native-evolution",
                base_url="http://in-process",
                client=Sink(),
                protein_index=index,
                judgment=scripted_judgment(),
            )
            for n in range(3):
                pair(m, n)
            assert items(m)["items"][0]["net"] == 3

        try:
            await anyio.to_thread.run_sync(exercise)
            table, _ = await index.table()
            # Six observations, a lesson and a candidate skill share the native DB.
            assert await table.count_rows() == 8
        finally:
            await manager.dispose_connection()
            load_settings.cache_clear()

    asyncio.run(run())
