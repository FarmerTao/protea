"""Role-validated L1/L2 Foldseek rank agreement; no predictive model calls.

See COMPRESSION_RECALL_ASSUMPTIONS.md for eligibility and denominator rules.
Importing this module does not invoke a codec, Foldseek, or a model.
"""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.protein"


import copy
import math
from pathlib import Path
import re

from .features import CachedFoldseek, digest, exclusive, ref, verify
from protein_memory.retrieval.neighborhood import _interface_hit, _manifest_roles
from protein_memory.retrieval.protein import FoldseekSearch
from protein_memory.storage.compression import (
    BACKBONE, FRAME, ChainwiseFoldcomp, _decoded_atoms, gemmi_chains, validate_decoded_mapping,
)

AMINO = dict(zip(
    "ALA ARG ASN ASP CYS GLN GLU GLY HIS ILE LEU LYS MET PHE PRO SER THR TRP TYR VAL".split(),
    "ARNDCQEGHILKMFPSTWYV"))
KS = (1, 3, 5)


def _key(chain):
    return chain["auth_asym_id"], chain["label_asym_id"]


def _mapping(chain):
    return [dict(codec_index=i, **{key: row[key] for key in
            ("auth_seq_id", "label_seq_id", "insertion_code", "name")})
            for i, row in enumerate(chain["residues"], 1)]


def _atoms(chain):
    output = {}
    for index, row in enumerate(chain["residues"], 1):
        for atom in row["atoms"]:
            key = index, atom["name"]
            xyz = atom["xyz"]
            if key in output or atom.get("altloc") or len(xyz) != 3 or any(not math.isfinite(x) for x in xyz):
                raise ValueError("Ambiguous or nonfinite coordinate atoms")
            output[key] = list(xyz)
    return output


def _record_chains(record, chain_reader):
    verify(record["structure"])
    for namespace in ("auth_asym_id", "label_asym_id"):
        roles, reason = _manifest_roles(record, namespace)
        if reason or set(roles.values()) != {"antigen", "binder"}:
            raise ValueError("Exact role binding invalid: " + str(reason))
    sources = record.get("source_receipts", [])
    if not sources:
        raise ValueError("Role annotation source receipts required")
    for source in sources:
        verify(source)
    manifest = record["role_manifest"]
    annotation_hashes = manifest.get("source_annotation_hashes")
    if (not isinstance(annotation_hashes, list) or not annotation_hashes
            or not all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) for value in annotation_hashes)
            or not set(annotation_hashes) <= {source["sha256"] for source in sources}
            or manifest["annotation_sha256"] != digest(sorted(annotation_hashes))):
        raise ValueError("Role annotation receipt closure differs")
    actual = {}
    for chain in chain_reader(record["structure"]["path"]):
        identity = _key(chain)
        if identity in actual:
            raise ValueError("Ambiguous coordinate chain namespaces")
        actual[identity] = chain
    required = {}
    for role in manifest["chains"].values():
        identity = _key(role)
        if identity not in actual or not all(identity):
            raise ValueError("Required role chain absent from exact coordinates")
        chain = actual[identity]
        if not chain.get("entity_id") or not chain["residues"]:
            raise ValueError("Coordinate entity or modeled residues missing")
        if not manifest.get("derived_structure") and str(chain["entity_id"]) != str(role["entity_id"]):
            raise ValueError("Public-source role entity differs from coordinate entity")
        _atoms(chain)
        required[identity] = chain
    primary = manifest.get("sequence_chain")
    if primary not in manifest["chains"]:
        raise ValueError("Explicit primary binder sequence chain required")
    primary_chain = required[_key(manifest["chains"][primary])]
    if "".join(AMINO[row["name"]] for row in primary_chain["residues"]) != record.get("sequence"):
        raise ValueError("Primary binder sequence differs from exact coordinate provenance")
    return required


def _cif_token(value):
    if value is None or value == "":
        return "?"
    value = str(value)
    if not re.fullmatch(r"[A-Za-z0-9_.+\-]+", value) or value in {"?", "."}:
        raise ValueError("Unsupported ambiguous mmCIF identity token")
    return value


