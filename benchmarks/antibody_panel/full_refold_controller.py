"""One-time sequential controller for a frozen source-refold calibration cohort.

Never retries a started case. A resource shortfall leaves untouched cases pending
for a separate, explicitly audited continuation rather than spending their budget.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from benchmarks.antibody_panel.full_refold_control import (
    gpu_guard, validate_registration, verify_ref)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path: Path, data: dict) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    os.replace(temporary, path)


def preflight(registration_path: Path, expected_sha: str):
    if sha(registration_path) != expected_sha:
        raise ValueError("Registration SHA differs from launch command")
    registration = json.loads(registration_path.read_text())
    if registration.get("status") != "frozen" or registration.get("purpose") != "scientific_positive_control":
        raise ValueError("Only frozen scientific positive controls may launch")
    if registration.get("controller_sha256") != sha(Path(__file__)):
        raise ValueError("Controller code differs from frozen registration")
    smoke_path = verify_ref(registration["smoke_audit_ref"])
    smoke = json.loads(smoke_path.read_text())
    if (smoke.get("status") != "smoke_audited" or
            smoke.get("scientific_refold_count") != 0 or
            smoke.get("atomic_sequence_verified") is not True):
        raise ValueError("Independent real-tool smoke audit is missing")
    for case in registration["cases"]:
        validate_registration(registration, registration_path, case["identity"])
    return registration


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--registration", type=Path, required=True)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args()
    registration = preflight(args.registration, args.expected_sha256)
    if args.preflight:
        print(json.dumps({"status": "frozen_science_preflight_passed_no_model_call",
                          "cases": len(registration["cases"])}))
        return

    root = Path(registration["science_root"])
    if root.exists():
        raise ValueError("One-time science root already exists")
    root.mkdir(parents=True)
    with (root / "controller.lock").open("x") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = {
            "identity": registration["controller_identity"],
            "registration_sha256": args.expected_sha256,
            "controller_pid": os.getpid(), "started_at": now(),
            "status": "running", "current": None,
            "started": [], "completed": [], "failed": [],
            "pending": [case["identity"] for case in registration["cases"]],
        }
        status_path = root / "controller-status.json"
        atomic_json(status_path, state)
        for case in registration["cases"]:
            identity = case["identity"]
            if Path(case["output"]).exists():
                raise ValueError("Pending case output unexpectedly exists")
            try:
                validate_registration(registration, args.registration, identity)
            except (ValueError, KeyError) as exc:
                state["status"] = "provenance_changed_untouched_cases_pending"
                state["provenance_block"] = {"at": now(), "case": identity,
                                             "type": type(exc).__name__,
                                             "detail": str(exc)[:300]}
                atomic_json(status_path, state)
                return
            try:
                gpu_guard(case["gpu_uuid"])
            except (RuntimeError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
                state["status"] = "resource_wait_untouched_cases_pending"
                state["resource_block"] = {"at": now(), "case": identity,
                                           "type": type(exc).__name__,
                                           "detail": str(exc)[:300]}
                atomic_json(status_path, state)
                return
            log_path = root / (identity + ".log")
            env = os.environ.copy()
            env["PYTHONPATH"] = ":".join(registration["required_pythonpath"])
            command = [registration["runtime_python"],
                       registration["runner_path"],
                       "--registration", str(args.registration),
                       "--case-id", identity]
            with log_path.open("x") as log:
                child = subprocess.Popen(command, cwd="/data/tyy/dev/protein_memory",
                                         env=env, stdin=subprocess.DEVNULL,
                                         stdout=log, stderr=subprocess.STDOUT)
                state["started"].append({"identity": identity,
                                         "pid": child.pid, "at": now()})
                state["pending"].remove(identity)
                state["current"] = {"identity": identity, "pid": child.pid}
                atomic_json(status_path, state)
                return_code = child.wait()
            run_status_path = Path(case["output"]) / "run-status.json"
            run_status = (json.loads(run_status_path.read_text())
                          if run_status_path.is_file() else None)
            outcome = {"identity": identity, "pid": child.pid,
                       "exit_code": return_code, "at": now(),
                       "run_status": run_status}
            if return_code == 0 and run_status and run_status.get("status") == "completed":
                state["completed"].append(outcome)
            else:
                state["failed"].append(outcome)
            state["current"] = None
            atomic_json(status_path, state)
        state["status"] = "completed_with_retained_failures" if state["failed"] else "completed"
        state["finished_at"] = now()
        atomic_json(status_path, state)


if __name__ == "__main__":
    main()
