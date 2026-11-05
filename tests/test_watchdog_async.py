import asyncio
import json
import time

import pytest

from protein_memory.memory.watchdog import StallTimeoutError, run_with_watchdog


def test_async_deadline_captures_live_stack_and_cancels_without_retry(tmp_path):
    state = {"calls": 0, "cancelled": False}

    async def stuck_provider():
        state["calls"] += 1
        try:
            await asyncio.Event().wait()
        finally:
            state["cancelled"] = True

    async def run():
        with pytest.raises(StallTimeoutError) as error:
            await run_with_watchdog(stuck_provider(), tmp_path, stage="provider_call", timeout=0.1)
        path = error.value.evidence_dir
        assert "stuck_provider" in (path / "python_stacks.txt").read_text()
        assert "ASYNCIO TASKS" in (path / "python_stacks.txt").read_text()
        assert json.loads((path / "inflight.json").read_text())["stage"] == "provider_call"

    started = time.monotonic()
    asyncio.run(run())
    assert time.monotonic() - started < 3
    assert state == {"calls": 1, "cancelled": True}


def test_completed_stage_returns_value(tmp_path):
    async def complete():
        return "result"

    assert asyncio.run(run_with_watchdog(complete(), tmp_path, stage="context", timeout=1)) == "result"
    assert not list(tmp_path.glob("stall-evidence-*"))
