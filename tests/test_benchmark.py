import argparse
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest


def test_harness_import_preserves_case_without_inventing_labels(tmp_path):
    case = {"identity": {"target": "T1"}, "outcome": {"binding": None}, "evidence": {"file": "result.json"}}
    event = {"id": "e1", "scope": "p1", "available_at": "2025-01-01T00:00:00Z", "source": "run:1", "case": case}
    source = tmp_path / "events.jsonl"
    source.write_text(json.dumps(event) + "\n")
    output = tmp_path / "imported"
    script = Path(__file__).parents[1] / "benchmarks/import_harness.py"
    result = subprocess.run(
        [sys.executable, str(script), "--input", str(source), "--out", str(output)], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    record = json.loads((output / "corpus.jsonl").read_text())
    assert record["record"]["metadata"]["design_case"] == case
    with pytest.raises(ValueError, match="No reviewed queries"):
        load_script("run").load_dataset(output)


def load_script(name):
    path = Path(__file__).parents[1] / "benchmarks" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"benchmark_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_dataset_reproducible_and_gold_visible(tmp_path):
    prepare, runner = load_script("prepare"), load_script("run")
    a = prepare.generate(tmp_path / "a")
    b = prepare.generate(tmp_path / "b")
    assert a == b
    manifest, docs, queries = runner.load_dataset(tmp_path / "a")
    assert len(docs) == 192 and len(queries) == 264
    assert sum(q["track"] == "text" for q in queries) == 240
    assert sum(q["track"] == "sequence" for q in queries) == 24


def test_dataset_hash_tampering_rejected(tmp_path):
    load_script("prepare").generate(tmp_path)
    with (tmp_path / "queries.jsonl").open("a") as file:
        file.write("{}\n")
    with pytest.raises(ValueError, match="Checksum"):
        load_script("run").load_dataset(tmp_path)


def test_future_gold_is_rejected_even_with_updated_hash(tmp_path):
    load_script("prepare").generate(tmp_path)
    path = tmp_path / "queries.jsonl"
    rows = [json.loads(s) for s in path.read_text().splitlines()]
    rows[0]["as_of"] = "2000-01-01T00:00:00Z"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    manifest["files"]["queries.jsonl"] = hashlib.sha256(path.read_bytes()).hexdigest()
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="not visible"):
        load_script("run").load_dataset(tmp_path)


def test_metrics_and_empty_queries_are_separate():
    runner = load_script("run")
    docs = {key: {"scope": "a", "available_at": "2025-01-01T00:00:00Z"} for key in ("a", "b", "c")}
    q = {"scope": "a", "as_of": "2025-01-02T00:00:00Z", "relevant_ids": ["a", "b"]}
    result = runner.score_query(q, [{"source_id": "c"}, {"source_id": "a"}], docs)
    assert result["recall"] == result["precision"] == result["mrr"] == 0.5
    assert result["all_evidence"] == 0 and result["empty_result_correct"] is None
    q["relevant_ids"] = []
    result = runner.score_query(q, [], docs)
    assert result["recall"] is None and result["empty_result_correct"] == 1


def test_runner_output_and_refuses_overwrite(tmp_path):
    load_script("prepare").generate(tmp_path / "data")
    args = argparse.Namespace(
        data=tmp_path / "data",
        out=tmp_path / "out",
        split="test",
        track="text",
        limit=5,
        backends=["none", "text"],
        top_k=5,
        context_bytes=12000,
    )
    runner = load_script("run")
    assert runner.run(args) == 0
    summary = json.loads((args.out / "summary.json").read_text())
    assert summary["summary"]["none"]["recall_macro"] == 0
    assert summary["summary"]["text"]["errors"] == 0
    assert len((args.out / "results.jsonl").read_text().splitlines()) == 10
    with pytest.raises(ValueError, match="already exists"):
        runner.run(args)


def test_missing_optional_backend_fails_visibly(tmp_path):
    load_script("prepare").generate(tmp_path / "data")
    args = argparse.Namespace(
        data=tmp_path / "data",
        out=tmp_path / "out",
        split="test",
        track="sequence",
        limit=1,
        backends=["sequence"],
        top_k=5,
        context_bytes=12000,
    )
    # Fixture contains no precomputed vectors and this process has no configured ESM.
    with pytest.MonkeyPatch.context() as patch:
        patch.delenv("PROTEIN_MEMORY_ESM_MODEL", raising=False)
        assert load_script("run").run(args) == 1
    summary = json.loads((args.out / "summary.json").read_text())
    assert summary["summary"]["sequence"]["errors"] == 1
