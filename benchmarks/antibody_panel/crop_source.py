"""Source-only antibody complex cropping for target-matched design comparisons.

The interval rule is fixed before scientific outcomes: for a monomeric antigen,
retain residues from the first to last antigen CA within 10 Å of any binder CA,
plus 30 source label positions on either side. Oligomeric antigens retain their
full observed assembly. Every observed binder residue is retained. This uses
only the public source complex, never a generated design or measured score.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import gemmi


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def position(atom):
    p = atom.pos
    return (p.x, p.y, p.z)


def distance2(left, right):
    return sum((a - b) ** 2 for a, b in zip(left, right))


def crop(annotation_path: Path, source_path: Path, output_path: Path) -> dict:
    annotation = json.loads(Path(annotation_path).read_text())
    source_path = Path(source_path)
    output_path = Path(output_path)
    if sha(source_path) != annotation["source_sha256"]:
        raise ValueError("Source differs from frozen annotation")
    structure = gemmi.read_structure(str(source_path))
    selected = {item["auth_id"]: item["label_ids"][0] for item in annotation["chains"]}
    if any(len(item["label_ids"]) != 1 for item in annotation["chains"]):
        raise ValueError("Ambiguous selected source subchain")
    binder_auth = set(annotation["antibody_mapping"])
    binder_xyz = []
    antigens = {}
    for chain in structure[0]:
        if chain.name not in selected:
            continue
        for residue in chain:
            atom = residue.find_atom("CA", "*")
            if atom is None or residue.label_seq is None or residue.subchain != selected[chain.name]:
                continue
            if chain.name in binder_auth:
                info = annotation["antibody_mapping"][chain.name]
                if info["variable_start"] <= residue.label_seq <= info["variable_end"]:
                    binder_xyz.append(position(atom))
            else:
                antigens.setdefault(chain.name, []).append((residue.label_seq, position(atom)))
    if not binder_xyz or not antigens:
        raise ValueError("Original source lacks a mapped antigen or binder")
    contacts = {
        chain: sorted({index for index, xyz in entries
                       if any(distance2(xyz, b) < 100.0 for b in binder_xyz)})
        for chain, entries in antigens.items()
    }
    if not any(contacts.values()):
        raise ValueError("Source complex has no observed antigen contact")
    oligomeric = len(antigens) > 1
    intervals = {}
    for chain, entries in antigens.items():
        present = sorted(index for index, _ in entries)
        if oligomeric or not contacts[chain]:
            intervals[chain] = (present[0], present[-1])
        else:
            intervals[chain] = (max(present[0], contacts[chain][0] - 30),
                                min(present[-1], contacts[chain][-1] + 30))
    removed = {}
    for chain_index in reversed(range(len(structure[0]))):
        chain = structure[0][chain_index]
        if chain.name not in selected:
            del structure[0][chain_index]
            continue
        if chain.name in intervals:
            low, high = intervals[chain.name]
        else:
            info = annotation["antibody_mapping"][chain.name]
            low, high = info["variable_start"], info["variable_end"]
        deleted = []
        for index in reversed(range(len(chain))):
            residue = chain[index]
            if (residue.label_seq is None or residue.subchain != selected[chain.name]
                    or not low <= residue.label_seq <= high):
                deleted.append(residue.label_seq if residue.label_seq is not None else "unmapped")
                del chain[index]
        removed[chain.name] = sorted(deleted, key=str)
    if output_path.exists():
        raise FileExistsError("Never replace an existing cropped source")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    document = structure.make_mmcif_document()
    document.write_file(str(output_path))
    reopened = gemmi.read_structure(str(output_path))
    counts = {c.name: len(c) for c in reopened[0]}
    if set(counts) != set(selected) or any(counts.get(ch, 0) == 0 for ch in selected):
        raise ValueError("Cropping dropped a required chain")
    return {
        "target": annotation["target"],
        "source": str(source_path),
        "source_sha256": sha(source_path),
        "output": str(output_path),
        "output_sha256": sha(output_path),
        "source_annotation": str(annotation_path),
        "annotation_sha256": sha(annotation_path),
        "rule": "CA contacts <10A, monomer antigen contact span +/-30 source labels; retain all observed binder residues and full oligomers",
        "antigen_intervals": {k: list(v) for k, v in intervals.items()},
        "antigen_contacts": {k: v for k, v in contacts.items()},
        "removed_positions": removed,
        "result_chain_residue_counts": counts,
    }
