from protein_memory import ProteinMemory
from protein_memory.storage.design_family import build_cluster_cases


def test_excluded_is_top_level_and_denominator_is_explicit(monkeypatch):
    import protein_memory.retrieval.interface_clustering as native
    import protein_memory.storage.design_family as family

    receipt = dict(groups=[dict(case_ids=["a", "b"])], excluded=[dict(case_id="c", reason="no_archived_structure")])
    monkeypatch.setattr(native, "cluster_records", lambda *a, **kw: receipt)
    monkeypatch.setattr(family, "_proof", lambda *a: {})
    monkeypatch.setattr(family, "_summarize_family", lambda *a, **kw: dict(id="family"))
    result = build_cluster_cases(None, ["a", "b", "c"], title="title", definition="definition")
    assert result["excluded"] == receipt["excluded"]
    assert result["coverage_status"] == "partial"
    assert (result["requested_member_count"], result["included_member_count"], result["excluded_member_count"]) == (
        3,
        2,
        1,
    )


def test_family_suppresses_members_before_final_budget(monkeypatch):
    memory = object.__new__(ProteinMemory)
    family = dict(id="f", case_kind="protein_design_family", membership=dict(source_case_ids=["a", "b"]))
    rows = [dict(case_id=i, record={"id": i}, score=1, match_type="text") for i in ["a", "b"]]
    rows += [
        dict(case_id="f", record=family, score=0.8, match_type="text"),
        dict(case_id="other", record={"id": "other"}, score=0.7, match_type="text"),
    ]
    monkeypatch.setattr(memory, "search_by_text", lambda *a, **kw: rows)
    monkeypatch.setattr(memory, "_qualified_case", lambda r: True)
    monkeypatch.setattr(memory, "_case_to_prompt", lambda r: r["id"])
    assert [h["case_id"] for h in memory.search_multi_modal(text="x", top_k=2)] == ["f", "other"]
