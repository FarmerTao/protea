"""H5 evaluator wrapper; applies the same original-antigen check to every arm."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from benchmarks.antibody_panel.panel_backend import PanelBackend
from benchmarks.antibody_panel.scoring import _quality
from benchmarks.antibody_panel_h5.antigen_fidelity import from_structure_files


SOURCE_EPITOPE_RECALL_FLOOR = 0.80


def original_antigen_admission(metrics: dict) -> tuple[bool, str]:
    old_ok, old_reason = _quality(metrics)
    if not old_ok:
        return False, old_reason
    proxy = metrics.get("original_antigen_proxy")
    if not isinstance(proxy, dict) or proxy.get("proxy_only") is not True:
        return False, "original_antigen_geometry_unavailable"
    if proxy.get("ca_clash_against_original_antigen") is not False:
        return False, "original_antigen_ca_clash"
    recall = proxy.get("source_epitope_contact_recall")
    if not isinstance(recall, (float, int)) or recall < SOURCE_EPITOPE_RECALL_FLOOR:
        return False, "source_epitope_contact_below_calibrated_floor"
    return True, "original_antigen_proxy_admitted"


class PanelBackendH5(PanelBackend):
    async def evaluate_sequence(self, call_id: str, sequences: dict, *, seed: int,
                                design_path: Path, mapping_input: Path):
        result = await super().evaluate_sequence(
            call_id, sequences, seed=seed, design_path=design_path,
            mapping_input=mapping_input)
        path = Path(result["metrics_path"])
        metrics = json.loads(path.read_text())
        mapping = json.loads(Path(mapping_input).read_text())
        try:
            metrics["original_antigen_proxy"] = from_structure_files(
                self.source_path, result["structure_path"], mapping,
                self.binder_chains)
        except (ValueError, IndexError, KeyError) as exc:
            metrics["original_antigen_proxy"] = {
                "proxy_only": True, "status": "failed",
                "error_type": type(exc).__name__}
        admitted, reason = original_antigen_admission(metrics)
        metrics["original_antigen_admission"] = {"admitted": admitted, "reason": reason,
            "epitope_recall_floor": SOURCE_EPITOPE_RECALL_FLOOR,
            "threshold_origin": "five source complexes plus 15 translated nonbinder controls"}
        path.write_text(json.dumps(metrics, indent=2))
        result["metrics_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        result["quality_pass"] = admitted
        result["quality_reason"] = reason
        self.artifacts[call_id] = result
        return result
