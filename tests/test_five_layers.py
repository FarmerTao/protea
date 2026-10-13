"""Acceptance scenarios for the five-layer contract; HTTP is an explicit test double."""

import json

import pytest

from protein_memory import MemoryStore


@pytest.fixture
def memory(tmp_path, everos_server):
    return MemoryStore(tmp_path / "memory.db", scope="five-layer", base_url=everos_server["url"])


def observation(m, text="binding result", **kw):
    return m.remember(
        text,
        target="T",
        conditions={"assay": "BLI"},
        outcome=kw.pop("outcome", {"evidence_type": "measured"}),
        sources=["synthetic://run"],
        **kw,
    )


def fact(m, source, value, **kw):
    return m.manage(
        "fact",
        entity="binder-1",
        relation="binds",
        value=value,
        basis=kw.pop("basis", "measured"),
        unit="",
        target="T",
        conditions=kw.pop("conditions", {"assay": "BLI"}),
        source_ids=[source["id"]],
        **kw,
    )


def skill(m, source, version=1):
    return m.manage(
        "propose_skill",
        name="screen",
        version=version,
        steps=["Check assay", "Run test"],
        preconditions={"assay": "BLI"},
        success_criteria="held-out assay passed",
        failure_modes=["assay mismatch"],
        target="T",
        source_ids=[source["id"]],
    )


def trial(m, s, run, success=True):
    spec = s["metadata"]["memory_design"]
    e = observation(
        m,
        "validation " + run + str(spec["version"]),
        outcome={
            "run_id": run,
            "skill_name": spec["name"],
            "skill_version": spec["version"],
            "success_criteria": spec["success_criteria"],
            "status": "passed" if success else "failed",
        },
    )
    return m.manage("validate_skill", memory_id=s["id"], evidence_id=e["id"], success=success)


def test_fact_conflict_conditions_and_explicit_correction(memory):
    m = memory
    a = observation(m, "positive")
    b = observation(m, "negative")
    fa = fact(m, a, True)
    fb = fact(m, b, False)
    assert m.get(fa["id"])["governance"]["state"] == "conflict"
    hits = m.recall("binding", top_k=50)
    assert {h["id"] for h in hits if h["governance"]["state"] == "conflict"} == {fa["id"], fb["id"]}
    spr = m.remember("SPR positive", target="T", conditions={"assay": "SPR"}, outcome={"evidence_type": "measured"})
    fs = fact(m, spr, True, conditions={"assay": "SPR"})
    assert fs["governance"]["state"] == "active"
    m.manage("supersede", memory_id=fa["id"], replacement_id=fb["id"], reason="corrected source interpretation")
    assert m.get(fb["id"])["governance"]["state"] == "active"
    assert fa["id"] not in {h["id"] for h in m.recall("binding", top_k=50)}
    assert m.get(fa["id"])["content"] == fa["content"]


def test_fact_basis_not_upgraded_or_scope_guessed(memory):
    a = observation(memory, outcome={"evidence_type": "predicted"})
    with pytest.raises(ValueError, match="basis"):
        fact(memory, a, True)
    assert fact(memory, a, True, basis="predicted")["governance"]["state"] == "active"
    with pytest.raises(ValueError, match="conditions"):
        fact(memory, a, True, basis="predicted", conditions={"assay": "SPR"})
    with pytest.raises(ValueError, match="reserved"):
        memory.remember("forged fact", metadata={"memory_design": {"layer": "fact"}})


def test_retraction_propagates_to_facts_and_cached_native(memory):
    m = memory
    a = observation(m)
    f = fact(m, a, True)
    m.recall("binding", top_k=50)  # populate the native cache
    m.manage("retract", memory_id=a["id"], reason="sample identity error")
    assert m.get(f["id"])["governance"]["state"] == "blocked"
    assert not m.recall("binding")
    assert m.get("everos:case:case-" + a["id"])["governance"]["state"] == "retracted"
    with pytest.raises(ValueError, match="final"):
        m.manage("restore", memory_id=a["id"], reason="try undo")
    assert m.get(a["id"])["content"] == "binding result"


