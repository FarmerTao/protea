"""Regressions for the write-block, degraded-retrieval and masking findings."""

import asyncio
import json
import threading
from types import SimpleNamespace

import pytest

from protea.client import ProteaClient
from protea.integrations.harness import HarnessBackend
from protea.memory import trajectory_dream
from protea.memory.mv2_dream import DreamStore
from protea.memory.trajectory import TrajectoryStore
from protea.memory.watchdog import StallWatchdog
from protea.server import LocalService, http_server
from tests.backend_fixtures import Fixture


def service(tmp_path):
    return LocalService(tmp_path, project="p", user_id="u", agent_id="a", embedder=Fixture())


def rpc(s, operation, args=None, owner="agent"):
    return s.call(
        dict(
            project="p",
            owner_type=owner,
            owner_id="a" if owner == "agent" else "u",
            operation=operation,
            arguments=args or {},
        )
    )


def serve(s, *, writer_token=None):
    token = "t" * 40
    from protea.storage.mv2 import MV2Archive

    MV2Archive.__init__  # noqa: B018 - documents that the service owns the archive
    server = http_server(s, token, 0, writer_token=writer_token)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, token


def health(port):
    from urllib.request import urlopen

    try:
        with urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as response:
            return response.status, json.load(response)
    except Exception as exc:  # HTTPError carries the body we want to inspect
        return exc.code, json.loads(exc.read())


def test_health_reports_a_blocked_writer_instead_of_ok(tmp_path, monkeypatch):
    s = service(tmp_path)

    def broken():
        raise RuntimeError("fsync failed")

    monkeypatch.setattr(s.archive._memory, "commit", broken)
    with pytest.raises(RuntimeError, match="fsync"):
        s.memories["agent"].record_observation(dict(id="one", content="original"))
    server, _ = serve(s)
    try:
        code, body = health(server.server_port)
        assert code == 503 and body["status"] == "blocked" and body["write_blocked"] is True
        assert body["capabilities"]["storage"] is False
    finally:
        server.shutdown()
        server.server_close()
        s.close()


def test_reopen_clears_the_block_after_the_cause_is_gone(tmp_path, monkeypatch):
    s = service(tmp_path)
    real_commit = s.archive._memory.commit
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("fsync failed")
        return real_commit()

    monkeypatch.setattr(s.archive._memory, "commit", flaky)
    with pytest.raises(RuntimeError):
        s.memories["agent"].record_observation(dict(id="one", content="original"))
    assert s.archive.stats()["write_blocked"] is True
    assert rpc(s, "reopen")["write_blocked"] is False
    assert rpc(s, "observation_record", dict(observation=dict(id="two", content="after reopen")))["id"] == "two"
    s.close()


def test_recall_forwards_sequence_and_structure_modes(tmp_path):
    s = service(tmp_path)
    seen = []

    def search_multi_modal(**kwargs):
        seen.append(kwargs)
        return []

    s.unified_cases.search = search_multi_modal
    server, token = serve(s)
    try:
        client = ProteaClient(f"http://127.0.0.1:{server.server_port}", token, "p", "a")
        client.recall(query="q", mode="structure", structure_path="/x.cif", chain_roles={"A": "target"})
        client.recall(query="q", mode="sequence", sequence="ACDE")
        assert seen[0]["structure_path"] == "/x.cif" and seen[0]["chain_roles"] == {"A": "target"}
        assert seen[0]["sequence"] is None
        assert seen[1]["sequence"] == "ACDE" and seen[1]["structure_path"] is None
    finally:
        server.shutdown()
        server.server_close()
        s.close()


def test_design_case_write_failure_is_not_swallowed(tmp_path):
    token = tmp_path / "token"
    token.write_text("x" * 48)
    backend = HarnessBackend(
        SimpleNamespace(
            config=dict(project_id="p", base_url="http://127.0.0.1:1", token_file=str(token)),
            services=SimpleNamespace(
                user_id="u", agent_id="a", provider=SimpleNamespace(chat=lambda **kw: None), model="fixture"
            ),
        )
    )

    def fail(op, args=None, **kw):
        raise RuntimeError("service down")

    backend._rpc = fail
    with pytest.raises(RuntimeError, match="service down"):
        asyncio.run(backend.store("s", [{"role": "user", "content": "hi"}], metadata={"memory_type": "design_case"}))
    # A plain transcript may still degrade to a logged failure.
    assert asyncio.run(backend.store("s", [{"role": "user", "content": "hi"}], metadata={})) is False
    assert "service down" in backend.last_error


def test_watchdog_never_replaces_a_real_error(tmp_path):
    with pytest.raises(ValueError, match="real failure"):
        with StallWatchdog(tmp_path, stage="s", timeout=5):
            raise ValueError("real failure")


def test_removed_skill_stack_is_gone():
    with pytest.raises(ImportError):
        __import__("protea.validation.applicability_validator")
    with pytest.raises(ImportError):
        __import__("protea.storage.skill_with_evidence")
    assert not hasattr(DreamStore, "add_skill")
    assert not hasattr(TrajectoryStore, "add_skill")
    assert not hasattr(trajectory_dream, "review_due")


def test_removed_case_search_operation_is_gone(tmp_path):
    """Case retrieval is memory_search with memory_type="agent_case"; the old name must not answer."""
    s = service(tmp_path)
    try:
        assert rpc(s, "memory_search", dict(query="x", memory_type="agent_case")) == []
        with pytest.raises(ValueError, match="Unknown native memory operation"):
            rpc(s, "memory_case_search", dict(query="x"))
    finally:
        s.close()


def test_retry_rpc_bounds_repeated_failures():
    """Ten failures in a row stop the worker; a permanent error still fails immediately."""
    from protea.client import RPCError
    from protea.memory.mv2_dream import MAX_REJECTED_RESPONSES, retry_rpc

    class Failing:
        calls = 0

        def __init__(self, error):
            self.error = error

        def _rpc(self, operation, arguments=None):
            self.calls += 1
            raise self.error("still failing")

    for error in (lambda _: RPCError("dream_finish", 503, "Previous commit outcome uncertain"), ConnectionRefusedError):
        failing, delays = Failing(error), []
        with pytest.raises(Exception):
            retry_rpc(failing, "dream_finish", sleep=delays.append)
        assert failing.calls == MAX_REJECTED_RESPONSES
        assert delays == sorted(delays)

    class Permanent:
        calls = 0

        def _rpc(self, operation, arguments=None):
            self.calls += 1
            raise RPCError(operation, 400, "bad request")

    permanent = Permanent()
    with pytest.raises(RPCError):
        retry_rpc(permanent, "dream_finish", sleep=lambda _: pytest.fail("no delay"))
    assert permanent.calls == 1
