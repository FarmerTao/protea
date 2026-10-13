"""Start only the first frozen matched scientific pair, once.

Each child independently rechecks all registered sources and its GPU lease.
The remaining 58 rows stay registered but unstarted until actual first-round
provider, evaluation, and full-memory observations can be inspected.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path
from urllib.request import urlopen

from benchmarks.antibody_panel.panel_run_h4 import _verify_registration


ROOT = Path("/home/zkln/.opendde_harness/protea/antibody-panel-20261004/science-H4-v1")
REPO = Path("/data/tyy/dev/protein_memory")
PYTHON = Path("/data/tyy/protea-diffusion-loop-20261003/local-memory-runtime/laya-venv/bin/python")
CONFIG = Path("/home/zkln/.opendde_harness/config.json")
PYTHONPATH = ":".join((
    "/home/zkln/.opendde_harness/protea/antibody-panel-20261004/science-deps",
    "/home/zkln/.opendde_harness/protea/antibody-panel-20261004/runtime-source-snapshot",
    str(REPO), str(REPO / "src"),
))


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    cohort = json.loads((ROOT / "cohort.json").read_text())
    assert cohort["status"] == "frozen" and len(cohort["runs"]) == 60
    assert [x["order"] for x in cohort["runs"][:2]] == [1, 2]
    first = cohort["runs"][:2]
    if (ROOT / "first-pair-startup.json").exists() or (ROOT / "logs").exists():
        raise RuntimeError("Scientific first-pair launch already attempted")
    if any(Path(x["output"]).exists() for x in first):
        raise RuntimeError("A registered first-pair output already exists")
    if not CONFIG.is_file() or not PYTHON.is_file():
        raise RuntimeError("Provider runtime unavailable")
    if os.statvfs(ROOT).f_bavail * os.statvfs(ROOT).f_frsize < 30 * 1024**3:
        raise RuntimeError("Less than 30 GiB free on scientific artifact disk")
    with urlopen("http://127.0.0.1:18827/health", timeout=5) as response:
        if response.status != 200:
            raise RuntimeError("Scientific memory service not healthy")
    for row in first:
        registration = ROOT / "registrations" / (row["identity"] + ".json")
        _verify_registration(json.loads(registration.read_text()), registration)
    env = os.environ.copy()
    env["PYTHONPATH"] = PYTHONPATH
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    logs = ROOT / "logs"
    logs.mkdir(exist_ok=False)
    started = []
    result = {"status": "starting", "cohort_sha256": sha(ROOT / "cohort.json"),
              "started_at": time.time(), "runs": started,
              "remaining_registered_unstarted": 60}
    status_path = ROOT / "first-pair-startup.json"
    status_path.write_text(json.dumps(result, indent=2) + "\n")
    try:
        for row in first:
            registration = ROOT / "registrations" / (row["identity"] + ".json")
            path = logs / (row["identity"] + ".log")
            with path.open("x") as handle:
                process = subprocess.Popen((str(PYTHON), "-m",
                    "benchmarks.antibody_panel.panel_run_h4", "--registration",
                    str(registration), "--config", str(CONFIG)),
                    cwd=REPO, env=env, stdin=subprocess.DEVNULL,
                    stdout=handle, stderr=subprocess.STDOUT, start_new_session=True)
            started.append({"order": row["order"], "identity": row["identity"],
                            "pid": process.pid, "registration_sha256": sha(registration),
                            "gpu_uuid": row["gpu_uuid"], "log": str(path),
                            "scientific": True})
            result["remaining_registered_unstarted"] = 60 - len(started)
            status_path.write_text(json.dumps(result, indent=2) + "\n")
        result["status"] = "two_first_runs_started"
    except Exception as exc:
        result.update(status="partial_launch_failed", error_type=type(exc).__name__)
        raise
    finally:
        status_path.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
