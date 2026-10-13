from test_procedural_dream import now
from test_procedural_dream import setup as setup

from protein_memory.judging.judgment import LayaJudgment


def run(m, ids):
    return m.evolve("dream", task_id="task", child_ids=ids, as_of=now())


def choose(m, action):
    m.evolution.judgment = LayaJudgment(
        base_url="",
        transport=lambda p: {
            "answers": {k: {"type": "choice", "choice": action, "confidence": 0.9} for k in p["questions"]}
        },
    )


def test_revision_overlap_and_old_version_removed(setup):
    m, obs, root, good, bad, calls = setup
    a = run(m, [good])["skills"][0]
    b = run(m, [good, bad])["skills"][0]
    assert a["skill_id"] == b["skill_id"] and b["version"] == 2 and a["id"] != b["id"]
    assert len(b["evidence"]) == 2
    assert m.get(a["id"])["governance"]["state"] == "archived"
    assert [
        x["skill_id"] for x in m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop")["items"]
    ] == [b["id"]]
    c = run(m, [bad])
    assert c["skills"] == [] and c["updates"][0]["reason"] == "no_new_evidence"


def test_narrow_and_archive_do_not_resurrect(setup):
    m, obs, root, good, bad, calls = setup
    run(m, [good])
    choose(m, "narrow")
    b = run(m, [bad])["skills"][0]
    new = obs("new", "AYYS", 1.9, root)
    assert not m.evolve("procedural_advice", parent_id=new, intervention="adjust_loop")["items"]
    more = obs("more", "AFYA", 1.8, root)
    choose(m, "archive")
    run(m, [more])
    assert m.get(b["id"])["governance"]["state"] == "archived"
    later = obs("later", "AYWA", 1.7, root)
    choose(m, "offer")
    assert run(m, [later])["updates"][0]["action"] == "blocked_inactive"


def test_retain_records_new_evidence_without_version(setup):
    m, obs, root, good, bad, calls = setup
    a = run(m, [good])["skills"][0]
    choose(m, "retain")
    out = run(m, [bad])
    assert not out["skills"] and out["updates"][0]["version"] == 1
    more = obs("more", "AFYA", 1.8, root)
    choose(m, "offer")
    b = run(m, [more])["skills"][0]
    assert b["version"] == 2 and len(b["evidence"]) == 3 and a["skill_id"] == b["skill_id"]


def test_old_source_retraction_blocks_update(setup):
    m, obs, root, good, bad, calls = setup
    run(m, [good])
    m.manage("archive", memory_id=good, reason="test")
    out = run(m, [bad])
    assert out["updates"][0]["action"] == "blocked_inactive"


def test_uncommitted_revision_not_offered(setup, monkeypatch):
    import pytest
    m, obs, root, good, bad, calls = setup
    first = run(m, [good])['skills'][0]
    def broken(*args, **kwargs):
        raise RuntimeError('archive interrupted')
    monkeypatch.setattr(m.governance, 'manage', broken)
    with pytest.raises(RuntimeError):
        run(m, [bad])
    items = m.evolve('procedural_advice', parent_id=root, intervention='adjust_loop')['items']
    assert [x['skill_id'] for x in items] == [first['id']]
    assert run(m, [bad])['status'] == 'reserved_incomplete'
