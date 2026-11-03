import asyncio
import json

import pytest

from protein_memory.memory.cluster_worker import run_once


class Backend:
    def __init__(self):
        self.calls = []
        self.checkpoint = True
        self.fail = False
        self.skills = True

    def _rpc(self, op):
        if op == "dream_status":
            return [dict(target="IL6", protocol="p")] if self.checkpoint else []
        if op == "case_catalog":
            return [dict(id=str(i), target="IL6", protocol="p", case_kind="protein_design") for i in range(10)]
        raise AssertionError(op)

    async def consolidate(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("tool unavailable")
        return dict(published=[dict(id="skill-1")] if self.skills else [], clustering={})


def test_checkpoint_trigger_bounded_cohort_and_no_duplicate_paid_work(tmp_path):
    b = Backend()
    b.checkpoint = False
    assert asyncio.run(run_once(b, tmp_path))["status"] == "waiting_for_checkpoint"
    b.checkpoint = True
    first = asyncio.run(run_once(b, tmp_path))
    second = asyncio.run(run_once(b, tmp_path))
    assert len(first["case_ids"]) == 8 and len(second["case_ids"]) == 2
    assert not set(first["case_ids"]) & set(second["case_ids"])
    assert first["published_skill_ids"] == ["skill-1"]
    assert asyncio.run(run_once(b, tmp_path))["status"] == "waiting_for_cases"
    assert len(b.calls) == 2


def test_failures_are_durable_and_not_blindly_retried(tmp_path):
    b = Backend()
    b.fail = True
    with pytest.raises(RuntimeError, match="tool unavailable"):
        asyncio.run(run_once(b, tmp_path))
    row = json.loads(next(tmp_path.glob("batch-*.json")).read_text())
    assert row["status"] == "failed"
    with pytest.raises(RuntimeError, match="interrupted/failed"):
        asyncio.run(run_once(b, tmp_path))
    assert len(b.calls) == 1


def test_no_skill_is_explicit_not_reported_as_success(tmp_path):
    b = Backend()
    b.skills = False
    assert asyncio.run(run_once(b, tmp_path))["status"] == "no_skill"
