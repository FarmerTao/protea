"""Once-only bounded scheduler for the 58 preregistered antibody trajectories.

Starts only after an independent first-round evidence gate is written.  One
worker per GPU serializes its assigned rows; a failed run is retained, never
retried or replaced.  A preflight failure stops new launches.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen


ROOT = Path("/home/zkln/.opendde_harness/protea/antibody-panel-20261004/science-H4-v1")
REPO = Path("/data/tyy/dev/protein_memory")
PYTHON = Path("/data/tyy/protea-diffusion-loop-20261003/local-memory-runtime/laya-venv/bin/python")
CONFIG = Path("/home/zkln/.opendde_harness/config.json")
PYTHONPATH = ":".join((
    "/home/zkln/.opendde_harness/protea/antibody-panel-20261004/science-deps",
    "/home/zkln/.opendde_harness/protea/antibody-panel-20261004/runtime-source-snapshot",
    str(REPO), str(REPO / "src"),
))
STARTUP = ROOT / "remaining-scheduler-startup.json"
STATUS = ROOT / "remaining-scheduler-status.json"
EVENTS = ROOT / "remaining-scheduler-events.jsonl"
GUARD = threading.Lock()
STOP = threading.Event()
progress = {"status": "preparing", "started": [], "completed": [],
            "failed": [], "pending": 58, "active": [], "stop_reason": None}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_progress():
    STATUS.write_text(json.dumps(progress, indent=2) + "\n")


def event(kind: str, row: dict | None = None, **details):
    with GUARD:
        item = {"at": datetime.now(timezone.utc).isoformat(), "event": kind,
                "identity": row["identity"] if row else None, **details}
        with EVENTS.open("a") as handle:
            handle.write(json.dumps(item, sort_keys=True) + "\n")
        if kind == "started":
            progress["started"].append(item)
            progress["active"].append(item["identity"])
            progress["pending"] -= 1
        elif kind in {"completed", "failed"}:
            progress[kind].append(item)
            progress["active"].remove(item["identity"])
        elif kind == "stopped":
            progress["stop_reason"] = details.get("reason")
        write_progress()


def health():
    if os.statvfs(ROOT).f_bavail * os.statvfs(ROOT).f_frsize < 20 * 1024**3:
        raise RuntimeError("Less than 20 GiB artifact space; stop new launches")
    with urlopen("http://127.0.0.1:18827/health", timeout=5) as response:
        if response.status != 200:
            raise RuntimeError("Memory service unhealthy; stop new launches")


def original_alive(uuid: str, first: list[dict]) -> bool:
    return any(row["gpu_uuid"] == uuid and Path("/proc", str(row["pid"])).exists()
               for row in first)


def worker(uuid: str, rows: list[dict], first: list[dict]):
    for row in rows:
        while original_alive(uuid, first) and not STOP.is_set():
            time.sleep(15)
        if STOP.is_set():
            return
        registration = ROOT / "registrations" / (row["identity"] + ".json")
        output = Path(row["output"])
        if output.exists():
            STOP.set()
            event("stopped", row, reason="Registered output existed before launch")
            return
        try:
            health()
            if STOP.is_set():
                return
            log = ROOT / "logs" / (row["identity"] + ".log")
            env = os.environ.copy()
            env.update(PYTHONPATH=PYTHONPATH, PYTHONDONTWRITEBYTECODE="1")
            with log.open("x") as handle:
                proc = subprocess.Popen((str(PYTHON), "-m",
                    "benchmarks.antibody_panel.panel_run_h4", "--registration",
                    str(registration), "--config", str(CONFIG)),
                    cwd=REPO, env=env, stdin=subprocess.DEVNULL,
                    stdout=handle, stderr=subprocess.STDOUT, start_new_session=True)
            event("started", row, pid=proc.pid,
                  registration_sha256=sha(registration), gpu_uuid=uuid)
            code = proc.wait()
            final = output / "agent/run-status.json"
            run_status = json.loads(final.read_text()).get("status") if final.exists() else None
            if code == 0 and run_status == "completed":
                event("completed", row, pid=proc.pid, exit_code=code,
                      run_status=run_status)
            else:
                event("failed", row, pid=proc.pid, exit_code=code,
                      run_status=run_status, output_exists=output.exists())
                if not output.exists():
                    STOP.set()
                    event("stopped", row, reason="Preflight failed before run output")
                    return
        except Exception as exc:
            STOP.set()
            event("stopped", row, reason=type(exc).__name__ + ": " + str(exc)[:200])
            return


def main():
    if STARTUP.exists() or STATUS.exists() or EVENTS.exists():
        raise RuntimeError("Remaining scheduler already attempted")
    cohort = json.loads((ROOT / "cohort.json").read_text())
    first_launch = json.loads((ROOT / "first-pair-startup.json").read_text())
    gate = json.loads((ROOT / "first-round-gate.json").read_text())
    if cohort["status"] != "frozen" or len(cohort["runs"]) != 60:
        raise RuntimeError("Complete frozen cohort missing")
    if first_launch["cohort_sha256"] != sha(ROOT / "cohort.json"):
        raise RuntimeError("First-pair cohort mismatch")
    if gate.get("status") != "passed" or gate.get("cohort_sha256") != sha(ROOT / "cohort.json"):
        raise RuntimeError("First-round real-evidence gate is absent")
    if [x["order"] for x in first_launch["runs"]] != [1, 2]:
        raise RuntimeError("Unexpected first-pair startup")
    if len(list((ROOT / "runs").iterdir())) != 2:
        raise RuntimeError("Unexpected science outputs before scheduler")
    health()
    queues = defaultdict(list)
    for row in cohort["runs"][2:]:
        queues[row["gpu_uuid"]].append(row)
    if len(queues) != 7 or sum(map(len, queues.values())) != 58:
        raise RuntimeError("Remaining registered GPU queues incomplete")
    progress["status"] = "running"
    startup = {"status": "started", "pid": os.getpid(),
               "cohort_sha256": sha(ROOT / "cohort.json"),
               "first_round_gate_sha256": sha(ROOT / "first-round-gate.json"),
               "rows": 58, "workers": len(queues),
               "started_at": datetime.now(timezone.utc).isoformat()}
    STARTUP.write_text(json.dumps(startup, indent=2) + "\n")
    write_progress()
    workers = [threading.Thread(target=worker,
                args=(uuid, rows, first_launch["runs"]), name=uuid)
               for uuid, rows in queues.items()]
    for thread in workers:
        thread.start()
    for thread in workers:
        thread.join()
    with GUARD:
        progress["status"] = "stopped" if STOP.is_set() else "all_rows_attempted"
        write_progress()


if __name__ == "__main__":
    main()
