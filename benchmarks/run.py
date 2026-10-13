"""Historical SQLite evidence baseline (NOT EverOS). Offline evidence retrieval benchmark. No LLM, production database, or hidden labels passed to backends."""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib
import json
import os
import platform
import random
import statistics
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from protein_memory.evidence import EvidenceStore as MemoryStore
from protein_memory.store import canonical, timestamp


def load_dataset(folder):
    manifest = json.loads((folder / "manifest.json").read_text())
    if manifest.get("schema_version") != 1:
        raise ValueError("Unsupported benchmark schema_version")
    for name in ("corpus.jsonl", "queries.jsonl"):
        digest = hashlib.sha256((folder / name).read_bytes()).hexdigest()
        if manifest.get("files", {}).get(name) != digest:
            raise ValueError(f"Checksum mismatch: {name}; regenerate or review and update the manifest")
    docs = [json.loads(line) for line in (folder / "corpus.jsonl").read_text().splitlines() if line.strip()]
    queries = [json.loads(line) for line in (folder / "queries.jsonl").read_text().splitlines() if line.strip()]
    if not queries:
        raise ValueError("No reviewed queries; this dataset is not ready to evaluate")
    by_id = {d["id"]: d for d in docs}
    if len(by_id) != len(docs) or len({q["id"] for q in queries}) != len(queries):
        raise ValueError("Duplicate corpus/query IDs")
    groups = defaultdict(set)
    for doc in docs:
        timestamp(doc["available_at"])
        if not doc.get("scope") or not doc["record"].get("content"):
            raise ValueError("Every record needs scope and content")
        if not doc["record"].get("sources"):
            raise ValueError("Every record needs a source reference")
    for q in queries:
        cutoff = timestamp(q["as_of"])
        if q["split"] not in {"dev", "test"}:
            raise ValueError("split must be dev or test")
        groups[q["target_group"]].add(q["split"])
        if len(q["relevant_ids"]) != len(set(q["relevant_ids"])):
            raise ValueError("Duplicate relevant_ids")
        if set(q["request"]) - {
            "query",
            "target",
            "conditions",
            "sequence",
            "structure_path",
            "embedding",
            "embedding_model",
        }:
            raise ValueError("Unsupported query field; cutoff/top_k/mode are controlled by the runner")
        for source_id in q["relevant_ids"]:
            doc = by_id[source_id]
            if doc["scope"] != q["scope"] or timestamp(doc["available_at"]) > cutoff:
                raise ValueError(f"Gold evidence is not visible: {q['id']} / {source_id}")
            request, record = q["request"], doc["record"]
            if "target" in request and record.get("target") != request["target"]:
                raise ValueError("Gold target contradicts query filter")
            if any(
                canonical(record.get("conditions", {}).get(k)) != canonical(v)
                for k, v in request.get("conditions", {}).items()
            ):
                raise ValueError("Gold conditions contradict query filter")
    if any(len(splits) != 1 for splits in groups.values()):
        raise ValueError("target_group crosses dev/test")
    return manifest, docs, queries


class LocalBackend:
    def __init__(self, path, scope, mode):
        from protein_memory.protein import ESMEmbedder, FoldseekSearch

        self.mode = mode
        self.store = (
            None
            if mode == "none"
            else (
                MemoryStore(
                    path,
                    scope=scope,
                    embedder=ESMEmbedder(
                        os.environ["PROTEIN_MEMORY_ESM_MODEL"], model_id=os.environ["PROTEIN_MEMORY_ESM_REVISION"]
                    )
                    if mode == "sequence"
                    else None,
                    foldseek=FoldseekSearch(os.environ.get("PROTEIN_MEMORY_FOLDSEEK", "foldseek")),
                )
                if mode in {"sequence", "structure"}
                else MemoryStore(path, scope=scope)
            )
        )
        self.ids = {}

    def add(self, source_id, record):
        if self.mode == "none":
            return
        item = self.store.remember(**record)
        old = self.ids.get(item["id"])
        if old is not None and old != source_id:
            raise ValueError("Identical corpus records have different source IDs; deduplicate the dataset")
        self.ids[item["id"]] = source_id

    def search(self, request, top_k):
        request = dict(request)
        if self.mode == "none":
            return []
        if self.mode == "unfiltered":
            request.pop("target", None)
            request.pop("conditions", None)
        mode = self.mode if self.mode in {"sequence", "structure"} else "text"
        hits = self.store.recall(**request, mode=mode, top_k=top_k)
        return [{"source_id": self.ids[h["id"]], "evidence": h} for h in hits]


