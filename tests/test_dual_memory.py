import asyncio
from types import SimpleNamespace

import pytest

from protein_memory.adapters.dual_memory import DualMemoryBackend


class Backend:
    def __init__(self, hits=(), ok=True):
        self.hits, self.ok, self.calls = list(hits), ok, []

    async def recall_scoped(self, query, **kw):
        self.calls.append(("recall", kw))
        return self.hits

    async def store(self, session, messages, **kw):
        self.calls.append(("store", kw))
        return self.ok

    async def feedback(self, signals):
        self.calls.append(("feedback", signals))
        return "accepted"

    async def consult(self, **kw):
        return "consult"

    async def observe(self, **kw):
        return "observe"

    async def start(self):
        self.calls.append(("start", {}))

    async def stop(self):
        self.calls.append(("stop", {}))


def pair(native=None, protein=None):
    n, p = native or Backend(), protein or Backend()
    return DualMemoryBackend(n, p, user_id="u", agent_id="a", app_id="app", project_id="project"), n, p


def test_user_native_scope_and_no_protein_access():
    b, n, p = pair()
    asyncio.run(b.recall("preference", user_id="u"))
    assert n.calls[0][1]["project_id"] == "project" and n.calls[0][1]["user_id"] == "u"
    assert p.calls == []


@pytest.mark.parametrize("owners", [{}, {"user_id": "u", "agent_id": "a"}, {"user_id": "other"}, {"agent_id": "other"}])
def test_owner_isolation(owners):
    b, n, p = pair()
    assert asyncio.run(b.recall("x", **owners)) == []
    assert n.calls == p.calls == []


def test_agent_preserves_protein_governance_without_native_bypass():
    def hit(id):
        return SimpleNamespace(text=id, score=0.4, metadata={"id": id, "type": "skill"})

    b, n, p = pair(Backend([hit("withdrawn")]), Backend([hit("active")]))
    assert [x.text for x in asyncio.run(b.recall("x", agent_id="a", top_k=3))] == ["active"]
    assert not n.calls and len(p.calls) == 1


def test_chat_only_native_design_both_and_partial_failure():
    b, n, p = pair(protein=Backend(ok=False))
    messages = [{"role": "user", "content": "I prefer Chinese"}]
    assert asyncio.run(b.store("chat", messages))
    assert not p.calls
    assert not asyncio.run(b.store("design", messages, metadata={"target": "CRLF2"}))
    assert len(n.calls) == 2 and len(p.calls) == 1


def test_domain_methods_and_feedback():
    b, n, p = pair()
    assert asyncio.run(b.consult()) == "consult"
    assert asyncio.run(b.observe()) == "observe"
    asyncio.run(b.feedback({"schema": "protein_memory_feedback_v1"}))
    asyncio.run(b.feedback({"skill": "native"}))
    assert p.calls[0][0] == n.calls[0][0] == "feedback"


def test_real_native_backend_user_episode_and_message_identity(tmp_path):
    from opendde_harness.plugin.context import PluginContext, ServiceLocator
    from opendde_harness.plugin.memory.longterm.backend import LongTermMemoryBackend

    class Adapter:
        async def search(self, **kwargs):
            assert kwargs["user_id"] == "u" and kwargs["agent_id"] is None
            return SimpleNamespace(episodes=[SimpleNamespace(id="ep", summary="Prefers Chinese")], profiles=[])

        async def memorize(self, session, payload, **kwargs):
            self.payload = payload

        async def aclose(self):
            pass

    adapter = Adapter()
    ctx = PluginContext(config={"app_id": "app", "project_id": "project"}, services=ServiceLocator(tmp_path, "u", "a"))
    native = LongTermMemoryBackend(ctx, adapter=adapter)
    b, _, p = pair(native=native)

    async def scenario():
        hits = await b.recall("language", user_id="u")
        assert hits[0].text == "Prefers Chinese" and hits[0].metadata["owner_type"] == "user"
        assert await b.store(
            "conversation", [{"role": "user", "content": "Chinese please"}], metadata={"is_final": True}
        )
        assert adapter.payload[0]["sender_id"] == "u"
        assert not p.calls

    asyncio.run(scenario())
