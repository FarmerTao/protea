"""Cross-boundary regressions for shared evidence, state and transport contracts."""

import asyncio
import hashlib
import io
import json
from urllib.error import HTTPError

import pytest

from protein_memory import observations
from protein_memory.client import ProteaClient, RetryPolicy, RPCError, call, retry_call, retry_call_async
from protein_memory.integrations import harness
from protein_memory.memory import evidence_audit, replay_verifier, trajectory_dream
from protein_memory.memory.job_state import job_state
from protein_memory.storage.mv2 import MV2Archive, digest
from protein_memory.storage.serialization import HASH_SCHEME, canonical
from tests.test_local_mv2 import Fixture
from tests.test_mv2_dream import tree


def test_hashes_match_across_archive_replay_and_audit():
    value = {"unicode": "蛋白质", "nested": [1, True, {"b": 2, "a": 1}]}
    expected = hashlib.sha256(canonical(value).encode()).hexdigest()
    assert trajectory_dream.encoded(value) == canonical(value)
    assert trajectory_dream.sha256(value) == digest(value) == expected
    for invalid in [float("inf"), float("nan")]:
        with pytest.raises(ValueError):
            digest(invalid)
        with pytest.raises(ValueError):
            trajectory_dream.sha256(invalid)


def test_replay_rejects_unknown_or_unversioned_hash_scheme():
    t = trajectory_dream.normalize_for_replay(tree())

    def choose(skills, view):
        return dict(action="continue", parent_id=view["available_parents"][0])

    report = trajectory_dream.replay(t, [], choose, budget=2)
    assert report["hash_scheme"] == HASH_SCHEME
    assert replay_verifier.verify_replay(t, report, [], 2) == []
    for scheme in [None, "spaced-json-sha256-v0"]:
        altered = dict(report)
        if scheme is None:
            del altered["hash_scheme"]
        else:
            altered["hash_scheme"] = scheme
        assert replay_verifier.verify_replay(t, altered, [], 2)[0]["check"] == "hash_scheme"


def test_audit_rejects_unversioned_binding_before_publication():
    with pytest.raises(ValueError, match="hash scheme"):
        evidence_audit.verify_audit_facts({"version": 1}, [], "", {})


def test_shared_measurements_reject_bool_and_nonfinite():
    for value in [True, False, None, "2", float("nan"), float("inf")]:
        assert not observations.finite(value)
        assert not harness._finite(value)
        assert not trajectory_dream.number(value)
    assert not observations.finite(10**1000)
    assert observations.finite(10**100)
    assert observations.sequence_edits("AAAA", "AACA") == ["A3C"]
    assert observations.sequence_edits("AAAA", "AAA") is None
    assert observations.sequence_edits("AAAA", "AAAA") == []
    assert observations.observed_change(-1, "lower") == "improved"
    assert observations.observed_change(-1, "higher") == "worsened"
    assert observations.observed_change(0, "higher") == "equal"
    assert observations.observed_change(1, None) == "unavailable"


def test_loopback_transports_share_owner_payload_errors_and_timeouts(monkeypatch):
    import protein_memory.client as transport

    requests = []

    def opener(request, timeout):
        requests.append((json.loads(request.data), timeout, request.get_header("Authorization")))
        return io.StringIO('{"result":{"ok":true}}')

    monkeypatch.setattr(transport, "urlopen", opener)
    monkeypatch.setattr(harness, "urlopen", opener)
    client = ProteaClient("http://localhost:1234", "secret", "p", "a")
    backend = object.__new__(harness.HarnessBackend)
    backend.project_id, backend.agent_id, backend.user_id = "p", "a", "u"
    backend.url, backend.token, backend.settings = "http://localhost:1234", "secret", {}
    assert client.call("status") == backend._rpc("status")
    assert requests[0] == requests[1]
    backend._rpc("status", owner="user")
    assert requests[-1][0]["owner_id"] == "u"
    for url in ["https://localhost", "http://example.org", "http://user@localhost", "http://localhost?token=x"]:
        with pytest.raises(ValueError):
            ProteaClient(url, "secret", "p", "a")

    def fail(request, timeout):
        raise HTTPError(request.full_url, 503, "unavailable", {}, io.BytesIO(b"not-json"))

    with pytest.raises(RPCError) as exc:
        call("http://localhost", "secret", "p", "agent", "a", "status", opener=fail)
    assert exc.value.status == 503
    assert "unavailable" in str(exc.value)