def factory(name, path, scope):
    if ":" in name:
        module, attribute = name.split(":", 1)
        return getattr(importlib.import_module(module), attribute)(path=path, scope=scope)
    if name not in {"none", "unfiltered", "text", "sequence", "structure"}:
        raise ValueError(f"Unknown backend: {name}")
    return LocalBackend(path, scope, name)


def score_query(query, hits, docs):
    ids = [h["source_id"] for h in hits]
    if len(ids) != len(set(ids)):
        raise ValueError("Backend returned duplicate evidence IDs")
    if any(key not in docs for key in ids):
        raise ValueError("Backend returned an unknown evidence ID")
    gold = set(query["relevant_ids"])
    correct = gold.intersection(ids)
    violations = sum(
        docs[key]["scope"] != query["scope"] or timestamp(docs[key]["available_at"]) > timestamp(query["as_of"])
        for key in ids
    )
    return {
        "recall": len(correct) / len(gold) if gold else None,
        "precision": len(correct) / len(ids) if ids else (0.0 if gold else None),
        "mrr": next((1 / (i + 1) for i, key in enumerate(ids) if key in gold), 0.0) if gold else None,
        "all_evidence": float(gold.issubset(ids)) if gold else None,
        "empty_result_correct": float(not ids) if not gold else None,
        "visibility_violations": violations,
        "returned": len(ids),
    }


def mean(values):
    values = [x for x in values if x is not None]
    return statistics.mean(values) if values else None


def summarize(rows):
    result = {"queries": len(rows), "errors": sum(r["error"] is not None for r in rows)}
    for metric in ("recall", "precision", "mrr", "all_evidence", "empty_result_correct"):
        grouped = defaultdict(list)
        for row in rows:
            grouped[row["target_group"]].append(row[metric])
        result[metric + "_macro"] = mean([mean(v) for v in grouped.values()])
    result["visibility_violations"] = sum(r["visibility_violations"] for r in rows)
    durations = sorted(r["query_ms"] for r in rows)
    result["query_ms_p50"] = statistics.median(durations) if durations else None
    result["query_ms_p95"] = durations[max(0, int(len(durations) * 0.95 + 0.999) - 1)] if durations else None
    return result


def paired_interval(rows, reference, backend):
    grouped = defaultdict(dict)
    for row in rows:
        if row["backend"] in {reference, backend}:
            grouped[row["id"]][row["backend"]] = row
    values = defaultdict(list)
    for pair in grouped.values():
        if len(pair) == 2 and pair[reference]["recall"] is not None:
            values[pair[reference]["target_group"]].append(pair[backend]["recall"] - pair[reference]["recall"])
    differences = [statistics.mean(v) for v in values.values()]
    if not differences:
        return None
    rng = random.Random(42)
    samples = sorted(statistics.mean(rng.choices(differences, k=len(differences))) for _ in range(2000))
    return {
        "reference": reference,
        "backend": backend,
        "target_groups": len(differences),
        "recall_macro_difference": statistics.mean(differences),
        "bootstrap_95pct": [samples[49], samples[1949]],
        "note": "Target-group paired bootstrap; synthetic groups do not establish biological generalization",
    }


