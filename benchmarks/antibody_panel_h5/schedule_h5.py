"""One-shot bounded scheduler for the frozen 90-run H5-137 cohort."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

ROOT = Path.home() / ".opendde_harness/protea/antibody-panel-20261004/science-H5-137-v1"
REPO = Path("/data/tyy/dev/protein_memory")
RUNTIME = ROOT / "runtime-source"
PYTHON = Path("/data/tyy/protea-diffusion-loop-20261003/local-memory-runtime/laya-venv/bin/python")
CONFIG = Path.home() / ".opendde_harness/config.json"
PYTHONPATH = ":".join((str(ROOT.parent / "science-deps"), str(RUNTIME),
    str(ROOT.parent / "runtime-source-snapshot"), str(REPO), str(REPO / "src"),
    "/data/tyy/dev/release/OpenDDE-Harness"))
STATUS = ROOT / "scheduler-status.json"
EVENTS = ROOT / "scheduler-events.jsonl"
STARTUP = ROOT / "scheduler-startup.json"
GUARD = threading.Lock()
STOP = threading.Event()
progress = {"status": "preparing", "started": [], "completed": [],
            "failed": [], "pending": 90, "active": [], "stop_reason": None}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write_status():
    temporary = STATUS.with_suffix(".tmp")
    temporary.write_text(json.dumps(progress, indent=2) + "\n")
    os.replace(temporary, STATUS)


def event(kind, row=None, **detail):
    with GUARD:
        item = {"at": datetime.now(timezone.utc).isoformat(), "event": kind,
                "identity": row["identity"] if row else None, **detail}
        with EVENTS.open("a") as stream:
            stream.write(json.dumps(item, sort_keys=True) + "\n")
        if kind == "started":
            progress["started"].append(item)
            progress["active"].append(item["identity"])
            progress["pending"] -= 1
        elif kind in {"completed", "failed"}:
            progress[kind].append(item)
            progress["active"].remove(item["identity"])
        elif kind == "stopped":
            progress["stop_reason"] = detail.get("reason")
        _write_status()


def health():
    if os.statvfs(ROOT).f_bavail * os.statvfs(ROOT).f_frsize < 50 * 1024**3:
        raise RuntimeError("Less than 50 GiB artifact space")
    for port in (18827, 18828, 8093):
        with urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as reply:
            if reply.status != 200:
                raise RuntimeError("Required service unhealthy: " + str(port))


def worker(uuid, rows):
    for row in rows:
        if STOP.is_set():
            return
        registration = ROOT / "registrations" / (row["identity"] + ".json")
        if Path(row["output"]).exists():
            STOP.set()
            event("stopped", row, reason="Registered output already exists")
            return
        try:
            health()
            environment = os.environ.copy()
            environment.update(PYTHONPATH=PYTHONPATH, PYTHONDONTWRITEBYTECODE="1")
            log = ROOT / "logs" / (row["identity"] + ".log")
            with log.open("x") as stream:
                process = subprocess.Popen((str(PYTHON), "-m",
                    "benchmarks.antibody_panel_h5.panel_run_h5", "--registration",
                    str(registration), "--config", str(CONFIG)),
                    cwd=RUNTIME, env=environment, stdin=subprocess.DEVNULL,
                    stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
            event("started", row, pid=process.pid, registration_sha256=digest(registration), gpu_uuid=uuid)
            code = process.wait()
            final = Path(row["output"]) / "agent/run-status.json"
            run_status = json.loads(final.read_text()).get("status") if final.exists() else None
            kind = "completed" if code == 0 and run_status == "completed" else "failed"
            event(kind, row, pid=process.pid, exit_code=code,
                  run_status=run_status, output_exists=Path(row["output"]).exists())
            if not Path(row["output"]).exists():
                STOP.set()
                event("stopped", row, reason="Preflight failed before registered output")
                return
        except Exception as exc:
            STOP.set()
            event("stopped", row, reason=type(exc).__name__ + ": " + str(exc)[:200])
            return


def main():
    if any(path.exists() for path in (STARTUP, STATUS, EVENTS)):
        raise RuntimeError("H5 scheduler was already attempted; never restart")
    cohort_path = ROOT / "cohort.json"
    cohort = json.loads(cohort_path.read_text())
    gate = json.loads((ROOT / "preflight-gate.json").read_text())
    if cohort.get("status") != "frozen" or len(cohort.get("runs", [])) != 90:
        raise RuntimeError("Complete frozen H5 cohort required")
    if gate.get("status") != "passed" or cohort["preflight_gate"]["sha256"] != digest(ROOT / "preflight-gate.json"):
        raise RuntimeError("Frozen H5 preflight gate changed")
    if list((ROOT / "runs").iterdir()):
        raise RuntimeError("Scientific outputs already exist")
    health()
    queues = defaultdict(list)
    for row in cohort["runs"]:
        queues[row["gpu_uuid"]].append(row)
    if len(queues) != 4 or sum(map(len, queues.values())) != 90:
        raise RuntimeError("Incomplete four-GPU queue assignment")
    progress["status"] = "running"
    STARTUP.write_text(json.dumps({"status": "started", "pid": os.getpid(),
        "cohort_sha256": digest(cohort_path), "rows": 90,
        "workers": len(queues), "started_at": datetime.now(timezone.utc).isoformat()}, indent=2))
    _write_status()
    threads = [threading.Thread(target=worker, args=(uuid, rows), name=uuid)
               for uuid, rows in queues.items()]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    with GUARD:
        progress["status"] = "stopped" if STOP.is_set() else "all_rows_attempted"
        _write_status()


if __name__ == "__main__":
    main()
