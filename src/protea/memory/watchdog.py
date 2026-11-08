"""Bounded wait and automatic stall forensics dumper.

When a stage exceeds its timeout, captures all Python thread stacks, active
asyncio task stacks, subprocess state, and in-flight request metadata into
a timestamped directory. Async deadlines cancel unfinished tasks; synchronous
monitoring preserves a body that finishes successfully.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path


class StallTimeoutError(TimeoutError):
    def __init__(self, stage: str, timeout: float, evidence_dir: Path):
        self.stage = stage
        self.timeout = timeout
        self.evidence_dir = evidence_dir
        super().__init__(f"Stage {stage} stalled after {timeout}s; forensics saved to {evidence_dir}")


def dump_stall_forensics(
    root: Path,
    *,
    stage: str,
    timeout: float,
    elapsed: float,
    flight_info: dict | None = None,
    child_pids: list[int] | None = None,
) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{uuid.uuid4().hex[:10]}"
    out = Path(root) / f"stall-evidence-{stamp}"
    out.mkdir(parents=True, exist_ok=True, mode=0o700)

    # 1. Python thread stacks + asyncio task stacks
    lines = [f"=== STALL FORENSICS: stage={stage} elapsed={elapsed:.3f}s timeout={timeout}s ===\n"]
    frames = sys._current_frames()
    by_ident = {t.ident: t.name for t in threading.enumerate()}
    for ident, frame in frames.items():
        name = by_ident.get(ident, "unknown")
        lines.append(f"\n--- Thread {name} (ident={ident}) ---\n")
        lines.extend(traceback.format_stack(frame))

    try:
        tasks = asyncio.all_tasks()
    except RuntimeError:
        tasks = set()
    if tasks:
        lines.append("\n=== ASYNCIO TASKS ===\n")
        for task in tasks:
            lines.append(f"\n--- Task {task.get_name()} (done={task.done()}) ---\n")
            for frame in task.get_stack():
                lines.extend(traceback.format_stack(frame, limit=1))

    (out / "python_stacks.txt").write_text("".join(lines), encoding="utf-8")

    # 2. Subprocess states
    proc_lines = []
    for pid in child_pids or []:
        proc_lines.append(f"=== PID {pid} ===\n")
        proc_stack = Path(f"/proc/{pid}/stack")
        if proc_stack.is_file():
            try:
                proc_lines.append(proc_stack.read_text(errors="replace"))
            except OSError as exc:
                proc_lines.append(f"/proc/{pid}/stack error: {exc}\n")
        try:
            res = subprocess.run(["lsof", "-p", str(pid)], capture_output=True, text=True, timeout=3, check=False)
            proc_lines.append(res.stdout or res.stderr)
        except Exception as exc:
            proc_lines.append(f"lsof error: {exc}\n")
    if proc_lines:
        (out / "subprocesses.txt").write_text("".join(proc_lines), encoding="utf-8")

    # 3. In-flight IPC / request ledger
    meta = dict(
        stage=stage,
        timeout=timeout,
        elapsed_seconds=round(elapsed, 4),
        pid=os.getpid(),
        timestamp=time.time(),
        flight_info=flight_info or {},
        child_pids=list(child_pids or []),
    )
    (out / "inflight.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return out


class StallWatchdog:
    """Monitor synchronous work without discarding a completed result."""

    def __init__(
        self,
        evidence_root: Path | str,
        *,
        stage: str,
        timeout: float,
        poll_interval: float = 0.2,
        flight_info: dict | None = None,
        child_pids: list[int] | None = None,
    ):
        self.evidence_root = Path(evidence_root)
        self.stage = stage
        self.timeout = float(timeout)
        self.poll_interval = min(float(poll_interval), max(0.02, self.timeout / 4))
        self.flight_info = flight_info
        self.child_pids = child_pids
        self._last_progress = time.monotonic()
        self._stop = threading.Event()
        self._stalled_dir: Path | None = None
        self._thread: threading.Thread | None = None

    def _watch(self):
        while not self._stop.wait(self.poll_interval):
            elapsed = time.monotonic() - self._last_progress
            if elapsed >= self.timeout:
                self._stalled_dir = dump_stall_forensics(
                    self.evidence_root,
                    stage=self.stage,
                    timeout=self.timeout,
                    elapsed=elapsed,
                    flight_info=self.flight_info,
                    child_pids=self.child_pids,
                )
                return

    def __enter__(self):
        self._last_progress = time.monotonic()
        self._thread = threading.Thread(target=self._watch, name=f"watchdog-{self.stage}", daemon=True)
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
        return False


async def run_with_watchdog(awaitable, root, *, stage, timeout, flight_info=None, child_pids=None):
    """Bound an async stage and capture live wait stacks before cancellation.

    This is a total stage deadline, not a claim that a model was idle. It does
    not retry a request with an unknown outcome. The thread monitor also leaves
    evidence if the event loop itself stops servicing timers.
    """
    if timeout <= 0:
        return await awaitable
    started = time.monotonic()
    task = asyncio.ensure_future(awaitable)
    monitor = StallWatchdog(root, stage=stage, timeout=timeout, flight_info=flight_info, child_pids=child_pids)
    monitor.__enter__()
    try:
        done, _ = await asyncio.wait({task}, timeout=timeout)
        if task in done:
            return task.result()
        # Run on the owner loop while the awaited task still exists. This
        # captures asyncio stacks that a watchdog thread cannot enumerate.
        monitor._stop.set()
        if monitor._thread is not None:
            await asyncio.to_thread(monitor._thread.join)
        evidence = monitor._stalled_dir or dump_stall_forensics(
            Path(root),
            stage=stage,
            timeout=timeout,
            elapsed=time.monotonic() - started,
            flight_info=flight_info,
            child_pids=child_pids,
        )
        if monitor._stalled_dir is not None:
            with (evidence / "python_stacks.txt").open("a", encoding="utf-8") as stream:
                stream.write("\n=== ASYNCIO TASKS ===\n")
                for pending in asyncio.all_tasks():
                    stream.write(f"\n--- Task {pending.get_name()} (done={pending.done()}) ---\n")
                    for frame in pending.get_stack():
                        stream.write("".join(traceback.format_stack(frame, limit=1)))
        task.cancel()
        await asyncio.wait({task}, timeout=1.0)
        if task.done():
            if not task.cancelled():
                return task.result()
        else:
            task.add_done_callback(lambda future: None if future.cancelled() else future.exception())
        raise StallTimeoutError(stage, timeout, evidence)
    except asyncio.CancelledError:
        task.cancel()
        raise
    finally:
        monitor._stop.set()
        if monitor._thread is not None:
            await asyncio.to_thread(monitor._thread.join, 2.0)