def _cif(chains, source_sha):
    """Write decoded atoms only, preserving their absolute coordinates."""
    columns = ("group_PDB id type_symbol label_atom_id label_alt_id label_comp_id label_asym_id "
               "label_entity_id label_seq_id pdbx_PDB_ins_code Cartn_x Cartn_y Cartn_z occupancy "
               "B_iso_or_equiv auth_seq_id auth_comp_id auth_asym_id auth_atom_id pdbx_PDB_model_num").split()
    lines = ["data_h34_l1_" + source_sha[:16], "#", "loop_", *["_atom_site." + c for c in columns]]
    serial = 0
    for chain in chains:
        for row in chain["residues"]:
            for atom in row["atoms"]:
                serial += 1
                x, y, z = atom["xyz"]
                values = ["ATOM", str(serial), _cif_token(atom["element"]), _cif_token(atom["name"]), ".",
                          _cif_token(row["name"]), _cif_token(chain["label_asym_id"]),
                          _cif_token(chain["entity_id"]), _cif_token(row["label_seq_id"]),
                          _cif_token(row["insertion_code"]), f"{x:.6f}", f"{y:.6f}", f"{z:.6f}",
                          "1.0", "0.0", str(row["auth_seq_id"]), _cif_token(row["name"]),
                          _cif_token(chain["auth_asym_id"]), _cif_token(atom["name"]), "1"]
                lines.append(" ".join(values))
    return "\n".join([*lines, "#", ""])


def _decode(chain, exact):
    mapping = chain["residue_map"]
    if mapping != _mapping(exact):
        raise ValueError("L1 residue map differs from exact coordinate provenance")
    text = chain["pdb"]
    validate_decoded_mapping(text, mapping)
    positions = _decoded_atoms(text)
    original = _atoms(exact)
    needed = {(i, name) for i in range(1, len(mapping) + 1) for name in BACKBONE}
    if (not needed <= positions.keys() or not needed <= original.keys()
            or any(not 1 <= i <= len(mapping) for i, _ in positions)):
        raise ValueError("Decoded required-chain backbone or residue mapping incomplete")
    elements = {}
    for line in text.splitlines():
        if line.startswith(("ATOM  ", "HETATM")):
            key = int(line[22:26]), line[12:16].strip()
            elements[key] = line[76:78].strip() if len(line) >= 78 else ""
    rebuilt = {key: copy.deepcopy(exact[key]) for key in ("auth_asym_id", "label_asym_id", "entity_id")}
    rebuilt["residues"] = []
    for index, row in enumerate(mapping, 1):
        original_elements = {atom["name"]: atom["element"] for atom in exact["residues"][index - 1]["atoms"]}
        atoms = []
        for key in sorted(key for key in positions if key[0] == index):
            element = elements[key] or original_elements.get(key[1])
            if not element or (key[1] in original_elements and element != original_elements[key[1]]):
                raise ValueError("Decoded atom element differs from mapped provenance")
            atoms.append(dict(name=key[1], xyz=positions[key], element=element, altloc="", occupancy=1., b_iso=0.))
        rebuilt["residues"].append(dict(**{k: row[k] for k in
            ("auth_seq_id", "label_seq_id", "insertion_code", "name")}, atoms=atoms))

    def rmsd(keys):
        keys = set(keys) & positions.keys() & original.keys()
        return math.sqrt(math.fsum(math.dist(original[k], positions[k]) ** 2 for k in keys) / len(keys)) if keys else None

    fidelity = dict(alignment="none_global_absolute", backbone_rmsd=rmsd(needed),
                    common_atom_rmsd=rmsd(original), compared_atoms=len(original.keys() & positions.keys()),
                    missing_atoms=[list(k) for k in sorted(original.keys() - positions.keys())],
                    extra_atoms=[list(k) for k in sorted(positions.keys() - original.keys())])
    return rebuilt, fidelity


