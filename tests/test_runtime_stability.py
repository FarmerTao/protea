"""Lifecycle and retention regressions using real archives and RPC transport."""

import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from protea.client import ProteaClient, RPCError
from protea.errors import StaleObservations
from protea.retrieval import foldseek
from tests.test_operational_regressions import health, rpc, serve, service


def test_reopen_drains_long_calls_and_rejects_new_admissions(tmp_path, monkeypatch):
    s = service(tmp_path)
    entered, release = threading.Event(), threading.Event()
    old = s.archive
    closed = []
    original_close = old.close

    def close():
        closed.append(True)
        original_close()

    def work():
        entered.set()
        assert release.wait(5)
        assert not closed
        return "done"

    monkeypatch.setattr(old, "close", close)
    monkeypatch.setattr(s.memories["agent"], "rebuild_structure_view", work)
    server, token = serve(s, writer_token="w" * 40)
    writer_key = tmp_path / "writer-token"
    writer_key.write_text("w" * 40)
    client = ProteaClient(f"http://127.0.0.1:{server.server_port}", token, "p", "a", writer_token_file=str(writer_key))
    try:
        with ThreadPoolExecutor(3) as pool:
            active = pool.submit(client.call, "rebuild_structure_view")
            assert entered.wait(3)
            recovery = pool.submit(client.call, "reopen")
            try:
                deadline = time.monotonic() + 3
                while not s._transitioning and time.monotonic() < deadline:
                    time.sleep(0.005)
                assert s._transitioning and not closed
                assert health(server.server_port)[0] == 503
                with pytest.raises(RPCError) as error:
                    client.status()
                assert error.value.status == 503
            finally:
                release.set()
            assert active.result(5) == {"path": "done"}
            assert recovery.result(5)["status"] == "reopened"
        assert closed == [True] and s.archive is not old
        assert health(server.server_port)[0] == 200
    finally:
        release.set()
        server.shutdown()
        server.server_close()
        s.close()


def test_drain_timeout_leaves_archive_usable(tmp_path):
    s = service(tmp_path)
    old = s.archive
    try:
        with s.operation():
            with pytest.raises(TimeoutError, match="drain"):
                s.reopen(timeout=0.01)
        assert s.archive is old and rpc(s, "status")["records"] >= 1
    finally:
        s.close()


def test_failed_reopen_is_closed_to_requests_but_retryable(tmp_path, monkeypatch):
    import protea.server as module

    s = service(tmp_path)
    original = module.MV2Archive
    monkeypatch.setattr(module, "MV2Archive", lambda *a, **kw: (_ for _ in ()).throw(OSError("open failed")))
    with pytest.raises(OSError):
        s.reopen()
    with pytest.raises(RuntimeError, match="unavailable"):
        rpc(s, "status")
    monkeypatch.setattr(module, "MV2Archive", original)
    try:
        assert rpc(s, "reopen")["status"] == "reopened"
        with ThreadPoolExecutor(4) as pool:
            assert all(x["status"] == "reopened" for x in pool.map(lambda _: s.reopen(), range(12)))
        assert rpc(s, "status")["records"] >= 1
    finally:
        s.close()


def test_archive_close_waits_for_native_users_and_retains_lease_on_failure(tmp_path, monkeypatch):
    s = service(tmp_path)
    archive = s.archive
    native = archive._memory
    original_close = native.close
    monkeypatch.setattr(native, "close", lambda: (_ for _ in ()).throw(OSError("close failed")))
    with pytest.raises(OSError):
        archive.close()
    assert archive._memory is native and not archive._lease.closed
    monkeypatch.setattr(native, "close", original_close)
    with ThreadPoolExecutor(1) as pool:
        with archive._lock:
            closing = pool.submit(archive.close)
            time.sleep(0.03)
            assert not closing.done()
        closing.result(3)
    s.close()


