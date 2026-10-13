"""One real Agent-controlled antibody design round in an isolated scope."""
import argparse
import asyncio
import fcntl
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

from benchmarks.antibody_panel.panel_agent import run_agent
from benchmarks.antibody_panel.panel_backend import PanelBackend
from benchmarks.antibody_panel.panel_memory import PanelMemory

ROOT = Path("/home/zkln/.opendde_harness/protea/antibody-panel-20261004")
GPU_LEASES = Path("/data/tyy/protea-diffusion-loop-20261003/leases")


async def run(paradigm: str, arm: str, gpu: int, version: int):
    identity = "engineering-agent-" + paradigm + "-" + arm + f"-v{version}-20261004"
    output = ROOT / ("agent-round-smoke-" + paradigm + "-" + arm + f"-v{version}")
    if output.exists():
        raise RuntimeError("This engineering Agent round was already attempted")
    output.mkdir()
    status = {"identity": identity, "status": "checking", "scientific": False,
              "started_at": time.time(), "pid": os.getpid(), "max_rounds": 1,
              "max_evaluations": 1}
    (output / "status.json").write_text(json.dumps(status, indent=2))
    uuid = subprocess.check_output(["nvidia-smi", "-i", str(gpu),
                "--query-gpu=uuid", "--format=csv,noheader"], text=True).strip()
    try:
        with (GPU_LEASES / (uuid + ".lock")).open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            readings = []
            for _ in range(3):
                value = subprocess.check_output(["nvidia-smi", "-i", uuid,
                    "--query-gpu=memory.free,memory.used,utilization.gpu",
                    "--format=csv,noheader,nounits"], text=True, timeout=10).strip()
                free, used, util = map(int, value.split(","))
                readings.append({"free_mib": free, "used_mib": used,
                                 "utilization_percent": util, "at": time.time()})
                if free < 60000:
                    raise RuntimeError("Insufficient protected GPU memory")
                time.sleep(2)
            status.update(status="running", gpu_uuid=uuid, resource_samples=readings)
            (output / "status.json").write_text(json.dumps(status, indent=2))
            backend = PanelBackend(target="PDL1", output=output / "tools", gpu_uuid=uuid)
            protocol = {"schema_version": 2,
                "operation": "context_conditioned_design_batch",
                "evaluation_protocol": "antibody-pair-iptm-best40-v1",
                "allowed_parameters": {"operation": [paradigm]}, "samples_per_batch": 1,
                "artifact_roots": [str(output), str(backend.cropped_path)],
                "purpose": "One-round Agent engineering; excluded from H and all science arms"}
            memory = PanelMemory(identity=identity, arm=arm, target="PDL1",
                protocol=protocol, output=output / "memory", source_pdb=backend.pdb,
                source_structure=backend.cropped_path, query_roles={}, target_roles={},
                scope="antibody-panel-agent-engineering-v1")
            from opendde_harness.cli._helpers import load_runtime_config, make_provider
            runtime = load_runtime_config("/home/zkln/.opendde_harness/config.json", None)
            provider = make_provider(runtime)
            actual = provider.chat_with_retry
            async def recorded(*args, **kwargs):
                with (output / "provider-inputs.jsonl").open("a") as handle:
                    handle.write(json.dumps({"args": args, "kwargs": kwargs}, default=str) + "\n")
                result = await actual(*args, **kwargs)
                with (output / "provider-outputs.jsonl").open("a") as handle:
                    value = result.model_dump() if hasattr(result, "model_dump") else vars(result)
                    handle.write(json.dumps(value, default=str) + "\n")
                return result
            provider.chat_with_retry = recorded
            await run_agent(provider, runtime.agents.defaults.model, backend=backend,
                memory=memory, output=output / "agent", paradigm=paradigm,
                identity=identity, seed=890,
                rounds=1, evaluation_limit_per_round=1)
            finished = json.loads((output / "agent/run-status.json").read_text())
            records = [json.loads(x) for x in (output / "agent/evaluation-slots.jsonl").read_text().splitlines()]
            if finished["status"] != "completed" or len(records) != 4 or records[0]["status"] != "completed":
                raise RuntimeError("Agent did not complete one actual tool evaluation")
            status.update(status="completed_audit_pending", model=runtime.agents.defaults.model,
                          slot_statuses=[x["status"] for x in records],
                          first_score=records[0]["metrics"]["antigen_binder_pair_iptm_mean"],
                          tool_calls=finished["tool_calls"])
    except Exception as exc:
        status.update(status="failed", error_type=type(exc).__name__, error=str(exc)[:500])
    finally:
        status["finished_at"] = time.time()
        (output / "status.json").write_text(json.dumps(status, indent=2))
    print(json.dumps(status))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--paradigm", required=True,
                        choices=["llm_cdr_edit", "diffusion_cdr_generation"])
    parser.add_argument("--arm", required=True,
                        choices=["strong_text", "full_laya_dream"])
    parser.add_argument("--gpu", required=True, type=int)
    parser.add_argument("--version", type=int, default=1, choices=[1, 2])
    args = parser.parse_args()
    asyncio.run(run(args.paradigm, args.arm, args.gpu, args.version))
