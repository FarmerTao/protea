import math

import pytest
from protein_memory.memory.adaptive_scheduler import BatchDreamScheduler

from protein_memory.memory.case_clustering import CaseClusterer
from protein_memory.memory.text_embeddings import TextEmbeddings


class Vectors:
    model_name = "fixture-vectors-not-a-real-embedding-model"

    def __init__(self, vectors):
        self.vectors = vectors

    def embed_documents(self, texts):
        return self.vectors


def case(id, **kw):
    return dict(id=id, content="workflow troubleshooting", case_kind="general", **kw)


def groups(report):
    return [x["case_ids"] for x in report["groups"]]


def test_complete_link_does_not_bridge():
    rows = [case("a"), case("b"), case("c")]
    vectors = [[math.cos(t), math.sin(t)] for t in [0, 0.5, 1.0]]
    assert groups(CaseClusterer(embedder=Vectors(vectors), text_min=0.8).cluster(rows)) == [["a", "b"], ["c"]]


def test_counterexamples_can_stay_together():
    rows = [case("a", outcome={"success": True}), case("b", outcome={"success": False})]
    report = CaseClusterer(embedder=Vectors([[1, 0], [1, 0]])).cluster(rows)
    assert groups(report) == [["a", "b"]]
    assert report["text_backend"] == "embedding"


@pytest.mark.parametrize(
    "key",
    [
        "target",
        "conditions",
        "evaluation",
        "protocol",
        "owner_id",
        "owner_type",
        "project_id",
        "agent_id",
        "user_id",
        "namespace",
    ],
)
def test_incompatible_scope_cannot_merge(key):
    rows = [case("a", **{key: "first"}), case("b", **{key: "second"})]
    assert groups(CaseClusterer(embedder=Vectors([[1, 0], [1, 0]])).cluster(rows)) == [
        ["a"],
        ["b"],
    ]


@pytest.mark.parametrize("vectors", [[[0, 0]], [[float("nan"), 1]], [[float("inf"), 1]], [[]]])
def test_invalid_singleton_embedding_rejected(vectors):
    with pytest.raises(ValueError):
        CaseClusterer(embedder=Vectors(vectors)).cluster([case("a")])


def test_mixed_dimensions_rejected():
    with pytest.raises(ValueError):
        CaseClusterer(embedder=Vectors([[1, 0], [1, 0, 0]])).cluster([case("a"), case("b")])


def test_provider_failure_visible():
    class Broken:
        def embed_documents(self, texts):
            raise RuntimeError("embedding unavailable")

    with pytest.raises(RuntimeError, match="embedding unavailable"):
        CaseClusterer(embedder=Broken()).cluster([case("a")])


def test_no_laya_constructor_or_scheduler():
    with pytest.raises(ValueError, match="Laya clustering has been removed"):
        CaseClusterer(object())
    scheduler = BatchDreamScheduler()
    assert scheduler.should_dream([case(str(i)) for i in range(5)], [])[0]
    assert not scheduler.should_dream([case("a")], [])[0]


def test_biology_not_bypassed_by_identical_embeddings():
    rows = [
        dict(id="a", case_kind="protein_design", content="protein"),
        dict(id="b", case_kind="protein_design", content="protein"),
    ]
    report = CaseClusterer(embedder=Vectors([[1, 0], [1, 0]])).cluster(rows)
    assert groups(report) == [["a"], ["b"]]
    assert report["biological_comparisons"][0]["status"] == "biological_reference_unavailable"


def test_chunks_preserve_tail_and_unicode():
    text = "蛋白质 antibody " * 1000 + "unique tail"
    chunks = TextEmbeddings._chunks(text)
    assert "".join(chunks) == text
    assert all(len(x.encode()) <= 400 for x in chunks)


def test_no_duplicate_ids_or_missing_vectors():
    with pytest.raises(ValueError, match="Duplicate"):
        CaseClusterer(embedder=Vectors([])).cluster([case("a"), case("a")])
    with pytest.raises(ValueError, match="count"):
        CaseClusterer(embedder=Vectors([])).cluster([case("a")])


def test_empty_batch_needs_no_provider():
    assert CaseClusterer().cluster([])["groups"] == []


def test_new_case_description_is_embedded():
    from protein_memory.memory.case_clustering import case_text

    assert "distinctive new description" in case_text({"id": "x", "description": "distinctive new description"})


def test_public_api_uses_new_clusterer(tmp_path):
    pytest.importorskip("memvid_sdk")
    from protein_memory import ProteinMemory

    with ProteinMemory(tmp_path, embedder=Vectors([[1, 0], [1, 0]])) as memory:
        report = memory.cluster_cases([case("a"), case("b")])
        assert groups(report) == [["a", "b"]]


def test_memvid_external_embedding_contract(tmp_path):
    sdk = pytest.importorskip("memvid_sdk")

    class FixtureProvider:
        model_name = "explicit-test-fixture-not-semantic"
        dimension = 2

        def embed_documents(self, texts):
            return [[1.0, 0.0] for text in texts]

        def embed_query(self, text):
            return [1.0, 0.0]

    provider = FixtureProvider()
    with sdk.create(str(tmp_path / "contract.mv2")) as memory:
        memory.put_many(
            [
                dict(
                    title="test",
                    label="case",
                    metadata={},
                    text="fixture document",
                    uri="mv2://test/1",
                )
            ],
            embeddings=provider.embed_documents(["fixture document"]),
            embedding_identity={"provider": "test-fixture", "model": provider.model_name, "dimension": 2},
        )
        memory.commit()
        hits = memory.find("fixture", mode="sem", embedder=provider, k=1, adaptive=False)["hits"]
        assert hits and hits[0]["uri"] == "mv2://test/1"


def test_sequence_biological_gate_and_error_isolation():
    class Aligner:
        def search_details(self, query, targets):
            return [dict(fident=0.95, qcov=0.95, tcov=0.95)]

    rows = [dict(id=id, content="same method", case_kind="protein_design", sequence="ACDEFG") for id in ["a", "b"]]
    report = CaseClusterer(embedder=Vectors([[1, 0], [1, 0]]), mmseqs=Aligner()).cluster(rows)
    assert groups(report) == [["a", "b"]]

    class Broken:
        def search_details(self, query, targets):
            raise RuntimeError("tool failed")

    report = CaseClusterer(embedder=Vectors([[1, 0], [1, 0]]), mmseqs=Broken()).cluster(rows)
    assert groups(report) == [["a"], ["b"]]
    assert report["biological_comparisons"][0]["status"] == "unavailable"


def test_artifact_path_and_checksum_guard(tmp_path):
    from protein_memory.storage.artifacts import ArtifactResolver

    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside"
    outside.write_text("data")
    resolver = ArtifactResolver(roots=[allowed])
    with pytest.raises(ValueError, match="outside"):
        resolver.path({"path": str(outside)})
    inside = allowed / "inside"
    inside.write_text("data")
    with pytest.raises(ValueError, match="changed"):
        resolver.path({"path": str(inside), "sha256": "wrong"})