def reconstruct_record(record, compression, *, store, reconstructor, output_dir,
                       chain_reader=gemmi_chains):
    """Reassemble all role-required L1 chains or raise; never use L2 coordinates."""
    exact = _record_chains(record, chain_reader)
    source_sha = record["structure"]["sha256"]
    if (compression.get("schema") not in ("protein-memory-chainwise-fcz-v2", "h34-chainwise-fcz-v1") or compression.get("frame") != FRAME
            or compression.get("source_sha256") != source_sha):
        raise ValueError("Compression manifest differs from the exact structure/frame")
    selected = {}
    for chain in compression["chains"]:
        identity = _key(chain)
        if identity in selected:
            raise ValueError("Duplicate compression chain identity")
        selected[identity] = chain
    for identity, original in exact.items():
        chain = selected.get(identity)
        if not chain or chain.get("status") != "compressed":
            raise ValueError("Required role chain has no compressed L1: " + repr(identity))
        if (chain.get("source_sha256") != source_sha or chain.get("frame") != FRAME
                or chain.get("entity_id") != original["entity_id"]
                or chain.get("residue_map") != _mapping(original)):
            raise ValueError("Compression chain provenance differs from exact coordinates")
    required_manifest = copy.deepcopy(compression)
    required_manifest["chains"] = [selected[key] for key in sorted(exact)]
    decoded = reconstructor.reconstruct_chains(store, required_manifest)
    if len(decoded) != len(exact) or {_key(chain) for chain in decoded} != set(exact):
        raise ValueError("Reconstructor omitted or duplicated a required chain")
    assembled, metrics = [], []
    for chain in sorted(decoded, key=_key):
        identity = _key(chain)
        if chain.get("frame") != FRAME or chain.get("entity_id") != exact[identity]["entity_id"]:
            raise ValueError("Decoded coordinate frame/entity differs")
        rebuilt, fidelity = _decode(chain, exact[identity])
        saved = selected[identity].get("fidelity", {})
        if saved.get("alignment") != "none_global_absolute":
            raise ValueError("Compression fidelity did not use the original global frame")
        for key in ("backbone_rmsd", "common_atom_rmsd"):
            if (not isinstance(saved.get(key), (int, float)) or not math.isfinite(saved[key])
                    or not math.isclose(saved[key], fidelity[key], rel_tol=1e-7, abs_tol=1e-7)):
                raise ValueError("Decoded absolute coordinate fidelity differs from compression receipt")
        assembled.append(rebuilt)
        metrics.append(dict(auth_asym_id=identity[0], label_asym_id=identity[1], **fidelity))
    folder = Path(output_dir)
    folder.mkdir(parents=True, exist_ok=False)
    path = folder / "reconstructed.cif"
    with path.open("x") as stream:
        stream.write(_cif(assembled, source_sha))
    result = copy.deepcopy(record)
    result["structure"] = ref(path)
    result["role_manifest"].update(structure_sha256=result["structure"]["sha256"],
                                    derived_structure=True, sequence_binding_verified=True)
    lineage = dict(source_structure=copy.deepcopy(record["structure"]),
                   source_role_manifest_sha256=digest(record["role_manifest"]),
                   compression_manifest_sha256=digest(compression), frame=FRAME)
    result["role_manifest"]["l1_derivation"] = lineage
    roundtrip = _record_chains(result, chain_reader)
    for chain in assembled:
        rebuilt = roundtrip[_key(chain)]
        if (_mapping(rebuilt) != _mapping(chain) or rebuilt["entity_id"] != chain["entity_id"]
                or _atoms(rebuilt) != _atoms(chain)):
            raise ValueError("Reassembled mmCIF changed mapped residues or global coordinates")
    provenance = dict(schema="protein-memory-l1-reconstruction-v2", **lineage, structure=result["structure"],
                      role_manifest=result["role_manifest"], chains=metrics,
                      exact_coordinates_used_for_reconstruction=False)
    exclusive(folder / "provenance.json", provenance)
    return dict(record=result, provenance=ref(folder / "provenance.json"), fidelity=metrics)


