"""Launch two once-only engineering Agent rounds; no scientific arms."""
import json
import os
import subprocess
import time
from pathlib import Path

ROOT = Path("/home/zkln/.opendde_harness/protea/antibody-panel-20261004")
PY = "/data/tyy/protea-diffusion-loop-20261003/local-memory-runtime/laya-venv/bin/python"
SCRIPT = "/data/tyy/dev/protein_memory/benchmarks/antibody_panel/smoke_panel_agent_round.py"
LAUNCH = ROOT / "agent-round-smoke-launch-v1.json"
PAIRS = (("llm_cdr_edit", "strong_text", 1),
         ("diffusion_cdr_generation", "full_laya_dream", 2))
if LAUNCH.exists() or any((ROOT / ("agent-round-smoke-" + p + "-" + a + "-v1")).exists()
                          for p, a, _ in PAIRS):
    raise RuntimeError("Agent round smoke already launched or output exists")
env = dict(os.environ,
    PYTHONPATH=":".join([str(ROOT / "science-deps"), str(ROOT / "runtime-source-snapshot"),
                          "/data/tyy/dev/protein_memory", "/data/tyy/dev/protein_memory/src"]),
    OPENDDE_HARNESS_NODE="/data/tyy/protea-diffusion-loop-20261003/runtime/node-v22.20.0")
rows = []
for paradigm, arm, gpu in PAIRS:
    log = ROOT / ("agent-round-smoke-" + paradigm + "-" + arm + "-v1.log")
    with log.open("x") as handle:
        p = subprocess.Popen([PY, SCRIPT, "--paradigm", paradigm, "--arm", arm,
                              "--gpu", str(gpu)], stdin=subprocess.DEVNULL,
                             stdout=handle, stderr=subprocess.STDOUT,
                             env=env, start_new_session=True)
    rows.append({"paradigm": paradigm, "arm": arm, "gpu": gpu,
                 "pid": p.pid, "log": str(log), "scientific": False})
LAUNCH.write_text(json.dumps({"started_at": time.time(), "runs": rows}, indent=2))
print(json.dumps(rows))