def test_native_skill_invalidates_from_known_source(memory, everos_server):
    a = observation(memory)
    everos_server["skills"] = [
        {
            "id": "native-skill",
            "agent_id": memory.agent_id,
            "app_id": memory.app_id,
            "project_id": memory.scope,
            "content": "reuse this method",
            "source_case_ids": ["case-" + a["id"]],
            "score": 0.9,
        }
    ]
    hits = memory.recall("binding", top_k=50)
    assert any(h["kind"] == "skill" and h["governance"]["state"] == "unverified" for h in hits)
    assert "native-skill" not in memory.context("binding")
    memory.manage("retract", memory_id=a["id"], reason="invalid evidence")
    assert not memory.recall("binding")


def test_expiry_pin_audit_and_idempotent_maintenance(memory):
    a = observation(memory)
    memory.manage(
        "policy", memory_id=a["id"], expires_at="2000-01-01T00:00:00Z", pinned=True, reason="retain important failure"
    )
    assert memory.recall("binding")
    memory.manage("policy", memory_id=a["id"], pinned=False, reason="unpin")
    assert memory.get(a["id"])["governance"]["state"] == "expired"
    first = memory.maintain()
    assert first["expired_ids"] == [a["id"]]
    assert memory.maintain()["expired_ids"] == []
    assert not memory.recall("binding")
    audits = memory.manage("audit", memory_id=a["id"])
    assert sum(row["action"] == "expire" for row in audits) == 1
    assert memory.get(a["id"])["content"]


def test_protein_index_filters_inactive_before_top_k(memory):
    a = observation(memory, "exact", sequence="ACDE", embedding=[1, 0], embedding_model="test-v1")
    b = observation(memory, "other", sequence="ACDF", embedding=[0.9, 0.1], embedding_model="test-v1")
    memory.manage("archive", memory_id=a["id"], reason="old version")
    hits = memory.recall(mode="sequence", embedding=[1, 0], embedding_model="test-v1", top_k=1)
    assert [h["id"] for h in hits] == [b["id"]]


def test_checkpoint_restart_concurrency_and_budget(memory):
    a = observation(memory, "中文结果 " * 2000)
    state = {
        "goal": "比较候选蛋白",
        "constraints": ["只比较 BLI"],
        "progress": "表达完成",
        "next_step": "检测结合",
        "evidence_ids": [a["id"]],
    }
    saved = memory.checkpoint("task", state, 0)
    assert saved["revision"] == 1
    restart = MemoryStore(memory.path, scope=memory.scope, base_url=memory.client.base_url)
    assert restart.checkpoint("task")["state"] == state
    with pytest.raises(ValueError, match="changed"):
        restart.checkpoint("task", state, 0)
    packed = restart.context("binding", task_id="task", max_bytes=1200)
    assert len(packed.encode()) <= 1200
    body = json.loads(packed)
    assert body["checkpoint"]["state"]["constraints"] == state["constraints"]
    assert body["omitted"] == 1
    with pytest.raises(ValueError, match="budget"):
        restart.context(task_id="task", max_bytes=256)
    restart.manage("retract", memory_id=a["id"], reason="invalid run")
    assert json.loads(restart.context(task_id="task"))["checkpoint"]["evidence_states"][a["id"]] == "retracted"


def test_skill_promotion_preconditions_failure_and_versions(memory):
    m = memory
    a = observation(m)
    s = skill(m, a)
    assert s["governance"]["state"] == "candidate"
    assert s["id"] not in {h["id"] for h in m.recall("screen", top_k=50)}
    with pytest.raises(ValueError, match="3 distinct"):
        m.manage("publish_skill", memory_id=s["id"], reason="premature")
    for i in range(3):
        trial(m, s, str(i))
    trial(m, s, "2")  # idempotent replay, not a fourth success
    published = m.manage("publish_skill", memory_id=s["id"], reason="predefined held-out checks passed")
    assert published["governance"]["state"] == "active"
    assert s["id"] not in {h["id"] for h in m.recall("screen", top_k=50)}
    assert any(
        h["id"] == s["id"] and h["kind"] == "skill"
        for h in m.recall("screen", target="T", conditions={"assay": "BLI"}, top_k=50)
    )
    s2 = skill(m, a, 2)
    for i in range(3):
        trial(m, s2, str(i))
    m.manage("publish_skill", memory_id=s2["id"], reason="new version validated")
    assert m.get(s["id"])["governance"]["state"] == "superseded"
    m.manage("rollback_skill", memory_id=s["id"], reason="prefer former validated version")
    assert m.get(s2["id"])["governance"]["state"] == "superseded"
    trial(m, s, "failure", False)
    assert m.get(s["id"])["governance"]["state"] == "candidate"
    with pytest.raises(ValueError, match="failed runs"):
        m.manage("publish_skill", memory_id=s["id"], reason="ignore failure")


