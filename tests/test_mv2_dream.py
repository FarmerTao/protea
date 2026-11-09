from types import SimpleNamespace

import pytest

from protea.memory.mv2_dream import execute
from protea.server import LocalService
from tests.backend_fixtures import Fixture


def tree(name="run@c4", run="run"):
    return dict(
        id=name,
        scope="project",
        protocol="p",
        target="IL6",
        run_id=run,
        window=dict(phase="in_progress", cycles=[0, 4]),
        direction="lower",
        complete=True,
        initial_utility=3.0,
        initial_observation=dict(sequence="AAAA"),
        nodes=[
            dict(
                id="a",
                parent_id="root",
                status="completed",
                utility=2.0,
                cost=1.0,
                observation=dict(sequence="AAAC"),
                action={},
            ),
            dict(
                id="b",
                parent_id="root",
                status="completed",
                utility=1.0,
                cost=1.0,
                observation=dict(sequence="AAAD"),
                action={},
            ),
            dict(
                id="c",
                parent_id="a",
                status="failed",
                utility=None,
                cost=1.0,
                observation={},
                action={},
            ),
        ],
    )


class Agent:
    def __init__(self):
        self.phases = []

    def ask(self, phase, payload, contract):
        self.phases.append(phase)
        if phase == "dream_trigger":
            return dict(decision="dream", reason="New observations")
        if phase == "propose":
            return dict(
                candidates=[
                    dict(
                        id="trial",
                        skills=[
                            dict(
                                id="s",
                                hypothesis="Compare parents",
                                applicability="Multiple parents visible",
                                test_steps=["Compare observed loss before choosing a parent"],
                                evidence_ids=[payload["legal_evidence_ids"][0]],
                                limitation="Not causal evidence",
                            )
                        ],
                    )
                ]
            )
        if phase == "evidence_audit":
            return dict(
                reviews=[
                    dict(
                        statement_id=row["id"],
                        verdict="hypothesis",
                        reason="Tentative procedural recommendation, no numeric claims",
                        evidence_ids=[],
                    )
                    for row in payload["statements"]
                ]
            )
        if phase == "replay_action":
            # The unrevealed scores/tree must never be in this payload.
            assert "trajectories" not in payload
            return dict(
                action="continue",
                parent_id=payload["available_parents"][0],
                reason="Observed prefix only",
            )
        if phase == "select":
            return dict(
                candidate_id="trial",
                reason="Bounded prospective trial; no causal claim",
            )
        raise AssertionError(phase)


@pytest.fixture
def service(tmp_path):
    s = LocalService(tmp_path, project="project", user_id="u", agent_id="a", embedder=Fixture())
    yield s
    s.close()


def rpc(s, operation, args=None, owner="agent"):
    return s.call(
        dict(
            project="project",
            owner_type=owner,
            owner_id="a" if owner == "agent" else "u",
            operation=operation,
            arguments=args or {},
        )
    )


def test_full_replay_publish_reopen_and_no_sqlite(service, tmp_path):
    assert service.archive.embedder.calls == 0  # metadata put skips embedding
    q = rpc(service, "dream_submit", dict(development=[tree()], budget=3))
    assert service.archive.embedder.calls == 0  # dream_tree and dream_job skip embedding
    assert rpc(service, "dream_submit", dict(development=[tree()], budget=3))["status"] == "unchanged"
    claim = rpc(service, "dream_claim")
    agent = Agent()
    result = execute(claim, agent)
    assert len(result["report"]["replays"]) == 2
    assert all(r["new_fold_calls"] == 0 and r["new_mpnn_calls"] == 0 for r in result["report"]["replays"])
    assert "replay_action" in agent.phases and "select" not in agent.phases
    rpc(service, "dream_finish", dict(job_id=q["job_id"], outcome=result))
    skills = service.extracted.records("agent", memory_type="agent_skill", protocol="p")
    assert skills == []  # Development-only ties cannot publish a new skill.
    assert not list(tmp_path.glob("agents/a/skills/*/SKILL.md"))
    assert service.extracted.records("agent", memory_type="agent_skill", protocol="other") == []
    service.close()
    other = LocalService(tmp_path, project="project", user_id="u", agent_id="a", embedder=Fixture())
    try:
        assert rpc(other, "dream_current", dict(protocol="p", target="IL6"))["revision"] == 1
    finally:
        other.close()
    assert not list(tmp_path.rglob("*.sqlite*"))


