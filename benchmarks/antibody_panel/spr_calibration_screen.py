"""Independent, label-blind SPR evaluator screen; no H5 state is read or written."""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import hashlib
import json
import os
import time
from pathlib import Path


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_and_validate(path: Path) -> tuple[dict, list[dict]]:
    reg = json.loads(path.read_text())
    if reg.get("status") != "frozen" or reg.get("kind") != "igdesign-spr-score-calibration-screen-v1":
        raise ValueError("Pilot registration is not frozen")
    for key in ("backend_config_ref", "requests_ref", "runner_ref", "complex_refold_ref",
                "complex_metrics_ref", "gpu_guard_ref", "fold_source_ref", "refold_backend_ref"):
        ref = reg[key]
        source = Path(ref["path"])
        if not source.is_file() or sha(source) != ref["sha256"]:
            raise ValueError(f"Registered asset changed: {key}")
    if sha(Path(__file__)) != reg["runner_ref"]["sha256"]:
        raise ValueError("Executing runner differs from frozen source")
    if Path(reg["controller_status_path"]).exists():
        raise ValueError("Controller already started; inspect original handle")
    request_lines = Path(reg["requests_ref"]["path"]).read_text().splitlines()
    if len(request_lines) != 144:
        raise ValueError("Expected 144 unique frozen request lines")
    if not 1 <= len(reg["cases"]) <= 121 or len({c["sample_id"] for c in reg["cases"]}) != len(reg["cases"]):
        raise ValueError("Expected two distinct pilot cases")
    if len({c["output"] for c in reg["cases"]}) != len(reg["cases"]):
        raise ValueError("Pilot outputs must be distinct")
    checked = []
    for case in reg["cases"]:
        idx = case["request_line_zero_based"]
        if type(idx) is not int or not 0 <= idx < len(request_lines):
            raise ValueError("Invalid request line index")
        raw = request_lines[idx]
        if hashlib.sha256(raw.encode()).hexdigest() != case["native_request_sha256"]:
            raise ValueError("Request digest differs from registration")
        if case["sample_id"] != case["native_request_sha256"][:20]:
            raise ValueError("Sample identifier is not derived from native request digest")
        if any(key in case for key in ("assay_label", "binder", "binding_replicates", "kd_nm")):
            raise ValueError("Assay label leaked into model registration")
        request = json.loads(raw)
        if request["name"] != "input_0000" or request["modelSeeds"] != [case["seed"]]:
            raise ValueError("Native singleton name or seed differs")
        sequences = {
            entry["proteinChain"]["id"][0]: entry["proteinChain"]["sequence"]
            for entry in request["sequences"]
        }
        if list(sequences) != ["H", "L", "A"] or request["covalent_bonds"]:
            raise ValueError("Three-chain sequence-only request differs")
        if sum(map(len, sequences.values())) > 700 or case["seed"] not in (101, 102, 103):
            raise ValueError("Frozen ACVR2B pilot length or seed differs")
        if any(set(s) - set("ACDEFGHIKLMNPQRSTVWY") for s in sequences.values()):
            raise ValueError("Noncanonical request sequence")
        if case["target"] not in {"IL17A", "ACVR2B", "FXI", "IL36R", "TSLP", "TNFRSF9"} or Path(case["output"]).exists():
            raise ValueError("Pilot target or fresh output contract differs")
        checked.append({"case": case, "sequences": sequences})
    if not reg["gpu_uuid"].startswith("GPU-"):
        raise ValueError("Physical GPU UUID required")
    if not Path(reg["lease_root"]).is_dir():
        raise ValueError("Existing GPU lease directory required")
    return reg, checked


async def run_case(reg: dict, item: dict, registration_path: Path) -> dict:
    case = item["case"]
    sequences = item["sequences"]
    output = Path(case["output"])
    lease = Path(reg["lease_root"]) / (reg["gpu_uuid"] + ".lock")
    output.mkdir(parents=True, exist_ok=False)
    (output / "registration-copy.json").write_text(json.dumps(reg, indent=2))
    started = time.time()
    try:
        import gemmi
        from benchmarks.antibody_panel.complex_metrics import interface_metrics
        from benchmarks.antibody_panel.complex_refold import ComplexRefold
        from benchmarks.antibody_panel.full_refold_control import gpu_guard
        with lease.open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            resources = gpu_guard(reg["gpu_uuid"], min_free_mib=60000)
            (output / "resource-samples.json").write_text(json.dumps(resources, indent=2))
            config = json.loads(Path(reg["backend_config_ref"]["path"]).read_text())["opendde_refold"]
            result = await ComplexRefold(config, reg["gpu_uuid"]).predict(
                sequences, case["seed"], output / "evaluation"
            )
            native = json.loads((output / "evaluation/sequence-only.json").read_text())
            if hashlib.sha256(json.dumps(native, sort_keys=True, separators=(",", ":")).encode()).hexdigest() != case["native_request_sha256"]:
                raise ValueError("Actual native request differs from frozen sample")
            confidence = json.loads(Path(result["confidence_paths"][0]).read_text())
            full = json.loads(Path(result["atom_confidence_path"]).read_text())
            metrics = interface_metrics(sequences, ["H", "L"], confidence, full)
            predicted = gemmi.read_structure(result["structure_path"])
            chains = {c.name: c for c in predicted[0]}
            for name, sequence in sequences.items():
                observed = "".join(gemmi.find_tabulated_residue(r.name).one_letter_code
                                   for r in chains[name])
                if observed != sequence:
                    raise ValueError(f"Predicted atom sequence differs for chain {name}")
            metrics.update({"score_scope": "independent_igdesign_spr_screen",
                            "case_id_excluded_from_model_request": True,
                            "elapsed_seconds": time.time() - started})
            (output / "metrics.json").write_text(json.dumps(metrics, indent=2))
        status = {"status": "completed", "sample_id": case["sample_id"],
                  "target": case["target"], "seed": case["seed"],
                  "registration_sha256": sha(registration_path),
                  "native_request_sha256": case["native_request_sha256"],
                  "native_request_file_sha256": sha(output / "evaluation/sequence-only.json"),
                  "structure_sha256": sha(Path(result["structure_path"])),
                  "metrics_sha256": sha(output / "metrics.json"),
                  "elapsed_seconds": time.time() - started}
    except BaseException as exc:
        status = {"status": "failed", "sample_id": case["sample_id"],
                  "error_type": type(exc).__name__, "error": str(exc)[:500],
                  "elapsed_seconds": time.time() - started}
    (output / "run-status.json").write_text(json.dumps(status, indent=2))
    return status


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("registration", type=Path)
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args()
    reg, cases = load_and_validate(args.registration)
    if args.preflight:
        print(json.dumps({"status": "inputs_verified_no_model_call", "cases": len(cases),
                          "targets": sorted({x["target"] for x in reg["cases"]})}))
        return
    with Path(reg["controller_status_path"]).open("x") as handle:
        json.dump({"status": "running", "pid": os.getpid(),
                   "registration_sha256": sha(args.registration), "started_at_unix": time.time()}, handle)
    outcomes = []
    for item in cases:
        outcomes.append(asyncio.run(run_case(reg, item, args.registration)))
        Path(reg["controller_status_path"]).write_text(json.dumps(dict(status="running",pid=os.getpid(),completed=len(outcomes),outcomes=outcomes)))
    controller = {"status": "completed" if all(x["status"] == "completed" for x in outcomes)
                  else "completed_with_failures", "outcomes": outcomes}
    Path(reg["controller_status_path"]).write_text(json.dumps(controller, indent=2))
    print(json.dumps(controller))


if __name__ == "__main__":
    main()