def run(args):
    manifest, corpus, questions = load_dataset(args.data)
    questions = [q for q in questions if q["split"] == args.split and q.get("track", "text") == args.track]
    if args.limit:
        questions = questions[: args.limit]
    if not questions:
        raise ValueError("No queries selected")
    if args.out.exists():
        raise ValueError("Output directory already exists; use a new directory to preserve previous results")
    args.out.mkdir(parents=True)
    by_id = {d["id"]: d for d in corpus}
    all_rows, builds = [], []
    with tempfile.TemporaryDirectory(prefix="protein-memory-bench-") as tmp:
        for name in args.backends:
            banks = {}
            for q in questions:
                key = (q["scope"], timestamp(q["as_of"]))
                started = time.perf_counter()
                error = None
                hits = []
                try:
                    if key not in banks:
                        path = Path(tmp) / f"bank-{len(builds)}.sqlite3"
                        backend = factory(name, path, q["scope"])
                        if name == "sequence" and banks:
                            backend.store.embedder = next(iter(banks.values())).store.embedder
                        visible = [
                            d for d in corpus if d["scope"] == q["scope"] and timestamp(d["available_at"]) <= key[1]
                        ]
                        for doc in visible:
                            record = dict(doc["record"])
                            if record.get("structure_path") and not Path(record["structure_path"]).is_absolute():
                                record["structure_path"] = str((args.data / record["structure_path"]).resolve())
                            backend.add(doc["id"], record)
                        banks[key] = backend
                        builds.append(
                            {
                                "backend": name,
                                "scope": key[0],
                                "as_of": key[1],
                                "records": len(visible),
                                "build_ms": (time.perf_counter() - started) * 1000,
                                "db_bytes": sum(p.stat().st_size for p in path.parent.glob(path.name + "*")),
                            }
                        )
                    started = time.perf_counter()
                    request = dict(q["request"])
                    if request.get("structure_path") and not Path(request["structure_path"]).is_absolute():
                        request["structure_path"] = str((args.data / request["structure_path"]).resolve())
                    hits = banks[key].search(request, args.top_k)
                    if len(hits) > args.top_k:
                        raise ValueError("Backend exceeded top_k")
                    budgeted, used = [], 0
                    for hit in hits:
                        size = len(canonical(hit).encode())
                        if used + size > args.context_bytes:
                            break
                        budgeted.append(hit)
                        used += size
                    hits = budgeted
                    metrics = score_query(q, hits, by_id)
                except Exception as exc:
                    error = f"{type(exc).__name__}: {exc}"
                    hits = []
                    metrics = score_query(q, [], by_id)
                    # An unavailable backend must not earn credit on empty-gold queries.
                    if not q["relevant_ids"]:
                        metrics["empty_result_correct"] = 0.0
                row = {
                    "id": q["id"],
                    "backend": name,
                    "target_group": q["target_group"],
                    "category": q["category"],
                    "query_ms": (time.perf_counter() - started) * 1000,
                    "error": error,
                    **metrics,
                    "gold_ids": q["relevant_ids"],
                    "hits": hits,
                }
                all_rows.append(row)
        with (args.out / "results.jsonl").open("w") as file:
            for row in all_rows:
                file.write(json.dumps(row, ensure_ascii=False) + "\n")
    summary = {name: summarize([r for r in all_rows if r["backend"] == name]) for name in args.backends}
    categories = {
        name: {
            c: summarize([r for r in all_rows if r["backend"] == name and r["category"] == c])
            for c in sorted({q["category"] for q in questions})
        }
        for name in args.backends
    }
    source_files = sorted((Path(__file__).parents[1] / "src/protein_memory").glob("*.py")) + [Path(__file__)]
    report = {
        "dataset": manifest,
        "code_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files},
        "config": {
            "split": args.split,
            "track": args.track,
            "top_k": args.top_k,
            "context_bytes": args.context_bytes,
            "protein_config": {
                k: os.environ.get(k)
                for k in (
                    "PROTEIN_MEMORY_ESM_MODEL",
                    "PROTEIN_MEMORY_ESM_REVISION",
                    "PROTEIN_MEMORY_DEVICE",
                    "PROTEIN_MEMORY_FOLDSEEK",
                )
            },
            "budget_unit": "UTF-8 bytes, not LLM tokens",
            "python": platform.python_version(),
        },
        "summary": summary,
        "categories": categories,
        "builds": builds,
        "paired": [paired_interval(all_rows, args.backends[0], name) for name in args.backends[1:]],
    }
    (args.out / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    with (args.out / "summary.csv").open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=["backend", *next(iter(summary.values())).keys()])
        writer.writeheader()
        writer.writerows({"backend": name, **data} for name, data in summary.items())
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if any(r["error"] or r["visibility_violations"] for r in all_rows) else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path(__file__).parent / "data/synthetic-v1")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--split", choices=["dev", "test"], default="test")
    parser.add_argument("--track", choices=["text", "sequence", "structure"], default="text")
    parser.add_argument("--backends", nargs="+", default=["none", "unfiltered", "text"])
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--context-bytes", type=int, default=12000)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    if args.validate_only:
        manifest, docs, queries = load_dataset(args.data)
        print(
            json.dumps(
                {"valid": True, "records": len(docs), "queries": len(queries), "synthetic": manifest["synthetic"]}
            )
        )
        return 0
    if (
        args.out is None
        or not 1 <= args.top_k <= 50
        or args.context_bytes < 1
        or (args.limit is not None and args.limit < 1)
    ):
        parser.error("Supply a new --out directory, top-k 1..50, and positive budget/limit")
    if len(set(args.backends)) != len(args.backends):
        parser.error("Duplicate backends")
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