def test_recovery_does_not_repeat_paid_work(service, monkeypatch):
    from protea.memory import mv2_dream

    q = rpc(service, "dream_submit", dict(development=[tree()]))
    assert rpc(service, "dream_claim")
    # A still-running worker keeps its paid job...
    monkeypatch.setattr(mv2_dream, "_pid_alive", lambda pid: True)
    rpc(service, "dream_recover")
    assert rpc(service, "dream_status")[0]["status"] == "running_or_interrupted"
    # ...and only a dead owner's claim becomes interrupted.
    monkeypatch.setattr(mv2_dream, "_pid_alive", lambda pid: False)
    rpc(service, "dream_recover")
    assert rpc(service, "dream_claim") is None
    assert rpc(service, "dream_status")[0]["status"] == "interrupted"
    with pytest.raises(ValueError):
        rpc(
            service,
            "dream_finish",
            dict(job_id=q["job_id"], outcome=dict(status="wait")),
        )


def test_splits_and_immutable_checkpoints(service):
    rpc(service, "dream_submit", dict(development=[tree()]))
    different = tree()
    different["nodes"][0]["utility"] = 99
    with pytest.raises(ValueError):
        rpc(service, "dream_submit", dict(development=[different]))
    with pytest.raises(ValueError):
        rpc(
            service,
            "dream_submit",
            dict(development=[tree("other", "other")], validation=[tree("run@final")]),
        )
    with pytest.raises(ValueError):
        rpc(service, "dream_submit", dict(development=[tree()]), owner="user")
    later = tree("run@c9")
    later["window"]["cycles"] = [0, 9]
    rpc(service, "dream_submit", dict(development=[later]))
    jobs = service.dream.rows("job")
    assert len(jobs[-1]["tree_ids"]) == 1


def test_failure_retains_previous_skills(service):
    q = rpc(service, "dream_submit", dict(development=[tree()]))
    claim = rpc(service, "dream_claim")
    rpc(
        service,
        "dream_finish",
        dict(job_id=q["job_id"], outcome=execute(claim, Agent())),
    )
    q = rpc(service, "dream_submit", dict(development=[tree("run@c9")]))
    rpc(service, "dream_claim")
    rpc(
        service,
        "dream_finish",
        dict(
            job_id=q["job_id"],
            outcome=dict(status="failed", error="provider unavailable"),
        ),
    )
    assert rpc(service, "dream_current", dict(protocol="p", target="IL6"))["revision"] == 1


def test_harness_checkpoint_and_final(monkeypatch, tmp_path):
    import asyncio

    asyncio.run(_checkpoint(monkeypatch, tmp_path))


async def _checkpoint(monkeypatch, tmp_path):
    from protea.integrations.harness import HarnessBackend

    token = tmp_path / "token"
    token.write_text("x" * 48)
    b = HarnessBackend(
        SimpleNamespace(
            config=dict(
                project_id="project",
                base_url="http://127.0.0.1:18805",
                token_file=str(token),
                evolution={"enabled": True},
            ),
            services=SimpleNamespace(user_id="u", agent_id="a"),
        )
    )
    calls = []

    def call(op, args=None, **kw):
        calls.append((op, args))
        return dict(status="queued", job_id="test")

    b._rpc = call
    cfg = SimpleNamespace(cycles=30, target="IL6", metadata={"mv2_trajectory": {"session_id": "run", "steps": 40}})
    snap = SimpleNamespace(task_id="run", cycle=29)
    await b.checkpoint_distillation(task_id="run", cycle=0, config=cfg, task_dir=tmp_path, snapshot=snap)
    await b.checkpoint_distillation(task_id="run", cycle=4, config=cfg, task_dir=tmp_path, snapshot=snap)
    await b.record_task_distillation(snapshot=snap, config=cfg, task_dir=tmp_path)
    assert [x[0] for x in calls] == [
        "trajectory_schedule",
        "trajectory_schedule",
        "trajectory_close",
        "trajectory_schedule",
    ]
    assert calls[-1][1]["expected_steps"] == 40


