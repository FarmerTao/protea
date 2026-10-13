"""Real HTTP sequence/structure/Laya/Dream path on one completed engineering case."""
import asyncio
import hashlib
import json
from pathlib import Path

from benchmarks.antibody_panel.panel_agent import live_context
from benchmarks.antibody_panel.panel_backend import PanelBackend
from benchmarks.antibody_panel.panel_memory import PanelMemory

ROOT = Path("/home/zkln/.opendde_harness/protea/antibody-panel-20261004")
SMOKE = ROOT / "agent-tool-smoke-diffusion_cdr_generation-v1"
OUT = ROOT / "panel-memory-engineering-smoke-v1"


async def run():
    if OUT.exists():
        raise RuntimeError("Engineering memory smoke already attempted")
    state = json.loads((SMOKE / "status.json").read_text())
    if state["status"] != "completed_audit_pending" or state["context_mode"] != "constrained_generation":
        raise RuntimeError("Real backend smoke not available")
    OUT.mkdir()
    backend = PanelBackend(target="PDL1", output=OUT / "unused-backend-output",
        gpu_uuid="GPU-56897672-b162-90c3-fcc2-b8dbd556b971")
    protocol = {"schema_version": 2,
        "operation": "context_conditioned_design_batch",
        "evaluation_protocol": "antibody-pair-iptm-best40-v1",
        "allowed_parameters": {"operation": ["diffusion_cdr_generation"]},
        "samples_per_batch": 1,
        "artifact_roots": [str(SMOKE), str(backend.cropped_path)],
        "purpose": "Real engineering artifact, isolated scope, no scientific comparison"}
    memory = PanelMemory(identity="panel-memory-engineering-smoke-20261004",
        arm="full_laya_dream", target="PDL1", protocol=protocol,
        output=OUT / "memory", source_pdb=backend.pdb,
        source_structure=backend.cropped_path, query_roles={}, target_roles={},
        scope="antibody-panel-engineering-smoke-v1")
    binder = "/".join(backend.original_sequences[c] for c in sorted(backend.binder_chains))
    context = live_context(backend, "diffusion_cdr_generation", None)
    result = await memory.recall(1, context,
        {"operation": "diffusion_cdr_generation"}, binder)
    if result["history_record_ids"] != [memory.expected["record_id"]]:
        raise RuntimeError("History mismatch")
    if not result["native_sequence"]:
        raise RuntimeError("Native ESM2 route failed")
    receipt_path = SMOKE / "observations/slot-01/receipt.json"
    receipt = json.loads(receipt_path.read_text())
    episode = dict(receipt["batch"], receipt={"path": str(receipt_path),
        "sha256": hashlib.sha256(receipt_path.read_bytes()).hexdigest()})
    observed = await memory.observe(1, episode)
    dreamed = await memory.dream(1, offline=True)
    summary = {"scientific": False, "gpu_calls": 0,
        "scope": "antibody-panel-engineering-smoke-v1",
        "source_case_id": memory.expected["record_id"],
        "sequence_hits": len(result["native_sequence"]),
        "structure_hits": len(result["native_structure"]),
        "observed_id": observed["id"],
        "protocol_hash": memory.protocol_hash,
        "dream_status": dreamed.get("status"),
        "dream_error_type": dreamed.get("error_type"),
        "method_count": len(dreamed.get("skills", []))}
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary))


if __name__ == "__main__":
    asyncio.run(run())
