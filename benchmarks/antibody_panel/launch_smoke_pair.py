"""Start each once-only engineering GPU smoke exactly once; no science arms."""
import json
import os
import subprocess
import time
from pathlib import Path

ROOT = Path("/home/zkln/.opendde_harness/protea/antibody-panel-20261004")
PY = "/data/tyy/protea-diffusion-loop-20261003/local-memory-runtime/laya-venv/bin/python"
SCRIPT = "/data/tyy/dev/protein_memory/benchmarks/antibody_panel/smoke_panel_tools.py"
SNAP = ROOT / "runtime-source-snapshot"
DEPS = ROOT / "science-deps"
LAUNCH = ROOT / "agent-tool-smoke-launch-v1.json"

if LAUNCH.exists():
    raise RuntimeError("Smoke pair already launched; use original PIDs")
rows = []
for kind in ("llm_cdr_edit", "diffusion_cdr_generation"):
    if (ROOT / ("agent-tool-smoke-" + kind + "-v1")).exists():
        raise RuntimeError("Smoke output already exists; refuse to rerun")
env = dict(os.environ,
    PYTHONPATH=":".join([str(DEPS), str(SNAP), "/data/tyy/dev/protein_memory",
        "/data/tyy/dev/protein_memory/src"]),
    OPENDDE_HARNESS_NODE="/data/tyy/protea-diffusion-loop-20261003/runtime/node-v22.20.0")
for kind, gpu in (("llm_cdr_edit", 1), ("diffusion_cdr_generation", 2)):
    log = (ROOT / ("agent-tool-smoke-" + kind + "-v1.log")).open("x")
    process = subprocess.Popen([PY, SCRIPT, "--kind", kind, "--gpu-index", str(gpu)],
                               env=env, stdin=subprocess.DEVNULL, stdout=log,
                               stderr=subprocess.STDOUT, start_new_session=True)
    rows.append({"paradigm": kind, "pid": process.pid, "gpu_index": gpu,
                 "log": log.name, "engineering_only": True})
    log.close()
LAUNCH.write_text(json.dumps({"launched_at": time.time(),
    "scientific": False, "runs": rows}, indent=2))
print(json.dumps(rows))
