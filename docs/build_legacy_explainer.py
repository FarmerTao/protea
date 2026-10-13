"""Refresh the archived SQLite 0.1 explainer with real MemoryStore outputs over synthetic records."""

from __future__ import annotations

import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from protein_memory.evidence import EvidenceStore as MemoryStore  # noqa: E402 - allow building directly from a checkout


def build():
    rows = [
        (
            "A",
            "c01",
            "T-A",
            "BLI",
            "binding affinity: candidate c01, KD 12 nM.",
            {"status": "measured", "kd": 12, "unit": "nM"},
        ),
        (
            "A",
            "c02",
            "T-A",
            "SPR",
            "binding affinity: candidate c02, KD 9 nM.",
            {"status": "measured", "kd": 9, "unit": "nM"},
        ),
        (
            "A",
            "c03",
            "T-B",
            "BLI",
            "binding affinity: candidate c03, KD 4 nM.",
            {"status": "measured", "kd": 4, "unit": "nM"},
        ),
        (
            "B",
            "c04",
            "T-A",
            "BLI",
            "binding affinity: candidate c04, project B only.",
            {"status": "predicted", "binding": None},
        ),
        (
            "A",
            "c05",
            "T-A",
            "BLI",
            "expression failed 表达失败. Binding was not tested.",
            {"status": "expression_failed", "binding": None},
        ),
        (
            "A",
            "c06",
            "T-A",
            "BLI",
            "binding affinity: candidate c06, KD 15 nM. "
            + "Synthetic supporting detail; preserve original evidence. " * 28,
            {"status": "measured", "kd": 15, "unit": "nM"},
        ),
        (
            "B",
            "c07",
            "T-A",
            "SPR",
            "binding affinity: candidate c07 from the other project.",
            {"status": "untested", "binding": None},
        ),
        (
            "A",
            "c08",
            "T-A",
            "SPR",
            "binding affinity: candidate c08 did not bind under this assay.",
            {"status": "measured_negative", "binding": False},
        ),
    ]
    records, recalls = [], {}
    with tempfile.TemporaryDirectory(prefix="protein-memory-explainer-") as tmp:
        stores = {s: MemoryStore(Path(tmp) / "demo.sqlite3", scope=s) for s in ("A", "B")}
        for scope, label, target, assay, content, outcome in rows:
            record = stores[scope].remember(
                content,
                target=target,
                conditions={"assay": assay, "construct": "domain-v1"},
                outcome=outcome,
                sources=[f"synthetic://{label}/result.json"],
                metadata={"candidate_id": label, "synthetic": True, "tool_version": "demo-only"},
            )
            records.append({"scope": scope, "label": label, "record": record})
        first = records[0]["record"]
        repeat = stores["A"].remember(
            **{k: first[k] for k in ("content", "target", "conditions", "outcome", "sources", "metadata")}
        )
        for scope in ("A", "B"):
            for assay in ("all", "BLI", "SPR"):
                for top_k in (1, 3):
                    recalls[f"{scope}|{assay}|{top_k}"] = stores[scope].recall(
                        "binding", target="T-A", conditions={} if assay == "all" else {"assay": assay}, top_k=top_k
                    )
    source_hashes = {
        name: hashlib.sha256((ROOT / "src/protein_memory" / name).read_bytes()).hexdigest()
        for name in ("store.py", "protein.py", "harness.py")
    }
    data = {
        "records": records,
        "recalls": recalls,
        "duplicate_id_unchanged": repeat["id"] == first["id"],
        "source_sha256": source_hashes,
        "synthetic": True,
    }
    page = ROOT / "docs/memory-explainer-sqlite-v0.1.html"
    html = page.read_text()
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    html, count = re.subn(
        r'(<script id="demo-data" type="application/json">)[\s\S]*?(</script>)', lambda m: m[1] + payload + m[2], html
    )
    if count != 1:
        raise ValueError("Expected one demo-data script")
    page.write_text(html)
    print(f"Generated {len(recalls)} actual retrieval snapshots and {len(records)} synthetic records: {page}")


if __name__ == "__main__":
    build()