def test_module_cli_reaches_real_http_rpc(tmp_path):
    s = service(tmp_path)
    server, token = serve(s)
    token_file = tmp_path / "token"
    token_file.write_text(token)
    env = dict(
        os.environ,
        PROTEA_URL=f"http://127.0.0.1:{server.server_port}",
        PROTEA_TOKEN_FILE=str(token_file),
        PROTEA_PROJECT="p",
        PROTEA_AGENT_ID="a",
    )
    try:
        result = subprocess.run(
            [sys.executable, "-m", "protea.client", "status", "--json", "{}"],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        assert json.loads(result.stdout)["records"] >= 1
    finally:
        server.shutdown()
        server.server_close()
        s.close()


def test_rpc_conflict_code_and_other_errors(tmp_path, monkeypatch):
    s = service(tmp_path)
    server, token = serve(s)
    client = ProteaClient(f"http://127.0.0.1:{server.server_port}", token, "p", "a")
    try:
        for exc, status, code in [
            (StaleObservations("changed"), 409, "STALE_OBSERVATIONS"),
            (ValueError("invalid"), 400, None),
        ]:
            monkeypatch.setattr(s, "_call", lambda payload: (_ for _ in ()).throw(exc))
            with pytest.raises(RPCError) as error:
                client.call("memory_search", query="fixture")
            assert (error.value.status, error.value.code) == (status, code)
    finally:
        server.shutdown()
        server.server_close()
        s.close()


def cache(tmp_path, monkeypatch, **options):
    binary = tmp_path / "foldseek"
    binary.write_text("fake binary")

    def run(args, **kwargs):
        if args[1] == "version":
            return SimpleNamespace(stdout="v1", returncode=0)
        for suffix in ["", ".dbtype", ".index"]:
            Path(args[3] + suffix).write_text("database" * 100)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(foldseek, "_run", run)
    search = foldseek.FoldseekSearch(index_dir=tmp_path / "cache", **options)
    monkeypatch.setattr(search, "_write_targets", lambda structures, directory, resolve: directory.mkdir())
    return search, str(binary)


def test_cache_bounds_survive_churn_and_protect_active_readers(tmp_path, monkeypatch):
    search, binary = cache(tmp_path, monkeypatch, cache_max_entries=2)
    with search._targets({"first": {"sha256": "first"}}, binary) as active:
        for n in range(40):
            with search._targets({str(n): {"sha256": str(n)}}, binary) as target:
                assert active.exists() and target.exists()
            assert len(list(search.index_dir.glob("*/manifest.json"))) <= 2
    assert len(list(search.index_dir.glob("*/manifest.json"))) <= 2
    assert len(list(search.index_dir.glob("*.lock"))) == 1


def test_cache_byte_limit_and_crashed_builder_cleanup(tmp_path, monkeypatch):
    search, binary = cache(tmp_path, monkeypatch, cache_max_bytes=1)
    search.index_dir.mkdir()
    orphan = search.index_dir / ".build-crashed"
    orphan.mkdir()
    (orphan / "partial").write_text("partial")
    with search._targets({"a": {"sha256": "a"}}, binary) as target:
        assert target.exists() and not orphan.exists()
    assert not target.exists()


def test_cache_honors_reader_in_another_process(tmp_path, monkeypatch):
    search, binary = cache(tmp_path, monkeypatch, cache_max_entries=1)
    with search._targets({"a": {"sha256": "a"}}, binary) as first:
        child = subprocess.Popen(
            [
                sys.executable,
                "-c",
                'import fcntl,sys; f=open(sys.argv[1],"a"); fcntl.flock(f,fcntl.LOCK_SH); '
                'print("ready",flush=True); sys.stdin.readline()',
                str(first.parent / ".readers"),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        assert child.stdout.readline().strip() == "ready"
    try:
        with search._targets({"b": {"sha256": "b"}}, binary) as second:
            assert first.exists() and second.exists()
        assert first.exists()  # b is idle and can be reclaimed, a is protected.
    finally:
        child.communicate("\n", timeout=5)
    with search._targets({"c": {"sha256": "c"}}, binary):
        assert not first.exists()


def test_failed_cache_build_cleans_temporary_files(tmp_path, monkeypatch):
    search, binary = cache(tmp_path, monkeypatch)

    def fail(structures, directory, resolve):
        directory.mkdir()
        (directory / "partial").write_text("partial")
        raise OSError("interrupted staging")

    monkeypatch.setattr(search, "_write_targets", fail)
    with pytest.raises(OSError, match="interrupted"):
        with search._targets({"a": {"sha256": "a"}}, binary):
            pass
    assert list(search.index_dir.iterdir()) == [search.index_dir / ".cache.lock"]
