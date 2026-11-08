"""Tests for the standalone, heuristic interface geometry profiler."""

import pytest

from protea.retrieval.interactions import (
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


def test_missing_chain_or_unparsable_cif_fails_instead_of_zero_hits(tmp_path):
    pdb = tmp_path / "one.pdb"
    pdb.write_text(_pdb_atom(1, "CA", "ALA", "A", 1, 0, 0, 0))
    with pytest.raises(ValueError, match="missing requested chains"):
        extract_interface_interactions(pdb, binder_chains=["D"], target_chains=["A"])
    cif = tmp_path / "bad.cif"
    cif.write_text("data_test\n#\n")
    from protea.retrieval.structure_io import read_protein_structure

    with pytest.raises(ValueError, match="Invalid protein structure"):
        read_protein_structure(cif)
    with pytest.raises(ValueError, match="nonempty and disjoint"):
        extract_interface_interactions(pdb, binder_chains=["A"], target_chains=["A"])


@pytest.mark.parametrize("binders, targets", [(["D", "E"], ["A"]), (["D"], ["A", "B"])])
def test_every_requested_chain_must_exist(tmp_path, binders, targets):
    pdb = tmp_path / "partial.pdb"
    pdb.write_text(_pdb_atom(1, "NZ", "LYS", "D", 53, 0, 0, 0) + _pdb_atom(2, "OD1", "ASP", "A", 158, 3, 0, 0))
    with pytest.raises(ValueError, match="missing requested chains"):
        extract_interface_interactions(pdb, binder_chains=binders, target_chains=targets)


def test_geometry_excludes_input_hydrogens(tmp_path):
    p = tmp_path / "hydrogen.pdb"
    heavy = _pdb_atom(1, "NZ", "LYS", "D", 53, 0, 0, 0) + _pdb_atom(2, "OD1", "ASP", "A", 158, 3, 0, 0)
    p.write_text(heavy)
    before = extract_interface_interactions(p, binder_chains=["D"], target_chains=["A"])
    p.write_text(heavy + _pdb_atom(3, "H", "LYS", "D", 53, 50, 0, 0))
    after = extract_interface_interactions(p, binder_chains=["D"], target_chains=["A"])
    assert before == after
    assert after["structure_reader"]["library"] == "biotite"


def test_already_parsed_atoms_are_reused_instead_of_reparsed(tmp_path, monkeypatch):
    """The case builder parses once; the profiler must accept that array, not read the file again."""
    from protea.retrieval import interactions
    from protea.retrieval.structure_io import read_protein_structure

    p = tmp_path / "pair.pdb"
    p.write_text(_pdb_atom(1, "NZ", "LYS", "D", 53, 0, 0, 0) + _pdb_atom(2, "OD1", "ASP", "A", 158, 3.1, 0, 0))
    atoms = read_protein_structure(p)

    def refuse(*args, **kwargs):
        raise AssertionError("the structure was parsed a second time")

    monkeypatch.setattr(interactions, "read_protein_structure", refuse)
    profile = interactions.extract_interface_interactions(p, atoms=atoms, binder_chains=["D"], target_chains=["A"])
    assert profile["tokens"] == ["hbond:D:K53-A:D158", "salt_bridge:D:K53-A:D158"]
