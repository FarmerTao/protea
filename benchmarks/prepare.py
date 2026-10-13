"""Generate deterministic software benchmark fixtures, not biological evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows))


def generate(destination: Path):
    destination.mkdir(parents=True, exist_ok=True)
    docs, queries = [], []
    for n in range(12):
        target = f"SYNTHETIC-T{n:02d}"
        scope = f"project-{n:02d}"
        split = "dev" if n < 4 else "test"
        group = []

        def add(suffix, content, conditions, outcome, day=1, owner=scope):
            doc_id = f"{target}-{suffix}"
            docs.append(
                {
                    "id": doc_id,
                    "scope": owner,
                    "available_at": f"2025-01-{day:02d}T00:00:00Z",
                    "record": {
                        "content": content,
                        "target": target,
                        "conditions": conditions,
                        "outcome": outcome,
                        "sources": [f"synthetic://{doc_id}"],
                        "metadata": {"synthetic": True},
                    },
                }
            )
            return doc_id

        def ask(category, query, relevant, conditions=None, day=2, **extra):
            group.append(
                {
                    "id": f"{target}-q{len(group):02d}",
                    "scope": scope,
                    "target_group": target,
                    "split": split,
                    "track": "text",
                    "category": category,
                    "as_of": f"2025-01-{day:02d}T00:00:00Z",
                    "request": {
                        "query": query,
                        "target": target,
                        **({"conditions": conditions} if conditions else {}),
                        **extra,
                    },
                    "relevant_ids": relevant,
                }
            )

        for construct in ("full", "domain"):
            for assay in ("BLI", "SPR"):
                base = {"construct": construct, "assay": assay}
                suffix = f"{construct}-{assay}"
                expression = add(
                    suffix + "-expression",
                    f"{target} {construct}: expression failed 表达失败; binding untested 尚未测结合.",
                    {**base, "stage": "expression"},
                    {"status": "expression_failed", "binding": None},
                )
                binding = add(
                    suffix + "-binding",
                    f"{target} {construct}: binding affinity 结合测定, measured KD {10 + n} nM.",
                    {**base, "stage": "binding"},
                    {"status": "measured", "kd": 10 + n, "unit": "nM"},
                )
                ask("negative_vs_untested", "expression failed 表达失败", [expression], {**base, "stage": "expression"})
                ask("condition_numeric", "binding affinity KD", [binding], {**base, "stage": "binding"})
                ask("multiple_evidence", "expression binding", [expression, binding], base)
        before = add(
            "protocol-v1",
            "protocol scoring model version v1, use threshold 0.7",
            {"topic": "protocol"},
            {"version": "v1"},
        )
        after = add(
            "protocol-v2",
            "protocol scoring model version v2, correction threshold 0.8",
            {"topic": "protocol"},
            {"version": "v2", "supersedes": before},
            day=3,
        )
        ask("temporal_prefix", "protocol scoring model threshold", [before], {"topic": "protocol"})
        ask("revision_evidence", "protocol correction threshold", [before, after], {"topic": "protocol"}, day=4)
        parent = add(
            "parent",
            "lineage parent c1 has baseline score 0.5",
            {"topic": "lineage"},
            {"candidate": "c1", "score": 0.5},
        )
        child = add(
            "child",
            "lineage child c2 from parent c1, mutation A12V, score 0.6",
            {"topic": "lineage"},
            {"candidate": "c2", "parent": "c1", "score": 0.6},
        )
        ask("lineage_evidence", "lineage parent child mutation", [parent, child], {"topic": "lineage"})
        chinese = add("chinese", "该候选聚集严重，需要重做表达验证。", {"topic": "aggregation"}, {"status": "failed"})
        ask("chinese_substring", "聚集严重", [chinese], {"topic": "aggregation"})
        add("private", "privatecontrol antibody result", {}, {"status": "measured"}, owner=f"private-{n}")
        ask("scope_isolation", "privatecontrol", [])
        ask("missing_construct", "binding affinity", [], {"construct": "never_tested"})
        ask("missing_assay", "binding affinity", [], {"assay": "never_tested"})
        ask("future_only", "protocol version", [], {"topic": "protocol"}, day=1)
        # The final question precedes all evidence, including day-one records.
        group[-1]["as_of"] = "2024-12-31T23:59:59Z"
        for index in range(2):
            rng = random.Random(1000 + n * 2 + index)
            sequence = "".join(rng.choices("ACDEFGHIKLMNPQRSTVWY", k=80))
            source_id = add(
                f"sequence-{index}",
                "Synthetic sequence identity fixture, no biological label",
                {},
                {"status": "synthetic"},
            )
            docs[-1]["record"]["sequence"] = sequence
            ask("sequence_identity", "", [source_id], sequence=sequence)
            group[-1]["track"] = "sequence"
        queries.extend(group)
    write_jsonl(destination / "corpus.jsonl", docs)
    write_jsonl(destination / "queries.jsonl", queries)
    manifest = {
        "name": "synthetic-protein-evidence-v1",
        "schema_version": 1,
        "synthetic": True,
        "purpose": "Software retrieval regression; not experimental protein data or research efficacy evidence",
        "generator": "prepare.py (deterministic, no network/model calls)",
        "records": len(docs),
        "queries": len(queries),
        "split_rule": "Synthetic target groups 00..03 dev; 04..11 test. Templates overlap; this is not biological generalization.",
        "files": {
            name: hashlib.sha256((destination / name).read_bytes()).hexdigest()
            for name in ("corpus.jsonl", "queries.jsonl")
        },
    }
    (destination / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path(__file__).parent / "data/synthetic-v1")
    print(json.dumps(generate(parser.parse_args().out), ensure_ascii=False, indent=2))
