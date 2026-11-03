import asyncio
import json
from pathlib import Path

from protein_memory.memory.distillation import work_pass
from protein_memory.memory.worker import learning_worker


def test_empty_queue():
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        assert work_pass(Path(d)) == []


def test_lifecycle_lock_and_shutdown(tmp_path):
    async def check():
        calls = []

        def process(base, **kwargs):
            calls.append(base)
            assert kwargs["model_loop"].is_running()
            return []

        async with learning_worker(tmp_path, interval=0.01, pass_fn=process):
            await asyncio.sleep(0.04)
            count = len(calls)
            assert count > 0
            async with learning_worker(
                tmp_path, interval=0.01, pass_fn=lambda *a, **k: (_ for _ in ()).throw(AssertionError("duplicate"))
            ):
                await asyncio.sleep(0.02)
            p = Path(str(tmp_path / ".system/protein/evidence.sqlite3") + ".distillation") / "worker.json"
            assert json.loads(p.read_text())["status"] == "running"
        assert json.loads(p.read_text())["status"] == "stopped"
        count = len(calls)
        await asyncio.sleep(0.03)
        assert len(calls) == count

    asyncio.run(check())
