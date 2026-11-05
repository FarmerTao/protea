"""Structure identity, selection and failure boundaries for the Biotite reader."""

import biotite.structure as struc
import numpy as np
import pytest
from biotite.structure.io import pdbx

from protein_memory.retrieval.structure_io import read_protein_structure


def write_cif(path, rows, *, reverse_columns=False):
    names = (
        "group_PDB id type_symbol label_atom_id label_alt_id label_comp_id "
        "label_asym_id label_entity_id label_seq_id pdbx_PDB_ins_code "
        "Cartn_x Cartn_y Cartn_z occupancy B_iso_or_equiv "
        "auth_seq_id auth_comp_id auth_asym_id auth_atom_id pdbx_PDB_model_num"
    ).split()
    defaults = dict(
        zip(
            names,
            [
                "ATOM",
                "1",
                "C",
                "CA",
                ".",
                "ALA",
                "X",
                "1",
                "1",
                "?",
                "0",
                "0",
                "0",
                "1",
                "50",
                "53",
                "ALA",
                "D",
                "CA",
                "1",
            ],
        )
    )
    values = [dict(defaults, id=str(i + 1), **row) for i, row in enumerate(rows)]
    file = pdbx.CIFFile()
    file["test"] = pdbx.CIFBlock()
    file["test"]["atom_site"] = pdbx.CIFCategory(
        {k: [r[k] for r in values] for k in (names[::-1] if reverse_columns else names)}
    )
    file.write(path)


@pytest.mark.parametrize("reverse", [False, True])
def test_author_identity_model_altloc_and_hydrogen(tmp_path, reverse):
    path = tmp_path / "identity.cif"
    write_cif(
        path,
        [
            dict(label_alt_id="A", occupancy="0.2", Cartn_x="1", pdbx_PDB_ins_code="B"),
            dict(label_alt_id="B", occupancy="0.8", Cartn_x="2", pdbx_PDB_ins_code="B"),
            dict(type_symbol="H", label_atom_id="H", auth_atom_id="H", pdbx_PDB_ins_code="B"),
            dict(pdbx_PDB_model_num="2", Cartn_x="99", pdbx_PDB_ins_code="B"),
        ],
        reverse_columns=reverse,
    )
    atoms = read_protein_structure(path)
    assert isinstance(atoms, struc.AtomArray)
    assert atoms.chain_id.tolist() == ["D", "D"]
    assert atoms.res_id.tolist() == [53, 53]
    assert atoms.ins_code.tolist() == ["B", "B"]
    assert atoms.element.tolist() == ["C", "H"]
    assert atoms.coord[:, 0].tolist() == [2, 0]


def test_pdb_and_cif_match_author_identity(tmp_path):
    from tests.test_interactions import _pdb_atom

    pdb = tmp_path / "one.pdb"
    pdb.write_text(_pdb_atom(1, "CA", "ALA", "D", 53, 1, 2, 3))
    cif = tmp_path / "one.cif"
    write_cif(cif, [dict(Cartn_x="1", Cartn_y="2", Cartn_z="3")])
    a, b = read_protein_structure(pdb), read_protein_structure(cif)
    for field in ("chain_id", "res_id", "ins_code", "res_name", "atom_name", "element"):
        assert getattr(a, field).tolist() == getattr(b, field).tolist()
    np.testing.assert_allclose(a.coord, b.coord)


def test_pdb_altloc_and_first_model(tmp_path):
    from tests.test_interactions import _pdb_atom

    first = _pdb_atom(1, "CA", "ALA", "D", 53, 1, 0, 0)
    second = _pdb_atom(2, "CA", "ALA", "D", 53, 2, 0, 0)
    first = first[:16] + "A" + first[17:54] + "  0.20" + first[60:]
    second = second[:16] + "B" + second[17:54] + "  0.80" + second[60:]
    path = tmp_path / "models.pdb"
    path.write_text(
        "MODEL        1\n"
        + first
        + second
        + "ENDMDL\nMODEL        2\n"
        + _pdb_atom(3, "CA", "ALA", "D", 53, 99, 0, 0)
        + "ENDMDL\n"
    )
    assert read_protein_structure(path).coord[:, 0].tolist() == [2]


@pytest.mark.parametrize("field", ["auth_asym_id", "auth_seq_id"])
def test_missing_author_identity_does_not_fall_back_to_label(tmp_path, field):
    path = tmp_path / "missing.cif"
    write_cif(path, [{field: "?"}])
    with pytest.raises(ValueError, match="author identity"):
        read_protein_structure(path)


@pytest.mark.parametrize(
    "rows,match",
    [
        ([{}, {}], "Duplicate"),
        ([dict(Cartn_x="nan")], "finite"),
        ([dict(label_comp_id="HOH", auth_comp_id="HOH")], "No canonical"),
    ],
)
def test_ambiguous_empty_and_nonfinite_structures_fail(tmp_path, rows, match):
    path = tmp_path / "bad.cif"
    write_cif(path, rows)
    with pytest.raises(ValueError, match=match):
        read_protein_structure(path)


def test_input_file_is_unchanged(tmp_path):
    path = tmp_path / "input.cif"
    write_cif(path, [{}])
    original = path.read_bytes()
    read_protein_structure(path)
    assert path.read_bytes() == original
