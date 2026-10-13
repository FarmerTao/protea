"""Original-antigen structural compatibility proxy for paired design loops.

This is geometry, not binding affinity. A predicted pair-ipTM is reported
separately and is never reinterpreted as measured affinity.
"""
from __future__ import annotations

import math
import numpy as np


def superpose_antigen(reference_ca, predicted_ca):
    """Map predicted coordinates onto reference antigen by a proper rotation."""
    a = np.asarray(reference_ca, dtype=float)
    b = np.asarray(predicted_ca, dtype=float)
    if a.shape != b.shape or a.ndim != 2 or a.shape[1] != 3 or len(a) < 3:
        raise ValueError("At least three corresponding antigen C-alpha atoms required")
    if not np.isfinite(a).all() or not np.isfinite(b).all():
        raise ValueError("Nonfinite antigen coordinates")
    ac, bc = a.mean(axis=0), b.mean(axis=0)
    u, _, vh = np.linalg.svd((b - bc).T @ (a - ac))
    diagonal = np.diag([1.0, 1.0, np.linalg.det(u @ vh)])
    rotation = u @ diagonal @ vh
    mapped = (b - bc) @ rotation + ac
    rmsd = math.sqrt(float(np.mean(np.sum((mapped - a) ** 2, axis=1))))
    return rotation, ac - bc @ rotation, rmsd


def _contact_mask(antigen_ca, binder_ca, cutoff):
    a = np.asarray(antigen_ca, dtype=float)
    b = np.asarray(binder_ca, dtype=float)
    if a.ndim != 2 or b.ndim != 2 or a.shape[1:] != (3,) or b.shape[1:] != (3,) or not len(b):
        raise ValueError("Both chains require C-alpha coordinates")
    distances = np.linalg.norm(a[:, None, :] - b[None, :, :], axis=2)
    return np.any(distances < cutoff, axis=1), float(distances.min())


def anchored_interface_proxy(reference_antigen_ca, reference_binder_ca,
                             predicted_antigen_ca, predicted_binder_ca,
                             *, epitope_cutoff=10.0, clash_cutoff=4.0):
    """Compare the predicted binder with the *original* antigen coordinates.

    Align only antigen C-alpha atoms; transform the predicted binder using the
    same rigid motion. A new pose must retain source-epitope proximity and
    avoid an impossible C-alpha clash. All reported values remain continuous.
    """
    a = np.asarray(reference_antigen_ca, dtype=float)
    native_binder = np.asarray(reference_binder_ca, dtype=float)
    predicted_binder = np.asarray(predicted_binder_ca, dtype=float)
    rotation, translation, rmsd = superpose_antigen(a, predicted_antigen_ca)
    mapped_binder = predicted_binder @ rotation + translation
    source_mask, source_min = _contact_mask(a, native_binder, epitope_cutoff)
    predicted_mask, original_target_min = _contact_mask(a, mapped_binder, epitope_cutoff)
    if not source_mask.any():
        raise ValueError("Source complex has no epitope C-alpha contacts")
    overlap = int((source_mask & predicted_mask).sum()) / int(source_mask.sum())
    return {
        "antigen_ca_rmsd_angstrom": rmsd,
        "source_epitope_residue_count": int(source_mask.sum()),
        "predicted_contact_residue_count": int(predicted_mask.sum()),
        "source_epitope_contact_recall": overlap,
        "minimum_original_antigen_binder_ca_distance_angstrom": original_target_min,
        "ca_clash_against_original_antigen": original_target_min < clash_cutoff,
        "source_minimum_ca_distance_angstrom": source_min,
        "proxy_only": True,
    }


def from_structure_files(source_path, predicted_path, mapping: dict, binder_chains):
    """Read mapped original and predicted C-alpha atoms from native CIF files."""
    import gemmi

    source = gemmi.read_structure(str(source_path))
    predicted = gemmi.read_structure(str(predicted_path))
    original = {(residue.subchain, residue.label_seq): residue
                for chain in source[0] for residue in chain
                if residue.label_seq is not None and residue.find_atom("CA", "*") is not None}
    pred_chains = {chain.name: chain for chain in predicted[0]}
    chain_map = mapping.get("source_chain_map", {})
    binders = set(binder_chains)
    reference_antigen, reference_binder = [], []
    predicted_antigen, predicted_binder = [], []
    for name, rows in mapping["mapping"].items():
        if name not in pred_chains:
            raise ValueError("Predicted structure lacks a registered chain")
        for item in rows:
            source_key = chain_map.get(name, name), item["source_label_position"]
            if source_key not in original:
                raise ValueError("Source structure lacks a mapped residue")
            old = original[source_key]
            new = pred_chains[name][item["index"] - 1]
            if old.find_atom("CA", "*") is None or new.find_atom("CA", "*") is None:
                raise ValueError("A mapped residue lacks C-alpha")
            old_xyz = list(old["CA"][0].pos)
            new_xyz = list(new["CA"][0].pos)
            if name in binders:
                reference_binder.append(old_xyz)
                predicted_binder.append(new_xyz)
            else:
                reference_antigen.append(old_xyz)
                predicted_antigen.append(new_xyz)
    if not reference_antigen or not reference_binder:
        raise ValueError("Both original antigen and binder must be mapped")
    return anchored_interface_proxy(reference_antigen, reference_binder,
                                    predicted_antigen, predicted_binder)


def original_ca_arrays(source_path, mapping: dict, binder_chains):
    """Extract the original mapped antigen and binder for positive controls."""
    import gemmi

    source = gemmi.read_structure(str(source_path))
    original = {(residue.subchain, residue.label_seq): residue
                for chain in source[0] for residue in chain
                if residue.label_seq is not None and residue.find_atom("CA", "*") is not None}
    chain_map = mapping.get("source_chain_map", {})
    antigens, binders = [], []
    for name, rows in mapping["mapping"].items():
        for item in rows:
            residue = original[(chain_map.get(name, name), item["source_label_position"])]
            (binders if name in binder_chains else antigens).append(list(residue["CA"][0].pos))
    if len(antigens) < 3 or not binders:
        raise ValueError("Original complex lacks mapped antigen or binder")
    return np.asarray(antigens), np.asarray(binders)


def paired_best_curve(slots, *, quality_gate):
    """Registered 40-slot search curve with failed/not-attempted slots retained."""
    if len(slots) != 40 or [s["slot"] for s in slots] != list(range(1, 41)):
        raise ValueError("Exactly forty numbered slots required")
    best = None
    curve = []
    for row in slots:
        if row["status"] == "completed" and quality_gate(row):
            score = row["metrics"]["antigen_binder_pair_iptm_mean"]
            if not isinstance(score, (int, float)) or not math.isfinite(score):
                raise ValueError("Invalid pair confidence")
            best = max(best, score) if best is not None else score
        curve.append(best)
    return {"A40": sum(x or 0 for x in curve) / 40,
            "best": best, "curve": curve,
            "qualified": sum(row["status"] == "completed" and quality_gate(row) for row in slots)}
