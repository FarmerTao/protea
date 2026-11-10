"""Failure-boundary regressions for the November operational review."""

import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from protea.memory.watchdog import StallWatchdog, run_with_watchdog
from protea.retrieval import foldseek
from protea.retrieval.structure_io import read_protein_structure
from protea.server import LocalService
from protea.storage.serialization import write_json
from tests.backend_fixtures import Fixture


def test_reopen_rebinds_all_memory_writers(tmp_path):
    s = LocalService(tmp_path, project="p", user_id="u", agent_id="a", embedder=Fixture())
    try:
        s.reopen()
        assert all(mem.write_lock is s.lock for mem in s.memories.values())
    finally:
        s.close()


def test_atomic_receipt_fsync_failure_preserves_previous_value(tmp_path, monkeypatch):
    from protea.storage import serialization as durable_json

    path = tmp_path / "receipt.json"
    write_json(path, {"status": "running"})

    def fail(fd):
        raise OSError("disk failed")

    monkeypatch.setattr(durable_json.os, "fsync", fail)
    with pytest.raises(OSError, match="disk failed"):
        write_json(path, {"status": "completed"})
    assert json.loads(path.read_text()) == {"status": "running"}
    assert not list(tmp_path.glob(".receipt-*"))


def test_completed_sync_and_blocked_loop_results_are_not_discarded(tmp_path):
    with StallWatchdog(tmp_path / "sync", stage="paid", timeout=0.03) as monitor:
        time.sleep(0.15)
        completed = "paid result"
    assert completed == "paid result" and monitor._stalled_dir is not None

    async def blocking():
        time.sleep(0.15)
        return "paid async result"

    assert (
        asyncio.run(run_with_watchdog(blocking(), tmp_path / "async", stage="paid", timeout=0.03))
        == "paid async result"
    )
    assert len(list((tmp_path / "async").glob("stall-evidence-*"))) <= 1


def test_truncated_pdb_is_rejected(tmp_path):
    path = tmp_path / "bad.pdb"
    path.write_text("ATOM  \n")
    with pytest.raises(ValueError, match="Invalid protein structure"):
        read_protein_structure(path)


def test_signature_indexes_reuse_filters_and_release_lock_during_search(tmp_path, monkeypatch):
    binary = tmp_path / "foldseek"
    binary.write_text("test binary")
    builds = []

    def run(args, **kw):
        if args[1] == "version":
            return SimpleNamespace(stdout="v1", returncode=0)
        builds.append(args)
        for suffix in ["", ".dbtype", ".index"]:
            Path(args[3] + suffix).write_text("database")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(foldseek, "_run", run)
    search = foldseek.FoldseekSearch(index_dir=tmp_path / "index")
    monkeypatch.setattr(search, "_write_targets", lambda structures, directory, resolve: directory.mkdir())
    a = {"a": {"sha256": "a" * 64}}
    b = {"b": {"sha256": "b" * 64}}

    def acquire():
        with search._targets(a, str(binary)) as target:
            return target

    pool = ThreadPoolExecutor(max_workers=1)
    try:
        with search._targets(a, str(binary)) as first:
            future = pool.submit(acquire)
            try:
                assert future.result(timeout=3) == first
            finally:
                # Leaving the first context also lets a regression unblock safely.
                pass
        with search._targets(b, str(binary)) as second:
            assert first != second
        assert acquire() == first and len(builds) == 2
    finally:
        pool.shutdown(wait=True)
    first.write_text("corrupt")
    with pytest.raises(ValueError, match="Corrupt immutable"):
        acquire()


def test_cif_mixed_nucleic_prime_and_quoted_protein_fields(tmp_path):
    from tests.test_structure_io import write_cif

    path = tmp_path / "mixed.cif"
    write_cif(
        path,
        [
            dict(label_atom_id="O5'", auth_atom_id="O5'", type_symbol="O", label_comp_id="DA", auth_comp_id="DA"),
            dict(auth_asym_id="chain one", Cartn_x="1", Cartn_y="2", Cartn_z="3"),
        ],
    )
    result = read_protein_structure(path)
    assert len(result) == 1 and result.chain_id[0] == "chain one"
    assert result.coord[0].tolist() == [1, 2, 3]