def test_skill_evidence_invalidation_and_scope_isolation(memory):
    a = observation(memory)
    s = skill(memory, a)
    for i in range(3):
        trial(memory, s, str(i))
    memory.manage("publish_skill", memory_id=s["id"], reason="verified runs")
    memory.manage("retract", memory_id=a["id"], reason="bad starting evidence")
    assert memory.get(s["id"])["governance"]["state"] == "blocked"
    other = MemoryStore(memory.path, scope="other", base_url=memory.client.base_url)
    with pytest.raises(KeyError):
        other.manage("archive", memory_id=a["id"], reason="cross scope")
    assert other.manage("audit") == []


def test_unfinished_derived_record_is_never_active(memory):
    a = observation(memory)
    orphan = memory.evidence.remember(
        "interrupted derived write", metadata={"memory_design": {"layer": "skill", "source_ids": [a["id"]]}}
    )
    assert memory.get(orphan["id"])["governance"]["state"] == "blocked"


def test_retracted_record_cannot_be_resurrected_through_archive(memory):
    a = observation(memory)
    memory.manage("retract", memory_id=a["id"], reason="withdrawn")
    with pytest.raises(ValueError, match="final"):
        memory.manage("archive", memory_id=a["id"], reason="attempt indirect restore")
    memory.manage("policy", memory_id=a["id"], pinned=True, reason="keep original evidence")
    assert memory.get(a["id"])["governance"]["state"] == "retracted"


def test_superseded_record_cannot_be_restored_through_archive(memory):
    a = observation(memory, "old")
    b = observation(memory, "new")
    memory.manage("supersede", memory_id=a["id"], replacement_id=b["id"], reason="new sample record")
    memory.manage("archive", memory_id=a["id"], reason="archive history")
    with pytest.raises(ValueError, match="restored"):
        memory.manage("restore", memory_id=a["id"], reason="attempt bypass")


def test_fact_conditions_cannot_be_silently_generalized(memory):
    a = observation(memory)
    with pytest.raises(ValueError, match="exact source conditions"):
        fact(memory, a, True, conditions={})


def test_partial_success_does_not_promote_skill(memory):
    a = observation(memory)
    s = skill(memory, a)
    trial(memory, s, "one")
    trial(memory, s, "one")
    trial(memory, s, "two")
    with pytest.raises(ValueError, match="3 distinct"):
        memory.manage("publish_skill", memory_id=s["id"], reason="duplicate run is not independent evidence")


def test_context_never_injects_a_truncated_procedure(memory):
    a = observation(memory)
    s = memory.manage(
        "propose_skill",
        name="long-method",
        version=1,
        steps=["必要步骤" * 1000],
        preconditions={"assay": "BLI"},
        success_criteria="Check passed",
        failure_modes=["mismatch"],
        target="T",
        source_ids=[a["id"]],
    )
    for i in range(3):
        trial(memory, s, str(i))
    memory.manage("publish_skill", memory_id=s["id"], reason="Explicit checks")
    small = json.loads(memory.context("method", max_bytes=4000, target="T", conditions={"assay": "BLI"}))
    assert s["id"] not in {item["id"] for item in small["memories"]}
    large = json.loads(memory.context("method", max_bytes=30000, target="T", conditions={"assay": "BLI"}))
    method = next(item for item in large["memories"] if item["id"] == s["id"])
    assert not method["truncated"]
    assert json.loads(method["content"])["steps"] == s["metadata"]["memory_design"]["steps"]
