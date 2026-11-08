import pytest

from protea.retrieval.interface_semantics import action_semantics, semantic_subclusters


class Embedder:
    model_name = "test-controlled-vectors"
    dimension = 2

    def embed_documents(self, texts):
        return [[0.0, 1.0] if "stability" in t else [1.0, 0.0] for t in texts]


def protein(action):
    return {"events": [{"tool_name": "design", "declared_design_scope": [action]}]}


def test_family_semantics_split_merge_and_deterministic_order():
    p = {"a": protein("affinity"), "b": protein("stability"), "c": protein("affinity")}
    first = semantic_subclusters(["c", "b", "a", "a"], p, Embedder())
    assert first == semantic_subclusters(["a", "b", "c"], p, Embedder())
    assert [g["member_refs"] for g in first["groups"]] == [["a", "c"], ["b"]]
    assert first["status"] == "completed"


def test_identical_text_does_not_pull_members_from_another_family():
    p = {"a": protein("affinity"), "other-family": protein("affinity")}
    r = semantic_subclusters(["a"], p, Embedder())
    assert r["groups"] == [{"representative_ref": "a", "member_refs": ["a"]}]


def test_missing_semantics_is_explicit_not_a_fake_cluster():
    p = {"a": {}, "b": protein("affinity")}
    r = semantic_subclusters(["a", "b"], p, Embedder())
    assert r["status"] == "partial" and r["unassigned"] == ["a"]
    assert semantic_subclusters(["a"], p, Embedder())["status"] == "unavailable"


def test_scores_and_identifiers_cannot_define_semantic_membership():
    p = protein("affinity")
    p["events"][0].update(source_tool_call_id="random", cycle=90, recorded_outcome={"scored_count": 4})
    assert action_semantics(p) == action_semantics(protein("affinity"))


def test_bad_embeddings_fail_visibly():
    e = Embedder()
    e.embed_documents = lambda _: [[float("nan"), 0.0]]
    with pytest.raises(ValueError, match="Nonfinite"):
        semantic_subclusters(["a"], {"a": protein("affinity")}, e)
