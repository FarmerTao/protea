import json

import pytest

from protein_memory import ProteinMemory
from protein_memory.retrieval.candidates import CandidateView
from protein_memory.storage.mv2 import MV2Archive


class Fixture:
    model_name = "fixture-not-semantic"
    dimension = 3

    def embed_documents(self, texts):
        return [[1.0, 0.0, 0.0] for t in texts]

    def embed_query(self, text):
        return [1.0, 0.0, 0.0]


def test_roundtrip_attachment_markdown_and_reopen(tmp_path):
    artifact = tmp_path / "original.cif"
    raw = b"data_exact\r\n" + bytes(range(256)) * 500
    artifact.write_bytes(raw)
    case = dict(
        id="case-1",
        description="long scientific observations " * 1000,
        structure_path=str(artifact),
        markdown="# Exact\r\nUser text\n",
    )
    with ProteinMemory(tmp_path / "memory", embedder=Fixture(), artifact_roots=[tmp_path]) as mem:
        mem.record_observation(case)
        assert mem.observation("case-1")["description"] == case["description"]
        assert mem._materialize(mem.observation("case-1"), str(artifact)).read_bytes() == raw
    artifact.unlink()
    with ProteinMemory(tmp_path / "memory", embedder=Fixture()) as mem:
        row = mem.observation("case-1")
        assert row["markdown"] == case["markdown"]
        assert mem._materialize(row, str(artifact)).read_bytes() == raw
        assert mem.observations()[0]["id"] == "case-1"
    assert not list(tmp_path.rglob("*.sqlite*")) and not list(tmp_path.rglob("*.db"))


def test_archive_grows_past_old_50mb_tier(tmp_path):
    # protea-mv2 has no vendor capacity tier; upstream memvid-sdk refused writes past 50 MB.
    import base64
    import os

    blobs = {f"big-{i}": base64.b64encode(os.urandom(8_000_000)).decode() for i in range(7)}
    archive = MV2Archive(tmp_path, embedder=Fixture())
    try:
        for ident, blob in blobs.items():
            archive.put("agent", "default", "case", ident, dict(id=ident, blob=blob), text=ident)
    finally:
        archive.close()
    assert (tmp_path / "memory.mv2").stat().st_size > 60 * 1024 * 1024
    archive = MV2Archive(tmp_path, embedder=Fixture())
    try:
        assert {r["id"]: r["blob"] for r in archive.records("agent", "default", "case")} == blobs
    finally:
        archive.close()


def test_owner_isolation_and_drafts(tmp_path):
    archive = MV2Archive(tmp_path, embedder=Fixture())
    try:
        user = ProteinMemory(tmp_path, archive=archive, owner_type="user", owner_id="tao")
        agent = ProteinMemory(tmp_path, archive=archive, owner_type="agent", owner_id="agent")
        user.record_observation(dict(id="same", content="private user text"))
        agent.record_observation(dict(id="same", content="agent evidence"))
        assert user.observation("same")["content"] == "private user text"
        assert agent.observations()[0]["content"] == "agent evidence"
        md = tmp_path / "users/tao/.cases/same.md"
        md.write_text("unpublished draft")
        user.record_observation(dict(id="same", content="private user text"))
        assert md.read_text() == "unpublished draft"
        with pytest.raises(ValueError):
            agent.record_observation(dict(id="x", namespace={"owner_type": "user", "owner_id": "tao"}))
    finally:
        archive.close()


def test_immutable_retry_and_single_writer(tmp_path):
    with ProteinMemory(tmp_path, embedder=Fixture()) as mem:
        mem.record_observation(dict(id="x", content="first"))
        mem.record_observation(dict(id="x", content="first"))
        assert mem.stats()["observation_count"] == 1
        with pytest.raises(ValueError, match="Immutable"):
            mem.record_observation(dict(id="x", content="changed"))
        with pytest.raises(BlockingIOError):
            ProteinMemory(tmp_path, embedder=Fixture())
        assert mem.observation("x")["content"] == "first"


