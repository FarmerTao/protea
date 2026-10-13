"""Deterministic engineering replay. No LLM, GPU or biological accuracy claims."""

import argparse
import json
import tempfile
import time
from pathlib import Path

from protein_memory import MemoryStore
from protein_memory.judgment import LayaJudgment


class EvidenceSink:
    """Explicit EverOS delivery stand-in: this benchmark exercises evolution only."""

    def memory(self, operation, body):
        return {"status": "test_double"}


def run(dataset):
    data = json.loads(Path(dataset).read_text())
    evaluation = data["evaluation"]
    started = time.monotonic()
    checks = []
    refs = {}
    decision = "hold"

    def scripted(payload):
        return {
            "model": "scripted-sufficiency",
            "answers": {
                key: (
                    {"type": "choice", "choice": decision, "confidence": 0.9}
                    if key == "decision"
                    else {"type": "score", "score": 1, "confidence": 0.9}
                )
                for key in payload["questions"]
            },
        }

    with tempfile.TemporaryDirectory() as root:
        m = MemoryStore(
            Path(root) / "memory.db",
            scope="synthetic",
            base_url="http://test-double",
            client=EvidenceSink(),
            judgment=LayaJudgment(base_url="", transport=scripted),
        )

        def consult():
            return m.consult(
                target="synthetic-T", conditions={"cluster": "A"}, evaluation=evaluation, intervention="adjust_loop"
            )

        for row in data["runs"]:
            fields = dict(row)
            expected = fields.pop("expected_lesson")
            decision = fields.pop("jev_decision")
            if fields.get("parent_id"):
                fields["parent_id"] = refs[fields["parent_id"]]
            result = m.evolve(
                "observe", target="synthetic-T", conditions={"cluster": "A"}, evaluation=evaluation, **fields
            )
            refs[row["run_id"]] = result["record"]["id"]
            checks.append({"run": row["run_id"], "passed": bool(consult()["items"]) == expected})
        # Three held-out validation runs publish the candidate produced by the last snapshot.
        with m.evidence._db() as db:
            skill = db.execute("SELECT skill FROM pm_evolution WHERE scope=?", (m.evidence.scope,)).fetchone()[0]
        for n in range(3):
            trial = m.evolve(
                "observe",
                run_id=f"heldout-{n}",
                target="synthetic-T",
                conditions={"cluster": "A"},
                evaluation=evaluation,
                scores={"score": 0.9},
                experiment_group=f"heldout-{n}",
                skill_trial={"skill_id": skill, "success": True},
            )["record"]
            m.evolve("validate", skill_id=skill, evidence_id=trial["id"])
        checks.append({"check": "published_skill_export", "passed": bool(m.export_skill(skill)["content"])})
        decision = "hold"
        m.manage("retract", memory_id=refs["child-0"], reason="synthetic invalidation")
        checks.append({"check": "source_retraction", "passed": not consult()["items"]})
    return {
        "dataset": str(dataset),
        "kind": "synthetic_engineering_replay",
        "laya_live": False,
        "judgment": "scripted decisions from cases.json; not a model-quality benchmark",
        "everos_delivery": "test_double",
        "seconds": time.monotonic() - started,
        "passed": sum(c["passed"] for c in checks),
        "total": len(checks),
        "checks": checks,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default=str(Path(__file__).with_name("cases.json")))
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    report = run(args.dataset)
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("kind", "passed", "total", "seconds")}))
    raise SystemExit(0 if report["passed"] == report["total"] else 1)
