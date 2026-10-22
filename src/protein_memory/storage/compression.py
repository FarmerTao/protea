"""Optional chainwise Foldcomp adapter with explicit original global coordinates.

``ChainwiseFoldcomp().compress_structure(store, path, expected_sha256=...)``
returns {schema, source_sha256, frame, codec, chains, l1, l2}. Each chain has
auth/label/entity identifiers, a residue map and measured reconstruction errors.
L2 is copied before parsing or compression; hetero atoms, alternate locations,
missing coordinates, original numbering and full headers remain there.

Only complete standard amino-acid chains with unambiguous conformers are sent
to the codec. Missing backbone, nonstandard residues and discontinuities yield
an explicit unavailable L1, never invented atoms. Codec failures are recorded
once with no retries. Chain extraction renumbers the *codec input* 1..n on A;
the sidecar maps it back to original auth/label IDs, including insertion codes.
Coordinates are never centered or independently aligned. No transform is applied
on reconstruction. Fine geometry must call EvidenceCardStore.exact_structure.

The default parser imports gemmi only when used; the default codec executes a
configured local Foldcomp binary. Injection protocol: codec.metadata dict,
codec.compress(pdb_text)->bytes and codec.decompress(bytes)->pdb_text. An injected
parser(path) yields the pure-Python chain dictionaries used by gemmi_chains.
Test codecs must explicitly identify themselves as synthetic.
"""
from __future__ import annotations

import copy
import hashlib
import math
from pathlib import Path
import shutil
import subprocess
import tempfile

from .cards import _digest, _number

STANDARD = {"ALA", "ARG", "ASN", "ASP", "CYS", "GLN", "GLU", "GLY", "HIS", "ILE",
            "LEU", "LYS", "MET", "PHE", "PRO", "SER", "THR", "TRP", "TYR", "VAL"}
BACKBONE = {"N", "CA", "C", "O"}
FRAME = "source_global_absolute_angstrom"


class FoldcompCodec:
    """Local CLI only. Identity records binary SHA and its reported version."""

    def __init__(self, executable="foldcomp", *, timeout=120, expected_sha256=None, license_id=None):
        resolved = shutil.which(executable)
        if resolved is None:
            raise RuntimeError("Foldcomp executable unavailable; configure an installed pinned binary")
        self.executable = str(Path(resolved).resolve())
        self.timeout = timeout
        digest = hashlib.sha256(Path(self.executable).read_bytes()).hexdigest()
        if expected_sha256 is not None and digest != _digest(expected_sha256):
            raise ValueError("Foldcomp binary hash mismatch")
        result = subprocess.run([self.executable, "--version"], capture_output=True, text=True,
                                check=False, timeout=min(timeout, 15))
        if result.returncode:
            raise RuntimeError("Foldcomp version probe failed")
        self.metadata = {"name": "foldcomp", "version": (result.stdout or result.stderr).strip(),
                         "executable_sha256": digest, "license": license_id, "synthetic": False}
        if not self.metadata["version"]:
            raise RuntimeError("Foldcomp did not report its version")

    def _run(self, mode, raw, input_suffix, output_suffix):
        with tempfile.TemporaryDirectory(prefix="protein-memory-foldcomp-") as root:
            root = Path(root)
            source = root / ("input" + input_suffix)
            destination = root / ("output" + output_suffix)
            source.write_bytes(raw)
            result = subprocess.run([self.executable, mode, str(source), str(destination)],
                                    capture_output=True, text=True, timeout=self.timeout, check=False)
            if result.returncode or not destination.is_file():
                raise RuntimeError(f"Foldcomp {mode} failed with exit {result.returncode}")
            return destination.read_bytes()

    def compress(self, pdb_text):
        return self._run("compress", pdb_text.encode(), ".pdb", ".fcz")

    def decompress(self, raw):
        return self._run("decompress", raw, ".fcz", ".pdb").decode()