def test_commit_failure_blocks_new_writes(tmp_path, monkeypatch):
    with ProteinMemory(tmp_path, embedder=Fixture()) as mem:

        def broken():
            raise RuntimeError("fsync failed")

        monkeypatch.setattr(mem.archive._memory, "commit", broken)
        with pytest.raises(RuntimeError, match="fsync"):
            mem.record_observation(dict(id="one", content="original"))
        with pytest.raises(RuntimeError, match="uncertain"):
            mem.record_observation(dict(id="two", content="next"))


def test_model_mismatch(tmp_path):
    with ProteinMemory(tmp_path, embedder=Fixture()) as mem:
        mem.record_observation(dict(id="x", content="hello"))
    other = Fixture()
    other.model_name = "different-space"
    with pytest.raises(ValueError, match="identity"):
        ProteinMemory(tmp_path, embedder=other)


def test_rrf_channels_have_equal_ranks():
    result = CandidateView._reciprocal_rank_fusion([[{"case_id": "a"}], [{"case_id": "b"}]], 10)
    assert result[0]["score"] == result[1]["score"]


def test_no_api_keys_or_network_for_archive(tmp_path, monkeypatch):
    import socket

    for key in ["OPENAI_API_KEY", "MEMVID_API_KEY", "GEMINI_API_KEY"]:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(
        socket.socket,
        "connect",
        lambda *a: (_ for _ in ()).throw(AssertionError("network forbidden")),
    )
    with ProteinMemory(tmp_path, embedder=Fixture()) as mem:
        mem.record_observation(dict(id="offline", content="offline test"))
        assert mem.observation("offline")["content"] == "offline test"


def test_http_auth_scope_and_service_roundtrip(tmp_path):
    import threading
    import urllib.error
    import urllib.request

    from protein_memory.server import LocalService, http_server

    service = LocalService(tmp_path / "archive", project="p", user_id="u", agent_id="a", embedder=Fixture())
    server = http_server(service, "x" * 32, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = "http://127.0.0.1:" + str(server.server_port)

    def call(payload, token="x" * 32):
        request = urllib.request.Request(
            base + "/rpc",
            data=json.dumps(payload).encode(),
            headers={"Authorization": "Bearer " + token},
        )
        with urllib.request.urlopen(request) as response:
            return json.load(response)

    try:
        payload = dict(
            project="p",
            owner_type="agent",
            owner_id="a",
            operation="observation_record",
            arguments={"observation": {"id": "one", "content": "user data"}},
        )
        assert call(payload)["result"]["id"] == "one"
        with pytest.raises(urllib.error.HTTPError) as e:
            call(payload, "wrong")
        assert e.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as e:
            call({**payload, "owner_id": "u"})
        assert e.value.code == 400
        assert service.call(dict(project="p", owner_type="agent", owner_id="a", operation="memory_records")) == []
    finally:
        server.shutdown()
        server.server_close()
        service.close()


def test_service_project_binding_is_durable(tmp_path):
    from protein_memory.server import LocalService

    service = LocalService(tmp_path, project="first", user_id="u", agent_id="a", embedder=Fixture())
    service.close()
    with pytest.raises(ValueError, match="different project"):
        LocalService(tmp_path, project="second", user_id="u", agent_id="a", embedder=Fixture())


def test_canonical_memory_is_semantically_indexed_and_observations_are_not(tmp_path):
    class SemanticFixture(Fixture):
        model_name = "two-topic-test-space"

        def embed_documents(self, texts):
            return [[1.0, 0.0, 0.0] if "alpha" in text else [0.0, 1.0, 0.0] for text in texts]

        def embed_query(self, text):
            return self.embed_documents([text])[0]

    archive = MV2Archive(tmp_path, embedder=SemanticFixture())
    try:
        archive.put("agent", "a", "memory", "beta", {"id": "beta"}, text="beta topic")
        archive.put("agent", "a", "memory", "alpha", {"id": "alpha"}, text="alpha topic")
        archive.put("agent", "a", "observation", "raw", {"id": "raw"}, text="alpha topic")
        assert archive.search("agent", "a", "alpha", top_k=1)[0]["id"] == "alpha"
        assert archive.search("agent", "a", "beta", top_k=1)[0]["id"] == "beta"
        assert {h["id"] for h in archive.search("agent", "a", "alpha", top_k=10)} == {"alpha", "beta"}
    finally:
        archive.close()
