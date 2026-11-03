"""Existing multimodal fusion remains the design retrieval implementation."""

import pytest

from protein_memory import ProteinMemory
from tests.test_mv2_dream import rpc, service  # noqa: F401


def test_existing_multimodal_three_lanes_rrf_and_scope(monkeypatch):
    memory = object.__new__(ProteinMemory)
    calls = []

    def lane(name, ids):
        def search(query, top_k, **kwargs):
            calls.append((name, query, top_k, kwargs))
            return [dict(case_id=i, score=0.9, record=dict(id=i), match_type=name) for i in ids]

        return search

    monkeypatch.setattr(memory, "search_by_text", lane("text", ["text", "shared"]))
    monkeypatch.setattr(memory, "search_by_sequence", lane("sequence", ["sequence", "shared"]))
    monkeypatch.setattr(memory, "search_by_structure", lane("structure", ["structure", "shared"]))
    hits = memory.search_multi_modal(
        text="lesson",
        sequence="AAAA",
        structure_path="/query.cif",
        chain_roles={"A": "antigen", "D": "binder"},
        target="IL6",
        protocol="p",
        top_k=2,
    )
    assert [h["case_id"] for h in hits] == ["shared", "sequence"]  # ties sorted by ID, no interface priority
    assert {m["lane"] for m in hits[0]["matches"]} == {"text", "sequence", "structure"}
    assert all(c[2] == 4 and c[3]["target"] == "IL6" and c[3]["protocol"] == "p" for c in calls)
    assert calls[1][1] == "AAAA"


def test_rpc_uses_existing_multimodal_and_excludes_attachments(service, monkeypatch):  # noqa: F811
    memory = service.memories["agent"]
    seen = []

    def search(**kwargs):
        seen.append(kwargs)
        return [
            dict(
                case_id="c",
                score=0.01,
                record=dict(id="c", target="IL6", protocol="p", description="evidence", _artifacts={"secret": "bytes"}),
                matches=[],
                match_type="multi_modal",
            )
        ]

    monkeypatch.setattr(memory, "search_multi_modal", search)
    result = rpc(service, "search_multi_modal", dict(text="q", sequence="AAAA", top_k=10, target="IL6", protocol="p"))
    assert seen[0]["sequence"] == "AAAA"
    assert "evidence" in result[0]["content"]
    assert "_artifacts" not in str(result)


def test_structure_failure_propagates(monkeypatch):
    memory = object.__new__(ProteinMemory)
    monkeypatch.setattr(memory, "search_by_text", lambda *a, **kw: [])

    def broken(*a, **kw):
        raise RuntimeError("structure tool failed")

    monkeypatch.setattr(memory, "search_by_structure", broken)
    with pytest.raises(RuntimeError, match="structure tool failed"):
        memory.search_multi_modal(text="q", structure_path="/q.cif", chain_roles={"D": "binder"})
