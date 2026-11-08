from protea.memory.mv2_dream import execute
from tests.test_mv2_dream import Agent, rpc, service  # noqa: F401
from tests.test_trajectory import ROOT, mutate, open_session, record


def add(s, index=1):
    return record(s, [ROOT], mutate(ROOT, index, "W"), 8.0, step_key=f"step-{index}")


def schedule(s, **kwargs):
    return rpc(s, "trajectory_schedule", dict(session_id="s1", min_new_steps=2, interval_seconds=100, **kwargs))


def finish(s):
    claim = rpc(s, "dream_claim", {"request_id": "claim-one"})

    class NoTriggerAgent(Agent):
        def ask(self, phase, *args, **kwargs):
            assert phase != "dream_trigger"
            return super().ask(phase, *args, **kwargs)

    outcome = execute(claim, NoTriggerAgent())
    result = rpc(s, "dream_finish", dict(job_id=claim["job"]["id"], outcome=outcome))
    assert result["status"] == "completed"
    assert rpc(s, "dream_verify", dict(job_id=claim["job"]["id"]))["ok"]


def test_count_dedup_replay_and_final(service):  # noqa: F811
    open_session(service)
    assert schedule(service)["reason"] == "no_new_evidence"
    add(service)
    assert schedule(service)["status"] == "waiting"
    add(service, 2)
    queued = schedule(service)
    assert queued["trigger_reason"] == "new_evidence"
    assert schedule(service)["reason"] == "scope_job_in_flight"
    finish(service)
    assert schedule(service)["reason"] == "no_new_evidence"
    add(service, 3)
    rpc(service, "trajectory_close", {"session_id": "s1"})
    assert schedule(service)["trigger_reason"] == "task_end"
    assert schedule(service)["reason"] == "scope_job_in_flight"


def test_timer_without_new_event_and_policy_survives_object_restart(service, monkeypatch):  # noqa: F811
    import protea.memory.trajectory as module
    from protea.memory.trajectory import TrajectoryStore

    monkeypatch.setattr(module.time, "time", lambda: 1000)
    open_session(service)
    add(service)
    assert schedule(service)["status"] == "waiting"
    service.trajectory = TrajectoryStore(service.archive, service.project, service.identities["agent"], service.dream)
    monkeypatch.setattr(module.time, "time", lambda: 1101)
    rows = rpc(service, "trajectory_tick", {})
    assert rows[0]["trigger_reason"] == "interval"
    assert rpc(service, "trajectory_tick", {})[0]["reason"] == "scope_job_in_flight"


def test_empty_final_does_not_call_model_and_failed_job_blocks(service):  # noqa: F811
    open_session(service)
    add(service)
    add(service, 2)
    schedule(service)
    claim = rpc(service, "dream_claim", {"request_id": "failed-claim"})
    rpc(
        service,
        "dream_finish",
        dict(job_id=claim["job"]["id"], outcome={"status": "failed", "error": "ambiguous timeout"}),
    )
    add(service, 3)
    assert schedule(service)["reason"] == "failed_job_requires_diagnosis"


def test_final_with_no_new_evidence_submits_once(service):  # noqa: F811
    open_session(service)
    add(service)
    add(service, 2)
    schedule(service)
    finish(service)
    rpc(service, "trajectory_close", {"session_id": "s1"})
    result = schedule(service)
    assert result["trigger_reason"] == "task_end"
    job = service.dream.get("job", result["job_id"])
    assert any(service.dream.get("tree", i)["tree"]["window"]["phase"] == "final" for i in job["tree_ids"])
    claim = rpc(service, "dream_claim", {"request_id": "final-claim"})
    rpc(service, "dream_finish", dict(job_id=claim["job"]["id"], outcome=execute(claim, Agent())))
    assert schedule(service)["reason"] == "no_new_evidence"
    assert len(rpc(service, "dream_status")) == 2


def test_harness_uses_evidence_scheduler_each_cycle_and_closes_final(tmp_path):
    import asyncio
    from types import SimpleNamespace

    from protea.integrations.harness import HarnessBackend

    backend = object.__new__(HarnessBackend)
    backend.settings = {"evolution": {"enabled": True, "min_new_steps": 7, "interval_seconds": 90}}
    calls = []

    def call(operation, args):
        calls.append((operation, args))
        return {"status": "waiting"}

    backend._rpc = call
    cfg = SimpleNamespace(metadata={"mv2_trajectory": {"session_id": "s", "steps": 3}})
    for final in (False, True):
        asyncio.run(
            backend.checkpoint_distillation(
                task_id="s", cycle=0, config=cfg, task_dir=tmp_path, snapshot=None, is_final=final
            )
        )
    assert [x[0] for x in calls] == ["trajectory_schedule", "trajectory_close", "trajectory_schedule"]
    assert calls[0][1]["min_new_steps"] == 7
    assert calls[0][1]["interval_seconds"] == 90


def test_delivered_timeout_only_schedules_distinct_evidence(service):  # noqa: F811
    open_session(service)
    add(service)
    add(service, 2)
    first = schedule(service)
    rpc(service, "dream_claim", {"request_id": "timed-out"})
    rpc(service, "dream_finish", dict(job_id=first["job_id"], outcome=dict(status="failed", error_type="TimeoutError")))
    assert schedule(service)["reason"] == "timeout_awaiting_new_evidence"
    add(service, 3)
    assert schedule(service)["status"] == "waiting"
    add(service, 4)
    second = schedule(service)
    assert second["status"] == "queued"
    assert second["job_id"] != first["job_id"]
    assert rpc(service, "dream_claim", {"request_id": "next-checkpoint"})["job"]["id"] == second["job_id"]
    rpc(
        service, "dream_finish", dict(job_id=second["job_id"], outcome=dict(status="failed", error_type="TimeoutError"))
    )
    rpc(service, "trajectory_close", {"session_id": "s1"})
    assert schedule(service)["reason"] == "timeout_awaiting_new_evidence"
    assert len(rpc(service, "dream_status")) == 2
