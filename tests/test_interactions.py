"""Tests for the standalone, heuristic interface geometry profiler."""

import pytest

from protein_memory.retrieval.interactions import (
    _load_residues_fallback,
    diff_interactions,
    extract_interface_interactions,
)


def _pdb_atom(serial, atom, res, chain, seq, x, y, z):
    return (
        f"ATOM  {serial:5d} {atom:4s} {res:3s} {chain}{seq:4d}    "
        f"{x:8.3f}{y:8.3f}{z:8.3f}{1.0:6.2f}{50.0:6.2f}          {atom[0]:>2s}\n"
    )


def test_pdb_salt_geometry_and_diff(tmp_path):
    p = tmp_path / "parent.pdb"
    c = tmp_path / "child.pdb"
    atoms = [_pdb_atom(1, "NZ", "LYS", "D", 53, 0, 0, 0)]
    p.write_text("".join(atoms + [_pdb_atom(2, "OD1", "ASP", "A", 158, 3.1, 0, 0)]))
    c.write_text("".join(atoms + [_pdb_atom(2, "OD1", "ASP", "A", 158, 9, 0, 0)]))
    profile = extract_interface_interactions(p, binder_chains=["D"], target_chains=["A"])
    assert profile["tokens"] == ["hbond:D:K53-A:D158", "salt_bridge:D:K53-A:D158"]
    assert "salt_bridge: D:K53-A:D158" in profile["text"]
    delta = diff_interactions(profile, extract_interface_interactions(c, binder_chains=["D"], target_chains=["A"]))
    assert delta["lost"] == profile["tokens"]
    assert delta["gained"] == []


@pytest.mark.parametrize("group_last", [False, True])
def test_cif_atom_site_headers_control_column_order(tmp_path, group_last):
    cif = tmp_path / "swapped.cif"
    headers = (
        "group_PDB Cartn_z Cartn_y Cartn_x auth_seq_id auth_asym_id "
        "label_comp_id label_atom_id type_symbol pdbx_PDB_ins_code "
        "pdbx_PDB_model_num label_asym_id label_alt_id id"
    ).split()
    rows = [
        "ATOM 0 0 0 53 D LYS NZ N ? 1 D . 1".split(),
        "ATOM 0 0 3 158 A ASP OD1 O ? 1 A . 2".split(),
        "ATOM 0 0 30 158 A ASP OD1 O ? 2 A . 3".split(),
    ]
    if group_last:
        headers = headers[1:] + headers[:1]
        rows = [row[1:] + row[:1] for row in rows]
    cif.write_text(
        "data_test\n#\nloop_\n"
        + "".join(f"_atom_site.{header}\n" for header in headers)
        + "".join(" ".join(row) + "\n" for row in rows)
        + "#\n"
    )
    fallback = _load_residues_fallback(cif)
    assert [(r["chain"], r["seqid"]) for r in fallback] == [("D", 53), ("A", 158)]
    assert fallback[1]["atoms"]["OD1"] == (3.0, 0.0, 0.0)
    assert extract_interface_interactions(cif, binder_chains=["D"], target_chains=["A"])["counts"]["salt_bridge"] == 1


def test_missing_chain_or_unparsable_cif_fails_instead_of_zero_hits(tmp_path):
    pdb = tmp_path / "one.pdb"
    pdb.write_text(_pdb_atom(1, "CA", "ALA", "A", 1, 0, 0, 0))
    with pytest.raises(ValueError, match="missing requested chains"):
        extract_interface_interactions(pdb, binder_chains=["D"], target_chains=["A"])
    cif = tmp_path / "bad.cif"
    cif.write_text("data_test\n#\n")
    with pytest.raises(ValueError, match="no standard-protein atoms"):
        _load_residues_fallback(cif)
    with pytest.raises(ValueError, match="nonempty and disjoint"):
        extract_interface_interactions(pdb, binder_chains=["A"], target_chains=["A"])


@pytest.mark.parametrize(
    "binders, targets", [(["D", "E"], ["A"]), (["D"], ["A", "B"])]
)
def test_every_requested_chain_must_exist(tmp_path, binders, targets):
    pdb = tmp_path / "partial.pdb"
    pdb.write_text(
        _pdb_atom(1, "NZ", "LYS", "D", 53, 0, 0, 0)
        + _pdb_atom(2, "OD1", "ASP", "A", 158, 3, 0, 0)
    )
    with pytest.raises(ValueError, match="missing requested chains"):
        extract_interface_interactions(pdb, binder_chains=binders, target_chains=targets)


@pytest.mark.parametrize("bad_row", ["0 0", ";multiline"])
def test_fallback_rejects_multiline_atom_rows(tmp_path, bad_row):
    cif = tmp_path / "multiline.cif"
    cif.write_text(
        "data_test\nloop_\n"
        + "".join(
            f"_atom_site.{header}\n" for header in
            "Cartn_x Cartn_y Cartn_z label_comp_id label_atom_id type_symbol group_PDB".split()
        )
        + bad_row + "\n#\n"
    )
    with pytest.raises(ValueError, match="unsupported multiline or malformed"):
        _load_residues_fallback(cif)


def test_fallback_reordered_rows_keep_atom_filters(tmp_path):
    cif = tmp_path / "filters.cif"
    cif.write_text(
        "data_test\nloop_\n"
        + "".join(
            f"_atom_site.{header}\n" for header in
            ("Cartn_x Cartn_y Cartn_z auth_seq_id auth_asym_id label_comp_id "
             "label_atom_id type_symbol label_alt_id pdbx_PDB_model_num group_PDB").split()
        )
        + "0 0 0 1 X ALA CA C . 2 HETATM\n"
        + "0 0 0 1 X ALA H H . 2 ATOM\n"
        + "0 0 0 1 X ALA D D . 2 ATOM\n"
        + "0 0 0 1 X ALA CA C B 2 ATOM\n"
        + "1 2 3 1 A ALA CA C A 1 ATOM\n"
        + "9 9 9 1 A ALA CA C . 2 ATOM\n#\n"
    )
    residues = _load_residues_fallback(cif)
    assert len(residues) == 1
    assert residues[0]["chain"] == "A"
    assert residues[0]["atoms"] == {"CA": (1.0, 2.0, 3.0)}


def test_diff_rejects_different_chain_roles():
    with pytest.raises(ValueError, match="different target_chains"):
        diff_interactions(
            {"binder_chains": ["D"], "target_chains": ["A"]},
            {"binder_chains": ["D"], "target_chains": ["B"]},
        )
