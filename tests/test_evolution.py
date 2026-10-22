"""Synthetic engineering cases, not evidence of biological improvement."""

import pytest
from conftest import FakeSequenceSearch
from protein_memory.judgment import LayaJudgment

from protein_memory import MemoryStore

EVAL = {
    "provenance": "synthetic-evaluator:v1",
    "metric": "score",
    "direction": "higher",
    "min_delta": 0.1,
    "pose_max": 2.0,
    "basis": "predicted",
    "settings": {"seeds": [1, 2], "aggregation": "mean"},
}


def scripted_judgment():
    """Legacy scenario decisions, explicitly mocked; NOT production admission logic."""

    def reply(payload):
        answers = {}
        for key, question in payload["questions"].items():
            if key == "decision":
                # Handle both old format (summary) and new format (projected state)
                state = payload["state"]
                if "summary" in state:
                    # Old format
                    group = state["summary"]
                    decision = "promote_" + group["direction"] if group["net"] >= 3 else "hold"
                else:
                    # New format (projected)
                    evidence = state.get("evidence", {})
                    improved = evidence.get("improved", 0)
                    worsened = evidence.get("worsened", 0)
                    comparable = evidence.get("comparable", 0)
                    independence = evidence.get("independence", {})
                    distinct_parents = independence.get("distinct_parents", 0)

                    # Calculate net support (like old logic: improved - worsened)
                    net = improved - worsened

                    # Use net >= 3 threshold AND require independence
                    # Require at least 3 distinct parents for reliability
                    if comparable >= 3 and net >= 3 and distinct_parents >= 3:
                        decision = "promote_prefer"
                    elif comparable >= 3 and net <= -3 and distinct_parents >= 3:
                        decision = "promote_avoid"
                    else:
                        decision = "hold"

                answers[key] = {"type": "choice", "choice": decision, "confidence": 0.9}
            elif key == "ready":
                answers[key] = {"type": "choice", "choice": "yes", "confidence": 0.9}
            elif question["type"] == "score":
                answers[key] = {"type": "score", "score": 1, "confidence": 0.9}
        return {"model": "scripted-test-only", "answers": answers}

    return LayaJudgment(base_url="", transport=reply)


@pytest.fixture
def memory(tmp_path, everos_server):
    store = MemoryStore(
        tmp_path / "evolution.db", scope="evolution", base_url=everos_server["url"], judgment=scripted_judgment()
    )
    store.evidence.sequence_search = FakeSequenceSearch()
    return store


def observe(m, run, score, **kwargs):
    return m.evolve(
        "observe",
        run_id=run,
        target="T",
        conditions={"cluster": "A"},
        evaluation=EVAL,
        scores={"score": score},
        **kwargs,
    )["record"]


def pair(m, n, score=0.8, **kwargs):
    parent = observe(m, f"root-{n}", 0.5, experiment_group=f"group-{n}")
    return observe(
        m,
        f"child-{n}",
        score,
        parent_id=parent["id"],
        intervention="adjust_loop",
        single_change=True,
        irmsd_to_parent=1.0,
        procedure=["Adjust loop", "Evaluate interface"],
        **kwargs,
    )


def items(m):
    return m.consult(target="T", conditions={"cluster": "A"}, evaluation=EVAL, intervention="adjust_loop")


def candidate(m):
    with m.evidence._db() as db:
        return db.execute(
            "SELECT skill FROM pm_evolution WHERE scope=? AND skill IS NOT NULL", (m.evidence.scope,)
        ).fetchone()[0]


def test_status_exposes_lifecycle_and_learning(memory):
    m = memory
    pair(m, 1)
    status = m.status()
    assert status["learning_degraded"] is False
    assert status["learning_provider"] == "laya"
    assert status["lifecycle_stats"]["observations_recorded"] >= 1
    # Regression: consolidate must write an audit row so last_consolidation is populated.
    assert status["lifecycle_stats"]["last_consolidation"] is not None


def test_learning_degraded_without_laya(tmp_path, everos_server):
    m = MemoryStore(
        tmp_path / "no-laya.db",
        scope="no-laya",
        base_url=everos_server["url"],
        judgment=LayaJudgment(base_url=""),
    )
    status = m.status()
    assert status["learning_degraded"] is True
    assert status["learning_provider"] == "rules"


