import threading

import pytest

from protea.client import ProteaClient
from protea.memory.mv2_dream import execute
from protea.memory.trajectory import protocol_id
from protea.memory.trajectory_dream import validate_tree
from protea.server import LocalService, http_server
from tests.test_mv2_dream import (
    Agent,
    Fixture,
    rpc,
    service,  # noqa: F401  (pytest fixture)
)

OBJECTIVE = dict(
    metric="ipae",
    direction="lower",
    evaluator="af2-multimer",
    evaluator_version="2.3.2",
    cost_unit="gpu_seconds",
)
ROOT = "EVQLVESGGGLVQPGGSLRLSCAAS"


def mutate(seq, i, aa):
    return seq[:i] + aa + seq[i + 1 :]


def open_session(s, sid="s1"):
    return rpc(
        s,
        "trajectory_open",
        dict(target="IL6", objective=OBJECTIVE, root=dict(sequence=ROOT), root_utility=9.0, session_id=sid),
    )


def record(s, inputs, output, utility=None, status="completed", **kw):
    return rpc(
        s,
        "trajectory_record",
        dict(
            session_id="s1",
            tool=kw.pop("tool", "proteinmpnn"),
            inputs=[dict(sequence=x) for x in inputs],
            output=dict(sequence=output) if output else {},
            utility=utility,
            status=status,
            cost=kw.pop("cost", 10.0),
            **kw,
        ),
    )


def test_lineage_is_derived_from_tool_inputs(service):  # noqa: F811
    open_session(service)
    a = mutate(ROOT, 3, "A")
    b = mutate(a, 7, "W")
    assert record(service, [ROOT], a, 7.5)["parent_id"] == "root"
    assert record(service, [a], b, 6.0)["parent_id"] == "a1"
    # Folding the same sequence again also descends from the node that produced it.
    assert record(service, [a], None, status="failed", tool="af2")["parent_id"] == "a1"
    tree = rpc(service, "trajectory_tree", dict(session_id="s1"))["tree"]
    validate_tree(tree, "project", tree["protocol"])
    assert [(n["id"], n["parent_id"]) for n in tree["nodes"]] == [("a1", "root"), ("a2", "a1"), ("a3", "a1")]
    assert tree["id"] == "s1@c3" and tree["window"]["phase"] == "in_progress"


@pytest.mark.parametrize(
    "inputs, kwargs, lineage",
    [
        (["MKTAYIAKQR"], {}, "unresolved"),  # sequence this session never produced
        ([], {}, "unresolved"),  # no inputs, no parent
    ],
)
def test_unknown_origin_blocks_tree(service, inputs, kwargs, lineage):  # noqa: F811
    open_session(service)
    receipt = record(service, inputs, mutate(ROOT, 1, "G"), 8.0, **kwargs)
    assert receipt["parent_id"] is None and receipt["lineage"] == lineage
    built = rpc(service, "trajectory_tree", dict(session_id="s1"))
    assert built["status"] == "unavailable" and built["steps"][0]["node_id"] == "a1"
    assert rpc(service, "trajectory_submit", dict(session_id="s1"))["status"] == "unavailable"


def test_merge_and_contradicting_parent_are_not_guessed(service):  # noqa: F811
    open_session(service)
    a = mutate(ROOT, 3, "A")
    b = mutate(ROOT, 5, "Y")
    record(service, [ROOT], a, 7.5)
    record(service, [ROOT], b, 7.0)
    assert record(service, [a, b], mutate(a, 5, "Y"), 6.0)["lineage"] == "merge"
    conflict = record(service, [a], mutate(a, 9, "K"), 6.5, parent_id="a2")
    assert conflict["lineage"] == "conflict" and conflict["parent_id"] is None
    # A declared parent that is not a recorded node is a caller error.
    with pytest.raises(ValueError):
        record(service, [], mutate(a, 2, "P"), 6.0, parent_id="a99")


def test_validation_rules_and_idempotency(service):  # noqa: F811
    open_session(service)
    a = mutate(ROOT, 3, "A")
    with pytest.raises(ValueError):
        record(service, [ROOT], a, None)  # completed needs a measured utility
    with pytest.raises(ValueError):
        record(service, [ROOT], None, 5.0, status="failed")  # failure cannot carry a score
    with pytest.raises(ValueError):
        record(service, [ROOT], a, 7.5, cost=-1.0)
    first = record(service, [ROOT], a, 7.5, step_key="k1")
    assert record(service, [ROOT], a, 7.5, step_key="k1") == first  # retry is a no-op
    with pytest.raises(ValueError):
        record(service, [ROOT], a, 1.0, step_key="k1")  # same key, different result
    assert len(service.trajectory.steps("s1")) == 1
    assert open_session(service)["status"] == "exists"
    other = dict(OBJECTIVE, evaluator_version="2.3.3")
    with pytest.raises(ValueError):
        rpc(
            service,
            "trajectory_open",
            dict(target="IL6", objective=other, root=dict(sequence=ROOT), root_utility=9.0, session_id="s1"),
        )
    # Different evaluator versions are different protocols and never pooled.
    assert protocol_id(OBJECTIVE) != protocol_id(other)


