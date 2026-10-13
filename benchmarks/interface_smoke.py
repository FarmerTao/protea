"""Real Foldseek interface wiring smoke; self-match is not biological retrieval validation."""

import argparse
import hashlib
import json
import subprocess
import time
from pathlib import Path

from protein_memory.protein import FoldseekSearch


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--foldseek", required=True)
    parser.add_argument("--structure", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    path = args.structure.resolve()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    report = {
        "purpose": "real interface command/output smoke; self-match only, not biological retrieval quality",
        "structure": str(path),
        "structure_sha256": digest,
        "status": "running",
    }
    start = time.monotonic()
    try:
        report["version"] = subprocess.check_output([args.foldseek, "version"], text=True).strip()
        report["executable_sha256"] = hashlib.sha256(Path(args.foldseek).read_bytes()).hexdigest()
        hits = FoldseekSearch(args.foldseek, timeout=240).search_details(
            str(path), {digest: {"path": str(path), "sha256": digest}}
        )
        report["hits"] = hits
        if not hits or hits[0]["id"] != digest or hits[0]["score"] < 0.95:
            raise AssertionError("Expected a high-scoring self interface hit")
        report["status"] = "passed"
    except Exception as exc:
        report["status"] = "failed"
        report["error"] = str(exc)
        raise
    finally:
        report["elapsed_seconds"] = time.monotonic() - start
        (args.output / "report.json").write_text(json.dumps(report, indent=2))
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