def _ranking(query, targets, foldseek, namespace):
    if not targets:
        return dict(status="ok", ranking=[], rejected=[])
    try:
        verify(query["structure"])
        for row in targets.values():
            verify(row["structure"])
        hits = foldseek.search_details(query["structure"]["path"],
                                       {key: row["structure"] for key, row in targets.items()})
        assignments = {key: [] for key in targets}
        for hit in hits:
            if (hit.get("id") not in targets or hit.get("metric") != "interfacelddt"
                    or hit.get("method") != "foldseek:easy-interfacesearch"):
                raise ValueError("Unmapped or non-interface Foldseek output")
            assignments[hit["id"]].extend(dict(row, chain_namespace=namespace) for row in hit.get("matches", []))
        ranked, rejected = [], []
        for key, rows in assignments.items():
            hit, reasons = _interface_hit(query, targets[key], rows)
            rejected.extend(dict(source_sha256=key, **row) for row in reasons)
            if hit is not None:
                ranked.append(dict(source_sha256=key, **hit))
        return dict(status="ok", ranking=sorted(ranked, key=lambda row: (-row["score"], row["source_sha256"])),
                    rejected=rejected)
    except Exception as exc:
        return dict(status="failed", ranking=[], rejected=[], reason=type(exc).__name__ + ": " + str(exc))