def gemmi_chains(path):
    """Read namespaces without heuristic entity assignment or role inference."""
    try:
        import gemmi
    except ImportError as exc:
        raise RuntimeError("Chainwise structure parsing requires optional gemmi") from exc
    structure = gemmi.read_structure(str(path))
    if len(structure) != 1:
        raise ValueError("Select one model explicitly before L1 compression; L2 retains all models")
    chains = []
    for chain in structure[0]:
        grouped = {}
        omitted = []
        nonstandard = False
        for residue in chain:
            if residue.name not in STANDARD or residue.het_flag != "A":
                omitted.append({"auth_seq_id": residue.seqid.num, "insertion_code": residue.seqid.icode.strip(),
                                "name": residue.name, "reason": "hetero_or_nonstandard"})
                if residue.entity_type == gemmi.EntityType.Polymer:
                    nonstandard = True
                continue
            label = residue.subchain or None
            entity = getattr(residue, "entity_id", "") or None
            key = (label, entity)
            record = grouped.setdefault(key, {"auth_asym_id": chain.name, "label_asym_id": label,
                "entity_id": entity, "residues": [], "omitted": omitted, "issues": []})
            atoms = [{"name": atom.name, "xyz": [atom.pos.x, atom.pos.y, atom.pos.z],
                      "element": atom.element.name, "altloc": atom.altloc.strip(" \x00"),
                      "b_iso": atom.b_iso, "occupancy": atom.occ}
                     for atom in residue if not atom.is_hydrogen()]
            record["residues"].append({"auth_seq_id": residue.seqid.num,
                "label_seq_id": residue.label_seq, "insertion_code": residue.seqid.icode.strip(),
                "name": residue.name, "atoms": atoms})
        for record in grouped.values():
            if nonstandard:
                record["issues"].append("nonstandard_polymer_residue")
            chains.append(record)
    if not chains:
        raise ValueError("No supported protein chain; exact source remains in L2")
    return chains


def _pdb_chain(chain):
    if chain.get("issues"):
        raise ValueError(",".join(chain["issues"]))
    residues = chain["residues"]
    if not residues or len(residues) > 9999:
        raise ValueError("unsupported_residue_count")
    lines, mapping, original = [], [], {}
    previous = None
    identifiers = set()
    serial = 0
    for index, residue in enumerate(residues, 1):
        if residue["name"] not in STANDARD:
            raise ValueError("nonstandard_residue")
        identity = (residue["auth_seq_id"], residue["insertion_code"])
        if identity in identifiers:
            raise ValueError("ambiguous_residue_identity")
        identifiers.add(identity)
        atoms = {}
        for atom in residue["atoms"]:
            if atom.get("altloc") or atom["name"] in atoms:
                raise ValueError("ambiguous_alternate_conformer")
            if len(atom["xyz"]) != 3:
                raise ValueError("invalid_coordinates")
            for value in atom["xyz"]:
                _number(value, -999.999, 9999.999)
            atoms[atom["name"]] = atom
        if not BACKBONE <= set(atoms):
            raise ValueError("missing_backbone")
        if previous is not None:
            old_residue, old_atoms = previous
            label, old_label = residue.get("label_seq_id"), old_residue.get("label_seq_id")
            if label is not None and old_label is not None and label != old_label + 1:
                raise ValueError("missing_residue_discontinuity")
            distance = math.sqrt(sum((a-b)**2 for a, b in zip(old_atoms["C"]["xyz"], atoms["N"]["xyz"])))
            if distance > 2.5:
                raise ValueError("coordinate_discontinuity")
        previous = residue, atoms
        mapping.append({"codec_index": index, "auth_seq_id": residue["auth_seq_id"],
                        "label_seq_id": residue.get("label_seq_id"), "insertion_code": residue["insertion_code"],
                        "name": residue["name"]})
        for atom in residue["atoms"]:
            serial += 1
            if serial > 99999:
                raise ValueError("PDB_atom_limit")
            name = atom["name"]
            if len(name) > 4 or len(atom["element"]) > 2:
                raise ValueError("unsupported_atom_name")
            x, y, z = atom["xyz"]
            name_field = (" " + name).ljust(4) if len(name) < 4 and len(atom["element"]) == 1 else name.rjust(4)
            bfactor = _number(atom.get("b_iso", 0), 0, 999.99)
            occupancy = _number(atom.get("occupancy", 1), 0, 1)
            lines.append(f"ATOM  {serial:5d} {name_field} {residue['name']:>3s} A{index:4d}    "
                         f"{x:8.3f}{y:8.3f}{z:8.3f}{occupancy:6.2f}{bfactor:6.2f}          {atom['element']:>2s}  ")
            original[(index, name)] = list(atom["xyz"])
    return "\n".join([*lines, "TER", "END", ""]), mapping, original


