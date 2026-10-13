import json
import logging
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from protein_memory.design_telemetry import FoldMeter, HostTokenHandler, RunLedger, summarize


def test_failed_submission_and_retry_both_count(tmp_path):
    class Predictor:
        calls = 0

        def predict_batch(self, inputs, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("backend failed")
            return [SimpleNamespace(success=True) for _ in inputs]

    ledger = RunLedger(tmp_path / "ledger.jsonl")
    meter = FoldMeter(Predictor(), ledger, lambda: 0)
    with pytest.raises(RuntimeError):
        meter.predict_batch([{"H": "AAA"}])
    meter.predict_batch([{"H": "AAA"}])
    ledger.emit("run_end", status="host_returned")
    report = summarize(ledger.path)
    assert report["candidate_submissions"] == 2
    assert report["submission_exceptions"] == 1
    assert report["executed_model_calls"] is None
    assert report["reported_llm_tokens"] is None
    assert report["wall_seconds"] >= 0


def test_logging_uses_only_numeric_usage_and_separates_cache(tmp_path):
    ledger = RunLedger(tmp_path / "ledger")
    handler = HostTokenHandler(ledger)
    for message in ["unrelated secret text", "LLM[Design] in=100 out=20 cache_read=80 cache_write=0 hit=80.0%"]:
        handler.handle(logging.LogRecord("test", logging.INFO, "", 0, message, (), None))
    report = summarize(ledger.path)
    assert report["reported_llm_tokens"] == 120  # Cache reads are included in input, not added twice.
    assert report["llm_usage_complete"] is False
    assert "secret" not in ledger.path.read_text()
    assert report["wall_seconds"] is None


def test_concurrent_events_have_unique_ids_and_no_partial_lines(tmp_path):
    ledger = RunLedger(tmp_path / "ledger")
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda x: ledger.emit("test", value=x), range(80)))
    rows = [json.loads(line) for line in ledger.path.read_text().splitlines()]
    assert [r["event_id"] for r in rows] == list(range(1, 81))


def test_unfinished_submission_is_visible_and_dryrun_excluded(tmp_path):
    ledger = RunLedger(tmp_path / "ledger")
    ledger.emit("fold_submission", candidates=5, dry_run=True)
    ledger.emit("fold_submission", candidates=2, dry_run=False)
    report = summarize(ledger.path)
    assert report["unfinished_submissions"] == 1
    assert report["candidate_submissions"] == 2
    assert report["status"] == "incomplete"
