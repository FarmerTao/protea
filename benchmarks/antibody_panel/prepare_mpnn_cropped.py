"""Prepare one source-bound CDR-only ProteinMPNN input from a cropped generator output.

Engineering witness only.  Do not reuse the input or score as a scientific trial.
"""

import hashlib
import json
import os
import sys
from pathlib import Path

import gemmi
import numpy as np


SOURCE = Path("/data/tyy/protea-antibody-panel-20261003")
ROOT = Path("/home/zkln/.opendde_harness/protea/antibody-panel-20261004")


def prepare(target: str, *, generated_path: Path | None = None,
            output_dir: Path | None = None) -> dict:
    mapping = json.loads((SOURCE / "annotation-v3" / target / "mapping.json").read_text())
    source_path = SOURCE / "sources" / mapping["pdb"] / (mapping["pdb"] + ".cif")
    source_structure = gemmi.read_structure(str(source_path))
    original = {
        (residue.subchain, residue.label_seq): residue
        for chain in source_structure[0]
        for residue in chain
        if residue.label_seq is not None and residue.find_atom("CA", "*") is not None
    }
    generated_path = Path(generated_path) if generated_path is not None else (
        ROOT / "configure-cropped-v1" / target / "configured"
        / "intermediate_designs" / "cdr-complex.cif"
    )
    generated = gemmi.read_structure(str(generated_path))
    redesign = {}
    roles = {}
    for auth_chain, antibody in mapping["antibody_mapping"].items():
        label_chain = next(
            chain["label_ids"][0]
            for chain in mapping["chains"]
            if chain["auth_id"] == auth_chain
        )
        redesign[label_chain] = {
            position
            for region, positions in antibody["regions"].items()
            if region.startswith("CDR")
            for position in positions
        }
        roles[label_chain] = antibody["role"]

    # Most generated chains retain source label IDs.  A generator may relabel an
    # antibody chain (TNF source G becomes output D), so resolve it using the
    # source-label residue sequence outside the registered CDR mask.
    chains = [chain.name for chain in generated[0]]
    if len(chains) != len(set(chains)):
        raise ValueError("Duplicate generated chain names")
    source_labels = {
        label for chain in mapping["chains"] for label in chain["label_ids"]
    }
    chain_map = {}
    for chain in generated[0]:
        if chain.name in source_labels:
            chain_map[chain.name] = chain.name
            continue
        candidates = [
            label for label in redesign
            if all(
                (label, residue.label_seq) in original
                and (
                    residue.label_seq in redesign[label]
                    or residue.name == original[(label, residue.label_seq)].name
                )
                for residue in chain
            )
        ]
        if len(candidates) != 1 or candidates[0] in chain_map.values():
            raise ValueError(f"Ambiguous generated/source chain mapping {target}:{chain.name}")
        chain_map[chain.name] = candidates[0]
    if not set(redesign) <= set(chain_map.values()):
        raise ValueError("Missing antibody source chain in cropped output")
    sequences = {}
    fixed_positions = {}
    residue_mapping = {}
    changed_cdr = []
    source_ca = []
    generated_ca = []
    for chain in generated[0]:
        name = chain.name
        source_chain = chain_map[name]
        sequence = ""
        fixed = []
        rows = []
        for index, residue in enumerate(chain, 1):
            position = residue.label_seq
            if (source_chain, position) not in original:
                raise ValueError(f"No original residue {source_chain}:{position}")
            source_residue = original[(source_chain, position)]
            if residue.find_atom("CA", "*") is None:
                raise ValueError(f"Missing generated CA {name}:{position}")
            sequence += gemmi.find_tabulated_residue(residue.name).one_letter_code
            can_redesign = position in redesign.get(source_chain, set())
            rows.append({"index": index, "source_label_position": position, "redesign": can_redesign})
            if can_redesign:
                if residue.name != source_residue.name:
                    changed_cdr.append([name, position])
            else:
                if residue.name != source_residue.name:
                    raise ValueError(f"Fixed residue changed {target} {name}:{position}")
                fixed.append(index)
                source_ca.append(list(source_residue["CA"][0].pos))
                generated_ca.append(list(residue["CA"][0].pos))
            residue.seqid = gemmi.SeqId(index, " ")
        sequences[name] = sequence
        fixed_positions[name] = fixed
        residue_mapping[name] = rows

    a = np.array(source_ca)
    b = np.array(generated_ca)
    if a.shape != b.shape or len(a) < 3:
        raise ValueError("Not enough matched fixed CA atoms")
    centered_a = a - a.mean(0)
    centered_b = b - b.mean(0)
    u, _, vt = np.linalg.svd(centered_b.T @ centered_a)
    rotation = u @ np.diag([1, 1, np.linalg.det(u @ vt)]) @ vt
    rmsd = float(np.sqrt(np.mean(np.sum((centered_b @ rotation - centered_a) ** 2, axis=1))))

    output = Path(output_dir) if output_dir is not None else ROOT / "mpnn-cropped-v1" / target
    output.mkdir(parents=True, exist_ok=False)
    pdb_text = generated.make_pdb_string()
    if not pdb_text or "\x00" in pdb_text:
        raise ValueError("Invalid PDB serialization")
    temporary = output / "complex.pdb.writing"
    with temporary.open("x") as handle:
        handle.write(pdb_text)
        handle.flush()
        os.fsync(handle.fileno())
    if temporary.read_text() != pdb_text:
        raise ValueError("PDB write/readback mismatch")
    pdb_path = output / "complex.pdb"
    temporary.rename(pdb_path)
    if pdb_path.read_text() != pdb_text:
        raise ValueError("Final PDB readback mismatch")
    (output / "fixed.json").write_text(json.dumps({"complex": fixed_positions}))
    result = {
        "target": target,
        "scientific": False,
        "status": "mpnn_input_ready",
        "input_cif": str(generated_path),
        "input_sha256": hashlib.sha256(generated_path.read_bytes()).hexdigest(),
        "source_cif": str(source_path),
        "source_sha256": hashlib.sha256(source_path.read_bytes()).hexdigest(),
        "pdb_path": str(pdb_path),
        "sequences": sequences,
        "mapping": residue_mapping,
        "designed_chains": sorted(chain for chain, source_chain in chain_map.items() if source_chain in redesign),
        "roles": {chain: roles[source_chain] for chain, source_chain in chain_map.items() if source_chain in roles},
        "source_chain_map": chain_map,
        "fixed_ca_rmsd_after_alignment": rmsd,
        "fixed_sequence_preserved": True,
        "changed_cdr_positions": changed_cdr,
    }
    (output / "input.json").write_text(json.dumps(result, indent=2))
    return {key: result[key] for key in ("target", "fixed_ca_rmsd_after_alignment", "status")}


if __name__ == "__main__":
    print(json.dumps([prepare(target) for target in sys.argv[1:]]), flush=True)
