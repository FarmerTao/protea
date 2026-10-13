"""Prospective source-sequence refold control; never imports or edits H5 run state.

This script is staged for a new experiment identity. It does not launch until a
frozen registration and a separate real-tool smoke have passed.
"""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import hashlib
import importlib.util
import json
import subprocess
import sys
import time
from pathlib import Path


TARGETS = ("PDL1", "HER2", "EGFR", "IL7RA", "TNF")
SEEDS = (101, 102, 103)
KIND = "source-sequence-full-refold-evaluability-v1"
SCORER = "antibody-original-antigen-best40-H5-v1"
AA = set("ACDEFGHIKLMNPQRSTVWY")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_ref(ref: dict) -> Path:
    if set(ref) != {"path", "sha256"}:
        raise ValueError("Source reference requires path and SHA256")
    path = Path(ref["path"])
    if not path.is_file() or sha(path) != ref["sha256"]:
        raise ValueError(f"Source reference changed: {path}")
    return path


def original_sequences(source_path: Path, mapping: dict) -> dict[str, str]:
    import gemmi

    source = gemmi.read_structure(str(source_path))
    residues = {(residue.subchain, residue.label_seq): residue
                for chain in source[0] for residue in chain
                if residue.label_seq is not None and residue.find_atom("CA", "*") is not None}
    chain_map = mapping.get("source_chain_map", {})
    result = {}
    for chain, positions in mapping["mapping"].items():
        sequence = "".join(gemmi.find_tabulated_residue(
            residues[(chain_map.get(chain, chain), item["source_label_position"])].name
        ).one_letter_code for item in positions)
        if not sequence or set(sequence) - AA or len(sequence) != len(mapping["sequences"][chain]):
            raise ValueError("Invalid mapped source sequence")
        if any(sequence[i] != mapping["sequences"][chain][i]
               for i, item in enumerate(positions) if not item["redesign"]):
            raise ValueError("Source and mapping differ at a fixed residue")
        result[chain] = sequence
    if set(result) != set(mapping["sequences"]):
        raise ValueError("Source/mapping chain set differs")
    return result


def validate_registration(registration: dict, registration_path: Path, case_id: str,
                          *, allow_draft: bool = False):
    valid_status = {"frozen", "frozen_smoke", "preflight_draft"} if allow_draft else {"frozen", "frozen_smoke"}
    if registration.get("kind") != KIND or registration.get("status") not in valid_status:
        raise ValueError("Only a registered evaluability control may run")
    if registration.get("scorer_id") != SCORER:
        raise ValueError("Registered scoring identity differs")
    runtime = registration.get("runtime_python")
    roots = registration.get("required_pythonpath")
    if not isinstance(runtime, str) or Path(runtime).resolve() != Path(sys.executable).resolve():
        raise ValueError("Registered Python runtime differs")
    if (not isinstance(roots, list) or len(roots) != 2 or
            any(not isinstance(root, str) or root not in sys.path for root in roots) or
            importlib.util.find_spec("opendde_harness") is None):
        raise ValueError("Required runtime import path missing")
    status = registration["status"]
    if status == "frozen" and registration.get("purpose") != "scientific_positive_control":
        raise ValueError("Scientific registration purpose differs")
    if status == "frozen_smoke" and registration.get("purpose") != "engineering_smoke":
        raise ValueError("Smoke registration purpose differs")
    cases = registration.get("cases")
    expected = ({("HER2", 101)} if status == "frozen_smoke" else
                {(target, seed) for target in TARGETS for seed in SEEDS})
    if not isinstance(cases, list) or len(cases) != len(expected):
        raise ValueError("Expected all registered fixed controls")
    actual = {(row.get("target"), row.get("seed")) for row in cases}
    if actual != expected or len({row.get("identity") for row in cases}) != len(cases):
        raise ValueError("Duplicate or missing target/seed control")
    cases_by_id = {row["identity"]: row for row in cases}
    if case_id not in cases_by_id:
        raise ValueError("Unregistered case")
    if registration.get("script_sha256") != sha(Path(__file__)):
        raise ValueError("Runner code differs from frozen registration")
    deps = registration.get("dependency_refs", [])
    if not isinstance(deps, list) or len(deps) < 6 or len({r.get("path") for r in deps}) != len(deps):
        raise ValueError("Six distinct frozen dependency sources required")
    for ref in deps:
        verify_ref(ref)
    backend_path = verify_ref(registration["backend_config_ref"])
    case = cases_by_id[case_id]
    if set(case) != {"identity", "target", "seed", "gpu_uuid", "output",
                     "annotation_ref", "source_complex_ref", "mapping_input_ref"}:
        raise ValueError("Case fields differ")
    if not case["gpu_uuid"].startswith("GPU-"):
        raise ValueError("GPU UUID required")
    if not Path(case["output"]).is_absolute() or Path(case["output"]).exists():
        raise ValueError("Case output must be new and absolute")
    annotation_path = verify_ref(case["annotation_ref"])
    source_path = verify_ref(case["source_complex_ref"])
    mapping_path = verify_ref(case["mapping_input_ref"])
    annotation = json.loads(annotation_path.read_text())
    if annotation.get("pdb") != source_path.stem:
        raise ValueError("Source structure differs from annotation")
    mapping = json.loads(mapping_path.read_text())
    if not mapping.get("roles") or not set(mapping["roles"]) <= set(mapping["mapping"]):
        raise ValueError("Binder roles missing")
    sequences = original_sequences(source_path, mapping)
    config = json.loads(backend_path.read_text())["opendde_refold"]
    if not Path(config["checkpoint_path"]).is_file():
        raise ValueError("Frozen checkpoint unavailable")
    return case, annotation_path, source_path, mapping_path, mapping, sequences, config


