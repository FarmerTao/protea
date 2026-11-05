import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from protein_memory import ProteinMemory
from protein_memory.retrieval.candidates import CandidateView
from protein_memory.retrieval.interface_clustering import parse_clusters
from tests.test_local_mv2 import Fixture


@pytest.fixture
def memory(tmp_path):
    with ProteinMemory(tmp_path / "archive", embedder=Fixture(), artifact_roots=[tmp_path]) as store:
        rows = []
        for i, distance in enumerate([3.0, 10.0, 3.0]):
            path = tmp_path / f"{i}.pdb"
            path.write_text(
                f"ATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 20.00           C  \nATOM      2  CA  ALA D   1    {distance:8.3f}   0.000   0.000  1.00 20.00           C  \nEND\n"
            )
            rows.append(
                store._pack(
                    dict(
                        id=f"m{i}",
                        case_kind="protein_design",
                        target="T",
                        protocol="p",
                        structure_path=str(path),
                        chain_roles={"A": "antigen", "D": "binder"},
                    )
                )
            )
            path.unlink()
        yield CandidateView(store, rows)


def test_parse_native_interfaces():
    inputs = {k: dict(chain_roles={"A": "antigen", "D": "binder"}, member_ids=[k]) for k in ["s1", "s2", "s3"]}
    parsed = parse_clusters("s1_A_D\ts1_A_D\ns1_A_D\ts2_A_D\ns3_A_D\ts3_A_D\n", inputs)
    assert [x["case_ids"] for x in parsed] == [["s1", "s2"], ["s3"]]
    for text in ["unknown_A_D\ts1_A_D", "s1_A_X\ts1_A_D", "s1_A_D\ts2_A_D", "s1_A_D\ts1_A_D\ns3_A_D\ts1_A_D"]:
        with pytest.raises(ValueError):
            parse_clusters(text, inputs)


def test_command_uses_full_archived_complex_and_preserves_native_receipt(memory, monkeypatch, tmp_path):
    # Reload retrieves the actual function, overriding only the fixture's helper stub.
    import importlib

    mod = importlib.reload(importlib.import_module("protein_memory.retrieval.interface_clustering"))
    binary = tmp_path / "foldseek"
    binary.write_text("fixture binary")
    memory.foldseek_bin = str(binary)
    monkeypatch.setattr(mod.shutil, "which", lambda x: str(binary))
    calls = []

    def run(args, **kw):
        calls.append(args)
        if args[1] == "version":
            return SimpleNamespace(returncode=0, stdout="fixture-version", stderr="")
        assert args[1] == "easy-interfacecluster"
        assert "--interface-lddt-threshold" in args
        inputs = list(Path(args[2]).glob("*"))
        assert len(inputs) == 2
        assert all("ALA A" in p.read_text() and "ALA D" in p.read_text() for p in inputs)
        names = sorted(p.stem for p in inputs)
        Path(args[3] + "_cluster.tsv").write_text("".join(f"{n}_A_D\t{n}_A_D\n" for n in names))
        return SimpleNamespace(returncode=0, stdout="native stdout", stderr="")

    monkeypatch.setattr(mod.subprocess, "run", run)
    result = mod.cluster_records(memory, ["m0", "m1", "m2"])
    assert len(result["groups"]) == 2
    assert sorted(len(g["case_ids"]) for g in result["groups"]) == [1, 2]
    saved = list((memory.storage_root / "analyses/interface-clustering").glob("*/receipt.json"))
    assert json.loads(saved[0].read_text())["status"] == "completed"
    assert len(calls) == 2
    assert not (saved[0].parent / "input").exists()
    assert not (saved[0].parent / "tmp").exists()
    assert (saved[0].parent / "clusters_cluster.tsv").exists()
    assert (saved[0].parent / "stdout.log").read_text() == "native stdout"


def test_failed_version_probe_creates_no_run_copies(memory, monkeypatch, tmp_path):
    import importlib
    import subprocess

    mod = importlib.reload(importlib.import_module("protein_memory.retrieval.interface_clustering"))
    binary = tmp_path / "bad-foldseek"
    binary.write_text("broken")
    monkeypatch.setattr(mod.shutil, "which", lambda _: str(binary))

    def failed(*a, **kw):
        raise subprocess.CalledProcessError(1, "version")

    monkeypatch.setattr(mod.subprocess, "run", failed)
    with pytest.raises(subprocess.CalledProcessError):
        mod.cluster_records(memory, ["m0"])
    assert not list((memory.storage_root / "analyses/interface-clustering").glob("run-*"))
