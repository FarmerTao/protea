import copy
from types import SimpleNamespace

import numpy as np
import pytest

from protea.retrieval.candidates import CandidateView
from protea.retrieval.clustering import Cluster, acluster_by_llm
from tests.test_native_memory_flow import service as service


def test_search_does_not_consume_callers_query(service):
    payload = dict(
        project="p", owner_type="agent", owner_id="a", operation="memory_search", arguments={"query": "needle"}
    )
    original = copy.deepcopy(payload)
    assert service.call(payload) == []
    assert payload == original
    assert service.call(payload) == []


def test_fusion_preserves_distinct_types_with_same_native_id():
    rows = [
        dict(case_id="same", memory_type=k, record={"memory_type": k}, score=0.9, match_type="text")
        for k in ("agent_case", "agent_skill")
    ]
    fused = CandidateView._reciprocal_rank_fusion([rows, []], 10)
    assert {h["memory_type"] for h in fused} == {"agent_case", "agent_skill"}


def test_native_id_can_be_disambiguated_by_type(service):
    refs = []
    for i, kind in enumerate(["agent_case", "agent_skill"]):
        row = dict(id=f"r{i}", logical_id="same", memory_type=kind, generation=1, content="example", data={})
        service.extracted.publish("agent", row)
        refs.append(dict(id=row["id"], logical_id="same", memory_type=kind, owner="agent"))
    service.extracted._put("commit", "c", dict(generation=1, session_id="fixture", records=refs))
    with pytest.raises(ValueError, match="memory_type"):
        service.extracted.get("agent", memory_id="same")
    assert service.extracted.get("agent", memory_id="same", memory_type="agent_skill")["id"] == "r1"


def test_biological_lane_respects_exact_scope(service, monkeypatch):
    cases = [
        dict(
            id="r",
            logical_id="c",
            memory_type="agent_case",
            target="T",
            protocol="p",
            data={"protein": {"conditions": {}}},
        )
    ]
    monkeypatch.setattr(service.unified_cases, "records", lambda: cases)
    monkeypatch.setattr(
        "protea.memory.unified_cases.candidate_rows", lambda *a: pytest.fail("out-of-scope biological case")
    )
    monkeypatch.setattr(CandidateView, "search_by_sequence", lambda *a, **kw: [])
    assert service.unified_cases.search(sequence="AAAA", exact_scope=True) == []


def test_native_only_excludes_dream_skill_supplement(service, monkeypatch):
    # It must skip before reading evidence/applicability from the Dream row.
    monkeypatch.setattr(service.extracted, "active_records", lambda *a, **kw: [{"source": "dream"}])
    assert service.unified_cases.with_skills([], {}, top_k=5, has_biology=True, native_only=True) == []


@pytest.mark.asyncio
async def test_cluster_assignment_cannot_select_an_unoffered_cluster(monkeypatch):
    import protea.retrieval.clustering.algorithm as module

    clusters = [
        Cluster(id=str(i), centroid=np.array(v), last_ts=0, members=[str(i)])
        for i, v in enumerate([[1.0, 0.0], [0.0, 1.0]])
    ]

    async def reply(*args):
        return SimpleNamespace(idx=1)

    monkeypatch.setattr(module, "_call_llm_for_cluster_assignment", reply)
    incoming = Cluster(centroid=np.array([1.0, 0.0]), last_ts=0, members=["new"], preview=["new"])
    assert await acluster_by_llm(incoming, clusters, llm=object(), k_candidates=1, llm_skip_threshold=1.1) is None
