import json
import math
from concurrent.futures import ThreadPoolExecutor

import pytest

from protein_memory.evidence import EvidenceStore as MemoryStore


@pytest.fixture
def store(tmp_path):
    return MemoryStore(tmp_path / "memory.db", scope="project-a")


def test_evidence_survives_restart_and_duplicate_write(store):
    record = dict(
        content="Binder expression failed",
        target="T1",
        conditions={"assay": "BLI"},
        outcome={"status": "failed", "kd": None},
        sources=["run:1/result.json"],
        metadata={"evidence": {"candidate": "c1"}, "supersedes": []},
    )
    first = store.remember(**record)
    again = MemoryStore(store.path, scope=store.scope).remember(**record)
    assert first == again
    assert store.get(first["id"])["outcome"]["kd"] is None
    assert len(store.recall("expression")) == 1
    assert store.recall("expression")[0]["sources"] == record["sources"]


def test_scope_target_conditions_and_time_before_limit(store):
    other = MemoryStore(store.path, scope="project-b")
    secret = other.remember("expression private")
    with pytest.raises(KeyError):
        store.get(secret["id"])
    wrong = store.remember("expression expression expression", target="T2", conditions={"assay": "SPR"})
    right = store.remember("expression", target="T1", conditions={"assay": "BLI", "pH": 7})
    result = store.recall("expression", target="T1", conditions={"assay": "BLI"}, top_k=1)
    assert [r["id"] for r in result] == [right["id"]]
    assert store.recall("expression", before="2000-01-01T00:00:00Z") == []
    assert wrong["id"] not in [r["id"] for r in result]
    assert store.recall("expression", conditions={"pH": True}) == []


def test_corrections_are_separate_and_full_record_can_be_expanded(store):
    first = store.remember("binding " + "x" * 1500, outcome={"status": "predicted"})
    second = store.remember("binding result corrected", metadata={"supersedes": [first["id"]]})
    assert first["id"] != second["id"]
    hit = next(h for h in store.recall("binding") if h["id"] == first["id"])
    assert hit["truncated"]
    assert len(store.get(hit["id"])["content"]) > len(hit["content"])


def test_fts_special_characters_and_chinese(store):
    item = store.remember("该候选表达失败，需要重新验证")
    assert store.recall("表达失败")[0]["id"] == item["id"]
    assert store.recall('" OR * --') == []
    assert store.recall("") == []


def test_sequence_matching_separates_models_and_validates_dimensions(store):
    a = store.remember("candidate A", sequence="ACDE", embedding=[1, 0], embedding_model="esm:rev1")
    store.remember("candidate B", sequence="ACDF", embedding=[0, 1], embedding_model="esm:rev1")
    store.remember("other model", embedding=[1, 0], embedding_model="esm:rev2")
    hits = store.recall(mode="sequence", embedding=[2, 0], embedding_model="esm:rev1")
    assert hits[0]["id"] == a["id"]
    assert hits[0]["score"] == 1
    assert len(hits) == 2
    with pytest.raises(ValueError, match="dimension"):
        store.recall(mode="sequence", embedding=[1, 2, 3], embedding_model="esm:rev1")
    for vector in ([math.nan], [math.inf], [0, 0]):
        with pytest.raises(ValueError):
            store.remember("bad", embedding=vector, embedding_model="esm:rev1")
    with pytest.raises(ValueError, match="another embedding model"):
        store.remember("candidate A", sequence="ACDE", embedding=[1, 0], embedding_model="esm:rev2")


def test_no_silent_optional_search_fallback(store):
    with pytest.raises(ValueError, match="provider"):
        store.recall(mode="sequence", sequence="ACDE")
    with pytest.raises(ValueError, match="Foldseek"):
        store.recall(mode="structure", structure_path="missing.pdb")
    with pytest.raises(ValueError):
        store.remember("bad sequence", sequence=">header\nACDE")
    with pytest.raises(ValueError):
        store.recall("x", top_k=0)
    with pytest.raises(ValueError, match="timezone"):
        store.recall("x", before="2026-01-01")


def test_concurrent_idempotent_ingest(store):
    def write(_):
        return MemoryStore(store.path, scope=store.scope).remember("same evidence")["id"]

    with ThreadPoolExecutor(max_workers=6) as pool:
        ids = list(pool.map(write, range(12)))
    assert len(set(ids)) == 1
    assert len(store.recall("evidence")) == 1


def test_structure_checksum_and_cosine_are_not_affinity(store, tmp_path, monkeypatch):
    from protein_memory.protein import FoldseekSearch

    pdb = tmp_path / "a.pdb"
    pdb.write_text("END\n")
    item = store.remember("structure reference", structure_path=str(pdb))
    monkeypatch.setattr("protein_memory.protein.shutil.which", lambda _: "/fake/foldseek")
    seen = []

    def run(args, **kwargs):
        from types import SimpleNamespace

        seen.append(args)
        assert args[1] == "easy-interfacesearch"
        if args[-1] == "-h":
            return SimpleNamespace(returncode=0, stdout="easy-interfacesearch", stderr="")
        from pathlib import Path

        Path(args[4]).write_text(f"query\t{item['id']}_A_B\t0.8\tA,B\tA,B\t0\t0.9\t0.8\t1.0\t0.9\n")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("protein_memory.protein.subprocess.run", run)
    store.foldseek = FoldseekSearch()
    hit = store.recall(mode="structure", structure_path=str(pdb))[0]
    assert hit["id"] == item["id"] and hit["metric"] == "interfacelddt"
    assert "--format-output" in seen[1]
    assert hit["interface"]["matches"][0]["target_chains"] == "A,B"
    pdb.write_text("CHANGED\n")
    with pytest.raises(ValueError, match="changed"):
        store.recall(mode="structure", structure_path=str(pdb))


def test_export_is_json_and_does_not_expose_vectors(store):
    record = store.remember("test", embedding=[1, 2], embedding_model="test")
    assert "embedding" not in record
    assert json.loads(json.dumps(record)) == record