@pytest.mark.parametrize("change", ["drop", "reorder", "modify"])
@pytest.mark.parametrize("same_submission", [False, True])
def test_checkpoint_requires_full_immutable_prefix(service, change, same_submission):
    import copy

    before = tree()
    after = copy.deepcopy(before)
    after["id"] = "run@c9"
    after["window"]["cycles"] = [0, 9]
    if change == "drop":
        after["nodes"] = after["nodes"][:1]
    elif change == "reorder":
        after["nodes"][0], after["nodes"][1] = after["nodes"][1], after["nodes"][0]
    else:
        after["nodes"][0]["utility"] = 0.1
    if not same_submission:
        rpc(service, "dream_submit", dict(development=[before]))
    with pytest.raises(ValueError, match="prefix"):
        rpc(service, "dream_submit", dict(development=[before, after] if same_submission else [after]))


def test_checkpoint_allows_prefix_extension_and_late_old_checkpoint(service):
    import copy

    before = tree()
    after = copy.deepcopy(before)
    after["id"] = "run@c9"
    after["nodes"].append(
        dict(
            id="d",
            parent_id="b",
            status="completed",
            utility=0.5,
            cost=1.0,
            observation=dict(sequence="AADD"),
            action={},
        )
    )
    rpc(service, "dream_submit", dict(development=[after]))
    rpc(service, "dream_submit", dict(development=[before]))
    claim = rpc(service, "dream_claim")
    assert len(claim["development"][0]["nodes"]) == 4


def test_claim_response_loss_does_not_claim_another_job(service):
    rpc(service, "dream_submit", dict(development=[tree()]))
    other = tree("other@c4", "other")
    other["target"] = "IL7"  # a different protocol/target key, so it may run in parallel
    rpc(service, "dream_submit", dict(development=[other]))
    first = rpc(service, "dream_claim", {"request_id": "request-1"})
    retry = rpc(service, "dream_claim", {"request_id": "request-1"})
    assert retry == first
    assert len(service.dream.rows("claim")) == 1
    second = rpc(service, "dream_claim", {"request_id": "request-2"})
    assert second["job"]["id"] != first["job"]["id"]


def test_finish_response_loss_is_idempotent_and_rejects_changed_outcome(service):
    rpc(service, "dream_submit", dict(development=[tree()]))
    claim = rpc(service, "dream_claim", {"request_id": "request"})
    outcome = execute(claim, Agent())
    args = dict(job_id=claim["job"]["id"], outcome=outcome)
    first = rpc(service, "dream_finish", args)
    assert rpc(service, "dream_finish", args) == first
    assert len(service.dream.rows("result")) == 1
    assert rpc(service, "dream_claim", {"request_id": "request"}) is None
    with pytest.raises(ValueError, match="different outcome"):
        rpc(service, "dream_finish", dict(job_id=claim["job"]["id"], outcome=dict(status="wait")))


def test_rpc_retry_uses_same_claim_request_after_committed_timeout(service):
    from protea.memory.mv2_dream import retry_rpc

    rpc(service, "dream_submit", dict(development=[tree()]))
    calls = []

    def call(op, args):
        result = rpc(service, op, args)
        calls.append(args.copy())
        if len(calls) == 1:
            raise TimeoutError("response lost after commit")
        return result

    sleeps = []
    result = retry_rpc(SimpleNamespace(_rpc=call), "dream_claim", {"request_id": "lost-response"}, sleep=sleeps.append)
    assert result["job"]
    assert calls == [{"request_id": "lost-response"}] * 2
    assert sleeps == [1]
    assert len(service.dream.rows("claim")) == 1