def audit_compression_recall(records, compression_by_sha, *, store, reconstructor, foldseek,
                             output_dir, foldseek_version, chain_namespace, allow_synthetic=False,
                             chain_reader=gemmi_chains):
    """Write a once-only post-storage engineering audit and return its report."""
    if chain_namespace not in {"auth_asym_id", "label_asym_id"} or not foldseek_version:
        raise ValueError("Pinned Foldseek version and verified chain namespace required")
    if not allow_synthetic:
        if (chain_reader is not gemmi_chains or not isinstance(reconstructor, ChainwiseFoldcomp)
                or reconstructor.codec is None or reconstructor.codec.metadata.get("synthetic") is not False
                or not isinstance(foldseek, (FoldseekSearch, CachedFoldseek))):
            raise ValueError("Production audit requires real configured compression/parsing/Foldseek providers")
    folder = Path(output_dir)
    folder.mkdir(parents=True, exist_ok=False)
    registration = dict(records_sha256=digest(records), compression_sha256=digest(compression_by_sha),
                        foldseek_version=foldseek_version, chain_namespace=chain_namespace,
                        synthetic=allow_synthetic, audit_source=ref(__file__))
    exclusive(folder / "audit.claim.json", registration)
    exact, unavailable, aliases, fingerprints = {}, [], {}, {}
    for record in records:
        identity = record.get("structure", {}).get("sha256")
        if (not isinstance(identity, str) or not re.fullmatch(r"[0-9a-f]{64}", identity)
                or not isinstance(record.get("evidence_id"), str) or not record["evidence_id"]):
            raise ValueError("Prepared records require evidence IDs and exact structure SHA256 identities")
        fingerprint = digest(dict(role_manifest=record.get("role_manifest"), sequence=record.get("sequence")))
        if identity in fingerprints and fingerprints[identity] != fingerprint:
            raise ValueError("Conflicting role or sequence bindings for identical source bytes")
        fingerprints[identity] = fingerprint
        aliases.setdefault(identity, []).append(record.get("evidence_id"))
        try:
            _record_chains(record, chain_reader)
        except Exception as exc:
            unavailable.append(dict(evidence_id=record.get("evidence_id"), source_sha256=identity,
                                    stage="exact", reason=type(exc).__name__ + ": " + str(exc)))
            continue
        exact.setdefault(identity, copy.deepcopy(record))
    approximate, reconstructions = {}, {}
    for identity, record in sorted(exact.items()):
        try:
            compression = compression_by_sha[identity]
            if compression.get("codec", {}).get("synthetic") and not allow_synthetic:
                raise ValueError("Synthetic compression cannot enter the production audit")
            result = reconstruct_record(record, compression, store=store, reconstructor=reconstructor,
                                        output_dir=folder / "l1" / identity, chain_reader=chain_reader)
            approximate[identity] = result.pop("record")
            reconstructions[identity] = result
        except Exception as exc:
            unavailable.append(dict(source_sha256=identity, stage="l1",
                                    reason=type(exc).__name__ + ": " + str(exc)))
    queries = []
    for identity, query in sorted(exact.items()):
        targets = {key: row for key, row in exact.items() if key != identity}
        exact_result = _ranking(query, targets, foldseek, chain_namespace)
        l1_targets = {key: row for key, row in approximate.items() if key != identity}
        l1_result = (_ranking(approximate[identity], l1_targets, foldseek, chain_namespace)
                     if identity in approximate else dict(status="unavailable", ranking=[], rejected=[],
                                                          reason="Required L1 query chains unavailable"))
        metrics = {}
        exact_ids = [row["source_sha256"] for row in exact_result["ranking"]]
        l1_ids = [row["source_sha256"] for row in l1_result["ranking"]]
        for k in KS:
            reference = exact_ids[:k]
            overlap = len(set(reference) & set(l1_ids[:k]))
            metrics[str(k)] = dict(numerator=overlap, denominator=len(reference),
                                   recall=overlap / len(reference) if reference else None,
                                   reference_ids=reference, retrieved_ids=l1_ids[:k])
        queries.append(dict(source_sha256=identity, eligible_target_count=len(targets),
                            available_l1_target_count=len(l1_targets),
                            unavailable_l1_targets=sorted(set(targets) - set(l1_targets)),
                            exact=exact_result, l1=l1_result, recall_at=metrics))
    aggregate = {}
    for k in KS:
        scored = [q for q in queries if q["exact"]["status"] == "ok" and q["recall_at"][str(k)]["denominator"]]
        conditional = [q for q in scored if q["l1"]["status"] == "ok"]
        numerator = sum(q["recall_at"][str(k)]["numerator"] for q in scored)
        denominator = sum(q["recall_at"][str(k)]["denominator"] for q in scored)
        aggregate[str(k)] = dict(query_count=len(scored), numerator=numerator, denominator=denominator,
            macro_recall=math.fsum(q["recall_at"][str(k)]["recall"] for q in scored) / len(scored) if scored else None,
            micro_recall=numerator / denominator if denominator else None,
            successful_l1_query_count=len(conditional),
            successful_l1_macro_recall=math.fsum(q["recall_at"][str(k)]["recall"] for q in conditional) / len(conditional) if conditional else None)
    result = dict(schema="protein-memory-compression-recall-v2", registration=registration,
        interpretation="Exact Foldseek rankings are a representation-engineering reference, not biological ground truth",
        logical_corpus=sorted(exact), self_exclusion="exact_source_sha256",
        tie_order="descending role-valid interfacelddt, ascending exact source SHA256",
        recall_denominator="min(k, exact role-valid hits); unavailable/failed L1 counts as misses; exact no-hit/failed queries unscored",
        scientific_inference_calls=0, synthetic=allow_synthetic, requested_record_count=len(records),
        exact_structure_count=len(exact), l1_structure_count=len(approximate),
        aliases={key: sorted(values) for key, values in aliases.items()}, unavailable=unavailable,
        exact_no_hit_queries=sum(q["exact"]["status"] == "ok" and not q["exact"]["ranking"] for q in queries),
        exact_failed_queries=sum(q["exact"]["status"] == "failed" for q in queries),
        l1_unavailable_queries=sum(q["l1"]["status"] == "unavailable" for q in queries),
        l1_failed_queries=sum(q["l1"]["status"] == "failed" for q in queries),
        l1_no_hit_queries=sum(q["l1"]["status"] == "ok" and not q["l1"]["ranking"] for q in queries),
        recall_at=aggregate, reconstructions=reconstructions, queries=queries,
        reconstructed_structures={key: row["structure"] for key, row in approximate.items()})
    exclusive(folder / "audit.json", result)
    return result