def test_lesson_counts_and_counterexample_withdrawal(memory):
    m = memory
    pair(m, 1)
    pair(m, 2)
    assert items(m)["evidence_status"] == "unknown"
    pair(m, 3)
    result = items(m)
    assert len(result["items"]) == 1  # candidate skill is not advertised
    assert result["items"][0]["net"] == 3
    skill = candidate(m)
    with pytest.raises(ValueError):
        m.export_skill(skill)
    pair(m, 4, score=0.2)
    assert items(m)["items"] == []
    assert m.get(skill)["governance"]["state"] != "active"


def test_same_lineage_cannot_supply_three_votes(memory):
    m = memory
    p = observe(m, "root", 0.5, experiment_group="one")
    for n in range(4):
        observe(
            m,
            f"child-{n}",
            0.9,
            parent_id=p["id"],
            intervention="adjust_loop",
            single_change=True,
            irmsd_to_parent=0.5,
            procedure=["Adjust loop", "Evaluate interface"],
        )
    assert items(m)["items"] == []
    with pytest.raises(ValueError):
        observe(m, "child-0", 0.1, parent_id=p["id"])


def test_pose_or_protocol_mismatch_is_unknown(memory):
    m = memory
    for n in range(3):
        p = observe(m, f"p{n}", 0.5, experiment_group=str(n))
        observe(m, f"c{n}", 0.9, parent_id=p["id"], intervention="adjust_loop", single_change=True, irmsd_to_parent=3)
    assert items(m)["items"] == []
    groups = m.evolution.aggregate()
    assert sum(g["unknown"] for g in groups.values()) == 3


def test_skill_fresh_validation_publication_and_failure(memory):
    m = memory
    for n in range(3):
        pair(m, n)
    skill = candidate(m)
    bad = observe(m, "leak", 0.9, experiment_group="group-0", skill_trial={"skill_id": skill, "success": True})
    with pytest.raises(ValueError):
        m.evolve("validate", skill_id=skill, evidence_id=bad["id"])
    for n in range(3):
        trial = observe(
            m, f"trial-{n}", 0.9, experiment_group=f"heldout-{n}", skill_trial={"skill_id": skill, "success": True}
        )
        m.evolve("validate", skill_id=skill, evidence_id=trial["id"])
    artifact = m.export_skill(skill)
    assert "Adjust loop" in artifact["content"]
    assert artifact["requires_live_status_check"]
    assert any(i["layer"] == "skill" for i in items(m)["items"])
    fail = observe(
        m, "failure", 0.2, experiment_group="heldout-failure", skill_trial={"skill_id": skill, "success": False}
    )
    m.evolve("validate", skill_id=skill, evidence_id=fail["id"])
    with pytest.raises(ValueError):
        m.export_skill(skill)


def test_feedback_does_not_turn_failure_into_support(memory):
    m = memory
    for n in range(3):
        pair(m, n)
    receipt = items(m)
    observe(m, "follow-failed", 0.1, experiment_group="new")
    decisions = {i["id"]: "follow" for i in receipt["items"]}
    m.evolve("feedback", consult_id=receipt["consult_id"], run_id="follow-failed", decisions=decisions)
    assert items(m)["items"][0]["net"] == 3
    with pytest.raises(ValueError):
        m.evolve(
            "feedback",
            consult_id=receipt["consult_id"],
            run_id="follow-failed",
            decisions={k: "override" for k in decisions},
        )


def test_retraction_propagates_without_manual_consolidation(memory):
    m = memory
    rows = [pair(m, n) for n in range(3)]
    skill = candidate(m)
    m.manage("retract", memory_id=rows[0]["id"], reason="bad result")
    m.maintain()
    assert items(m)["items"] == []
    assert m.get(skill)["governance"]["state"] != "active"


def test_jev_typed_contract_and_fallback():
    calls = []

    def transport(payload):
        calls.append(payload)
        return {"model": "jev-test", "answers": {"operation": {"type": "choice", "choice": "other", "confidence": 0.9}}}

    j = LayaJudgment(transport=transport)
    questions = {"operation": {"type": "choice", "criteria": {"other": "unknown"}}}
    assert j.judge("normalize", {"text": "x"}, questions)["provider"] == "laya"
    assert calls[0]["questions"] == questions
    j.transport = lambda _: {"answers": {"operation": {"type": "choice", "choice": "invented", "confidence": 1}}}
    assert j.judge("normalize", {}, questions)["provider"] == "rules"
    assert LayaJudgment(base_url="").judge("x", {}, questions)["fallback"] == "not_configured"


