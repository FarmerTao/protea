"""Build an auditable conditioning context from the actual antibody tool input.

The configured complex is a fixed constraint for generation. It is only a
parent when the design tool actually consumes it as a starting state.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from protein_memory.memory.conditioning import context_id, validate_context


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(
    *,
    target: str,
    mapping_path: Path,
    source_complex: Path,
    observed_backbone: Path,
    evaluation_protocol: str,
    source_pdb: str,
    mode: str = "constrained_generation",
    initial_input: Path | None = None,
    initial_kind: str | None = None,
    noise_level: float | None = None,
    annotation_path: Path | None = None,
    crop_manifest_path: Path | None = None,
) -> dict:
    mapping_path = Path(mapping_path)
    source_complex = Path(source_complex)
    observed_backbone = Path(observed_backbone)
    manifest = json.loads(mapping_path.read_text())
    if manifest["target"] != target or not manifest["fixed_sequence_preserved"]:
        raise ValueError("Unverified antibody target or fixed sequence")
    if _sha(observed_backbone) != manifest["input_sha256"]:
        raise ValueError("Observed generated backbone changed after mapping")
    source_sha = _sha(source_complex)
    annotation_path = Path(annotation_path) if annotation_path is not None else mapping_path.parents[2] / "annotation-v3" / target / "mapping.json"
    annotation = json.loads(annotation_path.read_text())
    if annotation["target"] != target or annotation["pdb"] != source_pdb:
        raise ValueError("Source target or PDB differs from annotation")
    crop_rule = None
    if crop_manifest_path is not None:
        crop_manifest_path = Path(crop_manifest_path)
        crop = json.loads(crop_manifest_path.read_text())
        if (crop["target"] != target or crop["output"] != str(source_complex)
                or crop["output_sha256"] != source_sha
                or crop["source_sha256"] != annotation["source_sha256"]
                or _sha(Path(crop["source"])) != annotation["source_sha256"]
                or crop["annotation_sha256"] != _sha(annotation_path)):
            raise ValueError("Cropped condition is not bound to source-only annotation")
        crop_rule = crop["rule"]
    elif annotation["source_sha256"] != source_sha:
        raise ValueError("Source complex differs from annotated source")
    sequences, rows = manifest["sequences"], manifest["mapping"]
    binder = sorted(manifest["roles"])
    antigen = sorted(set(sequences) - set(binder))
    if not binder or not antigen:
        raise ValueError("Explicit binder/antigen chains required")
    fixed, redesign = [], []
    for chain in sorted(sequences):
        indexed = sorted(rows[chain], key=lambda x: x["index"])
        if [x["index"] for x in indexed] != list(range(1, len(sequences[chain]) + 1)):
            raise ValueError("Mapping must cover every one-based residue")
        if any(x["redesign"] for x in indexed) and chain not in binder:
            raise ValueError("Antigen cannot silently become a redesign region")
        fpos = [x["index"] for x in indexed if not x["redesign"]]
        rpos = [x["index"] for x in indexed if x["redesign"]]
        if fpos:
            fixed.append({
                "chain": chain,
                "positions": fpos,
                "sequence": "".join(sequences[chain][i - 1] for i in fpos),
                "backbone_reference": source_sha,
            })
        if rpos:
            redesign.append({"chain": chain, "positions": rpos})
    if not redesign:
        raise ValueError("No observed CDR redesign mask")
    inputs = [{
        "id": "configured-complex:" + target,
        "role": "fixed_constraint",
        "sha256": source_sha,
    }]
    initial, parent = None, None
    if initial_input is not None:
        if initial_kind not in {"sequence", "structure"}:
            raise ValueError("Actual initial input kind required")
        initial_input = Path(initial_input)
        initial = {
            "input_id": "initial:" + _sha(initial_input),
            "kind": initial_kind,
            "sha256": _sha(initial_input),
            "noise_level": noise_level,
        }
        parent = {"input_id": initial["input_id"], "sha256": initial["sha256"]}
        inputs.append({
            "id": initial["input_id"],
            "role": "sequence" if initial_kind == "sequence" else "initial_structure",
            "sha256": initial["sha256"],
        })
    elif initial_kind is not None or noise_level is not None:
        raise ValueError("Initial input must be physically supplied")
    context = validate_context({
        "schema_version": 1,
        "mode": mode,
        "target": target,
        "evaluation_protocol": evaluation_protocol,
        "experimental_conditions": {
            "source_pdb": source_pdb,
            "assembly": "configured-antigen-binder-complex",
            "design_region": "observed-IMGT-CDRs",
            "source_crop_rule": crop_rule,
        },
        "fixed_regions": fixed,
        "redesign_regions": redesign,
        "interface_constraints": {
            "binder_chains": binder,
            "antigen_chains": antigen,
            "source_complex_sha256": source_sha,
        },
        "initial_state": initial,
        "parent": parent,
        "consumed_inputs": inputs,
    })
    return {
        "context": context,
        "context_id": context_id(context),
        "actual_input_paths": [str(source_complex)] + ([str(initial_input)] if initial_input else []),
        "observed_backbone": {
            "path": str(observed_backbone),
            "sha256": manifest["input_sha256"],
            "role": "output_of_generation_and_input_to_MPnn",
        },
        "mapping_path": str(mapping_path),
        "mapping_sha256": _sha(mapping_path),
        "annotation_path": str(annotation_path),
        "annotation_sha256": _sha(annotation_path),
    }
