import csv
import hashlib
import shutil

import pytest

from protein_memory import ProteinMemory
from protein_memory.storage.blobs import BlobStore
from protein_memory.storage.mv2 import MV2Archive
from tests.test_local_mv2 import Fixture


def test_external_bytes_dedup_relocation_and_view(tmp_path):
    a, b = tmp_path / "a.cif", tmp_path / "b.mmcif"
    raw = b"data_raw\r\n# exact bytes\n"
    a.write_bytes(raw)
    b.write_bytes(raw)
    root = tmp_path / "memory"
    with ProteinMemory(root / "archive", embedder=Fixture(), artifact_roots=[tmp_path]) as mem:
        for ident, source in [("a", a), ("b", b)]:
            mem.record_observation(
                dict(
                    id=ident,
                    candidate_id=ident,
                    cycle=0,
                    target="IL6",
                    outcome=dict(objective=1.5, objective_key="loss", gate_passed=False),
                    structure_path=str(source),
                )
            )
        ref = mem.observation("a")["_artifacts"][str(a)]
        assert set(ref) == {"storage", "sha256", "size", "suffix", "media_type", "role"}
        assert ref["sha256"] == hashlib.sha256(raw).hexdigest()
        assert ref == mem.observation("b")["_artifacts"][str(b)]
        assert len(list((root / "blobs").rglob("*.cif"))) == 1
        path = mem.rebuild_structure_view()
        assert path == root / "views/structures.csv"
        rows = list(csv.DictReader(path.open()))
        assert len(rows) == 2 and rows[0]["loss"] == "1.5" and rows[0]["gate_passed"] == "False"
    a.unlink()
    b.unlink()
    moved = tmp_path / "moved"
    shutil.copytree(root, moved)
    shutil.rmtree(root)
    with ProteinMemory(moved / "archive", embedder=Fixture()) as mem:
        assert mem._materialize(mem.observation("a"), str(a)).read_bytes() == raw
        assert str(moved) in mem.rebuild_structure_view().read_text()


@pytest.mark.parametrize("failure", ["missing", "tampered", "symlink"])
def test_fail_closed_on_bad_blob(tmp_path, failure):
    store = BlobStore(tmp_path / "blobs")
    ref = store.put(b"data_original", suffix=".cif")
    path = store.resolve(ref)
    path.unlink()
    if failure == "tampered":
        path.write_bytes(b"data_modified")
    elif failure == "symlink":
        outside = tmp_path / "outside.cif"
        outside.write_bytes(b"data_original")
        path.symlink_to(outside)
    with pytest.raises((ValueError, FileNotFoundError)):
        store.resolve(ref)
    if failure != "missing":
        with pytest.raises(ValueError):
            store.put(b"data_original", suffix=".cif")


def test_old_embedded_records_rejected_on_write_and_open(tmp_path, monkeypatch):
    old = dict(id="old", _artifacts={"x": dict(sha256="0" * 64, data="eA==", suffix=".cif")})
    with pytest.raises(ValueError, match="Legacy embedded"):
        BlobStore(tmp_path / "blobs").resolve(old["_artifacts"]["x"])
    archive = MV2Archive(tmp_path / "archive", embedder=Fixture())
    try:
        with pytest.raises(ValueError, match="Legacy embedded"):
            archive.put("agent", "default", "case", "old", old, text="old")
        # Build a genuine legacy payload without using the new write validator.
        monkeypatch.setattr(archive, "_validate", lambda row: None)
        archive.put("agent", "default", "case", "old", old, text="old")
    finally:
        archive.close()
    with pytest.raises(ValueError, match="Legacy embedded"):
        ProteinMemory(tmp_path / "archive", embedder=Fixture())


def test_blob_failure_never_commits_case(tmp_path, monkeypatch):
    source = tmp_path / "a.pdb"
    source.write_bytes(b"ATOM  ")
    with ProteinMemory(tmp_path / "archive", embedder=Fixture(), artifact_roots=[tmp_path]) as mem:

        def fail(*args, **kwargs):
            raise OSError("disk failure")

        monkeypatch.setattr("protein_memory.storage.blobs.fsync_directory", fail)
        with pytest.raises(OSError, match="disk failure"):
            mem.record_observation(dict(id="a", structure_path=str(source)))
        assert mem.observation("a") is None


def test_view_scope_and_failure_preserves_previous_projection(tmp_path):
    source = tmp_path / "a.cif"
    source.write_bytes(b"data_a")
    with ProteinMemory(tmp_path / "archive", embedder=Fixture(), artifact_roots=[tmp_path]) as mem:
        mem.record_observation(dict(id="a", structure_path=str(source)))
        path = mem.rebuild_structure_view()
        previous = path.read_bytes()
        other = ProteinMemory(tmp_path / "archive", archive=mem.archive, owner_type="user", owner_id="u")
        assert list(csv.DictReader(other.rebuild_structure_view().open())) == []
        assert path.read_bytes() == previous
        mem._materialize(mem.observation("a"), str(source)).unlink()
        with pytest.raises(FileNotFoundError):
            mem.rebuild_structure_view()
        assert path.read_bytes() == previous


def test_suffix_independent_byte_dedup(tmp_path):
    store = BlobStore(tmp_path / "blobs")
    a = store.put(b"same", suffix=".cif")
    b = store.put(b"same", suffix=".pdb", role="target")
    assert store.resolve(a) == store.resolve(b)
    assert b["role"] == "target"


def test_service_structure_view(tmp_path):
    from protein_memory.server import LocalService

    service = LocalService(tmp_path / "archive", project="p", user_id="u", agent_id="default", embedder=Fixture())
    try:
        result = service.call(
            dict(project="p", owner_type="agent", owner_id="default", operation="rebuild_structure_view")
        )
        assert result["path"] == str(tmp_path / "views/structures.csv")
    finally:
        service.close()


def test_failed_mv2_commit_leaves_only_safe_orphan(tmp_path, monkeypatch):
    source = tmp_path / "a.cif"
    source.write_bytes(b"data_orphan")
    with ProteinMemory(tmp_path / "archive", embedder=Fixture(), artifact_roots=[tmp_path]) as mem:

        def fail(*args, **kwargs):
            raise RuntimeError("MV2 unavailable")

        monkeypatch.setattr(mem.archive, "put", fail)
        with pytest.raises(RuntimeError, match="MV2 unavailable"):
            mem.record_observation(dict(id="a", structure_path=str(source)))
        assert mem.observation("a") is None
        assert len(list(mem.blobs.root.rglob("*.cif"))) == 1


@pytest.mark.parametrize("field,value", [("sha256", "../../escape"), ("suffix", "/evil"), ("size", True)])
def test_invalid_reference_rejected(tmp_path, field, value):
    store = BlobStore(tmp_path / "blobs")
    ref = store.put(b"data_a", suffix=".cif")
    with pytest.raises(ValueError, match="Invalid blob"):
        store.resolve({**ref, field: value})