def test_duplicate_sequences_and_groups_do_not_multiply_votes(memory):
    m = memory
    for n in range(3):
        p = observe(m, f"p-{n}", 0.5, experiment_group=f"g-{n}", sequence="AAAA")
        observe(
            m,
            f"c-{n}",
            0.9,
            parent_id=p["id"],
            intervention="adjust_loop",
            single_change=True,
            irmsd_to_parent=1,
            procedure=["adjust", "measure"],
        )
    assert items(m)["items"] == []


def test_scope_and_provenance_isolation(memory, tmp_path, everos_server):
    m = memory
    for n in range(3):
        pair(m, n)
    other = MemoryStore(
        m.path, scope="another-project", base_url=everos_server["url"], judgment=LayaJudgment(base_url="")
    )
    assert items(other)["items"] == []
    assert (
        m.consult(
            target="T",
            conditions={"cluster": "A"},
            intervention="adjust_loop",
            evaluation={**EVAL, "provenance": "different"},
        )["items"]
        == []
    )


def test_jev_timeout_and_low_confidence(memory):
    def fail(_):
        raise TimeoutError("sensitive remote failure body")

    memory.evolution.judgment = LayaJudgment(transport=fail)
    result = memory.evolve("normalize", description="shorten the tail")
    assert result["intervention"] == "other"
    assert "sensitive" not in str(result)
    memory.evolution.judgment.transport = lambda _: {
        "answers": {"intervention": {"type": "choice", "choice": "truncate_tail", "confidence": 0.4}}
    }
    assert memory.evolve("normalize", description="shorten tail")["intervention"] == "other"


def test_validation_same_group_cannot_publish(memory):
    m = memory
    for n in range(3):
        pair(m, n)
    skill = candidate(m)
    trial = observe(m, "v1", 0.9, experiment_group="heldout", skill_trial={"skill_id": skill, "success": True})
    m.evolve("validate", skill_id=skill, evidence_id=trial["id"])
    repeat = observe(m, "v2", 0.9, experiment_group="heldout", skill_trial={"skill_id": skill, "success": True})
    with pytest.raises(ValueError):
        m.evolve("validate", skill_id=skill, evidence_id=repeat["id"])


def test_protocol_mismatch_never_votes_and_retraction_is_final(memory):
    m = memory
    for n in range(3):
        p = observe(m, f"p{n}", 0.5, experiment_group=f"g{n}")
        m.evolve(
            "observe",
            run_id=f"c{n}",
            target="T",
            conditions={"cluster": "A"},
            evaluation={**EVAL, "provenance": "different-tool"},
            scores={"score": 0.9},
            parent_id=p["id"],
            intervention="adjust_loop",
            single_change=True,
            irmsd_to_parent=1,
            procedure=["adjust"],
        )
    assert all(g["net"] == 0 for g in m.evolution.aggregate().values())
    for n in range(3):
        pair(m, n)
    lesson = items(m)["items"][0]["id"]
    m.manage("retract", memory_id=lesson, reason="manual scientific correction")
    pair(m, 4)
    assert m.get(lesson)["governance"]["state"] == "retracted"


def test_concurrent_validation_cannot_double_count_group(memory):
    from concurrent.futures import ThreadPoolExecutor

    m = memory
    for n in range(3):
        pair(m, n)
    skill = candidate(m)
    trials = [
        observe(
            m, f"parallel-{n}", 0.9, experiment_group="one-heldout", skill_trial={"skill_id": skill, "success": True}
        )
        for n in range(2)
    ]

    def validate(record):
        try:
            m.manage("validate_skill", memory_id=skill, evidence_id=record["id"], success=True)
            return True
        except ValueError:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(validate, trials)) == 1


def test_jev_can_promote_one_group_and_reject_many(memory):
    m = memory
    decisions = ["promote_prefer"]
    calls = []

    def reply(payload):
        calls.append(payload)
        return {
            "model": "test-jev",
            "answers": {"decision": {"type": "choice", "choice": decisions[-1], "confidence": 0.7}},
        }

    m.evolution.judgment = LayaJudgment(transport=reply)
    pair(m, 0)
    assert candidate(m)
    # Verify projected state format (not raw evidence array)
    assert calls[0]["state"]["evidence"]["comparable"] > 0
    decisions.append("hold")
    for n in range(1, 6):
        pair(m, n)
    assert all(g["net"] >= 3 for g in m.evolution.aggregate().values())
    assert items(m)["items"] == []


