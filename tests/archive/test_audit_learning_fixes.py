"""Regression coverage for audit fixes 5, 6 and 11; all storage is temporary."""

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from protein_memory.memory.distillation import digest

from protein_memory.memory.trajectory_dream import DreamQueue

IDENTITY = dict(app_id="protea", project_id="p", agent_id="lab-agent")


def tree(ident, source="case-a", run=None):
    value = dict(
        id=ident,
        scope="p",
        protocol="v",
        complete=True,
        direction="higher",
        initial_utility=0.0,
        initial_observation={},
        source_case_id=source,
        target="target-a",
        nodes=[dict(id="a", parent_id="root", status="completed", utility=1.0, cost=1.0, action={}, observation={})],
    )
    if run is not None:
        value["run_id"] = run
    return value


def active(queue):
    with queue.db() as db:
        return {r[0] for r in db.execute("SELECT id FROM trajectories")}


def test_reverse_checkpoints_final_and_immutable_splits(tmp_path):
    q = DreamQueue(tmp_path, "p", "v")
    q.submit([tree("run@c010")])
    assert q.submit([tree("run@c005")])["status"] == "unchanged"
    assert active(q) == {"run@c010"}
    q.submit([tree("run@final")])
    assert q.submit([tree("run@c020")])["status"] == "unchanged"
    assert active(q) == {"run@final"}
    changed = tree("run@c010")
    changed["nodes"][0]["utility"] = 2.0
    with pytest.raises(ValueError, match="immutable"):
        q.submit([changed])
    with pytest.raises(ValueError, match="split"):
        q.submit([tree("other")], validation=[tree("run@c005")])
    with pytest.raises(ValueError, match="split"):
        q.submit([tree("other")], validation=[tree("run@c030")])


@pytest.mark.parametrize("run,other", [("run_1", "runX1"), ("run%1", "runXYZ1"), ("run@cpart", "run")])
def test_checkpoint_run_matching_is_exact(tmp_path, run, other):
    q = DreamQueue(tmp_path, "p", "v")
    q.submit([tree(run + "@c005"), tree(other + "@c005")])
    q.submit([tree(run + "@c010")])
    assert active(q) == {run + "@c010", other + "@c005"}


def test_checkpoint_order_is_numeric_not_lexicographic(tmp_path):
    q = DreamQueue(tmp_path, "p", "v")
    q.submit([tree("run@c9")])
    q.submit([tree("run@c10")])
    assert q.submit([tree("run@c001")])["status"] == "unchanged"
    assert active(q) == {"run@c10"}


def test_concurrent_checkpoint_arrivals_keep_newest(tmp_path):
    q = DreamQueue(tmp_path, "p", "v")
    barrier = threading.Barrier(3)

    def submit(ident):
        barrier.wait()
        return q.submit([tree(ident)])

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(submit, ["run@c010", "run@final", "run@c005"]))
    assert active(q) == {"run@final"}
    with q.db() as db:
        assert db.execute("SELECT count(*) FROM trajectory_lineage").fetchone()[0] == 3


def queue_for(root):
    return DreamQueue(
        root / ".system/protein/evidence.sqlite3.distillation" / digest("p") / digest("v") / "dream", "p", "v"
    )


def trajectory_skill(ident):
    return dict(
        id="s",
        title="advice",
        when_to_use="recorded conditions",
        steps=["check"],
        evidence_ids=[ident + ":a"],
        counterexamples=[],
        limitations="historical only",
    )


def test_old_queue_recovers_compacted_lineage_from_job(tmp_path):
    q = DreamQueue(tmp_path, "p", "v")
    q.submit([tree("run@c005")])
    q.submit([tree("run@c010", source="case-b")])
    with q.db() as db:
        db.execute("DROP TABLE trajectory_lineage")
    q = DreamQueue(tmp_path, "p", "v")
    with q.db() as db:
        lineage = {r[0]: r[1] for r in db.execute("SELECT id,source_case_id FROM trajectory_lineage")}
    assert lineage == {"run@c005": "case-a", "run@c010": "case-b"}
    assert active(q) == {"run@c010"}
    with pytest.raises(ValueError, match="immutable"):
        q.submit([tree("run@c005", source="different")])


def test_interrupted_lineage_migration_is_retryable(tmp_path, monkeypatch):
    q = DreamQueue(tmp_path, "p", "v")
    q.submit([tree("run@c005")])
    with q.db() as db:
        db.execute("DROP TABLE trajectory_lineage")
    original = DreamQueue._remember

    def interrupt(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("interrupted migration")

    monkeypatch.setattr(DreamQueue, "_remember", interrupt)
    with pytest.raises(RuntimeError, match="interrupted migration"):
        DreamQueue(tmp_path, "p", "v")
    with q.db() as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='trajectory_lineage'").fetchone()
    monkeypatch.setattr(DreamQueue, "_remember", original)
    q = DreamQueue(tmp_path, "p", "v")
    with q.db() as db:
        assert db.execute("SELECT source_case_id FROM trajectory_lineage").fetchone()[0] == "case-a"


def skill(ref):
    return dict(
        name="advice",
        description="when needed",
        content="Check recorded prerequisites.",
        applicability={"requirements": ["recorded conditions"]},
        source_case_ids=[ref],
    )


def read_managed(root, key):
    from everos.core.persistence import MarkdownReader
    from protein_memory.storage.project import ProjectLayout

    path = (
        ProjectLayout(root, "p", "lab-agent").agent("lab-agent") / "skills" / ("skill_protea_case_" + key) / "SKILL.md"
    )
    return asyncio.run(MarkdownReader.read(path)).frontmatter
