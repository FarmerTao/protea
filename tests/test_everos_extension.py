"""Five-layer behavior through the server extension; native extraction is a test double."""

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_evolution import scripted_judgment
from test_five_layers import fact, observation, skill, trial

from protein_memory.everos import EverOSClient
from protein_memory.everos_extension import install
from protein_memory.remote import RemoteMemoryStore


@pytest.fixture
def native(tmp_path, everos_server):
    # Explicit native-service stand-in. Production NativeServices calls everos.service directly.
    class Services:
        async def memory(self, op, body):
            return await asyncio.to_thread(EverOSClient(everos_server["url"]).memory, op, body)

    class Index:
        # Explicit storage double; real LanceDB is covered in test_native_index.py.
        def __init__(self):
            self.rows = {}

        def upsert(self, scope, key, vector, model):
            self.rows[(scope, key)] = (vector, model)

        def select(self, scope, ids, vector=None, model=None, limit=None):
            rows = []
            for (owner, key), (value, version) in self.rows.items():
                if owner == scope and key in ids and (vector is None or version == model):
                    rows.append((key, sum(a * b for a, b in zip(value, vector)) if vector is not None else 0))
            rows.sort(key=lambda r: (-r[1], r[0]))
            return rows[:limit] if limit is not None else rows

    app = install(
        FastAPI(),
        protein_index=Index(),
        judgment=scripted_judgment(),
        root=tmp_path / "everos",
        artifact_roots=[tmp_path / "artifacts"],
        services=Services(),
    )
    with TestClient(app) as http:

        class Transport:
            def request(self, endpoint, body):
                response = http.post(endpoint, json=body)
                if response.status_code != 200:
                    raise ValueError(response.text)
                return response.json()

        def connect(scope="p", agent="a"):
            return RemoteMemoryStore(base_url="http://native", scope=scope, agent_id=agent, client=Transport())

        yield connect, http


def test_working_memory_restart_and_budget(native):
    connect, _ = native
    m = connect()
    m.checkpoint(
        "task",
        {
            "goal": "screen",
            "constraints": ["keep framework"],
            "progress": "round 1",
            "next_step": "evaluate",
            "evidence_ids": [],
        },
        expected_revision=0,
    )
    fresh = connect()
    assert fresh.checkpoint("task")["state"]["goal"] == "screen"
    assert len(fresh.context(task_id="task", max_bytes=1000).encode()) <= 1000
    assert not hasattr(fresh, "evidence")


def test_episode_and_semantic_correction(native):
    connect, _ = native
    m = connect()
    a, b = observation(m, "positive"), observation(m, "negative")
    fa, fb = fact(m, a, True), fact(m, b, False)
    assert m.get(fa["id"])["governance"]["state"] == "conflict"
    assert m.get(fb["id"])["governance"]["state"] == "conflict"
    m.manage("retract", memory_id=a["id"], reason="invalid assay")
    assert m.get(fa["id"])["governance"]["state"] != "active"
    assert m.get(a["id"])["content"] == a["content"]
    assert a["id"] not in {r["id"] for r in m.recall("positive")}


def test_procedure_gate_and_governance(native):
    connect, _ = native
    m = connect()
    original = observation(m)
    s = skill(m, original)
    with pytest.raises(ValueError):
        m.manage("publish_skill", memory_id=s["id"], reason="too early")
    for i in range(3):
        trial(m, s, f"run-{i}")
    m.manage("publish_skill", memory_id=s["id"], reason="three distinct validations")
    assert m.get(s["id"])["governance"]["state"] == "active"
    m.manage("retract", memory_id=original["id"], reason="source invalid")
    assert m.get(s["id"])["governance"]["state"] != "active"


def test_sequence_and_project_isolation_share_status(native):
    connect, _ = native
    m = connect()
    a = m.remember("protein", sequence="AAAA", embedding=[1, 0], embedding_model="test:v1")
    query = dict(mode="sequence", embedding=[1, 0], embedding_model="test:v1")
    assert m.recall(**query)[0]["id"] == a["id"]
    assert connect("other").recall(**query) == []
    assert connect(agent="other").recall(**query) == []
    m.manage("retract", memory_id=a["id"], reason="invalid record")
    assert m.recall(**query) == []
    assert m.get(a["id"])["sequence"] == "AAAA"


def test_artifact_boundary_and_operation_allowlist(native, tmp_path):
    connect, http = native
    path = tmp_path / "outside.pdb"
    path.write_text("END\n")
    with pytest.raises(ValueError):
        connect().remember("bad file", structure_path=str(path))
    response = http.post("/api/v2/memory/protein/evidence", json={"project_id": "p"})
    assert response.status_code == 404
    assert connect().status()["architecture"] == "everos-native-extension"


def test_evolution_through_native_remote_boundary(native):
    from test_evolution import items, pair

    connect, _ = native
    m = connect()
    for n in range(3):
        pair(m, n)
    receipt = items(m)
    assert receipt["items"][0]["net"] == 3
    assert items(connect("other"))["items"] == []
    assert items(connect(agent="other"))["items"] == []
    m.evolve("consolidate")