def gpu_guard(uuid: str, *, min_free_mib: int = 60000):
    samples = []
    for _ in range(3):
        raw = subprocess.check_output([
            "nvidia-smi", "--id=" + uuid,
            "--query-gpu=memory.free,memory.used,utilization.gpu",
            "--format=csv,noheader,nounits"], text=True, timeout=10).strip()
        free, used, util = map(int, raw.split(","))
        samples.append({"at": time.time(), "free_mib": free,
                        "used_mib": used, "utilization_percent": util})
        if free < min_free_mib:
            raise RuntimeError("Registered GPU below 60-GiB control reserve")
        time.sleep(2)
    return samples


async def run_case(registration: dict, registration_path: Path, case_id: str):
    from benchmarks.antibody_panel.complex_metrics import evaluate
    from benchmarks.antibody_panel.complex_refold import ComplexRefold
    from benchmarks.antibody_panel_h5.antigen_fidelity import from_structure_files
    from benchmarks.antibody_panel_h5.backend_h5 import (
        SOURCE_EPITOPE_RECALL_FLOOR, original_antigen_admission)

    case, annotation_path, source_path, mapping_path, mapping, sequences, config = (
        validate_registration(registration, registration_path, case_id))
    output = Path(case["output"])
    lease = Path(registration["lease_root"]) / (case["gpu_uuid"] + ".lock")
    if not lease.parent.is_dir():
        raise ValueError("Existing resource lease root required")
    with lease.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        resource_samples = gpu_guard(case["gpu_uuid"])
        output.mkdir(parents=True, exist_ok=False)
        (output / "registration-copy.json").write_text(json.dumps(registration, indent=2))
        (output / "resource-samples.json").write_text(json.dumps(resource_samples, indent=2))
        (output / "mapping-input").mkdir()
        (output / "mapping-input/input.json").write_bytes(mapping_path.read_bytes())
        (output / "source-design.json").write_text(json.dumps({
            "kind": "unedited_source_sequence_control", "target": case["target"],
            "source_sha256": sha(source_path), "sequences": sequences,
        }, indent=2))
        try:
            predictor = ComplexRefold(config, case["gpu_uuid"])
            result = await predictor.predict(sequences, case["seed"], output / "evaluation")
            source_root = annotation_path.parents[2]
            metrics = evaluate(source_root, case["target"], source_root=source_root,
                               mpnn_dir=output / "mapping-input", refold_dir=output)
            try:
                metrics["original_antigen_proxy"] = from_structure_files(
                    source_path, Path(result["structure_path"]), mapping, mapping["roles"])
            except (ValueError, IndexError, KeyError) as exc:
                metrics["original_antigen_proxy"] = {
                    "proxy_only": True, "status": "failed",
                    "error_type": type(exc).__name__}
            admitted, reason = original_antigen_admission(metrics)
            metrics["original_antigen_admission"] = {
                "admitted": admitted, "reason": reason,
                "epitope_recall_floor": SOURCE_EPITOPE_RECALL_FLOOR,
                "threshold_origin": "five source complexes plus 15 translated nonbinder controls"}
            (output / "metrics.json").write_text(json.dumps(metrics, indent=2))
            (output / "run-status.json").write_text(json.dumps({
                "status": "completed", "identity": case_id, "target": case["target"],
                "seed": case["seed"], "purpose": registration["purpose"],
                "registration_sha256": sha(registration_path),
                "source_sequence_control": True,
                "native_request_sha256": sha(output / "evaluation/sequence-only.json"),
                "structure_sha256": sha(Path(result["structure_path"])),
                "metrics_sha256": sha(output / "metrics.json"),
                "admitted": admitted, "reason": reason,
            }, indent=2))
        except BaseException as exc:
            (output / "run-status.json").write_text(json.dumps({
                "status": "failed", "identity": case_id, "error_type": type(exc).__name__,
                "error": str(exc)[:500],
            }, indent=2))
            raise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--registration", type=Path, required=True)
    parser.add_argument("--case-id", required=True)
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args()
    registration = json.loads(args.registration.read_text())
    if args.preflight:
        case, *rest = validate_registration(registration, args.registration, args.case_id,
                                            allow_draft=True)
        print(json.dumps({"status": "inputs_verified_no_model_call", "identity": case["identity"]}))
    else:
        asyncio.run(run_case(registration, args.registration, args.case_id))


if __name__ == "__main__":
    main()
