"""Synthetic checks: no Fold and no external model calls."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_procedural_dream import now
from test_procedural_dream import setup as setup
from test_procedure_skills import fake

from protein_memory.memory.dream_schedule import review_event


def call(m, ids):
    return m.evolve("dream", task_id="task", child_ids=ids, as_of=now(), algorithm="procedure-v4")


def gates(m, review="review", publish="publish"):
    original = m.evolution.audit
    calls = []

    def audit(point, state, questions):
        if point in {"dream_review_worthiness", "dream_skill_publication"}:
            calls.append((point, state))
            choice = review if point == "dream_review_worthiness" else publish
            return {"provider": "laya", "context_complete": True, "answers": {"decision": {"choice": choice}, **({"event_kind": {"choice": "contrast"}} if "event_kind" in questions else {})}}
        return original(point, state, questions)

    m.evolution.audit = audit
    return calls


def test_sparse_and_duplicate_edit_do_not_generate(setup):
    m, obs, root, good, bad, _ = setup
    m.evolution.procedure_generator = lambda p: pytest.fail("must not generate")
    assert call(m, [good])["skills"] == []
    duplicate = obs("repeat", "AWYA", 1.5, root)
    assert call(m, [duplicate])["review"]["reason"] == "single_distinct_case"


@pytest.mark.parametrize("review,publish", [("hold", "publish"), ("review", "hold"), ("review", "retain")])
def test_laya_can_abstain_without_versions(setup, review, publish):
    m, obs, root, good, bad, _ = setup
    gates(m, review, publish)
    generated = []

    def gen(p):
        generated.append(p)
        return fake(p)

    m.evolution.procedure_generator = gen
    a = call(m, [good, bad])
    assert a["skills"] == []
    assert len(generated) == (review == "review")
    assert call(m, [good, bad])["skills"] == []
    assert len(generated) == (review == "review")
    with m.evidence._db() as db:
        assert db.execute("SELECT count(*) FROM pm_skill_versions").fetchone()[0] == 0


def test_candidate_retain_updates_facts_not_versions(setup):
    m, obs, root, good, bad, _ = setup
    gates(m)
    m.evolution.procedure_generator = fake
    a = call(m, [good, bad])["skills"][0]
    extra = obs("extra", "AYYS", 2.4, root)
    gates(m, publish="retain")
    out = call(m, [extra])
    assert out["skills"] == []
    offered = m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop")["items"]
    assert len(offered) == 1 and offered[0]["skill_id"] == a["id"]
    assert len(offered[0]["facts"]) == 3 and extra in offered[0]["review_evidence_ids"]
    assert m.get(a["id"])["governance"]["state"] == "candidate"
    m.manage("archive", memory_id=extra, reason="Withdraw additional observation")
    assert not m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop")["items"]


def test_identical_body_does_not_create_revision(setup):
    m, obs, root, good, bad, _ = setup
    gates(m)
    m.evolution.procedure_generator = fake
    a = call(m, [good, bad])["skills"][0]
    extra = obs("extra", "AYYS", 2.4, root)
    out = call(m, [extra])
    assert out["skills"] == [] and out["updates"][0]["action"] == "retain"
    assert m.get(a["id"])["governance"]["state"] == "candidate"


def test_laya_explicit_revision_and_archive(setup):
    m, obs, root, good, bad, _ = setup
    gates(m)
    m.evolution.procedure_generator = fake
    a = call(m, [good, bad])["skills"][0]

    def gen(p):
        v, r = fake(p)
        v["steps"] = ["Compare newly adverse positions before proposing another edit."]
        return v, r

    m.evolution.procedure_generator = gen
    extra = obs("extra", "AYYS", 2.4, root)
    b = call(m, [extra])["skills"][0]
    assert b["version"] == 2 and b["skill_id"] == a["skill_id"]
    gates(m, publish="archive")
    extra2 = obs("extra2", "AFYA", 2.5, root)
    assert call(m, [extra2])["updates"][0]["action"] == "archive"
    assert not m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop")["items"]


def test_unavailable_or_non_laya_never_generates(setup):
    m, obs, root, good, bad, _ = setup
    m.evolution.audit = lambda *a: {"provider": "rules", "answers": {"decision": {"choice": "review"}}}
    m.evolution.procedure_generator = lambda p: pytest.fail("not authorized by Laya")
    assert call(m, [good, bad])["skills"] == []


def history(values):
    return [dict(cycle=i - 1, metrics={"loss": v}) for i, v in enumerate([2.0] + values)]


def test_event_schedule_stall_checkpoint_cooldown_budget():
    assert review_event(history([2.1] * 4), 4) is None
    assert review_event(history([2.1] * 5), 5) is None
    assert review_event(history([2.1] * 9), 9, last_review=5, attempts=1) is None
    assert review_event(history([2.1] * 10), 10, last_review=5, attempts=1)["fresh"] == 5
    assert review_event(history([2.1] * 15), 15, last_review=10, attempts=2) is None
    assert review_event(history([2.1] * 10), 10, pending=True) is None
    assert review_event(history([2 - i / 100 for i in range(1, 11)]), 10) is None
    assert review_event(history([1.9]), 10) is None


def session_class():
    path = Path(__file__).parents[1] / "integrations/opendde/procedural/session.py"
    spec = importlib.util.spec_from_file_location("event_session_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.ProceduralSession


def test_session_event_runs_future_only_and_terminal(tmp_path):
    import asyncio

    task = tmp_path / "task"
    task.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    (task / "search_history.json").write_text(
        json.dumps([dict(**r, candidate_id="c" + str(r["cycle"])) for r in history([2.1] * 10)])
    )
    (task / "protea-evolution.jsonl").write_text(
        "\n".join(json.dumps(dict(candidate_id="c" + str(i), record_id="e" + str(i))) for i in range(-1, 10))
    )
    requests = []
    response = object()

    class Store:
        def evolve(self, action, **kw):
            requests.append((action, kw))
            return {"status": "completed", "skills": []}

    class Original:
        async def run(self, profile, prompt, **kw):
            assert prompt == "Choose freely"
            return response

    s = session_class()(
        Original(), store=Store(), task=task, directory=out, algorithm="procedure-v4", terminal_cutoff=10
    )

    async def run():
        result = await s.run(
            SimpleNamespace(role="design"),
            "Choose freely",
            tool_context=SimpleNamespace(metadata=dict(cycle=10, task_id="task", parent={"candidate_id": "c-1"})),
        )
        assert result is response
        await asyncio.gather(*s.jobs.values())
        assert requests[0][1]["algorithm"] == "procedure-v4"
        assert len(requests[0][1]["child_ids"]) == 10

    asyncio.run(run())
    assert json.loads((out / "dream-triggers.jsonl").read_text())["reason"] == "stagnation"


def test_session_missing_journal_records_failed_without_retry(tmp_path):
    import asyncio

    t = tmp_path / "task"
    t.mkdir()
    o = tmp_path / "out"
    o.mkdir()
    (t / "search_history.json").write_text("[]")
    s = session_class()(None, store=None, task=t, directory=o, algorithm="procedure-v4")
    asyncio.run(s.dream(5))
    assert json.loads((o / "dream-005/status.json").read_text())["status"] == "failed"


def test_publication_fallback_does_not_write(setup):
    m, obs, root, good, bad, _ = setup

    def audit(point, state, questions):
        return dict(
            provider="laya" if point == "dream_review_worthiness" else "rules",
            answers={"decision": {"choice": "review" if point == "dream_review_worthiness" else "publish"}},
        )

    m.evolution.audit = audit
    m.evolution.procedure_generator = fake
    assert call(m, [good, bad])["skills"] == []


def test_archive_without_previous_does_not_block_future(setup):
    m, obs, root, good, bad, _ = setup
    gates(m, publish="archive")
    m.evolution.procedure_generator = fake
    assert call(m, [good, bad])["status"] == "failed"
    extra = obs("extra", "AYYS", 2.4, root)
    gates(m)
    assert call(m, [good, bad, extra])["skills"]


def test_terminal_event_is_separate(tmp_path):
    import asyncio

    t = tmp_path / "task"
    t.mkdir()
    o = tmp_path / "out"
    o.mkdir()
    rows = [dict(**r, candidate_id="c" + str(r["cycle"])) for r in history([2.1] * 20)]
    (t / "search_history.json").write_text(json.dumps(rows))
    (t / "protea-evolution.jsonl").write_text(
        "\n".join(json.dumps(dict(candidate_id=r["candidate_id"], record_id="e" + str(r["cycle"]))) for r in rows)
    )
    calls = []

    class Store:
        def evolve(self, action, **kw):
            calls.append(kw)
            return dict(status="completed", skills=[])

    s = session_class()(None, store=Store(), task=t, directory=o, algorithm="procedure-v4")
    asyncio.run(s.finish(True))
    assert len(calls) == 1 and len(calls[0]["child_ids"]) == 20
    assert json.loads((o / "dream-020/status.json").read_text())["status"] == "completed"


def test_generation_failure_keeps_new_facts_and_pending_status(setup):
    m, obs, root, good, bad, _ = setup
    gates(m)
    m.evolution.procedure_generator = fake
    first = call(m, [good, bad])["skills"][0]
    extra = obs("extra", "AYYS", 2.4, root)

    def fail(payload):
        raise TimeoutError("synthetic")

    m.evolution.procedure_generator = fail
    result = call(m, [extra])
    assert result["status"] == "failed" and result["review"]["decision"] == "review"
    item = m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop")["items"][0]
    assert item["skill_id"] == first["id"]
    assert extra in item["review_evidence_ids"] and item["review_status"] == "error"
    assert call(m, [extra])["skills"] == []
    assert call(m, [extra])["status"] == "failed"


def test_failed_review_is_not_semantic_hold(setup):
    m, obs, root, good, bad, _ = setup
    m.evolution.audit = lambda *a: {"provider": "rules", "http_status": 422, "fallback": "HTTPError", "answers": {}}
    m.evolution.procedure_generator = lambda p: pytest.fail("failed review cannot publish")
    out = call(m, [good, bad])
    assert out["status"] == "failed" and out["stage"] == "review"
    assert out["updates"] == [] and out["skills"] == []
    assert call(m, [good, bad]) == out
