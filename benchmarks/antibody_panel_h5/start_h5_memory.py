"""Start one isolated H5 memory service; refuses existing port or root."""
from pathlib import Path
import json
import os
import shutil
import socket
import subprocess
import time

root = Path.home() / ".opendde_harness/protea/antibody-panel-20261004/science-H5-137-v1/context-memory"
repo = Path("/data/tyy/dev/protein_memory")
runtime = Path("/data/tyy/protea-diffusion-loop-20261003/local-memory-runtime")
port = 18828
with socket.socket() as connection:
    if connection.connect_ex(("127.0.0.1", port)) == 0:
        raise RuntimeError("H5 port already occupied; never restart an existing service")
root.mkdir(parents=True, exist_ok=False)
memory = root / "memory"
memory.mkdir()
(memory / "everos.toml").write_text(
    '[llm]\nmodel="harness-model-service"\napi_key="harness-placeholder-not-a-key"\n'
    'base_url="http://harness-model-service.invalid"\n'
    '[multimodal]\nmodel="harness-model-service"\napi_key="harness-placeholder-not-a-key"\n'
    'base_url="http://harness-model-service.invalid"\n')
shutil.copy2(runtime / "memory-venv/lib/python3.12/site-packages/everos/config/default_ome.toml",
             memory / "ome.toml")
env = dict(os.environ,
    PYTHONPYCACHEPREFIX=str(root / "pycache"),
    PYTHONPATH=str(repo / "src") + ":/data/tyy/dev/release/OpenDDE-Harness",
    OPENDDE_HARNESS_NODE="/data/tyy/protea-diffusion-loop-20261003/runtime/node-v22.20.0",
    CUDA_VISIBLE_DEVICES="", OMP_NUM_THREADS="4",
    PROTEIN_MEMORY_LAYA_URL="http://127.0.0.1:8093",
    PROTEIN_MEMORY_ARTIFACT_ROOTS=str(root.parents[1]),
    PROTEIN_MEMORY_FOLDSEEK=str(root.parents[1] / "tools/foldseek-official-avx2/foldseek/bin/foldseek"))
cmd = [str(runtime / "memory-venv/bin/python"), "-m",
       "opendde_harness.plugin.memory.protea.server", "--root", str(memory),
       "--config", str(Path.home() / ".opendde_harness/config.json"),
       "--port", str(port)]
with (root / "service.log").open("w") as log:
    process = subprocess.Popen(cmd, env=env, cwd=repo, stdout=log,
                               stderr=log, stdin=subprocess.DEVNULL,
                               start_new_session=True)
receipt = {"pid": process.pid, "port": port, "root": str(root),
           "started_at": time.time(), "scientific_run_started": False,
           "code_origin": "same-version official memory service",
           "config_origin": "existing host config; credentials not exported"}
(root / "startup.json").write_text(json.dumps(receipt, indent=2))
print(json.dumps(receipt))
