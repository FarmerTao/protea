import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from protein_memory.storage.mv2 import MV2Archive
from tests.test_local_mv2 import Fixture


class NoScan(dict):
    def __iter__(self):
        raise AssertionError("full archive scan")

    def items(self):
        raise AssertionError("full archive scan")

    def values(self):
        raise AssertionError("full archive scan")


def test_scoped_and_session_indexes_rebuild_after_reopen(tmp_path):
    for reopened in (False, True):
        a = MV2Archive(tmp_path, embedder=Fixture())
        try:
            if not reopened:
                for i in range(8):
                    a.put(
                        "agent",
                        "a",
                        "trajectory_step",
                        f"s{i}",
                        dict(id=f"s{i}", session_id="x" if i < 3 else "y"),
                        text="",
                    )
                a.put("user", "a", "trajectory_step", "s0", dict(id="s0", session_id="x"), text="")
                a.put("agent", "a", "memory", "c", dict(id="c"), text="content")
            a._rows = NoScan(a._rows)
            assert len(a.records("agent", "a", "trajectory_step", session_id="x")) == 3
            assert len(a.records("agent", "a", "trajectory_step")) == 8
            assert len(a.records("agent", "a")) == 9
            assert len(a.records("user", "a", "trajectory_step")) == 1
            assert a.search("agent", "a", "query")[0]["id"] == "c"
        finally:
            a.close()


@pytest.mark.parametrize("operation", ["put", "search"])
def test_embedding_does_not_hold_archive_lock(tmp_path, operation):
    started = threading.Event()
    release = threading.Event()

    class Blocking(Fixture):
        block = False

        def embed_documents(self, texts):
            if self.block:
                started.set()
                assert release.wait(3)
            return super().embed_documents(texts)

        def embed_query(self, text):
            if self.block:
                started.set()
                assert release.wait(3)
            return super().embed_query(text)

    e = Blocking()
    a = MV2Archive(tmp_path, embedder=e)
    try:
        a.put("agent", "a", "memory", "old", {"id": "old"}, text="old")
        e.block = True
        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = (
                pool.submit(a.put, "agent", "a", "memory", "new", {"id": "new"}, text="new")
                if operation == "put"
                else pool.submit(a.search, "agent", "a", "query")
            )
            assert started.wait(1)
            try:
                assert pool.submit(a.get, "agent", "a", "memory", "old").result(timeout=1)["id"] == "old"
                pool.submit(a.put, "agent", "a", "trajectory_step", "step", {"id": "step"}, text="").result(timeout=1)
            finally:
                release.set()
            pending.result()
    finally:
        a.close()


def test_concurrent_same_id_rechecked_after_embedding(tmp_path):
    barrier = threading.Barrier(2)

    class Racing(Fixture):
        def embed_documents(self, texts):
            barrier.wait(timeout=3)
            return super().embed_documents(texts)

    a = MV2Archive(tmp_path, embedder=Racing())
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [
                pool.submit(a.put, "agent", "a", "memory", "same", {"id": "same", "value": v}, text="x") for v in (1, 2)
            ]
            results = []
            for job in jobs:
                try:
                    results.append(job.result())
                except ValueError as e:
                    assert "Immutable" in str(e)
        assert len(results) == 1 and a.stats()["records"] == 1 and not a.stats()["write_blocked"]
    finally:
        a.close()
