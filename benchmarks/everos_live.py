"""Live EverOS ingest/readiness/retrieval benchmark on an isolated synthetic bank.

No mocked extraction, seeded search rows or local lexical fallback. Failures are saved and exit nonzero.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from protein_memory import MemoryStore


def run(args):
    args.out.mkdir(parents=True, exist_ok=False)
    corpus = [
        {
            "id": "a",
            "target": "T-A",
            "assay": "BLI",
            "content": "Protein binder expression failed during purification. Binding was not tested. Do not infer a negative binding result.",
            "status": "expression_failed",
        },
        {
            "id": "b",
            "target": "T-A",
            "assay": "SPR",
            "content": "Protein binder expression failed during purification. SPR binding was not tested. Repeat expression before assessing affinity.",
            "status": "expression_failed",
        },
        {
            "id": "c",
            "target": "T-B",
            "assay": "BLI",
            "content": "Protein binder expression failed during purification for a different target. Binding was not tested.",
            "status": "expression_failed",
        },
        {
            "id": "d",
            "target": "T-A",
            "assay": "BLI",
            "content": "Protein binder expression succeeded. BLI binding assay measured no binding under these conditions. This is a measured negative, not an untested candidate.",
            "status": "measured_negative",
        },
    ]
    queries = [
        {
            "id": "q-bli",
            "query": "protein binder expression binding",
            "target": "T-A",
            "conditions": {"assay": "BLI"},
            "gold": ["a", "d"],
        },
        {
            "id": "q-spr",
            "query": "protein binder expression binding",
            "target": "T-A",
            "conditions": {"assay": "SPR"},
            "gold": ["b"],
        },
        {
            "id": "q-other",
            "query": "protein binder expression binding",
            "target": "T-B",
            "conditions": {"assay": "BLI"},
            "gold": ["c"],
        },
        {
            "id": "q-empty",
            "query": "protein binder expression binding",
            "target": "T-A",
            "conditions": {"assay": "unavailable"},
            "gold": [],
        },
    ]
    (args.out / "corpus.json").write_text(json.dumps(corpus, indent=2))
    (args.out / "queries.json").write_text(json.dumps(queries, indent=2))
    project = "benchmark-" + uuid.uuid4().hex[:16]
    memory = MemoryStore(
        args.out / "evidence.db",
        scope=project,
        base_url=args.url,
        api_key=os.environ.get("PROTEIN_MEMORY_EVEROS_API_KEY"),
        agent_id="protein-memory-benchmark",
        app_id="protein-memory-benchmark",
        timeout=args.timeout,
        method=args.method,
    )
    report = {
        "synthetic": True,
        "project_id": project,
        "method": args.method,
        "purpose": "EverOS adapter engineering validation, not biological performance",
        "status": "running",
        "records": [],
        "queries": [],
        "errors": [],
    }

    def save():
        (args.out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False))

    save()
    try:
        report["health"] = memory.status()["health"]
        ids = {}
        for row in corpus:
            start = time.monotonic()
            record = memory.remember(
                row["content"],
                target=row["target"],
                conditions={"assay": row["assay"], "construct": "demo-v1"},
                outcome={"status": row["status"], "binding": False if row["status"] == "measured_negative" else None},
                sources=[f"synthetic://everos-benchmark/{row['id']}"],
                metadata={"synthetic": True},
            )
            ids[record["id"]] = row["id"]
            report["records"].append(
                {
                    "source_id": row["id"],
                    "id": record["id"],
                    "ingest_seconds": time.monotonic() - start,
                    "indexed": False,
                }
            )
            save()
        deadline = time.monotonic() + args.ready_timeout
        pending = {r["id"] for r in report["records"]}
        start = time.monotonic()
        while pending:
            for key in list(pending):
                result = memory.status(key)["record"]
                if result["indexed"]:
                    pending.remove(key)
                    row = next(r for r in report["records"] if r["id"] == key)
                    row.update(indexed=True, case_ids=result["case_ids"], indexed_memories=result["indexed_memories"])
            save()
            if pending and time.monotonic() >= deadline:
                raise RuntimeError(f"Readiness timeout: {len(pending)} records have no indexed EverOS case/episode")
            if pending:
                time.sleep(2)
        report["readiness_wait_seconds"] = time.monotonic() - start
        for query in queries:
            request = {k: v for k, v in query.items() if k not in {"id", "gold"}}
            for variant in ("everos_unfiltered", "everos_protein_filtered"):
                selected = request if variant.endswith("protein_filtered") else {"query": query["query"]}
                start = time.monotonic()
                hits = memory.recall(**selected, top_k=5)
                found = list(dict.fromkeys(ids[h["id"]] for h in hits if h["id"] in ids))
                correct = set(found) & set(query["gold"])
                report["queries"].append(
                    {
                        "id": query["id"],
                        "variant": variant,
                        "query_seconds": time.monotonic() - start,
                        "returned": found,
                        "recall": len(correct) / len(query["gold"]) if query["gold"] else None,
                        "precision": len(correct) / len(found) if found else None,
                        "empty_correct": not found if not query["gold"] else None,
                        "evidence_link_rate": sum(h["evidence_status"] == "linked" for h in hits) / len(hits)
                        if hits
                        else None,
                        "hits": hits,
                    }
                )
                save()
        report["summary"] = {}
        for variant in ("everos_unfiltered", "everos_protein_filtered"):
            rows = [r for r in report["queries"] if r["variant"] == variant]
            report["summary"][variant] = {
                k: statistics.mean(r[k] for r in rows if r[k] is not None)
                for k in ("recall", "precision", "empty_correct", "evidence_link_rate")
                if any(r[k] is not None for r in rows)
            }
        report["status"] = "completed"
    except Exception as exc:
        report["status"] = "failed"
        report["errors"].append(str(exc))
    save()
    print(
        json.dumps({k: report[k] for k in ("status", "errors", "summary") if k in report}, ensure_ascii=False),
        flush=True,
    )
    return 0 if report["status"] == "completed" else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--url",
        default=os.environ.get("PROTEIN_MEMORY_EVEROS_URL"),
        required=not bool(os.environ.get("PROTEIN_MEMORY_EVEROS_URL")),
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--method", default="keyword", choices=["keyword", "vector", "hybrid", "agentic"])
    parser.add_argument("--timeout", type=float, default=360)
    parser.add_argument("--ready-timeout", type=float, default=180)
    raise SystemExit(run(parser.parse_args()))
