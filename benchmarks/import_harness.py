"""Convert timestamped design_case_v2 JSONL to a corpus and reviewable retrieval queries."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from prepare import write_jsonl

from protein_memory.store import timestamp


def convert(input_path, out):
    if out.exists():
        raise ValueError("Use a new output directory")
    rows = [json.loads(line) for line in input_path.read_text().splitlines() if line.strip()]
    docs = []
    seen = set()
    for row in rows:
        # Explicit event time and scope are required; filesystem mtime is not evidence availability.
        case = row["case"]
        available_at = timestamp(row["available_at"])
        source_id = row["id"]
        if source_id in seen:
            raise ValueError("Duplicate event ID")
        seen.add(source_id)
        identity = case.get("identity", {})
        target = identity.get("target") or row.get("target")
        if not target or not row.get("scope") or not row.get("source"):
            raise ValueError("Each event requires target, scope, source and available_at")
        lesson = case.get("lesson", {})
        content = lesson.get("summary") or case.get("task_intent") or f"Design case for {target}"
        docs.append(
            {
                "id": source_id,
                "scope": row["scope"],
                "available_at": available_at,
                "record": {
                    "kind": "case",
                    "content": content + "\n" + json.dumps(case, ensure_ascii=False),
                    "target": target,
                    "conditions": row.get("conditions", {}),
                    "outcome": case.get("outcome", {}),
                    "sources": [row["source"]],
                    "metadata": {"design_case": case},
                },
            }
        )
    out.mkdir(parents=True)
    write_jsonl(out / "corpus.jsonl", docs)
    (out / "queries.jsonl").write_text("")
    manifest = {
        "name": input_path.stem,
        "schema_version": 1,
        "synthetic": False,
        "source_sha256": hashlib.sha256(input_path.read_bytes()).hexdigest(),
        "purpose": "Imported evidence; queries and relevance labels require review before evaluation",
        "files": {
            name: hashlib.sha256((out / name).read_bytes()).hexdigest() for name in ("corpus.jsonl", "queries.jsonl")
        },
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(
        f"Imported {len(docs)} cases. Add reviewed queries.jsonl and update manifest hashes; no labels were invented."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    convert(args.input, args.out)
