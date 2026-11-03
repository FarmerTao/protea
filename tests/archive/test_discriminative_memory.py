import copy
import json

import pytest
from protein_memory.retrieval.discriminative import DiscriminativeScanner, IncompleteScan

from protein_memory.storage.artifacts import ArtifactResolver


class Judge:
    identity = ["test", "model"]

    def __init__(self, decide=None):
        self.calls = []
        self.decide = decide or (lambda item, task: "yes")

    def judge(self, point, state, questions):
        self.calls.append(copy.deepcopy(state))
        task = point.removeprefix("text_")
        labels = list(questions[task]["criteria"])
        decision = self.decide({"text": state}, task)
        return dict(
            provider="laya",
            answers={task: dict(type="choice", choice=labels[decision == "no"], confidence=0.8)},
        )


def test_scan_is_exhaustive_batched_lossless_and_cache_invalidates(tmp_path):
    judge = Judge()
    scan = DiscriminativeScanner(
        judge,
        cache_path=tmp_path / "cache.sqlite3",
        model_revision="v1",
        max_state_bytes=4000,
        passage_bytes=600,
        max_questions=3,
    )
    rows = [dict(id=str(i), text="结构α\n" * 300 + str(i)) for i in range(7)]
    result = scan.require("recovery", rows)
    assert result["complete"] and result["evaluated_count"] == 7
    assert "".join(judge.calls) == "".join(row["text"] for row in rows)
    assert all(len(json.dumps(c, ensure_ascii=False).encode()) <= 4000 for c in judge.calls)
    assert scan.require("recovery", rows)["calls"] == 0
    rows[0]["text"] += "changed"
    assert scan.require("recovery", rows)["calls"] > 0
    assert scan.require("different question", rows)["calls"] > 0
    assert (
        DiscriminativeScanner(judge, cache_path=tmp_path / "cache.sqlite3", model_revision="v2").require(
            "recovery", rows
        )["calls"]
        > 0
    )


def test_partial_failure_is_not_empty_recall_or_cached(tmp_path):
    judge = Judge()
    judge.judge = lambda *a: dict(provider="rules", fallback="HTTPError")
    scanner = DiscriminativeScanner(judge, cache_path=tmp_path / "cache.sqlite3", model_revision="v1")
    with pytest.raises(IncompleteScan) as exc:
        scanner.require("query", [dict(id="a", text="text")])
    assert not exc.value.report["complete"]
    assert exc.value.report["evaluated_count"] == 0
    assert exc.value.report["results"][0]["decision"] == "uncertain"


def test_failed_provider_aborts_remaining_passages():
    judge = Judge()
    judge.judge = lambda *args: judge.calls.append(args[1]) or dict(provider="rules", fallback="HTTPError")
    scanner = DiscriminativeScanner(judge)
    with pytest.raises(IncompleteScan):
        scanner.require("query", [dict(id=str(i), text="passage") for i in range(8)])
    assert len(judge.calls) == 1


def test_relevance_and_applicability_do_not_conflate_partial_support():
    judge = Judge(lambda item, task: "no" if "forbidden" in item["text"] else "yes")
    scanner = DiscriminativeScanner(judge, passage_bytes=128)
    rows = [dict(id="a", text="a" * 128 + "forbidden")]
    assert scanner.require("q", rows)["results"][0]["decision"] == "yes"
    assert scanner.require("q", rows, task="applicability")["results"][0]["decision"] == "no"


def test_artifact_references_do_not_copy_and_detect_drift(tmp_path):
    fasta = tmp_path / "seq.fasta"
    fasta.write_text(">a\nACDE\n>b\nFGHI\n")
    resolver = ArtifactResolver(roots=[tmp_path])
    ref = resolver.register([dict(kind="sequence", role="designed_binder", locator=str(fasta), sequence_id="b")])[0]
    assert resolver.sequence(ref) == "FGHI"
    assert len(list(tmp_path.iterdir())) == 1
    with pytest.raises(ValueError, match="sequence_id"):
        resolver.sequence({k: v for k, v in ref.items() if k != "sequence_id"})
    fasta.write_text(">b\nAAAA\n")
    with pytest.raises(ValueError, match="changed"):
        resolver.sequence(ref)
    missing = resolver.register(
        [dict(kind="structure", role="designed_complex", artifact_id="remote-1", content_hash="a" * 64)]
    )[0]
    assert missing["availability"] == "unresolved"


def test_index_id_resolution_and_root_boundary(tmp_path):
    path = tmp_path / "x.cif"
    path.write_text("data_x")
    resolver = ArtifactResolver(roots=[tmp_path], lookup=lambda _: dict(locator=str(path)))
    assert resolver.path(dict(artifact_id="index:1")) == path
    with pytest.raises(ValueError, match="outside"):
        ArtifactResolver(roots=[tmp_path / "other"]).path(dict(locator=str(path)))


def test_unknown_answer_not_cached_and_query_conditions_the_classifier(tmp_path):
    class LowConfidence(Judge):
        def judge(self, point, state, questions):
            assert isinstance(state, str) and state == "The passage"
            assert "the actual query" in questions["relevance"]["instructions"]
            result = super().judge(point, state, questions)
            result["answers"]["relevance"]["confidence"] = 0.51
            return result

    judge = LowConfidence()
    scanner = DiscriminativeScanner(judge, cache_path=tmp_path / "cache.db", model_revision="r")
    for _ in range(2):
        result = scanner.require("the actual query", [dict(id="x", text="The passage")])
        assert result["results"][0]["decision"] == "uncertain"
        assert result["calls"] == 1