def test_close_final_tree_and_restart(service, tmp_path):  # noqa: F811
    open_session(service)
    a = mutate(ROOT, 3, "A")
    record(service, [ROOT], a, 7.5)
    assert rpc(service, "trajectory_close", dict(session_id="s1"))["steps"] == 1
    with pytest.raises(ValueError):
        record(service, [a], mutate(a, 7, "W"), 6.0)  # closed sessions are frozen
    built = rpc(service, "trajectory_tree", dict(session_id="s1"))["tree"]
    assert built["id"] == "s1@final" and built["window"]["phase"] == "final"
    service.close()
    again = LocalService(tmp_path, project="project", user_id="u", agent_id="a", embedder=Fixture())
    try:
        assert rpc(again, "trajectory_tree", dict(session_id="s1"))["tree"] == built
    finally:
        again.close()


def test_session_feeds_dream_and_skill_version_round_trip(service):  # noqa: F811
    open_session(service)
    a = mutate(ROOT, 3, "A")
    record(service, [ROOT], a, 7.5)
    record(service, [ROOT], mutate(ROOT, 5, "Y"), 8.2)
    record(service, [a], mutate(a, 7, "W"), 6.0)
    rpc(service, "trajectory_close", dict(session_id="s1"))
    queued = rpc(service, "trajectory_submit", dict(session_id="s1", budget=3))
    assert queued["status"] == "queued" and queued["tree_id"] == "s1@final"
    claim = rpc(service, "dream_claim")
    outcome = execute(claim, Agent())
    done = rpc(service, "dream_finish", dict(job_id=queued["job_id"], outcome=outcome))
    assert done["status"] == "completed"
    protocol = protocol_id(OBJECTIVE)
    assert service.extracted.records("agent", memory_type="agent_skill", protocol=protocol) == []
    from tests.test_replay_discrimination import BranchAgent, winning_inputs

    dev, val = winning_inputs()
    for t in dev + val:
        t.update(protocol=protocol)
    promoted = rpc(service, "dream_submit", dict(development=dev, validation=val, budget=7))
    promoted_outcome = execute(rpc(service, "dream_claim"), BranchAgent())
    assert promoted_outcome["report"]["selected"]["skills"]
    assert (
        rpc(service, "dream_finish", dict(job_id=promoted["job_id"], outcome=promoted_outcome))["status"] == "completed"
    )
    skill = service.extracted.records("agent", memory_type="agent_skill", protocol=protocol)[0]["data"]
    assert len(skill["skill_sha256"]) == 64
    # The agent echoes the version it applied; the next tree carries it per node.
    rpc(
        service,
        "trajectory_open",
        dict(target="IL6", objective=OBJECTIVE, root=dict(sequence=ROOT), root_utility=9.0, session_id="s2"),
    )
    applied = [dict(skill_id=skill["id"], skill_sha256=skill["skill_sha256"])]
    rpc(
        service,
        "trajectory_record",
        dict(
            session_id="s2",
            tool="proteinmpnn",
            inputs=[dict(sequence=ROOT)],
            output=dict(sequence=a),
            utility=7.4,
            cost=10.0,
            applied_skills=applied,
        ),
    )
    node = rpc(service, "trajectory_tree", dict(session_id="s2"))["tree"]["nodes"][0]
    assert node["action"]["applied_skills"] == applied


def test_loopback_client(service, tmp_path):  # noqa: F811
    token = "t" * 40
    writer_key = tmp_path / "writer"
    writer_key.write_text("w" * 40)
    server = http_server(service, token, 0, writer_token="w" * 40)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = ProteaClient(
            "http://127.0.0.1:%d" % server.server_port, token, "project", "a", writer_token_file=writer_key
        )
        assert (
            client.call(
                "trajectory_open",
                target="IL6",
                objective=OBJECTIVE,
                root=dict(sequence=ROOT),
                root_utility=9.0,
                session_id="s1",
            )["status"]
            == "opened"
        )
        with pytest.raises(RuntimeError, match="400"):
            client.call("trajectory_record", session_id="missing", tool="x", output={})
    finally:
        server.shutdown()
        server.server_close()
    with pytest.raises(ValueError):
        ProteaClient("http://example.com", token, "project", "a")  # never off-machine