def test_retry_policies_never_retry_application_rejection():
    for error in [ValueError("invalid evidence"), RPCError("job_result", 400, "wrong owner")]:
        calls = []

        def fail():
            calls.append(1)
            raise error

        with pytest.raises(type(error)):
            retry_call(fail, sleep=lambda _: pytest.fail("no delay"))
        assert len(calls) == 1
        with pytest.raises(type(error)):
            asyncio.run(retry_call_async(fail))
        assert len(calls) == 2
    calls, delays = [], []

    def transient():
        calls.append(1)
        if len(calls) < 4:
            raise RPCError("job_result", 503, "temporarily unavailable")
        return "delivered"

    assert retry_call(transient, policy=RetryPolicy(attempts=4), sleep=delays.append) == "delivered"
    assert delays == [1, 2, 4]


def test_latest_event_cache_updates_after_commit_and_reopen(tmp_path):
    for reopen in [False, True]:
        archive = MV2Archive(tmp_path, embedder=Fixture())
        try:
            if not reopen:
                archive.put("agent", "a", "event", "one", dict(request_id="r", recorded_at=1, status="failed"), text="")

            def read():
                return archive.latest_records("agent", "a", "event", group_by="request_id", order_by="recorded_at")

            assert read()[0]["status"] == ("completed" if reopen else "failed")
            if not reopen:
                archive.put(
                    "agent", "a", "event", "two", dict(request_id="r", recorded_at=2, status="completed"), text=""
                )
                assert read()[0]["status"] == "completed"
                archive.put("agent", "b", "event", "two", dict(request_id="r", recorded_at=9, status="failed"), text="")
                assert read()[0]["status"] == "completed"
                archive.put("agent", "a", "event", "old", dict(request_id="r", recorded_at=0, status="failed"), text="")
                assert read()[0]["status"] == "completed"
        finally:
            archive.close()


def test_abandonment_and_terminal_wait_have_consistent_precedence():
    assert job_state(result="failed", claimed=True) == "failed"
    assert job_state(result="failed", claimed=True, abandoned=True) == "abandoned"
    assert job_state(result="wait", claimed=True, interrupted=True) == "wait"
    assert job_state(result="completed", interrupted=True) == "completed"
    assert job_state(claimed=True) == "running_or_interrupted"
    assert job_state() == "queued"


def test_case_evaluator_identity_cannot_disagree_with_outcome():
    from protein_memory.observations import objective_protocol_id, validate_case_evaluation

    identity = dict(metric="loss", direction="lower", evaluator="test", evaluator_version="v1", cost_unit="calls")
    row = dict(evaluation=identity, outcome=dict(objective_key="loss", direction="lower"))
    validate_case_evaluation(row)
    with pytest.raises(ValueError, match="labels differ"):
        validate_case_evaluation(dict(row, outcome=dict(objective_key="loss", direction="higher")))
    assert objective_protocol_id(identity) != objective_protocol_id(dict(identity, evaluator_version="v2"))


def test_harness_uses_host_identity_without_a_fallback_namespace():
    runtime = pytest.importorskip("opendde_harness.plugin.protein_design.core.runtime")
    from types import SimpleNamespace

    config = SimpleNamespace(
        target="T",
        objective_key="loss",
        minimize=True,
        fold_backend="test",
        fold_options={},
        design_type="binder",
        quality_check_enabled=True,
        quality_check_threshold=0.5,
        seed=42,
    )
    assert harness.protocol_id(config) == runtime.evaluation_protocol_id(config)
    identity = harness.evaluation_objective(config)
    assert identity["evaluator_version"] == harness.protocol_id(config)
    assert identity["metric"] == "loss" and identity["direction"] == "lower"
