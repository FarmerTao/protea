"""Lightweight protein-protein interface *geometry candidates*, not bond assignments.

Distance-only contacts on a single static model do not establish hydrogen bonding,
protonation, binding affinity or biological activity. Explicit chain roles required.
"""

from __future__ import annotations

import math
import shlex
from pathlib import Path
from typing import Any, Iterable

AA3_TO_1 = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
    "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
    "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
    "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
}

POS_ATOMS = {
    "ARG": {"NE", "CZ", "NH1", "NH2"},
    "LYS": {"NZ"},
    # Histidine protonation cannot be inferred from coordinates alone.
}
NEG_ATOMS = {
    "ASP": {"OD1", "OD2"},
    "GLU": {"OE1", "OE2"},
}

HBOND_DONORS = {
    "ARG": {"NE", "NH1", "NH2"},
    "ASN": {"ND2"},
    "GLN": {"NE2"},
    "HIS": {"ND1", "NE2"},
    "LYS": {"NZ"},
    "SER": {"OG"},
    "THR": {"OG1"},
    "TRP": {"NE1"},
    "TYR": {"OH"},
}
HBOND_ACCEPTORS = {
    "ASN": {"OD1"},
    "ASP": {"OD1", "OD2"},
    "GLN": {"OE1"},
    "GLU": {"OE1", "OE2"},
    "HIS": {"ND1", "NE2"},
    "SER": {"OG"},
    "THR": {"OG1"},
    "TYR": {"OH"},
}

AROMATIC_RINGS = {
    "PHE": ("CG", "CD1", "CD2", "CE1", "CE2", "CZ"),
    "TYR": ("CG", "CD1", "CD2", "CE1", "CE2", "CZ"),
    "HIS": ("CG", "ND1", "CD2", "CE1", "NE2"),
    "TRP": ("CG", "CD1", "CD2", "NE1", "CE2", "CE3", "CZ2", "CZ3", "CH2"),
}
CATION_CENTERS = {
    "LYS": ("NZ",),
    "ARG": ("CZ", "NH1", "NH2"),
}

HYDROPHOBIC_RESIDUES = {"ALA", "VAL", "LEU", "ILE", "MET", "PHE", "TRP", "PRO", "TYR"}
HYDROPHOBIC_ATOMS = {
    "CB", "CG", "CG1", "CG2", "CD", "CD1", "CD2", "CE", "CE1", "CE2", "CE3", "CZ", "CZ2", "CZ3", "CH2", "SD"
}


