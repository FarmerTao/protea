"""Synthetic end-to-end v5 lifecycle: no model network or Fold."""

from test_procedural_dream import now
from test_procedural_dream import setup as setup
from test_procedure_skills import fake


def call(m, ids):
    return m.evolve("dream", task_id="task", child_ids=ids, as_of=now(), algorithm="procedure-v5")


def gates(m, relation="new_method", publication="publish", applicable="applicable"):
    original = m.evolution.audit
    preferred = []

    def audit(point, state, questions):
        if point.startswith("dream_"):
            answers = {}
            for key, q in questions.items():
                if point == "dream_evidence_episodes":
                    choice = "new_episode"
                elif point == "dream_review_worthiness":
                    choice = "contrast" if key == "event_kind" else "review"
                elif point == "dream_skill_publication":
                    choice = publication
                elif point == "dream_method_relation":
                    options = [c for c in q["criteria"] if c.startswith("existing_")]
                    if relation == "existing":
                        if not preferred and options:
                            preferred.append(options[0])
                        choice = preferred[0] if preferred and preferred[0] in options else "new_method"
                    else:
                        choice = relation

                elif point == "dream_method_applicability":
                    choice = applicable
                else:
                    raise AssertionError(point)
                answers[key] = {"choice": choice}
            return {"provider": "laya", "context_complete": True, "answers": answers}
        return original(point, state, questions)

    m.evolution.audit = audit


def test_separate_methods_survive_and_same_family_revises(setup):
    m, obs, root, good, bad, _ = setup
    gates(m)
    m.evolution.procedure_generator = fake
    first = call(m, [good, bad])
    a = first["skills"][0]
    assert first["request"]["episode_grouping"]["observations"]

    def different(p):
        v, r = fake(p)
        v["steps"] = ["Compare an alternative diagnostic before making an edit."]
        return v, r

    m.evolution.procedure_generator = different
    extra = obs("extra", "AYYS", 2.4, root)
    b = call(m, [extra])["skills"][0]
    assert a["skill_id"] != b["skill_id"]
    assert m.get(a["id"])["governance"]["state"] == "candidate"
    offered = m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop")["items"]
    assert len(offered) == 2 and all(extra in i["review_evidence_ids"] for i in offered)
    gates(m, relation="existing")

    def changed(p):
        v, r = fake(p)
        v["steps"] = ["Inspect conflicting observations and preserve unchanged constraints."]
        return v, r

    m.evolution.procedure_generator = changed
    out = call(m, [obs("extra2", "AFYA", 2.5, root)])
    assert out["skills"][0]["version"] == 2
    assert out["skills"][0]["skill_id"] in {a["skill_id"], b["skill_id"]}
    assert len(m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop")["items"]) == 2


def test_uncertain_relation_and_applicability_never_offer(setup):
    m, obs, root, good, bad, _ = setup
    gates(m, relation="hold")
    m.evolution.procedure_generator = fake
    assert not call(m, [good, bad])["skills"]
    gates(m)
    extra = obs("extra", "AYYS", 2.4, root)
    assert call(m, [extra])["skills"]
    gates(m, applicable="uncertain")
    assert not m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop")["items"]
    gates(m, applicable="not_applicable")
    assert not m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop")["items"]


def test_later_generation_failure_exposes_facts_and_cannot_retry(setup):
    m, obs, root, good, bad, _ = setup
    gates(m)
    m.evolution.procedure_generator = fake
    call(m, [good, bad])
    extra = obs("extra", "AYYS", 2.4, root)

    def fail(p):
        raise TimeoutError("synthetic")

    m.evolution.procedure_generator = fail
    assert call(m, [extra])["status"] == "failed"
    assert call(m, [extra])["status"] == "failed"
    items = m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop")["items"]
    assert items[0]["evidence_review_status"] == "error" and extra in items[0]["review_evidence_ids"]
    m.manage("archive", memory_id=extra, reason="withdraw")
    assert not m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop")["items"]


def test_current_parent_labels_and_previous_method_context(setup):
    m, obs, root, good, bad, _ = setup
    gates(m)
    m.evolution.procedure_generator = fake
    seen = []
    audit = m.evolution.audit

    def capture(point, state, questions):
        seen.append((point, state))
        return audit(point, state, questions)

    m.evolution.audit = capture
    child = obs("descendant", "AWYS", 1.5, good)
    call(m, [good, bad, child])
    for parent in [root, good]:
        m.evolve("procedural_advice", parent_id=parent, intervention="adjust_loop")
    contexts = [state for point, state in seen if point == "dream_method_applicability"]
    assert len(contexts) == 4  # two bounded batches per actual parent
    labels = [contexts[i]["parent_context"]["historical_parent_label"] for i in (0, 2)]
    assert labels[0] != labels[1]
    for label, expected_loss in zip(labels, [2.0, 1.6]):
        rows = []
        for context in contexts:
            if context["parent_context"]["historical_parent_label"] != label:
                continue
            table = context["observations"]
            rows.extend(dict(zip(table["columns"], row)) for row in table["rows"])
        assert all(r["parent_loss"] == expected_loss for r in rows if r["parent"] == label)
        assert any(r["parent"] == label for r in rows)
    call(m, [obs("extra", "AYYS", 2.4, root)])
    reviews = [state for point, state in seen if point == "dream_review_worthiness"]
    assert reviews[-1]["review_context"]["cases"]
    assert any(state["existing_methods"] for point, state in seen if point == "dream_method_relation")


def test_archive_one_family_does_not_mark_other_archived(setup):
    m, obs, root, good, bad, _ = setup
    gates(m)
    m.evolution.procedure_generator = fake
    a = call(m, [good, bad])["skills"][0]

    def different(p):
        v, r = fake(p)
        v["steps"] = ["Compare a distinct diagnostic."]
        return v, r

    m.evolution.procedure_generator = different
    b = call(m, [obs("extra", "AYYS", 2.4, root)])["skills"][0]
    assert a["skill_id"] != b["skill_id"]
    gates(m, relation="existing", publication="archive")
    result = call(m, [obs("extra2", "AFYA", 2.5, root)])
    archived = result["updates"][0]["skill_id"]
    offered = m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop")["items"]
    assert len(offered) == 1
    assert offered[0]["review_status"] == "publish"
    assert offered[0]["task_evidence_review"]["reviewed_family"] == archived
    assert offered[0]["evidence_review_status"] == "archive"
    assert m.get(offered[0]["skill_id"])["metadata"]["memory_design"]["name"] != archived
