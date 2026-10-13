"""Append-only benchmark telemetry at explicit, named observation boundaries."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from pathlib import Path


class RunLedger:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.started = time.monotonic()
        self.lock = threading.Lock()
        self.counter = 0

    def emit(self, event, **fields):
        with self.lock:
            self.counter += 1
            row = {
                "event_id": self.counter,
                "event": event,
                "elapsed_seconds": time.monotonic() - self.started,
                **fields,
            }
            with self.path.open("a") as file:
                file.write(json.dumps(row, allow_nan=False, ensure_ascii=False) + "\n")
            return row["event_id"]


class FoldMeter:
    """Count candidate submissions including host retries, not hidden kernel calls.

    Backend-internal retries, multi-seed/ensemble work and cache hits can make
    submission count differ from executed model evaluations. Keep this distinction.
    """

    def __init__(self, predictor, ledger, cycle):
        self._predictor, self._ledger, self._cycle = predictor, ledger, cycle

    def __getattr__(self, name):
        return getattr(self._predictor, name)

    def predict_batch(self, sequences_list, *args, **kwargs):
        digest = hashlib.sha256(json.dumps(sequences_list, sort_keys=True, default=str).encode()).hexdigest()
        dry_run = bool(kwargs.get("dry_run", False))
        started = time.monotonic()
        call = self._ledger.emit(
            "fold_submission",
            cycle=self._cycle(),
            candidates=len(sequences_list),
            input_sha256=digest,
            dry_run=dry_run,
            boundary="host_predict_batch",
            executed_model_calls=None,
        )
        try:
            results = self._predictor.predict_batch(sequences_list, *args, **kwargs)
        except BaseException as exc:
            self._ledger.emit(
                "fold_return",
                submission_id=call,
                status="exception",
                exception_type=type(exc).__name__,
                seconds=time.monotonic() - started,
            )
            raise
        self._ledger.emit(
            "fold_return",
            submission_id=call,
            status="returned",
            successful=sum(getattr(r, "success", None) is True for r in results),
            returned=len(results),
            seconds=time.monotonic() - started,
        )
        return results


class HostTokenHandler(logging.Handler):
    """Capture only host's structured numeric usage messages; do not log prompts/keys.

    Missing host reports remain unknown. These are reported tokens, not total
    provider-billed usage: failed requests and EverOS server calls may be absent.
    """

    pattern = re.compile(r"^LLM\[([^\]\n]+)\] in=(\d+) out=(\d+) cache_read=(\d+) cache_write=(\d+) hit=")

    def __init__(self, ledger):
        super().__init__(logging.INFO)
        self.ledger = ledger

    def emit(self, record):
        match = self.pattern.match(record.getMessage())
        if match:
            agent, incoming, outgoing, cache_read, cache_write = match.groups()
            self.ledger.emit(
                "reported_llm_usage",
                agent=agent,
                input_tokens=int(incoming),
                output_tokens=int(outgoing),
                cache_read_tokens=int(cache_read),
                cache_write_tokens=int(cache_write),
                coverage="host_report_only",
            )


def summarize(path):
    rows = [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
    starts = {r["event_id"]: r for r in rows if r["event"] == "fold_submission" and not r["dry_run"]}
    returns = {r["submission_id"]: r for r in rows if r["event"] == "fold_return"}
    usage = [r for r in rows if r["event"] == "reported_llm_usage"]
    terminal = [r for r in rows if r["event"] == "run_end"]
    return {
        "candidate_submissions": sum(r["candidates"] for r in starts.values()),
        "batch_submissions": len(starts),
        "submission_exceptions": sum(returns.get(i, {}).get("status") == "exception" for i in starts),
        "unfinished_submissions": sum(i not in returns for i in starts),
        "executed_model_calls": None,
        "reported_llm_tokens": sum(r["input_tokens"] + r["output_tokens"] for r in usage) if usage else None,
        "llm_usage_complete": False,
        "wall_seconds": terminal[-1]["elapsed_seconds"] if terminal else None,
        "status": terminal[-1]["status"] if terminal else "incomplete",
        "note": "Submission counts are not GPU evaluations; missing usage is unknown, never zero.",
    }
