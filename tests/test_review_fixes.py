"""Failure-boundary regressions for the November operational review."""

import asyncio
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from protein_memory.memory import mv2_dream
from protein_memory.memory.trajectory import molecule
from protein_memory.memory.watchdog import StallWatchdog, run_with_watchdog
from protein_memory.retrieval import foldseek
from protein_memory.retrieval.structure_io import read_protein_structure
from protein_memory.server import LocalService
from protein_memory.storage.serialization import write_json
from tests.test_local_mv2 import Fixture
from tests.test_mv2_dream import rpc, tree


def test_reopen_rebinds_all_memory_writers(tmp_path):
    s = LocalService(tmp_path, project="p", user_id="u", agent_id="a", embedder=Fixture())
    try:
        s.reopen()
        assert all(mem.write_lock is s.lock for mem in s.memories.values())
    finally:
        s.close()


def test_atomic_receipt_fsync_failure_preserves_previous_value(tmp_path, monkeypatch):
    from protein_memory.storage import serialization as durable_json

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


def test_saved_dream_outcome_survives_recovery_without_model_reexecution(tmp_path, monkeypatch):
    service = LocalService(tmp_path / "archive", project="project", user_id="u", agent_id="a", embedder=Fixture())
    try:
        rpc(service, "dream_submit", dict(development=[tree()]))
        claim = rpc(service, "dream_claim")
        folder = tmp_path / "worker" / claim["job"]["id"]
        mv2_dream.save_outcome(folder, claim, {"status": "wait", "reason": "insufficient evidence"})
        monkeypatch.setattr(mv2_dream, "_pid_alive", lambda _: False)
        rpc(service, "dream_recover")
        assert rpc(service, "dream_status")[0]["status"] == "interrupted"
        assert rpc(service, "dream_claim") is None
        calls = []

        def backend_rpc(op, args=None):
            calls.append(op)
            return rpc(service, op, args)

        backend = SimpleNamespace(_rpc=backend_rpc)
        mv2_dream.deliver_saved(backend, folder.parent)
        mv2_dream.deliver_saved(backend, folder.parent)
        assert calls == ["dream_finish"]
        assert rpc(service, "dream_status")[0]["status"] == "wait"
        assert service.dream.get("interruption", claim["job"]["id"]) is not None
    finally:
        service.close()


def test_unversioned_or_corrupt_saved_outcome_is_never_replayed(tmp_path):
    folder = tmp_path / "job"
    folder.mkdir()
    (folder / "outcome.json").write_text('{"status":"completed"}')

    def forbidden(operation, args=None):
        pytest.fail("Unsupported receipts must fail before any RPC")

    with pytest.raises(ValueError, match="Unsupported"):
        mv2_dream.deliver_saved(SimpleNamespace(_rpc=forbidden), tmp_path)


def test_truncated_pdb_is_rejected(tmp_path):
    path = tmp_path / "bad.pdb"
    path.write_text("ATOM  \n")
    with pytest.raises(ValueError, match="Invalid protein structure"):
        read_protein_structure(path)


def test_oversized_molecule_rejected_without_truncating():
    with pytest.raises(ValueError, match="exceeds"):
        molecule({"sequence": "A" * 300000}, "output")
    assert molecule({"sequence": "ACDE"}, "output") == {"sequence": "ACDE"}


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


def test_unversioned_receipt_is_rejected_without_an_upgrade_path(tmp_path):
    folder = tmp_path / "job"
    folder.mkdir()
    (folder / "outcome.json").write_text(json.dumps({"status": "wait"}))
    backend = SimpleNamespace(_rpc=lambda *args: pytest.fail("No legacy verification RPC"))
    with pytest.raises(ValueError, match="Unsupported"):
        mv2_dream.deliver_saved(backend, tmp_path)
    assert not (folder / "delivered.json").exists()


def test_worker_saves_paid_result_before_agent_cleanup(tmp_path, monkeypatch):
    from protein_memory.integrations import harness

    config = SimpleNamespace(
        plugins=SimpleNamespace(config={"protea": {}}), memory=SimpleNamespace(user_id="u", agent_id="a")
    )
    loader = pytest.importorskip("opendde_harness.config.loader")
    feature_config = pytest.importorskip("opendde_harness.config.opendde_harness")

    monkeypatch.setattr(loader, "set_config_path", lambda p: None)
    monkeypatch.setattr(feature_config, "load_opendde_harness_config", lambda: config)
    claim = {"job": {"id": "job", "max_calls": 3}}
    calls = []

    def backend_rpc(op, args=None):
        calls.append(op)
        if op == "dream_claim":
            return claim
        if op == "dream_finish":
            return {"status": "wait"}
        return None

    backend = SimpleNamespace(_rpc=backend_rpc)
    monkeypatch.setattr(harness, "HarnessBackend", lambda _: backend)

    def cleanup_failure():
        raise RuntimeError("agent cleanup failed")

    monkeypatch.setattr(
        mv2_dream, "NativeAgent", lambda *a, **kw: SimpleNamespace(loop=SimpleNamespace(close=cleanup_failure))
    )
    executed = []

    def execute(*args):
        executed.append(1)
        return {"status": "wait"}

    monkeypatch.setattr(mv2_dream, "execute", execute)
    monkeypatch.setattr(sys, "argv", ["worker", "--config", "unused", "--state", str(tmp_path), "--once"])
    with pytest.raises(RuntimeError, match="cleanup failed"):
        mv2_dream.main()
    assert json.loads((tmp_path / "job/outcome.json").read_text())["outcome"] == {"status": "wait"}
    assert "dream_finish" not in calls
    mv2_dream.deliver_saved(backend, tmp_path)
    assert executed == [1] and calls.count("dream_finish") == 1


def test_recovery_checks_claiming_worker_instead_of_live_service(tmp_path, monkeypatch):
    s = LocalService(tmp_path, project="project", user_id="u", agent_id="a", embedder=Fixture())
    try:
        rpc(s, "dream_submit", dict(development=[tree()]))
        claim = rpc(s, "dream_claim", dict(worker_pid=987654, worker_boot_id=mv2_dream._boot_id()))
        assert s.dream.get("claim", claim["job"]["id"])["pid"] == 987654
        seen = []

        def gone(pid):
            seen.append(pid)
            return False

        monkeypatch.setattr(mv2_dream, "_pid_alive", gone)
        rpc(s, "dream_recover")
        assert seen == [987654]
        assert rpc(s, "dream_status")[0]["status"] == "interrupted"
    finally:
        s.close()
