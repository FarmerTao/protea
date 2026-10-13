"""Contract tests for real interface output quirks and explicit failure modes."""

import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from protein_memory.protein import FoldseekSearch


@pytest.fixture
def interface_env(tmp_path, monkeypatch):
    pdb = tmp_path / "complex.pdb"
    pdb.write_text("END\n")
    key = hashlib.sha256(pdb.read_bytes()).hexdigest()
    refs = {key: {"path": str(pdb), "sha256": key}}
    monkeypatch.setattr("protein_memory.protein.shutil.which", lambda _: "/fake/foldseek")
    return pdb, key, refs


def test_interface_report_mapping_and_dedup(interface_env, monkeypatch):
    pdb, key, refs = interface_env

    def run(args, **kwargs):
        assert args[1] == "easy-interfacesearch"
        if args[-1] == "-h":
            return SimpleNamespace(returncode=0, stdout="easy-interfacesearch", stderr="")
        out = Path(args[4])
        out.write_text(
            "".join(f"q_A_B_{chain}\t{key}_A_B_{chain}\t0.9\t\t\t0\t0.9\t0.8\t1\t0.8\n" for chain in ["A", "B"])
            + f"q_C_D\t{key}_C_D\t0.6\tC,D\tC,D\t1\t0.7\t0.7\t0.6\t0.6\n"
        )
        Path(str(out) + "_report").write_text(
            f"q_A_B\t{key}_A_B\tA,B\tA,B\t0.9\t0.8\trotation\ttranslation\t1\t0.8\t1,1\t1,1\t0.9\t0\n"
        )
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("protein_memory.protein.subprocess.run", run)
    hit = FoldseekSearch().search_details(str(pdb), refs)[0]
    assert hit["score"] == 0.9
    assert len(hit["matches"]) == 2
    assert hit["matches"][0]["target_chains"] == "A,B"
    assert hit["matches"][1]["assignment_id"] == "1"
    assert hit["chain_roles_verified"] is False


def test_interface_unsupported_never_falls_back(interface_env, monkeypatch):
    pdb, _, refs = interface_env
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=1, stdout="", stderr="unknown command")

    monkeypatch.setattr("protein_memory.protein.subprocess.run", run)
    with pytest.raises(RuntimeError, match="no single-chain fallback"):
        FoldseekSearch().search_details(str(pdb), refs)
    assert len(calls) == 1 and calls[0][1] == "easy-interfacesearch"


@pytest.mark.parametrize("score", ["nan", "inf", "-0.1", "1.1"])
def test_interface_invalid_score_rejected(interface_env, monkeypatch, score):
    pdb, key, refs = interface_env

    def run(args, **kwargs):
        if args[-1] != "-h":
            Path(args[4]).write_text(f"q\t{key}\t{score}\tA,B\tA,B\t0\t1\t1\t1\t1\n")
        return SimpleNamespace(returncode=0, stdout="easy-interfacesearch", stderr="")

    monkeypatch.setattr("protein_memory.protein.subprocess.run", run)
    with pytest.raises(ValueError, match="Invalid Foldseek"):
        FoldseekSearch().search_details(str(pdb), refs)