def test_rpc_retry_does_not_hide_bad_requests():
    from urllib.error import HTTPError

    from protea.memory.mv2_dream import retry_rpc

    def call(*args):
        raise HTTPError("http://localhost/rpc", 400, "bad request", {}, None)

    with pytest.raises(HTTPError):
        retry_rpc(SimpleNamespace(_rpc=call), "dream_claim", {}, sleep=lambda _: pytest.fail("must not retry"))


def test_unavailable_checkpoint_has_durable_health_receipt(monkeypatch, tmp_path):
    import asyncio
    import json

    from protea.integrations.harness import HarnessBackend

    token = tmp_path / "token"
    token.write_text("x" * 48)
    backend = HarnessBackend(
        SimpleNamespace(
            config=dict(
                project_id="project",
                base_url="http://127.0.0.1:18805",
                token_file=str(token),
                evolution={"enabled": True},
            ),
            services=SimpleNamespace(user_id="u", agent_id="a"),
        )
    )
    result = asyncio.run(
        backend.checkpoint_distillation(
            task_id="run", cycle=4, config=SimpleNamespace(cycles=30), task_dir=tmp_path, snapshot=SimpleNamespace()
        )
    )
    assert result["status"] == "unavailable"
    assert json.loads((tmp_path / "protea-mv2-dream-status.json").read_text()) == result
    assert len((tmp_path / "protea-mv2-dream-checkpoints.jsonl").read_text().splitlines()) == 1


def test_staged_dream_skill_hidden_until_result_is_durable(service, monkeypatch):
    from tests.test_replay_discrimination import BranchAgent, winning_inputs

    development, validation = winning_inputs()
    queued = rpc(service, "dream_submit", dict(development=development, validation=validation, budget=7))
    saved = execute(rpc(service, "dream_claim"), BranchAgent())
    args = dict(job_id=queued["job_id"], outcome=saved)
    put = service.dream.put

    def interrupt(kind, ident, value):
        if kind == "result":
            raise OSError("lost before Dream result marker")
        return put(kind, ident, value)

    monkeypatch.setattr(service.dream, "put", interrupt)
    with pytest.raises(OSError, match="before Dream result"):
        rpc(service, "dream_finish", args)
    staged = service.archive.records("agent", "a", "memory")
    assert len(staged) == 1
    assert rpc(service, "memory_records", dict(memory_type="agent_skill")) == []
    assert rpc(service, "memory_get", dict(memory_id=staged[0]["logical_id"])) is None
    service.reopen()
    assert rpc(service, "status")["total_skills"] == 0
    done = rpc(service, "dream_finish", args)
    assert rpc(service, "dream_finish", args) == done
    service.reopen()
    assert rpc(service, "status")["total_skills"] == 1
    assert len(service.archive.records("agent", "a", "memory")) == 1
    assert rpc(service, "memory_get", dict(memory_id=staged[0]["logical_id"])) == staged[0]


def test_old_project_format_rejected_without_creating_skill_rows(tmp_path):
    from protea.storage.mv2 import MV2Archive

    archive = MV2Archive(tmp_path, embedder=Fixture())
    archive.put("agent", "system", "metadata", "project", {"id": "project", "project": "p"}, text="project")
    archive.close()
    with pytest.raises(ValueError, match="Unsupported archive format"):
        LocalService(tmp_path, project="p", user_id="u", agent_id="a", embedder=Fixture())
    archive = MV2Archive(tmp_path, embedder=Fixture())
    try:
        assert archive.stats()["records"] == 1
    finally:
        archive.close()


def test_rpc_retry_bounds_mixed_service_and_connection_failures():
    from protea.client import RPCError
    from protea.memory.mv2_dream import MAX_REJECTED_RESPONSES, retry_rpc

    calls = []

    def call(*args):
        calls.append(args)
        if len(calls) % 2:
            raise RPCError("dream_claim", 503, "blocked")
        raise ConnectionRefusedError("unavailable")

    with pytest.raises((RPCError, ConnectionRefusedError)):
        retry_rpc(SimpleNamespace(_rpc=call), "dream_claim", {}, sleep=lambda _: None)
    assert len(calls) == MAX_REJECTED_RESPONSES
