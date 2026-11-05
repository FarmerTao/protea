import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.test_dream_scheduling import add, open_session, schedule
from tests.test_mv2_dream import rpc
from tests.test_mv2_dream import service as _service

service = _service


def test_dream_abandon_unblocks_only_new_evidence(service):
    open_session(service)
    add(service)
    add(service, 2)
    job = schedule(service)["job_id"]
    rpc(service, "dream_claim", {"request_id": "failed"})
    rpc(service, "dream_finish", dict(job_id=job, outcome={"status": "failed", "error": "timeout"}))
    assert schedule(service)["status"] == "blocked"
    with pytest.raises(ValueError):
        rpc(service, "dream_abandon", dict(job_id=job, reason=""))
    ack = rpc(service, "dream_abandon", dict(job_id=job, reason="Reviewed ambiguous call; do not retry"))
    assert rpc(service, "dream_abandon", dict(job_id=job, reason=ack["reason"])) == ack
    assert service.dream.get("result", job)["status"] == "failed"
    assert schedule(service)["reason"] == "no_new_evidence"
    add(service, 3)
    add(service, 4)
    new = schedule(service)
    assert new["status"] == "queued" and new["job_id"] != job


@pytest.mark.parametrize(
    "operation",
    ["rebuild_structure_view"],
)
def test_slow_operation_does_not_block_status(service, monkeypatch, operation):
    started = threading.Event()
    release = threading.Event()

    def slow(**args):
        started.set()
        assert release.wait(3)
        return {"id": "x"}

    monkeypatch.setattr(service.memories["agent"], operation, slow)
    with ThreadPoolExecutor(max_workers=2) as pool:
        future = pool.submit(rpc, service, operation, {})
        assert started.wait(1)
        try:
            assert pool.submit(rpc, service, "status").result(timeout=1)["write_blocked"] is False
        finally:
            release.set()
        future.result()


def test_abandon_rejects_active_dream_and_final_empty_stays_idle(service):
    open_session(service)
    rpc(service, "trajectory_close", {"session_id": "s1"})
    assert schedule(service)["reason"] == "no_new_evidence"
    with pytest.raises(ValueError):
        rpc(service, "dream_abandon", dict(job_id="missing", reason="test"))
