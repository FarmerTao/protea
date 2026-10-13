"""One real GPU end-to-end tool-chain smoke per paradigm, never a science arm."""
from __future__ import annotations

import argparse
import asyncio
import fcntl
import json
import os
import subprocess
import time
from pathlib import Path

from benchmarks.antibody_panel.panel_agent import PanelTools, observe_receipt
from benchmarks.antibody_panel.panel_backend import PanelBackend
from protein_memory.memory.context_dream import validate_episode

ROOT = Path("/home/zkln/.opendde_harness/protea/antibody-panel-20261004")
LEASES = Path("/data/tyy/protea-diffusion-loop-20261003/leases")


class FixtureMemory:
    arm = "strong_text"
    identity = "panel-tools-real-gpu-engineering"


async def main(kind: str, gpu_index: int):
    output = ROOT / ("agent-tool-smoke-" + kind + "-v1")
    if output.exists():
        raise RuntimeError("This real GPU smoke has already been attempted")
    output.mkdir(parents=True)
    status = {"status": "checking", "scientific": False, "paradigm": kind,
              "target": "PDL1", "pid": os.getpid(), "started_at": time.time(),
              "new_outcomes_added_to_H": 0}
    (output / "status.json").write_text(json.dumps(status, indent=2))
    gpu_uuid = subprocess.check_output(["nvidia-smi", "-i", str(gpu_index),
                 "--query-gpu=uuid", "--format=csv,noheader"], text=True, timeout=10).strip()
    lock_path = LEASES / (gpu_uuid + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        samples = []
        for _ in range(3):
            raw = subprocess.check_output(["nvidia-smi", "-i", gpu_uuid,
                    "--query-gpu=memory.free,memory.used,utilization.gpu",
                    "--format=csv,noheader,nounits"], text=True, timeout=10).strip()
            free, used, utilization = map(int, raw.split(","))
            samples.append({"free_mib": free, "used_mib": used,
                            "utilization_percent": utilization, "time": time.time()})
            if free < 60000:
                raise RuntimeError("Not enough protected memory for complex refold smoke")
            time.sleep(2)
        status.update(status="running", gpu_uuid=gpu_uuid, resource_samples=samples)
        (output / "status.json").write_text(json.dumps(status, indent=2))
        try:
            backend = PanelBackend(target="PDL1", output=output / "tools", gpu_uuid=gpu_uuid)
            memory = FixtureMemory()
            agent = PanelTools(backend, memory, output / "agent", kind,
                               "engineering-" + kind, 889)
            agent.output.mkdir()
            agent.round = 1
            if kind == "llm_cdr_edit":
                agent.selected_input = "source"
                chain = sorted(backend.cdr_positions)[0]
                position = sorted(backend.cdr_positions[chain])[0]
                old = backend.original_sequences[chain][position - 1]
                new = next(x for x in "ACDEFGHIKLMNPQRSTVWY" if x != old)
                result = await agent.edit_and_refold({"parent_id": "source", "chain": chain,
                                                       "position": position, "amino_acid": new})
            elif kind == "diffusion_cdr_generation":
                generated = await agent.generate_backbone({"sampling_steps": 350})
                if generated["status"] != "completed":
                    raise RuntimeError("Real constrained generation failed")
                designed = await agent.design_sequence({"backbone_id": generated["artifact_id"],
                                                        "temperature": 0.2})
                if designed["status"] != "completed":
                    raise RuntimeError("Real CDR-only ProteinMPNN failed")
                result = await agent.refold_sequence({"design_id": designed["artifact_id"]})
            else:
                raise ValueError("Unregistered smoke paradigm")
            if result["status"] != "completed" or len(agent.slots) != 1:
                raise RuntimeError("Real independent complex evaluation failed")
            row = agent.slots[0]
            episode = observe_receipt(output, backend, memory, row, result)
            protocol = {"schema_version": 2,
                "operation": "context_conditioned_design_batch",
                "evaluation_protocol": "antibody-pair-iptm-best40-v1",
                "allowed_parameters": {"operation": [kind]},
                "samples_per_batch": 1,
                "artifact_roots": [str(output), str(backend.cropped_path)]}
            observed = validate_episode(episode, protocol)
            status.update(status="completed_audit_pending",
                          score=result["score"], quality_pass=result["quality_pass"],
                          context_mode=observed["context"]["mode"],
                          parent_present=observed["context"]["parent"] is not None,
                          artifact_id=result["artifact_id"],
                          evaluation_structure_sha256=result["structure_sha256"])
        except Exception as exc:
            status.update(status="failed", error_type=type(exc).__name__,
                          error=str(exc)[:500])
        finally:
            status["finished_at"] = time.time()
            (output / "status.json").write_text(json.dumps(status, indent=2))
    print(json.dumps(status))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", required=True,
                        choices=["llm_cdr_edit", "diffusion_cdr_generation"])
    parser.add_argument("--gpu-index", type=int, required=True)
    args = parser.parse_args()
    asyncio.run(main(args.kind, args.gpu_index))
