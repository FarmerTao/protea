import asyncio
from types import SimpleNamespace

import pytest

from protea.integrations.harness import HarnessBackend
from protea.memory.trajectory_dream import NativeAgent
from protea.utils.constants import DREAM_DEFAULT_BUDGET, DREAM_DEFAULT_CANDIDATES, DREAM_DEFAULT_MAX_CALLS
from tests.test_mv2_dream import rpc, tree
from tests.test_mv2_dream import service as service
from tests.test_trajectory import ROOT, mutate, open_session, record

DEFAULTS = dict(budget=DREAM_DEFAULT_BUDGET, candidates=DREAM_DEFAULT_CANDIDATES, max_calls=DREAM_DEFAULT_MAX_CALLS)
OVERRIDE = dict(budget=3, candidates=1, max_calls=11)


@pytest.mark.parametrize("entry", ["dream_submit", "trajectory_submit", "trajectory_schedule"])
@pytest.mark.parametrize("explicit", [False, True])
def test_effective_job_budgets_across_entrypoints(service, entry, explicit):
    options = OVERRIDE if explicit else {}
    expected = OVERRIDE if explicit else DEFAULTS
    if entry == "dream_submit":
        args = dict(development=[tree()], **options)
    else:
        open_session(service)
        record(service, [ROOT], mutate(ROOT, 1, "W"), 8.0, step_key="one")
        args = dict(session_id="s1", **options)
        if entry == "trajectory_schedule":
            args.update(min_new_steps=1, interval_seconds=100)
    result = rpc(service, entry, args)
    assert result["status"] == "queued"
    job = service.dream.get("job", result["job_id"])
    assert {k: job[k] for k in DEFAULTS} == expected
    # The persisted policy must have the same effective values, not just the submit method.
    if entry == "trajectory_schedule":
        admission = service.trajectory._get("trajectory_admission", result["job_id"])
        assert {k: admission["policy"][k] for k in DEFAULTS} == expected


@pytest.mark.parametrize("explicit", [False, True])
def test_harness_passes_shared_defaults_or_explicit_overrides(tmp_path, explicit):
    backend = object.__new__(HarnessBackend)
    policy = {"enabled": True}
    if explicit:
        policy.update({"checkpoint_" + k: v for k, v in OVERRIDE.items()})
    backend.settings = {"evolution": policy}
    calls = []

    def call(op, args):
        calls.append((op, args))
        return {"status": "waiting"}

    backend._rpc = call
    cfg = SimpleNamespace(metadata={"mv2_trajectory": {"session_id": "s", "steps": 1}})
    asyncio.run(
        backend.checkpoint_distillation(
            task_id="s", cycle=0, config=cfg, task_dir=tmp_path, snapshot=None, is_final=False
        )
    )
    assert calls[0][0] == "trajectory_schedule"
    assert {k: calls[0][1][k] for k in DEFAULTS} == (OVERRIDE if explicit else DEFAULTS)


def test_native_agent_call_limit_default_and_override(tmp_path):
    for kwargs, expected in [({}, DREAM_DEFAULT_MAX_CALLS), ({"max_calls": 11}, 11)]:
        agent = NativeAgent(tmp_path / "receipt.jsonl", **kwargs)
        try:
            assert agent.max_calls == expected
        finally:
            agent.loop.close()
