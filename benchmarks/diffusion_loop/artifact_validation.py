"""Read-only validation of diffusion-loop artifacts and a bound tool-chain receipt.

Requires numpy; PDB/mmCIF inspection additionally requires gemmi. No inference,
downloads, budget changes, or scientific-job launch is performed by this module.
The CLI can run in the BoltzGen environment when the controller lacks gemmi.

A passing check establishes consistency of recorded files/requests with an
independently supplied frozen manifest. It cannot authenticate GPU execution from
a caller-authored JSON document. CPU fixtures remain explicitly non-scientific.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

import numpy as np

STAGES = ("generate_backbone", "design_sequence", "refold_sequence")
AMINO_ACIDS = frozenset("ACDEFGHIKLMNPQRSTVWY")
SHA256 = re.compile(r"^[0-9a-f]{64}$")


class ArtifactValidationError(ValueError):
    """Recorded evidence is incomplete, inconsistent, or outside the contract."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ArtifactValidationError(message)


def sha256_file(path: str | Path) -> str:
    """Hash file bytes, including large checkpoints, without loading them all."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def manifest_digest(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _file_ref(ref: dict, label: str = "artifact") -> dict:
    _require(isinstance(ref, dict), f"{label}: file reference required")
    _require(isinstance(ref.get("path"), str) and bool(ref["path"]), f"{label}: path required")
    _require(isinstance(ref.get("sha256"), str) and SHA256.fullmatch(ref["sha256"]) is not None,
             f"{label}: explicit lowercase SHA-256 required")
    path = Path(ref["path"])
    _require(path.is_absolute(), f"{label}: absolute path required")
    _require(path.is_file() and path.stat().st_size > 0, f"{label}: nonempty file required")
    actual = sha256_file(path)
    _require(actual == ref["sha256"], f"{label}: disk SHA-256 mismatch")
    return {"path": str(path.resolve()), "sha256": actual}


def _same_ref(first: dict, second: dict) -> bool:
    return Path(first["path"]).resolve() == Path(second["path"]).resolve() and first["sha256"] == second["sha256"]


def _json_ref(ref: dict, label: str) -> dict:
    checked = _file_ref(ref, label)
    value = json.loads(Path(checked["path"]).read_text())
    _require(isinstance(value, dict), f"{label}: JSON object required")
    return value


def _sequence(value: str, length: int) -> str:
    _require(isinstance(length, int) and not isinstance(length, bool) and length >= 3, "Invalid expected length")
    _require(isinstance(value, str), "Sequence must be text")
    _require(len(value) == length and set(value) <= AMINO_ACIDS,
             f"Expected exactly {length} canonical, uppercase amino acids in one chain")
    return value


def validate_sequence_artifact(path: str | Path, expected_sha: str, sequence: str | None = None,
                               length: int = 100, record_index: int | None = None) -> dict:
    """Read FASTA; multiple ProteinMPNN records require an explicit index."""
    ref = _file_ref({"path": str(path), "sha256": expected_sha}, "sequence")
    records: list[tuple[str, str]] = []
    header: str | None = None
    chunks: list[str] = []
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith(">"):
            if header is not None:
                records.append((header, "".join(chunks)))
            header, chunks = line[1:], []
            _require(bool(header), "Empty FASTA header")
        else:
            _require(header is not None, "FASTA header required")
            chunks.append(line)
    if header is not None:
        records.append((header, "".join(chunks)))
    _require(bool(records), "Empty FASTA")
    if record_index is None:
        _require(len(records) == 1, "Multiple FASTA records require explicit record_index")
        record_index = 0
    _require(isinstance(record_index, int) and not isinstance(record_index, bool)
             and 0 <= record_index < len(records), "FASTA record_index out of range")
    actual = _sequence(records[record_index][1], length)
    if sequence is not None:
        _require(actual == _sequence(sequence, length), "FASTA sequence mismatch")
    return dict(ref, sequence=actual, length=len(actual), record_index=record_index,
                record_id=records[record_index][0])


def _structure(path: str | Path, length: int) -> dict:
    import gemmi

    structure = gemmi.read_structure(str(path))
    _require(len(structure) == 1, "Exactly one coordinate model required")
    chains = []
    for chain in structure[0]:
        residues = [residue for residue in chain if not residue.is_water()]
        if residues:
            chains.append((chain.name, residues))
    _require(len(chains) == 1, "Exactly one non-water chain required")
    chain_id, residues = chains[0]
    _require(len(residues) == length, f"Expected {length} residues, found {len(residues)}")
    letters, coords, confidence, residue_ids = [], [], [], []
    for residue in residues:
        tabulated = gemmi.find_tabulated_residue(residue.name)
        letter = tabulated.one_letter_code
        _require(tabulated.is_amino_acid() and letter in AMINO_ACIDS,
                 f"Noncanonical or nonprotein residue {residue.name}")
        key = (residue.seqid.num, residue.seqid.icode)
        _require(key not in residue_ids, "Duplicate residue identifier")
        residue_ids.append(key)
        atoms = [atom for atom in residue if atom.name.strip() == "CA"]
        _require(len(atoms) == 1, f"Residue {residue.seqid}: exactly one CA required")
        atom = atoms[0]
        _require(atom.element.name == "C", "CA must be a carbon atom")
        _require(math.isfinite(atom.occ) and atom.occ > 0, "Unobserved CA (zero/nonfinite occupancy)")
        position = [atom.pos.x, atom.pos.y, atom.pos.z]
        _require(all(math.isfinite(value) for value in position), "Nonfinite CA coordinates")
        letters.append(letter)
        coords.append(position)
        confidence.append(atom.b_iso)
    return {"sequence": _sequence("".join(letters), length), "chain": chain_id,
            "coords": np.asarray(coords, dtype=float), "ca_b_iso": np.asarray(confidence, dtype=float)}


def validate_stage_artifact(path: str | Path, expected_sha: str, sequence: str | None = None,
                            length: int = 100) -> dict:
    """Verify an actual PDB/mmCIF, canonical monomer and complete finite CA map."""
    ref = _file_ref({"path": str(path), "sha256": expected_sha}, "structure")
    result = _structure(path, length)
    if sequence is not None:
        _require(result["sequence"] == _sequence(sequence, length), "Coordinate sequence mismatch")
    return dict(ref, sequence=result["sequence"], chain=result["chain"], length=length, ca_count=length)


def kabsch_rmsd(mobile: Any, reference: Any) -> float:
    """CA RMSD in Angstrom using a proper rotation, never a mirror reflection.

    Row-vector convention: centered_mobile @ (U D Vt), where SVD is of
    centered_mobile.T @ centered_reference. The denominator is residues, not
    individual coordinate components.
    """
    mobile, reference = np.asarray(mobile, dtype=float), np.asarray(reference, dtype=float)
    _require(mobile.shape == reference.shape and mobile.ndim == 2 and mobile.shape[1] == 3
             and len(mobile) >= 3, "RMSD requires matching N x 3 coordinates, N >= 3")
    _require(np.isfinite(mobile).all() and np.isfinite(reference).all(), "Nonfinite RMSD input")
    left, right = mobile - mobile.mean(axis=0), reference - reference.mean(axis=0)
    _require(np.linalg.matrix_rank(left) >= 2 and np.linalg.matrix_rank(right) >= 2,
             "Degenerate CA geometry cannot establish structural correspondence")
    u, _, vt = np.linalg.svd(left.T @ right)
    correction = np.eye(3)
    correction[-1, -1] = -1.0 if np.linalg.det(u @ vt) < 0 else 1.0
    aligned = left @ (u @ correction @ vt)
    return float(np.sqrt(np.mean(np.sum((aligned - right) ** 2, axis=1))))


def validate_refold_request(request: dict, sequence: str, length: int = 100) -> dict:
    """Inspect actual sequence-only model input, rejecting templates/extra chains."""
    import yaml

    sequence = _sequence(sequence, length)
    ref = _file_ref(request, "refold request")
    if request.get("format") == "opendde_sequence_json":
        content = json.loads(Path(ref["path"]).read_text())
        _require(isinstance(content, dict) and set(content) == {"name", "modelSeeds", "sequences", "covalent_bonds"},
                 "OpenDDE request contains unregistered inputs")
        _require(isinstance(content["name"], str) and bool(content["name"]), "OpenDDE request name required")
        seeds = content["modelSeeds"]
        _require(isinstance(seeds, list) and len(seeds) == 1 and isinstance(seeds[0], int)
                 and not isinstance(seeds[0], bool), "One registered model seed required")
        _require(content["covalent_bonds"] == [], "No covalent-bond inputs permitted")
        entries = content["sequences"]
        _require(isinstance(entries, list) and len(entries) == 1 and isinstance(entries[0], dict)
                 and set(entries[0]) == {"proteinChain"}, "One OpenDDE protein chain required")
        protein = entries[0]["proteinChain"]
        _require(isinstance(protein, dict) and set(protein) == {"id", "sequence", "count"},
                 "OpenDDE protein input contains extra fields")
        ids = protein["id"]
        _require(isinstance(ids, list) and len(ids) == 1 and isinstance(ids[0], str) and bool(ids[0]),
                 "One explicit OpenDDE chain ID required")
        _require(protein["count"] == 1 and protein["sequence"] == sequence, "OpenDDE sequence/count mismatch")
        options = _json_ref(request.get("options"), "actual OpenDDE input options")
        flags = {"use_templates", "enable_msa_search", "use_msa"}
        _require(set(options) == flags and all(options[key] is False for key in flags),
                 "Actual sequence-only OpenDDE options must disable templates, MSA and MSA search")
        return dict(ref, chain=ids[0], sequence=sequence, template_input_absent=True,
                    options=_file_ref(request["options"]))
    _require(request.get("format") == "boltz2_sequence_yaml", "Unregistered refold request format")
    content = yaml.safe_load(Path(ref["path"]).read_text())
    _require(isinstance(content, dict) and set(content) == {"version", "sequences"},
             "Refold request permits only version and sequences; templates/constraints are forbidden")
    _require(content["version"] == 1, "Unsupported refold input version")
    entries = content["sequences"]
    _require(isinstance(entries, list) and len(entries) == 1 and isinstance(entries[0], dict)
             and set(entries[0]) == {"protein"}, "Refold request must contain one protein")
    protein = entries[0]["protein"]
    _require(isinstance(protein, dict) and set(protein) == {"id", "sequence", "msa"},
             "Unexpected protein inputs; sequence-only refold required")
    _require(isinstance(protein["id"], str) and bool(protein["id"]), "One explicit chain ID required")
    _require(protein["sequence"] == sequence, "Refold input sequence differs from selected MPNN sequence")
    _require(protein["msa"] == "empty", "Sequence-only refold requires msa: empty")
    return dict(ref, chain=protein["id"], sequence=sequence, template_input_absent=True)


def _confidence(contract: dict, refold_ref: dict, refold: dict, length: int) -> dict:
    _require(isinstance(contract, dict) and contract.get("quantity") == "plddt",
             "Explicit native pLDDT contract required; confidence_score is not pLDDT")
    scale = contract.get("native_scale")
    _require(scale in ("0_1", "0_100"), "Native confidence scale must be explicit, never inferred")
    artifact = _file_ref(contract.get("artifact"), "native confidence")
    source = contract.get("source")
    if source == "ca_b_iso":
        _require(_same_ref(artifact, refold_ref), "CA confidence must come from the refold output")
        values = refold["ca_b_iso"]
    elif source == "npz":
        key = contract.get("key")
        _require(isinstance(key, str) and bool(key), "Native NPZ key required")
        with np.load(artifact["path"], allow_pickle=False) as archive:
            _require(key in archive.files, "Native pLDDT NPZ key absent")
            values = np.asarray(archive[key], dtype=float).squeeze()
    elif source == "boltz_confidence_json":
        _require(scale == "0_1" and contract.get("key") == "complex_plddt",
                 "Boltz JSON complex_plddt has registered native scale 0_1")
        content = json.loads(Path(artifact["path"]).read_text())
        value = content.get("complex_plddt")
        _require(isinstance(value, (float, int)) and not isinstance(value, bool),
                 "Native complex_plddt must be a number")
        values = np.asarray([value], dtype=float)
    elif source == "native_json":
        key = contract.get("key")
        aggregation = contract.get("aggregation")
        _require(isinstance(key, str) and bool(key) and aggregation in ("scalar", "residue_mean"),
                 "Frozen native JSON key and scalar/residue_mean aggregation required")
        _require(key != "confidence_score", "Composite confidence_score is not pLDDT")
        content = json.loads(Path(artifact["path"]).read_text())
        _require(isinstance(content, dict) and key in content, "Native pLDDT JSON key absent")
        if aggregation == "scalar":
            _require(isinstance(content[key], (float, int)) and not isinstance(content[key], bool),
                     "Native pLDDT scalar must be numeric")
            values = np.asarray([content[key]], dtype=float)
        else:
            values = np.asarray(content[key], dtype=float)
    else:
        raise ArtifactValidationError("Unregistered native confidence source")
    scalar = source == "boltz_confidence_json" or (source == "native_json" and contract.get("aggregation") == "scalar")
    expected_count = 1 if scalar else length
    _require(values.shape == (expected_count,), "Native pLDDT shape violates its source contract")
    upper = 1.0 if scale == "0_1" else 100.0
    _require(np.isfinite(values).all() and (values >= 0).all() and (values <= upper).all(),
             "Native pLDDT nonfinite or outside the declared scale")
    mean_native = float(values.mean())
    return {"quantity": "plddt", "source": source, "native_scale": scale,
            "native_mean": mean_native, "mean_0_100": mean_native * (100.0 / upper),
            "residue_count": None if scalar else length,
            "aggregation": "single_chain_scalar" if scalar else "residue_mean",
            "artifact": artifact}


def validate_refold(sequence: str, backbone_path: str | Path, refold_path: str | Path,
                     manifest: dict, *, length: int = 100) -> dict:
    """Verify linked files, actual refold sequence, independent input and metrics.

    manifest has backbone/refold/sequence/request file references and confidence.
    Comparison backbone is a post hoc evaluation input, not a refold model input.
    Smoke validation additionally matches the confidence declaration to the
    independently frozen producer/source contract.
    """
    sequence = _sequence(sequence, length)
    for role, path in (("backbone", backbone_path), ("refold", refold_path)):
        ref = _file_ref(manifest.get(role), role)
        _require(Path(path).resolve() == Path(ref["path"]), f"{role} path/manifest mismatch")
    _require(not _same_ref(manifest["backbone"], manifest["refold"]), "Refold cannot reuse the generation artifact")
    _require(manifest["backbone"]["sha256"] != manifest["refold"]["sha256"],
             "Generation and refold bytes must be distinct artifacts")
    seq_ref = manifest.get("sequence")
    _require(isinstance(seq_ref, dict), "Selected sequence artifact required")
    validate_sequence_artifact(seq_ref["path"], seq_ref["sha256"], sequence, length, seq_ref.get("record_index"))
    inputs = manifest.get("input_artifacts")
    _require(isinstance(inputs, list) and len(inputs) == 1 and inputs[0].get("role") == "sequence"
             and _same_ref(inputs[0], seq_ref), "Refold model inputs must contain only the selected sequence artifact")
    request = validate_refold_request(manifest.get("request"), sequence, length)
    backbone = _structure(backbone_path, length)
    refold = _structure(refold_path, length)
    _require(refold["sequence"] == sequence, "Actual refold coordinate sequence differs from MPNN sequence")
    _require(refold["chain"] == request["chain"], "Refold coordinate chain differs from request")
    confidence = _confidence(manifest.get("confidence"), manifest["refold"], refold, length)
    return {"backbone": _file_ref(manifest["backbone"]), "refold": _file_ref(manifest["refold"]),
            "sequence": sequence, "length": length, "ca_count": length,
            "ca_rmsd_angstrom": kabsch_rmsd(refold["coords"], backbone["coords"]),
            "plddt_mean_0_100": confidence["mean_0_100"], "native_confidence": confidence,
            "independent_input": request, "correspondence": "single_chain_residue_order"}


def _roles(items: list, label: str) -> dict:
    _require(isinstance(items, list), f"{label}: artifact list required")
    mapped = {}
    for item in items:
        _require(isinstance(item, dict) and isinstance(item.get("role"), str), f"{label}: artifact role required")
        _require(item["role"] not in mapped, f"{label}: duplicate artifact role")
        _file_ref(item, f"{label}/{item['role']}")
        mapped[item["role"]] = item
    return mapped


def _validate_model(actual: dict, expected: dict) -> None:
    _require(isinstance(actual, dict) and actual == expected, "Stage model/source binding differs from frozen manifest")
    _require(all(isinstance(actual.get(key), str) and actual[key] for key in ("backend", "name")),
             "Named model and backend required")
    _file_ref(actual.get("checkpoint"), "model checkpoint")
    sources = actual.get("source_files")
    _require(isinstance(sources, list) and bool(sources), "Pinned backend/model source files required")
    for source in sources:
        _file_ref(source, "model source")


def verify_smoke_receipt(path: str | Path, expected_manifest: dict | str | Path,
                         *, require_real_gpu: bool = True) -> dict:
    """Validate one chain against caller-supplied frozen model/source/config data.

    expected_manifest must come from the registration/factory, never from the
    receipt under examination. Its keys are schema_version, run_id, length,
    stages (each has model and config file ref), and confidence contract (without
    the run-specific artifact). Receipt keys are schema_version, kind, status,
    run_id, frozen_manifest_sha256, and exactly three stage_manifests file refs.
    Each stage manifest contains model/config/request/input/output references
    and a disk execution receipt with matching identities, argv and exit_code.
    """
    if isinstance(expected_manifest, (str, Path)):
        expected_manifest = json.loads(Path(expected_manifest).read_text())
    _require(isinstance(expected_manifest, dict) and expected_manifest.get("schema_version") == 1,
             "Frozen manifest schema version 1 required")
    _require(set(expected_manifest.get("stages", {})) == set(STAGES), "Frozen manifest must bind all three stages")
    receipt = json.loads(Path(path).read_text())
    expected_kind = "real_gpu_tool_chain" if require_real_gpu else "cpu_fixture_tool_chain"
    _require(receipt.get("schema_version") == 1 and receipt.get("kind") == expected_kind
             and receipt.get("status") == "passed", f"A {expected_kind} receipt is required")
    _require(receipt.get("frozen_manifest_sha256") == manifest_digest(expected_manifest),
             "Smoke is not bound to the independently frozen manifest")
    run_id = expected_manifest.get("run_id")
    _require(isinstance(run_id, str) and bool(run_id) and receipt.get("run_id") == run_id,
             "Smoke run identity mismatch")
    length = expected_manifest.get("length")
    _require(length == 100, "This benchmark requires 100 residues")
    refs = receipt.get("stage_manifests")
    _require(isinstance(refs, list) and len(refs) == 3, "Exactly three distinct stage manifests required")
    stages, call_ids, execution_paths = {}, set(), set()
    for ref in refs:
        stage = _json_ref(ref, "stage manifest")
        name, call_id = stage.get("stage"), stage.get("call_id")
        _require(name in STAGES and name not in stages, "One unique manifest for each scientific stage required")
        _require(isinstance(call_id, str) and bool(call_id) and call_id not in call_ids, "Unique stage call IDs required")
        _require(stage.get("schema_version") == 1 and stage.get("run_id") == run_id
                 and stage.get("status") == "completed", "Stage identity/status mismatch")
        frozen = expected_manifest["stages"][name]
        _validate_model(stage.get("model"), frozen.get("model"))
        config = _file_ref(stage.get("config"), "resolved config")
        _require(_same_ref(config, _file_ref(frozen.get("config"), "frozen config")), "Stage config differs from frozen manifest")
        request = _file_ref(stage.get("request"), "actual request")
        inputs, outputs = _roles(stage.get("input_artifacts"), "stage input"), _roles(stage.get("output_artifacts"), "stage output")
        execution = _json_ref(stage.get("execution"), "execution receipt")
        execution_path = str(Path(stage["execution"]["path"]).resolve())
        _require(execution_path not in execution_paths, "Execution receipts must be distinct")
        execution_paths.add(execution_path)
        _require(all(execution.get(key) == stage[key] for key in ("run_id", "call_id", "stage")),
                 "Execution stage/run/call identity mismatch")
        _require(execution.get("exit_code") == 0 and execution.get("status") == "completed", "Execution did not complete")
        _require(execution.get("request_sha256") == request["sha256"]
                 and execution.get("config_sha256") == config["sha256"]
                 and execution.get("model_digest") == manifest_digest(stage["model"]), "Execution model/config/request binding mismatch")
        if stage["request"].get("format") == "opendde_sequence_json":
            options = _file_ref(stage["request"].get("options"), "actual OpenDDE options")
            _require(execution.get("options_sha256") == options["sha256"], "Execution OpenDDE options binding mismatch")
        _require(execution.get("input_artifacts") == stage["input_artifacts"]
                 and execution.get("output_artifacts") == stage["output_artifacts"], "Execution artifact binding mismatch")
        argv = execution.get("argv")
        invocation = execution.get("invocation")
        if invocation is not None:
            _require(name == "refold_sequence" and invocation.get("kind") == "python_api"
                     and invocation.get("callable") == "StructurePredictor.predict_batch",
                     "Only exact registered refold API invocation accepted")
            payload = json.loads(Path(request["path"]).read_text())
            native_sequences = payload.get("sequences", [])
            _require(len(native_sequences) == 1 and "proteinChain" in native_sequences[0],
                     "API request must have one protein chain")
            sequence = native_sequences[0]["proteinChain"].get("sequence")
            _require(invocation.get("inputs") == [{"A": sequence}]
                     and invocation.get("request_sha256") == request["sha256"],
                     "API inputs differ from actual prepared request")
            resolved = _json_ref(invocation.get("fold_config"), "actual FoldConfig")
            _require(resolved.get("use_templates") is False and resolved.get("use_msa") is False
                     and resolved.get("enable_msa_search") is False,
                     "API FoldConfig must be sequence-only")
            _require(resolved.get("gpus") == execution.get("device", {}).get("uuid")
                     and resolved.get("checkpoint_path") == stage["model"]["checkpoint"]["path"],
                     "API actual device/checkpoint mismatch")
        else:
            _require(isinstance(argv, list) and all(isinstance(value, str) for value in argv)
                     and request["path"] in argv, "Actual request path must occur in recorded argv")
        device = execution.get("device", {})
        if require_real_gpu:
            _require(device.get("type") == "cuda" and isinstance(device.get("uuid"), str)
                     and device["uuid"].startswith("GPU-"), "Recorded GPU identity required for every scientific stage")
        else:
            _require(device.get("type") == "cpu", "CPU fixture must remain labelled CPU")
        stages[name] = {"manifest": stage, "inputs": inputs, "outputs": outputs, "execution": execution}
        call_ids.add(call_id)
    generation, design, folding = (stages[name] for name in STAGES)
    _require(set(generation["outputs"]) == {"backbone"}, "Generation must produce one backbone")
    _require(set(design["outputs"]) == {"sequence"} and set(design["inputs"]) == {"backbone"},
             "Sequence design must consume the generated backbone and produce one selected sequence")
    _require(set(folding["inputs"]) == {"sequence"} and set(folding["outputs"]) in ({"refold"}, {"refold", "confidence"}),
             "Refold must consume only sequence and produce refold/native confidence")
    for previous, next_stage, role in ((generation, design, "backbone"), (design, folding, "sequence")):
        linked = next_stage["inputs"][role]
        _require(_same_ref(linked, previous["outputs"][role])
                 and linked.get("producer_call_id") == previous["manifest"]["call_id"], "Stage dependency does not bind the actual upstream artifact")
    backbone, sequence_ref, refold = generation["outputs"]["backbone"], design["outputs"]["sequence"], folding["outputs"]["refold"]
    primary = (backbone, sequence_ref, refold)
    _require(len({str(Path(item["path"]).resolve()) for item in primary}) == 3
             and len({item["sha256"] for item in primary}) == 3, "Smoke primary artifacts must be distinct")
    actual_sequence = validate_sequence_artifact(sequence_ref["path"], sequence_ref["sha256"], length=length,
                                                 record_index=sequence_ref.get("record_index"))["sequence"]
    validate_stage_artifact(backbone["path"], backbone["sha256"], length=length)
    confidence = folding["manifest"].get("confidence", {})
    declared = {key: value for key, value in confidence.items() if key != "artifact"}
    _require(declared == expected_manifest.get("confidence"), "Native pLDDT semantics differ from frozen producer contract")
    if confidence.get("source") in ("npz", "boltz_confidence_json", "native_json"):
        _require("confidence" in folding["outputs"] and _same_ref(confidence["artifact"], folding["outputs"]["confidence"]),
                 "Native confidence must be a recorded output of this refold call")
    manifest = {"backbone": backbone, "sequence": sequence_ref, "refold": refold,
                "request": folding["manifest"]["request"], "confidence": confidence,
                "input_artifacts": list(folding["inputs"].values())}
    _require(backbone["path"] not in folding["execution"].get("argv", []), "Generation backbone was supplied to refold argv")
    metrics = validate_refold(actual_sequence, backbone["path"], refold["path"], manifest, length=length)
    return {"status": "passed", "kind": expected_kind, "run_id": run_id,
            "frozen_manifest_sha256": manifest_digest(expected_manifest), "stages": list(STAGES),
            "metrics": metrics, "evidence_scope": "recorded_artifact_and_execution_consistency",
            "scientific_inference_performed_by_validator": False}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    artifact = sub.add_parser("structure")
    artifact.add_argument("path", type=Path)
    artifact.add_argument("sha256")
    artifact.add_argument("--sequence")
    artifact.add_argument("--length", type=int, default=100)
    refold = sub.add_parser("refold")
    refold.add_argument("manifest", type=Path)
    refold.add_argument("--sequence", required=True)
    smoke = sub.add_parser("smoke")
    smoke.add_argument("receipt", type=Path)
    smoke.add_argument("frozen_manifest", type=Path)
    smoke.add_argument("--cpu-fixture", action="store_true", help="Validate labelled fixtures; never produces a real GPU result")
    args = parser.parse_args()
    if args.command == "structure":
        result = validate_stage_artifact(args.path, args.sha256, args.sequence, args.length)
    elif args.command == "refold":
        value = json.loads(args.manifest.read_text())
        result = validate_refold(args.sequence, value["backbone"]["path"], value["refold"]["path"], value)
    else:
        result = verify_smoke_receipt(args.receipt, args.frozen_manifest, require_real_gpu=not args.cpu_fixture)
    print(json.dumps(result, allow_nan=False, sort_keys=True))


if __name__ == "__main__":
    main()
