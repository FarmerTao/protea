import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests.evidence_fixtures import rpc
from tests.evidence_fixtures import service as _service

service = _service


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
