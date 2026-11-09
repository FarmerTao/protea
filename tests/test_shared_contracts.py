"""Cross-boundary regressions for shared evidence, state and transport contracts."""

import asyncio
import hashlib
import io
import json
from urllib.error import HTTPError

import pytest

from protea import observations
from protea.client import ProteaClient, RetryPolicy, RPCError, call, retry_call, retry_call_async
from protea.integrations import harness
from protea.memory import evidence_audit, replay_verifier, trajectory_dream
from protea.memory.mv2_dream import _job_state
from protea.storage.mv2 import digest
from protea.storage.serialization import HASH_SCHEME, canonical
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
    import protea.client as transport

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


def test_abandonment_and_terminal_wait_have_consistent_precedence():
    assert _job_state(result="failed", claimed=True) == "failed"
    assert _job_state(result="failed", claimed=True, abandoned=True) == "abandoned"
    assert _job_state(result="wait", claimed=True, interrupted=True) == "wait"
    assert _job_state(result="completed", interrupted=True) == "completed"
    assert _job_state(claimed=True) == "running_or_interrupted"
    assert _job_state() == "queued"


def test_case_evaluator_identity_cannot_disagree_with_outcome():
    from protea.observations import objective_protocol_id, validate_case_evaluation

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


def test_limit_relationships_hold():
    """The hierarchy between budgets, checked here so an edited number fails a test, not ``import``."""
    from protea.utils import constants as c

    assert c.EXTRACTION_COMMIT_MAX_BYTES <= c.MV2_RECORD_MAX_BYTES
    assert c.PROTEIN_ARTIFACT_MAX_BYTES <= c.MV2_RECORD_MAX_BYTES
    assert c.TRAJECTORY_SMALL_PAYLOAD_MAX_BYTES < c.EXTRACTION_COMMIT_MAX_BYTES
    assert c.AUDIT_PAYLOAD_MAX_BYTES < c.AUDIT_REQUEST_MAX_BYTES < c.MODEL_REQUEST_MAX_BYTES
    assert c.DREAM_CORPUS_MAX_BYTES < c.MODEL_REQUEST_MAX_BYTES
    assert c.SEARCH_TOP_K_MIN <= c.SEARCH_TOP_K_DEFAULT <= c.SEARCH_TOP_K_MAX
    assert c.RECORDS_LIMIT_MIN <= c.RECORDS_LIMIT_DEFAULT <= c.RECORDS_LIMIT_MAX


def test_every_tiktoken_encode_goes_through_the_token_module():
    """``utils.tokens`` documents this invariant; nothing else may import tiktoken directly."""
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parents[1] / "src" / "protea"
    offenders = [
        path.relative_to(root).as_posix()
        for path in root.rglob("*.py")
        if "native" not in path.parts
        and path.name != "tokens.py"
        and re.search(r"^\s*(import tiktoken|from tiktoken)", path.read_text(), re.MULTILINE)
    ]
    assert offenders == []
    # A literal special-token name must not raise: this module only measures text.
    from protea.utils.tokens import count_tokens

    assert count_tokens("a <|endoftext|> b") > 0


def test_client_reopen_sends_bound_identity(monkeypatch):
    import protea.client as transport

    requests = []

    def opener(request, timeout):
        requests.append((request.full_url, json.loads(request.data)))
        return io.StringIO('{"result":{"ok":true}}')

    monkeypatch.setattr(transport, "urlopen", opener)
    client = ProteaClient("http://localhost:1234", "secret", "project", "agent", user_id="user")
    assert client.reopen() == {"ok": True}
    assert requests == [
        (
            "http://localhost:1234/rpc",
            {"project": "project", "owner_type": "agent", "owner_id": "agent", "operation": "reopen", "arguments": {}},
        )
    ]


@pytest.mark.parametrize("kind", ["missing", "empty_key", "empty_file", "file", "key"])
def test_mcp_token_configuration(monkeypatch, tmp_path, kind):
    from protea.mcp import server

    monkeypatch.setattr(server, "store", None)
    monkeypatch.setenv("PROTEA_URL", "http://localhost:1234")
    monkeypatch.setenv("PROTEA_PROJECT", "project")
    monkeypatch.setenv("PROTEA_AGENT_ID", "agent")
    monkeypatch.delenv("PROTEA_API_KEY", raising=False)
    monkeypatch.delenv("PROTEA_TOKEN_FILE", raising=False)
    if kind == "empty_key":
        monkeypatch.setenv("PROTEA_API_KEY", "")
    if kind in {"empty_file", "file"}:
        path = tmp_path / "token"
        path.write_text("  secret\n" if kind == "file" else "  ")
        monkeypatch.setenv("PROTEA_TOKEN_FILE", str(path))
    if kind == "key":
        monkeypatch.setenv("PROTEA_API_KEY", "secret")
    if kind in {"key", "file"}:
        assert server.init_store().token == "secret"
    else:
        with pytest.raises(ValueError, match="PROTEA_TOKEN_FILE or PROTEA_API_KEY"):
            server.init_store()


def test_trajectory_inline_limit_is_enforced():
    from protea.memory.trajectory import small
    from protea.utils.constants import TRAJECTORY_SMALL_PAYLOAD_MAX_BYTES as limit

    assert small("x" * (limit - 2), "value") == "x" * (limit - 2)
    with pytest.raises(ValueError, match="exceeds"):
        small("x" * (limit - 1), "value")