def test_missing_jev_never_promotes_and_explicit_retry_recovers(memory):
    m = memory
    m.evolution.judgment = LayaJudgment(base_url="")
    for n in range(4):
        pair(m, n)
    assert items(m)["items"] == []
    m.evolution.judgment = scripted_judgment()
    # Config transition invalidates a pending decision even without new evidence.
    assert m.evolve("consolidate")["updates"][0]["sufficiency_decision"] == "promote_prefer"
    m.evolution.judgment.transport = lambda _: (_ for _ in ()).throw(TimeoutError())
    pair(m, 9)
    assert items(m)["items"] == []
    m.evolution.judgment = scripted_judgment()
    assert m.evolve("consolidate", retry_pending=True)["updates"][0]["lesson_id"]


def test_laya_governance_review_archives_only_derived_advice(memory):
    m = memory
    for n in range(3):
        pair(m, n)
    lesson = items(m)["items"][0]["id"]
    raw = next(iter(m.evolution.records()[0]))
    calls = []

    def reply(payload):
        assert payload["state"]["records"][0]["id"] == lesson
        calls.append(payload)
        return {"model": "scripted-governance", "answers": {
            "item_0": {"type": "choice", "choice": "archive", "confidence": 0.95}
        }}

    m.evolution.judgment = LayaJudgment(transport=reply)
    m.recall("binding")
    assert calls == []  # Routine retrieval does not wait for a governance review.
    result = m.maintain()
    assert result["governance_review"]["archived_ids"] == [lesson]
    assert m.get(lesson)["governance"]["state"] == "archived"
    assert m.get(raw)["governance"]["state"] == "active"
    assert items(m)["items"] == []
    assert m.maintain()["governance_review"]["reviewed_ids"] == []
    assert len(calls) == 1
    assert any(r["action"] == "laya_governance_review" for r in m.manage("audit", memory_id=lesson))


def test_jev_governance_uncertain_and_pinned_advice_stays_active(memory):
    m = memory
    for n in range(3):
        pair(m, n)
    lesson = items(m)["items"][0]["id"]
    m.evolution.judgment = LayaJudgment(transport=lambda _: {
        "answers": {"item_0": {"type": "choice", "choice": "archive", "confidence": 0.4}}
    })
    result = m.maintain()["governance_review"]
    assert result["pending_ids"] == [lesson]
    assert m.get(lesson)["governance"]["state"] == "active"
    m.manage("policy", memory_id=lesson, pinned=True, reason="retain reviewed lesson")
    assert m.maintain()["governance_review"]["reviewed_ids"] == []
    assert m.get(lesson)["governance"]["state"] == "active"


@pytest.mark.parametrize('decision,expected', [('applicable', 1), ('not_applicable', 0), ('uncertain', 0)])
def test_protein_consult_links_retrieved_sources_and_gates(memory, decision, expected):

    m = memory
    m.evidence.sequence_search = FakeSequenceSearch()
    for n in range(3):
        pair(m, n, sequence='ACDE')
    original = m.evolution.judgment.transport
    calls = []

    def reply(payload):
        if 'applicability' not in payload['questions']:
            return original(payload)
        calls.append(payload)
        return {'answers': {'applicability': {'type': 'choice', 'choice': decision, 'confidence': 0.9}}}

    m.evolution.judgment.transport = reply
    result = m.consult(target='T', conditions={'cluster': 'A'}, evaluation=EVAL, intervention='adjust_loop',
                       retrieval={'mode': 'sequence', 'sequence': 'ACDE'}, design_context='Adjust the loop on target T')
    assert len(result['items']) == expected
    assert result['evidence_status'] == ('supported_pattern' if expected else 'unknown')
    assert len(result['assessments']) == 1
    assert result['assessments'][0]['decision'] == decision
    assert len(result['retrieval']['source_hits']) == 3
    assert calls[0]['state']['matches'][0]['metric'] == 'sequence_bits'
    assert calls[0]['state']['design_context'] == 'Adjust the loop on target T'
    assert calls[0]['state']['target'] == 'T'
    # An identical query on another target/condition/protocol must not use these lessons.
    for override in [{'target': 'OTHER'}, {'conditions': {'cluster': 'B'}},
                     {'evaluation': {**EVAL, 'provenance': 'different'}}]:
        args = dict(target='T', conditions={'cluster': 'A'}, evaluation=EVAL, intervention='adjust_loop',
                    retrieval={'mode': 'sequence', 'sequence': 'ACDE'})
        result = m.consult(**(args | override))
        assert result['items'] == []
        assert result['retrieval']['source_hits'] == []
    assert len(calls) == 1


