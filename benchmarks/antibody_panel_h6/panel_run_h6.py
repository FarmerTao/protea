"""Once-only launcher for a frozen antibody panel registration.

Draft registrations and existing outputs fail closed.  This command is not an
experiment by itself; the complete 60-run matrix must be frozen separately.
"""
from __future__ import annotations

import argparse
import asyncio
import fcntl
import hashlib
import json
import os
import subprocess
import sqlite3
import time
from pathlib import Path

from benchmarks.antibody_panel_h6.panel_agent_h6 import run_agent
from benchmarks.antibody_panel_h6.protocol import evidence_protocol
from benchmarks.antibody_panel_h5.backend_h5 import PanelBackendH5
from benchmarks.antibody_panel_h6.memory_h6 import PanelMemoryH6


def digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _verify_registration(run: dict, registration_path: Path):
    required = {"status", "kind", "cohort_manifest", "identity", "arm", "target",
                "paradigm", "seed", "rounds", "slots_per_round", "gpu_uuid",
                "output", "model", "sources", "node_runtime", "protocol_ref", "calibration_ref"}
    if set(run) != required or run["status"] != "frozen" or run["kind"] != "antibody-panel-context-H6-v1":
        raise ValueError("Only exact frozen antibody scientific registrations may launch")
    if run["arm"] not in {"strong_text", "full_protein"}:
        raise ValueError("Unknown memory arm")
    if run["target"] not in {"PDL1", "HER2", "EGFR", "IL7RA", "TNF"}:
        raise ValueError("Unknown registered target")
    if run["paradigm"] not in {"llm_cdr_edit", "diffusion_cdr_generation"}:
        raise ValueError("Unknown design paradigm")
    if run["seed"] not in {101, 102, 103} or run["rounds"] != 10 or run["slots_per_round"] != 4:
        raise ValueError("Unregistered seed or fixed 40-slot budget")
    if not run["identity"] or run["identity"] == run["arm"]:
        raise ValueError("Unique run identity required")
    if not run["model"]:
        raise ValueError("Registered provider model required")
    for reference in [*run["sources"], run["node_runtime"]]:
        path = Path(reference["path"])
        if set(reference) != {"path", "sha256"} or not path.is_file() or digest(path) != reference["sha256"]:
            raise ValueError("Registered source or runtime changed")
    for key in ("protocol_ref", "calibration_ref"):
        reference = run[key]
        if set(reference) != {"path", "sha256"} or digest(Path(reference["path"])) != reference["sha256"]:
            raise ValueError("Frozen H5 protocol/calibration changed")
    cohort_ref = run["cohort_manifest"]
    if set(cohort_ref) != {"path", "sha256"} or digest(Path(cohort_ref["path"])) != cohort_ref["sha256"]:
        raise ValueError("Frozen 60-run cohort manifest changed")
    cohort = json.loads(Path(cohort_ref["path"]).read_text())
    if cohort.get("status") != "frozen" or cohort.get("kind") != "antibody-panel-context-H6-v1":
        raise ValueError("Cohort not frozen")
    if cohort.get("history_manifest_sha256") != "9aa38157e271bbd173e63c05468ea1cc88fb2666ebb241aaaeff88e2c65ea1bc" or cohort.get("history_records") != 25:
        raise ValueError("Incomplete matched H4 history")
    rows = cohort.get("runs", [])
    if len(rows) != 60 or len({x.get("identity") for x in rows}) != 60:
        raise ValueError("Complete 60-run matrix required")
    keys = ("identity", "target", "paradigm", "arm", "seed", "gpu_uuid", "output")
    if sum(all(x.get(k) == run[k] for k in keys) for x in rows) != 1:
        raise ValueError("Run differs from registered cohort row")


def gpu_guard(uuid: str):
    samples = []
    for _ in range(3):
        raw = subprocess.check_output([
            "nvidia-smi", "--id=" + uuid, "--query-gpu=memory.free,memory.used,utilization.gpu",
            "--format=csv,noheader,nounits"], text=True, timeout=10).strip()
        free, used, util = map(int, raw.split(","))
        samples.append({"at": time.time(), "free_mib": free,
                        "used_mib": used, "utilization_percent": util})
        if free < 24000:
            raise RuntimeError("Registered GPU lacks protected 24-GiB free memory")
        time.sleep(2)
    return samples