def _decoded_atoms(text):
    atoms = {}
    for line in text.splitlines():
        if line.startswith(("ATOM  ", "HETATM")):
            if len(line) < 54 or line[16].strip() or line[26].strip():
                raise ValueError("Ambiguous decoded atom mapping")
            key = (int(line[22:26]), line[12:16].strip())
            if key in atoms:
                raise ValueError("Duplicate decoded atom")
            coordinates = [float(line[start:start+8]) for start in (30, 38, 46)]
            for value in coordinates:
                _number(value)
            atoms[key] = coordinates
    if not atoms:
        raise ValueError("No decoded atoms")
    return atoms


def validate_decoded_mapping(text, residue_map):
    """Reject sequence changes or hidden multichain output before fidelity scoring."""
    residues = {r["codec_index"]: r["name"] for r in residue_map}
    chains = set()
    for line in text.splitlines():
        if line.startswith(("ATOM  ", "HETATM")):
            if len(line) < 54 or residues.get(int(line[22:26])) != line[17:20].strip():
                raise ValueError("Decoded residue differs from its source mapping")
            chains.add(line[21])
    if len(chains) != 1:
        raise ValueError("Decoded output must contain exactly one chain")


class ChainwiseFoldcomp:
    def __init__(self, *, codec=None, parser=None, executable="foldcomp"):
        self.codec = codec
        self.parser = parser or gemmi_chains
        self.executable = executable

    def compress_structure(self, store, path, *, expected_sha256, interface_residues=None):
        _digest(expected_sha256)
        source_path = Path(path)
        raw = source_path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected_sha256:
            raise ValueError("Structure source hash mismatch")
        # Parse the same exact checked bytes, retaining the input extension.
        with tempfile.TemporaryDirectory(prefix="protein-memory-chains-") as folder:
            checked = Path(folder) / ("source" + source_path.suffix)
            checked.write_bytes(raw)
            source = store.import_asset(checked, level="L2", role="structure",
                media_type="chemical/x-mmcif" if source_path.suffix.lower() in {".cif", ".mmcif"} else "chemical/x-pdb")
            codec = self.codec or FoldcompCodec(self.executable)
            metadata = copy.deepcopy(codec.metadata)
            if not metadata.get("name") or not metadata.get("version") or type(metadata.get("synthetic")) is not bool:
                raise ValueError("Codec metadata must include name/version/synthetic flag")
            chains = self.parser(checked)
            result = {"schema": "protein-memory-chainwise-fcz-v2", "source_sha256": expected_sha256,
                      "frame": FRAME, "codec": metadata, "chains": [], "l1": [], "l2": [source]}
            interface = {(r["auth_asym_id"], r["auth_seq_id"], r.get("insertion_code", "")) for r in (interface_residues or [])}
            for index, chain in enumerate(chains):
                entry = {k: copy.deepcopy(chain.get(k)) for k in ("auth_asym_id", "label_asym_id", "entity_id", "omitted")}
                entry.update(frame=FRAME, chain_roles_verified=False, source_sha256=expected_sha256)
                result["chains"].append(entry)
                try:
                    text, mapping, original = _pdb_chain(chain)
                except ValueError as exc:
                    entry.update(status="unavailable", reason=str(exc), residue_map=[])
                    continue
                entry["residue_map"] = mapping
                try:
                    compressed = codec.compress(text)
                    if not isinstance(compressed, bytes) or not compressed:
                        raise ValueError("Codec returned no binary bytes")
                    decoded_text = codec.decompress(compressed)
                    validate_decoded_mapping(decoded_text, mapping)
                    decoded = _decoded_atoms(decoded_text)
                    shared = set(original) & set(decoded)
                    required_backbone = {key for key in original if key[1] in BACKBONE}
                    if not required_backbone <= shared:
                        raise ValueError("Decoded structure lost backbone mapping")
                    for number, _ in decoded:
                        if not 1 <= number <= len(mapping):
                            raise ValueError("Decoded residue is outside source mapping")

                    def rmsd(keys):
                        keys = set(keys) & shared
                        if not keys:
                            return None
                        return math.sqrt(sum(sum((original[k][d] - decoded[k][d])**2 for d in range(3)) for k in keys) / len(keys))
                    interface_indices = {m["codec_index"] for m in mapping if
                        (chain["auth_asym_id"], m["auth_seq_id"], m["insertion_code"]) in interface}
                    interface_keys = {k for k in original if k[0] in interface_indices}
                    fcz = Path(folder) / f"chain-{index}.fcz"
                    fcz.write_bytes(compressed)
                    ref = store.import_asset(fcz, level="L1", role="chain_fcz", media_type="application/x-foldcomp")
                    result["l1"].append(ref)
                    entry.update(status="compressed", asset=ref, residue_count=len(mapping),
                        fidelity={"alignment": "none_global_absolute", "atom_selection": "standard_residue_heavy_atoms",
                            "backbone_rmsd": rmsd(required_backbone), "common_atom_rmsd": rmsd(original),
                            "all_atom_rmsd": rmsd(original) if set(original) == set(decoded) else None,
                            "interface_rmsd": rmsd(interface_keys) if interface_keys <= shared else None,
                            "compared_atoms": len(shared), "original_atoms": len(original),
                            "missing_atoms": [list(k) for k in sorted(set(original) - set(decoded))],
                            "extra_atoms": [list(k) for k in sorted(set(decoded) - set(original))],
                            "full_atom_set_preserved": set(original) == set(decoded)},
                        bytes={"codec_input_pdb": len(text.encode()), "fcz": len(compressed),
                               "fcz_per_residue": len(compressed) / len(mapping)})
                except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
                    entry.update(status="failed", reason=type(exc).__name__ + ": " + str(exc))
        return result

    def reconstruct_chains(self, store, manifest):
        """Approximate codec PDB plus original mapping. Never reapply a pose transform."""
        if manifest.get("schema") not in ("protein-memory-chainwise-fcz-v2", "h34-chainwise-fcz-v1") or manifest.get("frame") != FRAME:
            raise ValueError("Unsupported chainwise coordinate frame")
        codec = self.codec or FoldcompCodec(self.executable)
        if codec.metadata != manifest["codec"]:
            raise ValueError("Reconstruction codec differs from registered codec")
        result = []
        for chain in manifest["chains"]:
            if chain["status"] == "compressed":
                text = codec.decompress(store.read_asset(chain["asset"]))
                validate_decoded_mapping(text, chain["residue_map"])
                _decoded_atoms(text)
                result.append({"auth_asym_id": chain["auth_asym_id"], "label_asym_id": chain["label_asym_id"],
                               "entity_id": chain["entity_id"], "residue_map": copy.deepcopy(chain["residue_map"]),
                               "frame": FRAME, "pdb": text})
        return result
