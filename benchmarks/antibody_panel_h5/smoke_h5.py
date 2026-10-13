"""Excluded one-round/one-evaluation real-tool smoke for an H5 arm."""
import argparse
import asyncio
import fcntl
import json
import os
import subprocess
import time
from pathlib import Path

from benchmarks.antibody_panel_h5.backend_h5 import PanelBackendH5
from benchmarks.antibody_panel_h5.memory_h5 import PanelMemoryH5
from benchmarks.antibody_panel_h5.panel_agent_h5 import run_agent

ROOT = Path.home() / ".opendde_harness/protea/antibody-panel-20261004/science-H5-137-v1"


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--paradigm", choices=("llm_cdr_edit", "diffusion_cdr_generation"), required=True)
    parser.add_argument("--arm", choices=("strong_text", "old_full", "new_full"), required=True)
    parser.add_argument("--gpu", required=True)
    parser.add_argument("--attempt", type=int, choices=(1, 2, 3), default=1)
    args = parser.parse_args()
    identity = f"h5-tool-smoke-HER2-{args.paradigm}-{args.arm}-a{args.attempt}"
    output = ROOT / "preflight-tool" / identity
    if output.exists():
        raise RuntimeError("Original smoke output exists; no restart")
    lock = Path("/data/tyy/protea-diffusion-loop-20261003/leases") / (args.gpu + ".lock")
    with lock.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        samples = []
        for _ in range(3):
            raw = subprocess.check_output(["nvidia-smi", "--id=" + args.gpu,
                "--query-gpu=memory.free,memory.used,utilization.gpu",
                "--format=csv,noheader,nounits"], text=True, timeout=10).strip()
            free, used, util = map(int, raw.split(","))
            samples.append({"at": time.time(), "free_mib": free,
                            "used_mib": used, "utilization_percent": util})
            if free < 24000:
                raise RuntimeError("Protected GPU free-memory floor failed")
            time.sleep(2)
        output.mkdir(parents=True, exist_ok=False)
        (output / "resource.json").write_text(json.dumps(samples, indent=2))
        protocol = {"schema_version": 2, "operation": "context_conditioned_design_batch",
            "evaluation_protocol": "antibody-original-antigen-best40-H5-v1",
            "allowed_parameters": {"operation": [args.paradigm]},
            "samples_per_batch": 1,
            "artifact_roots": [str(ROOT), str(ROOT.parent / "cropped-source-v3")],
            "purpose": "Excluded H5 real-tool smoke; not part of scientific comparison"}
        backend = PanelBackendH5(target="HER2", output=output / "tools", gpu_uuid=args.gpu)
        memory = PanelMemoryH5(identity=identity, study_arm=args.arm, target="HER2",
            protocol=protocol, output=output / "memory", source_pdb=backend.pdb,
            source_structure=backend.cropped_path, query_roles={}, target_roles={})
        os.environ["OPENDDE_HARNESS_NODE"] = "/data/tyy/protea-diffusion-loop-20261003/runtime/node-v22.20.0"
        from opendde_harness.cli._helpers import load_runtime_config, make_provider
        runtime = load_runtime_config(str(Path.home() / ".opendde_harness/config.json"), None)
        model = "deepseek/deepseek-v4-flash"
        runtime.agents.defaults.model = model
        provider = make_provider(runtime)
        original = provider.chat_with_retry

        async def recorded(*pos, **kw):
            with (output / "provider-inputs.jsonl").open("a") as stream:
                stream.write(json.dumps({"identity": identity, "args": pos, "kwargs": kw}, default=str) + "\n")
            result = await original(*pos, **kw)
            value = result.model_dump() if hasattr(result, "model_dump") else vars(result)
            with (output / "provider-outputs.jsonl").open("a") as stream:
                stream.write(json.dumps({"identity": identity, "response": value}, default=str) + "\n")
            return result

        provider.chat_with_retry = recorded
        await run_agent(provider, model, backend=backend, memory=memory,
                        output=output / "agent", paradigm=args.paradigm,
                        identity=identity, seed=991, rounds=1, evaluation_limit_per_round=1)
        status = json.loads((output / "agent/run-status.json").read_text())
        slots = [json.loads(line) for line in (output / "agent/evaluation-slots.jsonl").read_text().splitlines()]
        receipt = {"identity": identity, "status": status["status"],
                   "slot_status": [slot["status"] for slot in slots],
                   "provider_calls": sum(1 for _ in (output / "provider-inputs.jsonl").open()),
                   "science_slots": 0}
        (output / "smoke-receipt.json").write_text(json.dumps(receipt, indent=2))
        print(json.dumps(receipt))


asyncio.run(main())