async def execute(run: dict, registration_path: Path, config_path: Path):
    _verify_registration(run, registration_path)
    output = Path(run["output"])
    if output.exists():
        raise RuntimeError("Existing run cannot be restarted or replaced")
    dbpath = Path("/data/tyy/protea-h6-design-20261005/context-memory/memory/protein/evidence.sqlite3")
    if dbpath.exists():
        with sqlite3.connect("file:" + str(dbpath) + "?mode=ro", uri=True) as db:
            table = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='memories'").fetchone()
            actual_scope = json.dumps(["http://everos-in-process", "protein-design", "antibody-panel-H6-"+run["identity"], run["identity"]], separators=(",", ":"))
            if table and db.execute("SELECT COUNT(*) FROM memories WHERE scope=?", (actual_scope,)).fetchone()[0]:
                raise RuntimeError("Registered H6 scope is not empty")
    if not config_path.is_file():
        raise RuntimeError("Configured provider unavailable")
    lease = Path("/data/tyy/protea-diffusion-loop-20261003/leases") / (run["gpu_uuid"] + ".lock")
    with lease.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        samples = gpu_guard(run["gpu_uuid"])
        # The batch protocol accepts exactly one evaluated attempt per typed
        # observation.  Four observations per round are the same forty slots
        # used by the fixed primary outcome.
        output.mkdir(parents=True, exist_ok=False)
        (output / "registration.json").write_text(json.dumps(run, indent=2))
        (output / "resource-samples.json").write_text(json.dumps(samples, indent=2))
        backend = PanelBackendH5(target=run["target"], output=output / "tools", gpu_uuid=run["gpu_uuid"])
        protocol=evidence_protocol(backend, run["paradigm"], [str(output), str(Path("/home/zkln/.opendde_harness/protea/antibody-panel-20261004/cropped-source-v3").resolve())])
        memory = PanelMemoryH6(identity=run["identity"], study_arm=run["arm"], target=run["target"],
            protocol=protocol, output=output / "memory", source_pdb=backend.pdb,
            source_structure=backend.cropped_path, query_roles={}, target_roles={})
        os.environ["OPENDDE_HARNESS_NODE"] = run["node_runtime"]["path"]
        from opendde_harness.cli._helpers import load_runtime_config, make_provider
        runtime = load_runtime_config(str(config_path), None)
        runtime.agents.defaults.model = run["model"]
        provider = make_provider(runtime)
        original_chat = provider.chat_with_retry
        async def recorded_chat(*args, **kwargs):
            with (output / "provider-inputs.jsonl").open("a") as f:
                f.write(json.dumps({"identity": run["identity"], "args": args,
                                    "kwargs": kwargs}, default=str) + "\n")
            result = await original_chat(*args, **kwargs)
            value = result.model_dump() if hasattr(result, "model_dump") else vars(result)
            with (output / "provider-outputs.jsonl").open("a") as f:
                f.write(json.dumps({"identity": run["identity"], "response": value}, default=str) + "\n")
            return result
        provider.chat_with_retry = recorded_chat
        try:
            await run_agent(provider, run["model"], backend=backend, memory=memory,
                            output=output / "agent", paradigm=run["paradigm"],
                            identity=run["identity"], seed=run["seed"])
        finally:
            save_budget_ledger(output, run)



def save_budget_ledger(output, run):
    """Keep raw events unchanged; explicit unattempted remainder counts in A40."""
    from benchmarks.antibody_panel_h6.panel_agent_h6 import to_scoring_slots
    from benchmarks.antibody_panel.scoring import score_slots
    path = output / "agent/evaluation-slots.jsonl"
    rows = [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []
    indexed = {x["slot"]: x for x in rows}
    if len(indexed) != len(rows) or any(type(i) is not int or not 1 <= i <= 40 for i in indexed):
        raise RuntimeError("Invalid or duplicate scientific slot ledger")
    filled = [indexed.get(i, {"slot": i, "status": "not_attempted", "metrics": None,
        "operation": run["paradigm"], "parameters": None, "parent_id": None,
        "completion_origin": "terminal_budget_remainder"}) for i in range(1, 41)]
    report = {"identity": run["identity"], "registered_slots": 40,
        "raw_slots": len(rows), "unattempted_remainder": 40-len(rows), "slots": filled,
        "summary": score_slots(to_scoring_slots(filled)),
        "limitation": "Missing actions are unattempted, never synthesized evaluations or Dream evidence"}
    (output / "terminal-budget.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--registration", required=True, type=Path)
    parser.add_argument("--config", required=True, type=Path)
    args = parser.parse_args()
    asyncio.run(execute(json.loads(args.registration.read_text()), args.registration, args.config))
