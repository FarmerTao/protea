"""One-time H5-137 registration; requires green preflight and absent root files."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

REPO = Path("/data/tyy/dev/protein_memory")
H4 = Path.home() / ".opendde_harness/protea/antibody-panel-20261004/science-H4-v1"
ROOT = H4.parent / "science-H5-137-v1"
NEW_CODE = ROOT / "runtime-source/benchmarks/antibody_panel_h5"
IDENTITY_PREFIX = "antibody-panel-H5-137-v1"
KIND = "antibody-panel-context-H5-137-v1"
GPUS = (
    "GPU-29046477-76f7-ef4e-1e5f-cae927a2ef1a",  # host05 GPU0
    "GPU-1ff44b4a-0ada-17dc-f50a-c30a2300d596",  # GPU1
    "GPU-4b61613d-f396-13c5-5b03-6e184232c536",  # GPU4
    "GPU-233d7e7e-43ee-6698-ad44-509ac33956b7",  # GPU7
)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def reference(path):
    return {"path": str(path), "sha256": sha(path)}


def main():
    if not ROOT.is_dir() or (ROOT / "cohort.json").exists():
        raise RuntimeError("H5 root missing or already registered")
    gate = ROOT / "preflight-gate.json"
    preflight = json.loads(gate.read_text())
    if preflight.get("status") != "passed" or preflight.get("science_slots") != 0:
        raise RuntimeError("Independent H5 preflight gate not passed")
    old = json.loads((H4 / "runs/antibody-panel-H4-v1-PDL1-llm_cdr_edit-s101-full_laya_dream/registration.json").read_text())
    h4_cohort = json.loads((H4 / "cohort.json").read_text())
    if h4_cohort["status"] != "frozen" or h4_cohort["history_records"] != 25:
        raise RuntimeError("Matched frozen H4 history unavailable")
    sources = list(old["sources"])
    for item in sources:
        if sha(item["path"]) != item["sha256"]:
            raise RuntimeError("Previously frozen source changed: " + item["path"])
    formal = json.loads((ROOT / "formal-source-manifest.json").read_text())
    if formal.get("formal_root") != str(REPO / "benchmarks/antibody_panel_h5"):
        raise RuntimeError("Formal primary source root mismatch")
    for path in sorted(NEW_CODE.glob("*.py")):
        if not path.is_file():
            raise RuntimeError("H5 source missing")
        if formal["sha256_by_name"].get(path.name) != sha(path):
            raise RuntimeError("Host-local runtime differs from formal primary source: " + path.name)
        sources.append(reference(path))
    if len({row["path"] for row in sources}) != len(sources):
        raise RuntimeError("Duplicate frozen source")
    protocol = reference(ROOT / "PROTOCOL.md")
    calibration = reference(ROOT / "calibration-controls.jsonl")
    rows = []
    targets = ("PDL1", "HER2", "EGFR", "IL7RA", "TNF")
    paradigms = ("llm_cdr_edit", "diffusion_cdr_generation")
    arms = ("strong_text", "old_full", "new_full")
    for target in targets:
        for paradigm in paradigms:
            for seed in (101, 102, 103):
                order = arms[(seed - 101) % 3:] + arms[:(seed - 101) % 3]
                for arm in order:
                    identity = f"{IDENTITY_PREFIX}-{target}-{paradigm}-s{seed}-{arm}"
                    rows.append({"order": len(rows) + 1, "identity": identity,
                                 "target": target, "paradigm": paradigm,
                                 "seed": seed, "arm": arm,
                                 "gpu_uuid": GPUS[(len(rows)) % len(GPUS)],
                                 "output": str(ROOT / "runs" / identity)})
    if len(rows) != 90 or len({row["identity"] for row in rows}) != 90:
        raise RuntimeError("Incomplete H5 matrix")
    (ROOT / "registrations").mkdir(exist_ok=False)
    (ROOT / "logs").mkdir(exist_ok=False)
    (ROOT / "runs").mkdir(exist_ok=False)
    cohort = {
        "status": "frozen", "kind": KIND, "created_at": datetime.now(timezone.utc).isoformat(),
        "targets": targets, "paradigms": paradigms, "arms": arms,
        "seeds": (101, 102, 103), "rounds_per_run": 10, "slots_per_round": 4,
        "history_manifest_sha256": h4_cohort["history_manifest_sha256"],
        "history_records": 25, "protocol_ref": protocol,
        "calibration_ref": calibration, "preflight_gate": reference(gate),
        "formal_source_manifest": reference(ROOT / "formal-source-manifest.json"),
        "primary": "original-antigen-admitted predicted pair-ipTM A40; all fixed slots",
        "secondary": "H4-definition predicted pair-ipTM A40, structure distributions and cost",
        "source_code_count": len(sources), "rows": 90, "runs": rows,
        "failure_replacement": False, "alpha_reset": False,
        "source_complex_is_unscored_condition": True,
    }
    cohort_path = ROOT / "cohort.json"
    cohort_path.write_text(json.dumps(cohort, indent=2))
    cohort_ref = reference(cohort_path)
    for row in rows:
        run = {"status": "frozen", "kind": KIND,
               "cohort_manifest": cohort_ref,
               **{key: row[key] for key in ("identity", "arm", "target", "paradigm", "seed", "gpu_uuid", "output")},
               "rounds": 10, "slots_per_round": 4,
               "model": h4_cohort["provider_model"],
               "node_runtime": old["node_runtime"],
               "sources": sources,
               "protocol_ref": protocol, "calibration_ref": calibration}
        (ROOT / "registrations" / (row["identity"] + ".json")).write_text(json.dumps(run, indent=2))
    receipt = {"status": "frozen", "cohort_sha256": cohort_ref["sha256"],
               "registration_count": len(rows), "sources_per_run": len(sources),
               "protocol_sha256": protocol["sha256"],
               "calibration_sha256": calibration["sha256"],
               "created_at": cohort["created_at"]}
    (ROOT / "registration-receipt.json").write_text(json.dumps(receipt, indent=2))
    print(json.dumps(receipt))


if __name__ == "__main__":
    main()