def test_protein_consult_structure_link_failure_and_unlinked_hit(memory, monkeypatch):
    m = memory
    for n in range(3):
        pair(m, n)
    original = m.evolution.judgment.transport
    m.evolution.judgment.transport = lambda p: {} if 'applicability' in p['questions'] else original(p)
    calls = []

    def recall(**kwargs):
        calls.append(kwargs)
        ident = next(iter(kwargs['eligible_ids']))
        return [{'id': ident, 'score': 0.8, 'metric': 'interfacelddt', 'interface': {'query_chain': 'A'}},
                {'id': 'out-of-scope', 'score': 1, 'metric': 'interfacelddt'}]

    monkeypatch.setattr(m.evidence, 'recall', recall)
    result = m.consult(target='T', conditions={'cluster': 'A'}, evaluation=EVAL, intervention='adjust_loop',
                       retrieval={'mode': 'structure', 'structure_path': '/synthetic/query.pdb'})
    assert calls[0]['target'] == 'T'
    assert calls[0]['mode'] == 'structure'
    assert result['items'] == []
    assert result['assessments'][0]['decision'] == 'uncertain'
    assert len(result['retrieval']['source_hits']) == 1
    assert result['retrieval']['source_hits'][0]['metric'] == 'interfacelddt'


@pytest.mark.parametrize('retrieval', [
    {'mode': 'text'}, {'mode': 'sequence'}, {'mode': 'structure'},
    {'mode': 'sequence', 'sequence': 'ACDE', 'target': 'OTHER'},
    {'mode': 'sequence', 'sequence': 'ACDE', 'limit': True},
    {'mode': 'sequence', 'sequence': 'ACDE', 'limit': 20, 'candidate_k': 5},
    {'mode': 'sequence', 'embedding': [1, 0]},
])
def test_protein_consult_rejects_invalid_queries(memory, retrieval):
    with pytest.raises(ValueError):
        memory.consult(target='T', conditions={}, evaluation=EVAL, intervention='adjust_loop', retrieval=retrieval)


def test_protein_applicability_preserves_retrieval_order_and_assessment_limit(memory, monkeypatch):
    m = memory
    candidates, records, states = [], {}, {}
    for n in range(12):
        ident, source = f'lesson-{n:02}', f'source-{n:02}'
        candidates.append(dict(id=ident, source_ids=[source], content='Same-target advice',
                               direction='prefer', net=n, layer='lesson'))
        records[source] = dict(target='T', conditions={})
        records[ident] = {'metadata': {'memory_design': {'evolution': {'procedure': ['Adjust loop']}}}}
        states[source] = 'active'
    # A withdrawn source cannot enter the retrieval eligibility set.
    states['source-11'] = 'archived'
    snap = (records, None, None, states)

    def recall(**kwargs):
        assert 'source-11' not in kwargs['eligible_ids']
        return [dict(id=f'source-{n:02}', metric='sequence_bits', score=1 - n / 20) for n in range(11)]

    monkeypatch.setattr(m.evidence, 'recall', recall)
    m.evolution.judgment = LayaJudgment(transport=lambda _: {'answers': {
        'applicability': {'type': 'choice', 'choice': 'applicable', 'confidence': 0.9}}})
    accepted, assessments, report = m.evolution._protein_applicability(
        candidates, snap, 'T', {}, 'adjust_loop', EVAL,
        {'mode': 'sequence', 'sequence': 'ACDE'}, 'Adjust loop')
    assert [item['id'] for item in accepted] == [f'lesson-{n:02}' for n in range(10)]
    assert len(assessments) == 10
    assert report['unassessed_candidates'] == 1
