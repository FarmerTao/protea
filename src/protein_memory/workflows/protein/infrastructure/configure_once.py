"""Leased, inference-free BoltzGen source configuration; never resumes a claim."""

# Native workers keep their registered legacy imports in a separate process.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    import types as _types
    __package__ = "_protea_native_workflow"
    _namespace = _types.ModuleType(__package__)
    _namespace.__path__ = [str(_Path(__file__).resolve().parent)]
    _sys.modules.setdefault(__package__, _namespace)
    # Load discovery.common into the legacy namespace for subprocess isolation
    import importlib.util as _util
    _common_path = _Path(__file__).resolve().parents[2] / "discovery" / "common.py"
    _common_spec = _util.spec_from_file_location(f"{__package__}.common", _common_path)
    _common = _util.module_from_spec(_common_spec)
    _sys.modules[f"{__package__}.common"] = _common
    _common_spec.loader.exec_module(_common)

import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import time

from .common import exclusive, utcnow
from .native import prepare_sources, ref


def configure(config):
    folder = Path(config["root"]) / "setup" / config["configuration_lease_identity"]
    folder.mkdir(parents=True, exist_ok=True)
    exclusive(folder / "claim.json", dict(config=config, started_at=utcnow(), pid=os.getpid()))
    gpu = config["configuration_gpu_uuid"]
    lock_path = Path(config["lease_root"]) / (gpu + ".lock")
    acquired = False
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            samples = []
            for i in range(3):
                p = subprocess.run(["nvidia-smi", "--id=" + gpu,
                                    "--query-gpu=uuid,memory.used,memory.free", "--format=csv,noheader,nounits"],
                                   capture_output=True, text=True, check=True, timeout=15)
                identity, used, free = [s.strip() for s in p.stdout.strip().split(",")]
                if identity != gpu or int(used) >= 500 or int(free) < 24000:
                    raise RuntimeError("Configuration GPU is busy; no eviction or inference")
                samples.append(dict(gpu_uuid=gpu, used_mib=int(used), free_mib=int(free), at=utcnow()))
                if i < 2:
                    time.sleep(2)
            acquired = True
            exclusive(folder / "lease.json", dict(gpu_uuid=gpu, pid=os.getpid(), idle_samples=samples,
                                                   lease_identity=config["configuration_lease_identity"]))
            os.environ["PROTEA_LEASE_IDENTITY"] = config["configuration_lease_identity"]
            value = prepare_sources(config)
            receipt = dict(status="configured", manifest=ref(Path(value["root"]) / "source-manifest.json"),
                           native_inference_calls=0, gpu_configuration_query=True, finished_at=utcnow())
            exclusive(folder / "result.json", receipt)
            return receipt
        finally:
            exclusive(folder / "release.json", dict(acquired=acquired, released_at=utcnow(), pid=os.getpid()))


if __name__ == "__main__":
    if __package__ != "_protea_native_workflow":
        import sys
        os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]])
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    print(json.dumps(configure(json.loads(Path(args.config).read_text()))))
