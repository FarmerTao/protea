"""Excluded H5 retrieval/Laya preflight; no design or Fold invocation."""
import asyncio
import json
from pathlib import Path

from benchmarks.antibody_panel_h5.backend_h5 import PanelBackendH5
from benchmarks.antibody_panel_h5.memory_h5 import PanelMemoryH5
from benchmarks.antibody_panel_h5.panel_agent_h5 import live_context, native_query_sequence

root = Path.home() / ".opendde_harness/protea/antibody-panel-20261004/science-H5-137-v1"
protocol = {"schema_version": 2, "operation": "context_conditioned_design_batch",
    "evaluation_protocol": "antibody-original-antigen-best40-H5-v1",
    "allowed_parameters": {"operation": ["llm_cdr_edit", "diffusion_cdr_generation"]},
    "samples_per_batch": 1,
    "artifact_roots": [str(root), str(root.parent / "cropped-source-v3")],
    "purpose": "Excluded H5 retrieval preflight; no scientific observation"}


async def run():
    report = []
    for paradigm in ("llm_cdr_edit", "diffusion_cdr_generation"):
        for arm in ("strong_text", "old_full", "new_full"):
            identity = "h5-preflight-" + paradigm + "-" + arm
            output = root / "preflight-memory" / identity
            output.mkdir(parents=True, exist_ok=False)
            backend = PanelBackendH5(target="HER2", output=output / "tools",
                gpu_uuid="GPU-1ff44b4a-0ada-17dc-f50a-c30a2300d596")
            parent_file = None
            if paradigm == "llm_cdr_edit":
                parent_file = output / "source-input.json"
                parent_file.write_text(json.dumps(backend.original_sequences, sort_keys=True))
            context = live_context(backend, paradigm, parent_file)
            memory = PanelMemoryH5(study_arm=arm, identity=identity, target="HER2",
                protocol=protocol, output=output / "memory", source_pdb=backend.pdb,
                source_structure=backend.cropped_path, query_roles={}, target_roles={})
            _, sequence = native_query_sequence(backend, backend.original_sequences)
            reply = await memory.recall(1, context,
                {"operation": paradigm, "selected_input_id": "source" if parent_file else None},
                sequence, structure_query_path=backend.cropped_path)
            item = {"paradigm": paradigm, "arm": arm,
                    "ids": reply["history_record_ids"],
                    "fact_bytes": len(reply["history_text"].encode()),
                    "gate": reply.get("condition_gate"),
                    "batch_status": reply.get("batch_distribution_advice", {}).get("status")}
            report.append(item)
    (root / "preflight-memory/summary.json").write_text(json.dumps(report, indent=2))
    for row in report:
        print(json.dumps(row))


asyncio.run(run())