def _dist(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def _centroid(coords: list[tuple[float, float, float]]) -> tuple[float, float, float]:
    n = len(coords)
    return (
        sum(c[0] for c in coords) / n,
        sum(c[1] for c in coords) / n,
        sum(c[2] for c in coords) / n,
    )


def _label(res: dict[str, Any]) -> str:
    aa1 = AA3_TO_1.get(res["resname"], "X")
    ins = res.get("icode", "")
    return f"{res['chain']}:{aa1}{res['seqid']}{ins}"


def _load_residues(path: str | Path) -> list[dict[str, Any]]:
    """Parse residues and heavy atoms using gemmi (if installed) or pure-Python fallback."""
    path = Path(path).expanduser().resolve(strict=True)
    try:
        import gemmi

        st = gemmi.read_structure(str(path))
        if len(st) == 0:
            return []
        residues: list[dict[str, Any]] = []
        for chain in st[0]:
            for res in chain:
                if res.name not in AA3_TO_1:
                    continue
                atoms: dict[str, tuple[float, float, float]] = {}
                for atom in res:
                    if atom.is_hydrogen():
                        continue
                    alt = atom.altloc.strip(" \x00")
                    if alt and alt not in {"A", "1"} and atom.name in atoms:
                        continue
                    atoms[atom.name] = (float(atom.pos.x), float(atom.pos.y), float(atom.pos.z))
                if atoms:
                    residues.append(
                        {
                            "chain": chain.name,
                            "seqid": int(res.seqid.num),
                            "icode": res.seqid.icode.strip(),
                            "resname": res.name,
                            "atoms": atoms,
                        }
                    )
        return residues
    except ImportError:
        return _load_residues_fallback(path)


def _load_residues_fallback(path: Path) -> list[dict[str, Any]]:
    """Read ordinary single-model PDB or atom_site mmCIF; fail on unsupported CIF."""
    grouped: dict[tuple[str, int, str, str], dict[str, tuple[float, float, float]]] = {}
    if path.suffix.lower() in {".cif", ".mmcif"}:
        headers: list[str] = []
        in_atom_loop = False
        model: str | None = None
        required = {"group_PDB", "type_symbol", "label_atom_id", "label_comp_id",
                    "Cartn_x", "Cartn_y", "Cartn_z"}
        for line in path.open(encoding="utf-8"):
            line = line.strip()
            if line == "loop_":
                headers = []
                in_atom_loop = False
            elif line.startswith("_atom_site."):
                headers.append(line.split()[0].removeprefix("_atom_site."))
                in_atom_loop = True
            elif line.startswith("_") or line == "#":
                if in_atom_loop and line == "#":
                    in_atom_loop = False
            elif in_atom_loop and line:
                if not required.issubset(headers):
                    raise ValueError("mmCIF atom_site loop missing required fields")
                # Predicted atom_site rows are ordinarily unquoted; shlex is
                # ~10x slower than split. Keep the quoted-value path for CIFs
                # with spaces in atom-site fields.
                parts = shlex.split(line) if '"' in line or "'" in line else line.split()
                if line.startswith(";") or len(parts) != len(headers):
                    raise ValueError("unsupported multiline or malformed mmCIF atom_site row")
                row = dict(zip(headers, parts))
                if row["group_PDB"] != "ATOM":
                    continue
                if row["type_symbol"].upper() in {"H", "D"}:
                    continue
                if row.get("label_alt_id", ".") not in {".", "?", "A", "1"}:
                    continue
                current_model = row.get("pdbx_PDB_model_num", "1")
                if model is None:
                    model = current_model
                if current_model != model:
                    continue
                resname = row["label_comp_id"]
                if resname not in AA3_TO_1:
                    continue
                chain = row.get("auth_asym_id") or row.get("label_asym_id")
                seq = row.get("auth_seq_id")
                if not seq or seq in {"?", "."}:
                    seq = row.get("label_seq_id")
                if not chain or chain in {"?", "."} or not seq or seq in {"?", "."}:
                    raise ValueError("mmCIF atom_site row lacks chain or residue number")
                icode = row.get("pdbx_PDB_ins_code", "")
                if icode in {"?", "."}:
                    icode = ""
                atom_name = row.get("auth_atom_id") or row["label_atom_id"]
                xyz = tuple(float(row[f"Cartn_{axis}"]) for axis in "xyz")
                grouped.setdefault((chain, int(seq), icode, resname), {}).setdefault(atom_name, xyz)
    elif path.suffix.lower() in {".pdb", ".ent"}:
        for line in path.open(encoding="utf-8"):
            if line.startswith("ENDMDL"):
                break
            if not line.startswith("ATOM  "):
                continue
            atom_name = line[12:16].strip()
            alt = line[16].strip()
            resname = line[17:20].strip()
            chain = line[21].strip() or "A"
            if resname not in AA3_TO_1 or line[76:78].strip().upper() in {"H", "D"} or (alt and alt not in {"A", "1"}):
                continue
            seqid = int(line[22:26])
            icode = line[26].strip()
            xyz = (float(line[30:38]), float(line[38:46]), float(line[46:54]))
            grouped.setdefault((chain, seqid, icode, resname), {}).setdefault(atom_name, xyz)
    else:
        raise ValueError(f"unsupported structure format: {path.suffix}")
    if not grouped:
        raise ValueError(f"no standard-protein atoms parsed from {path}")
    return [
        {"chain": chain, "seqid": seqid, "icode": icode, "resname": resname, "atoms": atoms}
        for (chain, seqid, icode, resname), atoms in grouped.items()
    ]


def _is_donor(resname: str, atom: str) -> bool:
    return (atom == "N" and resname != "PRO") or atom in HBOND_DONORS.get(resname, set())


def _is_acceptor(resname: str, atom: str) -> bool:
    return atom in {"O", "OXT"} or atom in HBOND_ACCEPTORS.get(resname, set())


def _is_positive(resname: str, atom: str) -> bool:
    return atom in POS_ATOMS.get(resname, set())


def _is_negative(resname: str, atom: str) -> bool:
    return atom in NEG_ATOMS.get(resname, set())


def _is_hydrophobic(resname: str, atom: str) -> bool:
    if resname not in HYDROPHOBIC_RESIDUES or atom not in HYDROPHOBIC_ATOMS:
        return False
    if resname == "TYR" and atom == "CZ":
        return False
    if resname == "TRP" and atom in {"CD1", "NE1", "CE2"}:
        return False
    return True


def _ring_center(res: dict[str, Any]) -> tuple[float, float, float] | None:
    ring_atoms = AROMATIC_RINGS.get(res["resname"])
    if not ring_atoms:
        return None
    coords = [res["atoms"][a] for a in ring_atoms if a in res["atoms"]]
    return _centroid(coords) if len(coords) == len(ring_atoms) else None


def _cation_center(res: dict[str, Any]) -> tuple[float, float, float] | None:
    atoms = CATION_CENTERS.get(res["resname"])
    if not atoms:
        return None
    coords = [res["atoms"][a] for a in atoms if a in res["atoms"]]
    return _centroid(coords) if coords else None


def extract_interface_interactions(
    structure_path: str | Path,
    *,
    binder_chains: Iterable[str],
    target_chains: Iterable[str],
    contact_cutoff: float = 5.0,
    hbond_cutoff: float = 3.5,
    salt_bridge_cutoff: float = 4.0,
    pi_stacking_cutoff: float = 5.5,
    cation_pi_cutoff: float = 5.0,
    hydrophobic_cutoff: float = 4.2,
) -> dict[str, Any]:
    """Extract putative residue-pair contacts from one static model.

    Explicit chain roles are essential; numbering is the structure's author numbering.
    Distance-only hydrogen-bond and salt-bridge hits are *candidates*, not verified
    bonding or affinity. Ring-centroid hits do not establish pi stacking geometry.
    """
    residues = _load_residues(structure_path)
    b_set = {str(c) for c in binder_chains}
    t_set = {str(c) for c in target_chains}
    if not b_set or not t_set or b_set & t_set:
        raise ValueError("binder_chains and target_chains must be nonempty and disjoint")
    available = {r["chain"] for r in residues}
    if not (b_set | t_set) <= available:
        raise ValueError(f"missing requested chains; available: {sorted(available)}")
    binders = [r for r in residues if r["chain"] in b_set]
    targets = [r for r in residues if r["chain"] in t_set]

    cutoffs = {
        "contact": contact_cutoff, "hbond": hbond_cutoff,
        "salt_bridge": salt_bridge_cutoff, "pi_stacking": pi_stacking_cutoff,
        "cation_pi": cation_pi_cutoff, "hydrophobic": hydrophobic_cutoff,
    }
    if any(not math.isfinite(v) or v <= 0 for v in cutoffs.values()):
        raise ValueError("interaction cutoffs must be positive finite distances")
    for r in binders + targets:
        coords = list(r["atoms"].values())
        r["center"] = _centroid(coords)
        r["radius"] = max(_dist(r["center"], c) for c in coords)
        r["ring"] = _ring_center(r)
        r["cation"] = _cation_center(r)

    salt_bridges: list[dict[str, Any]] = []
    hbonds: list[dict[str, Any]] = []
    pi_stacking: list[dict[str, Any]] = []
    cation_pi: list[dict[str, Any]] = []
    hydrophobic: list[dict[str, Any]] = []
    contact_binder_residues: set[str] = set()
    contact_target_residues: set[str] = set()

    # A uniform grid on residue centroids avoids the full binder x target scan.
    # Cell width includes the largest residue radii, so a 27-cell neighborhood
    # conservatively covers every candidate under any configured cutoff.
    cell_width = max(cutoffs.values()) + 2 * max(r["radius"] for r in binders + targets)
    grid: dict[tuple[int, int, int], list[dict[str, Any]]] = {}
    for t in targets:
        cell = tuple(math.floor(v / cell_width) for v in t["center"])
        grid.setdefault(cell, []).append(t)
    for b in binders:
        b_label = _label(b)
        cell = tuple(math.floor(v / cell_width) for v in b["center"])
        nearby = (
            t
            for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1)
            for t in grid.get((cell[0] + dx, cell[1] + dy, cell[2] + dz), ())
        )
        for t in nearby:
            # Coarse bounding-sphere filter (skips distant residue pairs in O(1))
            if _dist(b["center"], t["center"]) > b["radius"] + t["radius"] + max(cutoffs.values()):
                continue
            t_label = _label(t)

            min_heavy = float("inf")
            best_sb: tuple[float, str, str] | None = None
            best_hb: tuple[float, str, str, str] | None = None
            best_hyd: float | None = None

            for b_atom, b_xyz in b["atoms"].items():
                for t_atom, t_xyz in t["atoms"].items():
                    d = _dist(b_xyz, t_xyz)
                    if d < min_heavy:
                        min_heavy = d
                    if d <= salt_bridge_cutoff:
                        if (_is_positive(b["resname"], b_atom) and _is_negative(t["resname"], t_atom)) or (
                            _is_negative(b["resname"], b_atom) and _is_positive(t["resname"], t_atom)
                        ):
                            if best_sb is None or d < best_sb[0]:
                                best_sb = (d, b_atom, t_atom)
                    if 2.2 <= d <= hbond_cutoff:
                        b_don_t_acc = _is_donor(b["resname"], b_atom) and _is_acceptor(t["resname"], t_atom)
                        t_don_b_acc = _is_donor(t["resname"], t_atom) and _is_acceptor(b["resname"], b_atom)
                        if b_don_t_acc or t_don_b_acc:
                            kind = (
                                "backbone"
                                if b_atom in {"N", "O", "OXT"} and t_atom in {"N", "O", "OXT"}
                                else "sidechain"
                            )
                            if best_hb is None or d < best_hb[0]:
                                best_hb = (d, b_atom, t_atom, kind)
                    if d <= hydrophobic_cutoff:
                        if _is_hydrophobic(b["resname"], b_atom) and _is_hydrophobic(t["resname"], t_atom):
                            if best_hyd is None or d < best_hyd:
                                best_hyd = d

            if min_heavy <= contact_cutoff:
                contact_binder_residues.add(b_label)
                contact_target_residues.add(t_label)

            if best_sb is not None:
                salt_bridges.append(
                    {
                        "pair": f"{b_label}-{t_label}",
                        "binder": b_label,
                        "target": t_label,
                        "binder_atom": best_sb[1],
                        "target_atom": best_sb[2],
                        "distance": round(best_sb[0], 2),
                    }
                )
            if best_hb is not None:
                hbonds.append(
                    {
                        "pair": f"{b_label}-{t_label}",
                        "binder": b_label,
                        "target": t_label,
                        "binder_atom": best_hb[1],
                        "target_atom": best_hb[2],
                        "subtype": best_hb[3],
                        "distance": round(best_hb[0], 2),
                    }
                )
            if b["ring"] is not None and t["ring"] is not None:
                ring_d = _dist(b["ring"], t["ring"])
                if ring_d <= pi_stacking_cutoff:
                    pi_stacking.append(
                        {
                            "pair": f"{b_label}-{t_label}",
                            "binder": b_label,
                            "target": t_label,
                            "distance": round(ring_d, 2),
                        }
                    )
            for cat_center, ring_center in ((b["cation"], t["ring"]), (t["cation"], b["ring"])):
                if cat_center is not None and ring_center is not None:
                    cp_d = _dist(cat_center, ring_center)
                    if cp_d <= cation_pi_cutoff:
                        cation_pi.append(
                            {
                                "pair": f"{b_label}-{t_label}",
                                "binder": b_label,
                                "target": t_label,
                                "distance": round(cp_d, 2),
                            }
                        )
                        break
            if best_hyd is not None:
                hydrophobic.append(
                    {
                        "pair": f"{b_label}-{t_label}",
                        "binder": b_label,
                        "target": t_label,
                        "distance": round(best_hyd, 2),
                    }
                )

    for items in (salt_bridges, hbonds, pi_stacking, cation_pi, hydrophobic):
        items.sort(key=lambda x: (x["distance"], x["pair"]))

    interactions = {
        "salt_bridge": salt_bridges,
        "hbond": hbonds,
        "pi_stacking": pi_stacking,
        "cation_pi": cation_pi,
        "hydrophobic": hydrophobic,
    }
    tokens = sorted(
        {
            f"{kind}:{item['pair']}"
            for kind, items in interactions.items()
            for item in items
        }
    )
    b_chains = ",".join(sorted(b_set))
    t_chains = ",".join(sorted(t_set))
    lines = [f"[INTERFACE_INTERACTIONS {b_chains}->{t_chains}]"]
    for kind in ("salt_bridge", "hbond", "pi_stacking", "cation_pi", "hydrophobic"):
        items = interactions[kind]
        if items:
            formatted = ", ".join(f"{x['pair']}({x['distance']:.1f}A)" for x in items[:12])
            if len(items) > 12:
                formatted += f" (+{len(items) - 12} more)"
            lines.append(f"{kind}: {formatted}")
    # Human-readable lines are capped, but all exact contact tokens remain available
    # for indexing (punctuation-sensitive matching should use the structured tokens).
    lines.append("tokens: " + " ".join(tokens))
    summary = (
        f"Binder {b_chains} vs target {t_chains}: {len(contact_binder_residues)} binder / "
        f"{len(contact_target_residues)} target residues within {contact_cutoff:.1f}A; "
        f"putative geometry hits: {len(salt_bridges)} salt-pair, {len(hbonds)} donor-acceptor, "
        f"{len(pi_stacking)} aromatic-centroid, {len(cation_pi)} cation-aromatic, "
        f"{len(hydrophobic)} nonpolar proximity. No bonding or affinity is inferred."
    )
    lines.append("summary: " + summary)
    return {
        "method": "static-distance-heuristics-v1",
        "limitations": "No hydrogen angles/protonation/ring orientation, solvent or confidence gating; geometry candidates only.",
        "binder_chains": sorted(b_set),
        "target_chains": sorted(t_set),
        "cutoffs": cutoffs,
        "counts": {k: len(v) for k, v in interactions.items()},
        "contact_binder_residues": sorted(contact_binder_residues),
        "contact_target_residues": sorted(contact_target_residues),
        "interactions": interactions,
        "tokens": tokens,
        "summary": summary,
        "text": "\n".join(lines),
    }


def diff_interactions(parent_profile: dict[str, Any], child_profile: dict[str, Any]) -> dict[str, Any]:
    """Compare geometric contact tokens; requires aligned chain and residue numbering."""
    for key in ("binder_chains", "target_chains"):
        if parent_profile.get(key) != child_profile.get(key):
            raise ValueError(f"cannot compare profiles with different {key}")
    if parent_profile.get("cutoffs") != child_profile.get("cutoffs"):
        raise ValueError("cannot compare profiles with different cutoffs")
    p_tokens = set(parent_profile.get("tokens") or [])
    c_tokens = set(child_profile.get("tokens") or [])
    gained = sorted(c_tokens - p_tokens)
    lost = sorted(p_tokens - c_tokens)
    retained = sorted(p_tokens & c_tokens)
    lines = ["[INTERACTION_DELTA]"]
    if gained:
        lines.append("gained: " + ", ".join("+" + t for t in gained))
    if lost:
        lines.append("lost: " + ", ".join("-" + t for t in lost))
    if not gained and not lost:
        lines.append("unchanged: same residue-pair geometry candidates at these cutoffs")
    return {
        "gained": gained,
        "lost": lost,
        "retained_count": len(retained),
        "text": "\n".join(lines),
    }
