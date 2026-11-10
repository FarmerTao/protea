import pytest

from tests.test_native_memory_flow import rpc
from tests.test_native_memory_flow import service as service


def populate(service):
    rows = [
        dict(id="old", logical_id="case", memory_type="agent_case", generation=0, retired=False, source="native"),
        dict(id="new", logical_id="case", memory_type="agent_case", generation=1, retired=False, source="native"),
        dict(id="retired", logical_id="skill", memory_type="agent_skill", generation=1, retired=True, source="native"),
        dict(id="active", logical_id="active", memory_type="agent_skill", generation=1, retired=False, source="native"),
    ]
    refs = []
    for r in rows:
        r.update(data={"nested": {"text": "x" * 1000}}, content="fixture", protocol="p")
        service.extracted.publish("agent", r)
        refs.append({k: r[k] for k in ("id", "logical_id", "memory_type")} | {"owner": "agent"})
    service.extracted._put("commit", "test", {"generation": 1, "session_id": "fixture", "records": refs})
    return rows


def test_projection_slices_before_copy_and_never_leaks_internal_dicts(service, monkeypatch):
    populate(service)
    # Warm active identity cache so the spy measures result serialization, not commit loading.
    expected = service.extracted.active_records("agent")
    import protea.storage.mv2 as module

    original = module.canonical
    copies = []

    def spy(row):
        copies.append(row["id"])
        return original(row)

    monkeypatch.setattr(module, "canonical", spy)
    result = service.extracted.records("agent", limit=1)
    assert result == expected[:1]
    assert copies == [result[0]["id"]]
    result[0]["data"]["nested"]["text"] = "corrupted"
    assert service.extracted.records("agent", limit=1) == expected[:1]


def test_count_preserves_active_retired_native_and_scope_semantics(service):
    populate(service)
    for kind in ("agent_case", "agent_skill", "agent_profile"):
        assert service.extracted.count("agent", memory_type=kind) == len(
            service.extracted.active_records("agent", memory_type=kind)
        )
    assert service.extracted.count("agent", memory_type="agent_case") == 1
    assert service.extracted.count("agent", memory_type="agent_skill", source="native") == 1
    assert service.extracted.count("user") == 0
    status = rpc(service, "status")
    assert status["total_cases"] == 1 and status["total_skills"] == 1
    assert "dream_skill_count" not in status
    assert status["native_memory"]["products"]["agent_skill"] == 1
    assert len(service.extracted.records("agent", include_retired=True)) == 3
    assert service.extracted.active_records("agent", protocol="other") == []


def test_archive_default_order_session_filter_and_invalid_limit(service):
    a = service.archive
    for name in ["z", "a", "b"]:
        a.put("agent", "a", "observation", name, dict(id=name, session_id="s" if name != "b" else "other"), text=name)
    assert [r["id"] for r in a.records("agent", "a", "observation")] == ["a", "b", "z"]
    assert [r["id"] for r in a.records("agent", "a", "observation", session_id="s", limit=1)] == ["a"]
    assert a.records("agent", "a", "observation", limit=0) == []
    with pytest.raises(ValueError):
        a.records("agent", "a", "observation", limit=-1)
