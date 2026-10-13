"""Freeze the complete 60-run antibody comparison before the first result.

This is intentionally once-only.  Run on zkln-05 after the isolated Agent
engineering audit passes.  It writes registrations but launches nothing.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path("/home/zkln/.opendde_harness/protea/antibody-panel-20261004")
SCIENCE = ROOT / "science-H4-v1"
REPO = Path("/data/tyy/dev/protein_memory")
SOURCE = Path("/data/tyy/protea-antibody-panel-20261003")
SNAPSHOT = ROOT / "runtime-source-snapshot"
OLD = Path("/data/tyy/protea-diffusion-loop-20261003")
TARGETS = ("PDL1", "HER2", "EGFR", "IL7RA", "TNF")
PARADIGMS = ("llm_cdr_edit", "diffusion_cdr_generation")
ARMS = ("strong_text", "full_laya_dream")
SEEDS = (101, 102, 103)
PDBS = {"PDL1": "5JDS", "HER2": "1N8Z", "EGFR": "1YY9",
        "IL7RA": "6P50", "TNF": "5M2I"}
PANEL_MODULES = (
    "panel_run_h4.py", "panel_agent_h4.py", "panel_backend.py", "panel_memory_h4.py", "panel_memory.py", "retrieval_h4.py",
    "panel_contexts.py", "scoring.py", "complex_metrics.py",
    "complex_refold.py", "prepare_mpnn_cropped.py", "interface_roles.py",
    "freeze_science_h4.py", "launch_science_first_pair_h4.py", "schedule_remaining_h4.py", "preflight_h4_full.py",
    "freeze_h4_history.py", "index_h4_history.py", "index_h4_interfaces.py",
)


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(1024 * 1024):
            h.update(block)
    return h.hexdigest()


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def source_files() -> list[Path]:
    files = [REPO / "benchmarks/antibody_panel" / n for n in PANEL_MODULES]
    files.extend(p for p in (REPO / "src/protein_memory").rglob("*.py") if "__pycache__" not in p.parts)
    files.extend((REPO / "benchmarks/diffusion_loop" / n for n in
                  ("model_worker.py", "mpnn_compat_worker.py")))
    files.extend((ROOT / n for n in
                  ("H4-shared-history-v1/manifest.json", "H4-index-v1/index.json", "H4-interface-index-v1/index.json")))
    files.append(OLD / "frozen-v6/backend.json")
    for target in TARGETS:
        pdb = PDBS[target]
        files.extend((
            SOURCE / "annotation-v3" / target / "mapping.json",
            SOURCE / "sources" / pdb / (pdb + ".cif"),
            ROOT / "cropped-source-v3" / target / (pdb + ".cif"),
            ROOT / "configure-cropped-v1" / target / "configured/config/design.yaml",
            ROOT / "mpnn-cropped-v1" / target / "input.json",
        ))
    files.extend(p for p in SNAPSHOT.rglob("*") if p.is_file() and
                 p.suffix in {".py", ".js", ".json"} and
                 "__pycache__" not in p.parts)
    unique = sorted(set(files), key=str)
    if len(unique) < 400 or not all(p.is_file() for p in unique):
        absent = [str(p) for p in unique if not p.is_file()]
        raise RuntimeError(f"Incomplete source freeze: count={len(unique)} absent={absent[:5]}")
    return unique


def gpu_uuids() -> list[str]:
    raw = subprocess.check_output(["nvidia-smi", "--query-gpu=index,uuid",
        "--format=csv,noheader"], text=True)
    pairs = [line.split(",", 1) for line in raw.strip().splitlines()]
    mapping = {int(index.strip()): uuid.strip() for index, uuid in pairs}
    if not set(range(1, 8)) <= set(mapping):
        raise RuntimeError("Seven registered GPUs are not visible")
    return [mapping[i] for i in range(1, 8)]


def main():
    if SCIENCE.exists():
        raise RuntimeError("Scientific registration already exists; never replace")
    # Read-only preflight precedes any registration directory creation.
    paths = source_files()
    uuids = gpu_uuids()
    if not (ROOT / "H4-index-v1/index.json").is_file():
        raise RuntimeError("Frozen history unavailable")
    index = json.loads((ROOT / "H4-index-v1/index.json").read_text())
    if index["manifest_sha256"] != "9aa38157e271bbd173e63c05468ea1cc88fb2666ebb241aaaeff88e2c65ea1bc":
        raise RuntimeError("Frozen history changed")
    pairs = []
    for target_i, target in enumerate(TARGETS):
        for paradigm_i, paradigm in enumerate(PARADIGMS):
            for seed_i, seed in enumerate(SEEDS):
                arms = ARMS if (target_i + paradigm_i + seed_i) % 2 == 0 else ARMS[::-1]
                for arm in arms:
                    pairs.append((target, paradigm, seed, arm))
    if len(pairs) != 60 or len(set(pairs)) != 60:
        raise RuntimeError("Matrix is not 60 unique trajectories")
    SCIENCE.mkdir(parents=True, exist_ok=False)
    (SCIENCE / "registrations").mkdir()
    (SCIENCE / "runs").mkdir()
    original_node = Path("/data/tyy/protea-diffusion-loop-20261003/runtime/node-v22.20.0")
    node = SCIENCE / "node-v22.20.0"
    shutil.copy2(original_node, node)
    node.chmod(node.stat().st_mode | 0o111)
    frozen = [{"path": str(p), "sha256": sha(p)} for p in paths]
    (SCIENCE / "source-freeze.json").write_text(canonical({
        "status": "frozen", "files": frozen, "node": {"path": str(node), "sha256": sha(node)},
        "created_at": datetime.now(timezone.utc).isoformat(),
    }) + "\n")
    # The same exact source freeze is checked before every trajectory by
    # panel_run.py. No data from a result can enter this immutable definition.
    source_ref = {"path": str(SCIENCE / "source-freeze.json"),
                  "sha256": sha(SCIENCE / "source-freeze.json")}
    frozen.append(source_ref)
    rows = []
    for i, (target, paradigm, seed, arm) in enumerate(pairs):
        identity = f"antibody-panel-H4-v1-{target}-{paradigm}-s{seed}-{arm}"
        rows.append({"order": i + 1, "identity": identity,
                     "target": target, "paradigm": paradigm,
                     "seed": seed, "arm": arm,
                     "gpu_uuid": uuids[i % len(uuids)],
                     "output": str(SCIENCE / "runs" / identity)})
    cohort = {
        "status": "frozen", "kind": "antibody-panel-context-H4-v1",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "evaluation_protocol": "antibody-pair-iptm-best40-v1",
        "primary": "quality-admitted pair-ipTM best-so-far mean over all 40 fixed slots; initial 0",
        "targets": list(TARGETS), "paradigms": list(PARADIGMS),
        "arms": list(ARMS), "seeds": list(SEEDS),
        "rounds_per_run": 10, "slots_per_round": 4,
        "history_manifest_sha256": index["manifest_sha256"],
        "history_records": 25, "history_fold_cost_separate": True,
        "history_case_budget": 3, "history_fact_bytes": 6000,
        "history_representation": "same_25_cases_text_vs_text_sequence_structure",
        "full_arm_laya_dream_enabled": True,
        "source_freeze": source_ref, "node_sha256": sha(node),
        "provider_model": "deepseek/deepseek-v4-flash",
        "source_complex_is_unscored_condition": True,
        "llm_actual_sequence_parent_only": True,
        "constrained_generation_parent": None,
        "no_failure_replacement": True, "rows_ordered_before_results": True,
        "runs": rows,
    }
    cohort_path = SCIENCE / "cohort.json"
    cohort_path.write_text(canonical(cohort) + "\n")
    cohort_ref = {"path": str(cohort_path), "sha256": sha(cohort_path)}
    for row in rows:
        run = {
            "status": "frozen", "kind": cohort["kind"],
            "cohort_manifest": cohort_ref,
            "identity": row["identity"], "arm": row["arm"],
            "target": row["target"], "paradigm": row["paradigm"],
            "seed": row["seed"], "rounds": 10, "slots_per_round": 4,
            "gpu_uuid": row["gpu_uuid"], "output": row["output"],
            "model": cohort["provider_model"], "sources": frozen,
            "node_runtime": {"path": str(node), "sha256": cohort["node_sha256"]},
        }
        (SCIENCE / "registrations" / (row["identity"] + ".json")).write_text(
            canonical(run) + "\n")
    result = {"science_root": str(SCIENCE), "status": "registered_not_launched",
              "runs": len(rows), "source_files": len(frozen),
              "cohort_sha256": cohort_ref["sha256"],
              "source_freeze_sha256": source_ref["sha256"],
              "node_sha256": cohort["node_sha256"],
              "gpu_uuids": uuids}
    (SCIENCE / "registration-summary.json").write_text(canonical(result) + "\n")
    print(canonical(result))


if __name__ == "__main__":
    main()
