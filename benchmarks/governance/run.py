"""Synthetic governance replay: checks state transitions, not Laya's scientific quality."""

import argparse
import json
import tempfile
import time
from pathlib import Path

from protein_memory import MemoryStore
from protein_memory.judgment import LayaJudgment


class EvidenceSink:
    def memory(self, operation, body):
        return {"status": "test_double"}


def run(dataset):
    cases = json.loads(Path(dataset).read_text())
    started = time.monotonic()
    checks = []
    with tempfile.TemporaryDirectory() as root:
        for index, case in enumerate(cases):
            calls = []

            def scripted(payload):
                calls.append(payload)
                return {"model": "scripted-governance", "answers": {
                    key: {"type": "choice", "choice": case["decision"], "confidence": case["confidence"]}
                    for key in payload["questions"]
                }}

            judgment = LayaJudgment(base_url="", transport=scripted if "decision" in case else None)
            memory = MemoryStore(
                Path(root) / f"case-{index}.sqlite3", scope="synthetic", base_url="http://test-double",
                client=EvidenceSink(), judgment=judgment,
            )
            source = memory.remember("Synthetic observed result", target="T", conditions={"assay": "A"})
            lesson = memory.governance.derived(
                {"layer": "lesson"}, "Synthetic conditional advice", "T", {"assay": "A"}, [source["id"]]
            )
            ident = lesson["id"]
            if case.get("pinned"):
                memory.manage("policy", memory_id=ident, pinned=True, reason="synthetic pin")
            report = memory.maintain()["governance_review"]
            state = memory.get(ident)["governance"]["state"]
            original = memory.get(source["id"])["governance"]["state"]
            reviewed = ident in report["reviewed_ids"]
            called_once = len(calls) == (0 if case.get("pinned") or "decision" not in case else 1)
            repeat = memory.maintain()["governance_review"]
            stable = not case["reviewed"] or ident not in repeat["reviewed_ids"]
            checks.append({"case": case["name"], "passed": all((
                state == case["expected"], original == "active", reviewed == case["reviewed"],
                called_once, stable,
            )), "state": state, "original_state": original, "reviewed": reviewed})
    return {
        "kind": "synthetic_governance_replay", "dataset": str(dataset),
        "laya_live": False, "everos_delivery": "test_double",
        "passed": sum(row["passed"] for row in checks), "total": len(checks),
        "seconds": time.monotonic() - started, "checks": checks,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default=str(Path(__file__).with_name("cases.json")))
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    report = run(args.dataset)
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({key: report[key] for key in ("kind", "passed", "total", "seconds")}))
    raise SystemExit(0 if report["passed"] == report["total"] else 1)
