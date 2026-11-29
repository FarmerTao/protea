"""Native algorithms, real MV2 publication, scope isolation and failure boundaries."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from protea.memory.extraction import MemoryWriter, conversation_items
from protea.server import LocalService
from tests.backend_fixtures import Fixture

STAMP = 1_800_000_000_000
SKILL = "## Steps\n1. Inspect the recorded inputs.\n2. Compare against the expected output.\n3. Reproduce the failing condition.\n4. Check the revised behavior.\n5. Preserve uncertainty in the report."


class Provider:
    def __init__(self, overrides=None):
        self.overrides = overrides or {}
        self.calls = []

    async def chat(self, **kw):
        schema = kw["tools"][0]["function"]["parameters"]
        name = schema["title"]
        self.calls.append((name, kw))
        replies = {
            "Reply": dict(reasoning="One topic", boundaries=[]),
            "_EpisodeReply": dict(
                content="The user requested concise replies and discussed debugging.",
                summary="The user requested concise replies.",
                title="Reply preference",
            ),
            "_AtomicFactsReply": dict(atomic_facts=dict(atomic_fact=["The user prefers concise replies."])),
            "_ForesightsReply": dict(foresights=[]),
            "_ProfileItems": dict(
                explicit_info=[
                    dict(
                        evidence="From now on, use concise replies.",
                        description="Prefers concise replies.",
                        category="Communication",
                    )
                ],
                implicit_traits=[],
            ),
            "_MemCellUpdateOutput": dict(operations=[dict(action="none")], update_note="Unchanged"),
            "_ProfileUpdateReply": dict(candidates=[]),
            "_CaseFilterReply": dict(has_exploration=True, has_user_correction=False, reason="Recorded tool checks"),
            "_CaseCompressReply": dict(
                task_intent="Debug the recorded failure",
                approach="Inspect, reproduce, then verify the correction.",
                key_insight="Compare the observed result to the expected contract.",
                quality_score=0.8,
            ),
            "_SkillExtractReply": dict(
                operations=[
                    dict(
                        action="add",
                        data=dict(
                            name="Verify a correction",
                            description="Verify a proposed correction against the recorded contract.",
                            content=SKILL,
                            confidence=0.5,
                        ),
                    )
                ],
                update_note="One grounded strategy",
            ),
            "_ReflectOutput": dict(
                content="Two conversations recorded a preference for concise replies.",
                summary="A recurring reply preference.",
                title="Communication preference",
            ),
            "_SummaryReply": dict(summary="A concise reply preference was recorded."),
        }
        value = self.overrides.get(name, replies.get(name))
        if callable(value):
            value = value(kw)
        if isinstance(value, Exception):
            raise value
        if value is None:
            raise AssertionError(f"Unexpected native operator: {name}")
        return SimpleNamespace(content=json.dumps(value), tool_calls=[], finish_reason="stop", usage={})


@pytest.fixture
def service(tmp_path):
    s = LocalService(tmp_path, project="p", user_id="u", agent_id="a", embedder=Fixture())
    yield s
    s.close()


def rpc(service, op, args=None, owner="agent"):
    return service.call(
        dict(
            project="p", owner_type=owner, owner_id="u" if owner == "user" else "a", operation=op, arguments=args or {}
        )
    )


def writer(service, provider):
    async def call(op, args=None, *, owner="agent"):
        return rpc(service, op, args, owner)

    return MemoryWriter(call, user_id="u", agent_id="a", provider=provider, model="fixture")


def chat(stamp=STAMP):
    return [
        dict(role="user", content="From now on, use concise replies.", timestamp=stamp),
        dict(role="assistant", content="I will keep replies concise.", timestamp=stamp + 1),
    ]


def trajectory(stamp=STAMP):
    rows = [dict(role="user", content="Debug this failing operation.", timestamp=stamp)]
    for i in range(3):
        rows.extend(
            [
                dict(
                    role="assistant",
                    content="Check the real output.",
                    timestamp=stamp + 1 + 2 * i,
                    tool_calls=[
                        dict(
                            id=f"call-{i}",
                            type="function",
                            function=dict(name="inspect", arguments='{"check":"result"}'),
                        )
                    ],
                ),
                dict(
                    role="tool", tool_call_id=f"call-{i}", content="Recorded check result.", timestamp=stamp + 2 + 2 * i
                ),
            ]
        )
    rows.append(dict(role="assistant", content="The corrected output passed the recorded checks.", timestamp=stamp + 8))
    return rows


def test_user_products_are_native_and_recalled_from_the_user_partition(service):
    p = Provider()
    result = asyncio.run(writer(service, p).ingest("chat", chat(), metadata=dict(is_final=True)))
    assert result["status"] == "completed"
    names = {n for n, _ in p.calls}
    assert {"_EpisodeReply", "_AtomicFactsReply", "_ForesightsReply", "_ProfileItems", "_ProfileUpdateReply"} <= names
    rows = rpc(service, "memory_records", owner="user")
    assert {r["memory_type"] for r in rows} == {"episode", "atomic_fact", "user_profile"}
    assert all(r["data"]["owner_id"] == "u" for r in rows)
    hits = rpc(service, "memory_search", dict(query="concise"), owner="user")
    assert hits and all(h["record"]["namespace"]["owner_type"] == "user" for h in hits)
    assert not rpc(service, "memory_search", dict(query="concise", memory_type="episode"), owner="agent")
    with pytest.raises(ValueError, match="Case products are agent-scoped"):
        rpc(service, "memory_search", dict(query="concise", memory_type="agent_case"), owner="user")
    count = len(p.calls)
    again = asyncio.run(writer(service, p).ingest("chat", chat(), metadata=dict(is_final=True)))
    assert again == result and len(p.calls) == count
    assert result["diagnostics"]["case_decisions"][0]["reason"] == "no_tool_single_user"


def test_oversized_memory_content_is_replaced_not_clipped():
    """A clipped record ends mid-sentence, so the caveat disappears with the text."""
    from protea.storage.extracted_memory import PROMPT_CONTENT_LIMIT, prompt_content

    short = dict(memory_type="agent_case", logical_id="case-1", content="x" * 10)
    assert prompt_content(short) == short["content"]
    exact = dict(memory_type="agent_case", logical_id="case-2", content="y" * PROMPT_CONTENT_LIMIT)
    assert prompt_content(exact) == exact["content"]
    long = dict(memory_type="agent_case", logical_id="case-3", content="z" * (PROMPT_CONTENT_LIMIT + 1))
    replaced = prompt_content(long)
    assert "exceeds the prompt budget" in replaced and "case-3" in replaced
    assert "z" not in replaced


def test_tail_survives_reopen_and_finalization(service):
    p = Provider()
    first = asyncio.run(writer(service, p).ingest("buffered", chat()))
    assert first["tail"] and not first["records"]
    service.reopen()
    second = asyncio.run(writer(service, p).ingest("buffered", [], metadata=dict(is_final=True)))
    assert not second["tail"] and second["records"]
    assert len(rpc(service, "memory_records", dict(memory_type="episode"), owner="user")) == 1


def test_native_agent_case_skill_and_updates_use_real_trajectory(service):
    p = Provider()
    first = asyncio.run(
        writer(service, p).ingest(
            "work", trajectory(), metadata=dict(is_final=True, memory_type="design_case", target="T", protocol="p")
        )
    )
    assert not rpc(service, "memory_records", owner="user")
    case = rpc(service, "memory_records", dict(memory_type="agent_case"))[0]
    skill = rpc(service, "memory_records", dict(memory_type="agent_skill"))[0]
    assert skill["data"]["source_case_ids"] == [case["logical_id"]]
    assert not skill["online_benefit_established"]
    assert {"_CaseFilterReply", "_CaseCompressReply", "_SkillExtractReply"} <= {n for n, _ in p.calls}
    p2 = Provider(
        {
            "_SkillExtractReply": dict(
                operations=[
                    dict(
                        action="update",
                        index=0,
                        data=dict(description="Check the corrected result and retain the failing example."),
                    )
                ],
                update_note="More precise check",
            )
        }
    )
    second = asyncio.run(
        writer(service, p2).ingest(
            "work-next",
            trajectory(STAMP + 20),
            metadata=dict(is_final=True, memory_type="design_case", target="T", protocol="p"),
        )
    )
    current = rpc(service, "memory_records", dict(memory_type="agent_skill"))
    assert len(current) == 1 and current[0]["logical_id"] == skill["logical_id"]
    assert len(current[0]["data"]["source_case_ids"]) == 2
    assert rpc(service, "memory_get", dict(memory_id=skill["id"])) is None
    assert first["generation"] < second["generation"]


def test_native_skill_cannot_update_another_scope(service):
    p = Provider()
    asyncio.run(
        writer(service, p).ingest(
            "one", trajectory(), metadata=dict(is_final=True, memory_type="design_case", target="T", protocol="p")
        )
    )

    def update(kw):
        assert '"index": 0' not in kw["messages"][1]["content"]
        return dict(
            operations=[dict(action="update", index=0, data=dict(description="Foreign update"))], update_note="invalid"
        )

    p = Provider({"_SkillExtractReply": update})
    result = asyncio.run(
        writer(service, p).ingest(
            "two",
            trajectory(STAMP + 20),
            metadata=dict(is_final=True, memory_type="design_case", target="OTHER", protocol="p"),
        )
    )
    assert len(rpc(service, "memory_records", dict(memory_type="agent_skill"))) == 1
    assert result["diagnostics"]["skill_decisions"][0]["outcomes"][0]["reason"] == "update_index_out_of_range"


def test_failure_is_durable_and_publishes_no_partial_products(service):
    p = Provider({"_AtomicFactsReply": TimeoutError("fixture timeout")})
    with pytest.raises(TimeoutError):
        asyncio.run(writer(service, p).ingest("fail", chat(), metadata=dict(is_final=True)))
    assert not rpc(service, "memory_records", owner="user")
    assert rpc(service, "memory_jobs")[0]["status"] == "failed"
    count = len(p.calls)
    with pytest.raises(RuntimeError, match="not reissued"):
        asyncio.run(writer(service, p).ingest("fail", chat(), metadata=dict(is_final=True)))
    assert len(p.calls) == count


def test_half_written_batch_is_hidden(service, monkeypatch):
    original = service.archive.put

    def fail_commit(owner, ident, kind, *args, **kwargs):
        if kind == "memory_commit":
            raise RuntimeError("interrupted before publication")
        return original(owner, ident, kind, *args, **kwargs)

    monkeypatch.setattr(service.archive, "put", fail_commit)
    with pytest.raises(RuntimeError):
        asyncio.run(writer(service, Provider()).ingest("partial", chat(), metadata=dict(is_final=True)))
    assert service.archive.records("user", "u", "memory")
    assert not rpc(service, "memory_records", owner="user")
    assert not rpc(service, "memory_search", dict(query="concise"), owner="user")


def test_reflection_and_summary_use_upstream_operators(service):
    p = Provider()
    asyncio.run(writer(service, p).ingest("one", chat(), metadata=dict(is_final=True)))
    asyncio.run(writer(service, p).ingest("two", chat(STAMP + 50), metadata=dict(is_final=True)))
    ids = [r["id"] for r in rpc(service, "memory_records", dict(memory_type="episode"), owner="user")]
    result = asyncio.run(writer(service, p).reflect(ids, session_id="reflection"))
    assert any(r["memory_type"] == "reflection" for r in result["records"])
    asyncio.run(writer(service, p).reflect([ids[0]], session_id="summary", summary_only=True))
    assert {"_ReflectOutput", "_SummaryReply"} <= {n for n, _ in p.calls}


def test_message_contract_rejects_foreign_senders_and_missing_tool_links(service):
    with pytest.raises(ValueError, match="sender"):
        conversation_items(
            [dict(role="user", content="other", sender_id="foreign")],
            session_id="s",
            user_id="u",
            agent_id="a",
            ingested_at_ms=STAMP,
        )
    with pytest.raises(ValueError, match="non-text"):
        conversation_items(
            [dict(role="user", content=[dict(type="image_url", image_url={})])],
            session_id="s",
            user_id="u",
            agent_id="a",
            ingested_at_ms=STAMP,
        )
    p = Provider()
    with pytest.raises(ValueError, match="preceding call"):
        asyncio.run(
            writer(service, p).ingest(
                "bad", [dict(role="tool", content="result", tool_call_id="missing")], metadata=dict(is_final=True)
            )
        )
    assert not p.calls


def profile_candidate(**changes):
    value = dict(
        target="agents",
        signal="Use concise replies",
        key="concise",
        evidence="use concise replies",
        speech_act="directive",
        persistence="implicit",
        directed_at="agent",
        novelty="new",
        conflict_excerpt=None,
        matched_pending_key="concise",
        reason="User instruction",
        patch=dict(action="add", section="Communication", old_text="", new_text="Use concise replies."),
    )
    value.update(changes)
    return value


def test_profile_recurrence_counts_distinct_sessions_and_requires_user_quote(service):
    p = Provider({"_ProfileUpdateReply": dict(candidates=[profile_candidate()])})
    w = writer(service, p)
    for n in range(2):
        asyncio.run(w.ingest("same-session", chat(STAMP + n * 10), metadata=dict(is_final=True)))
        state = rpc(service, "memory_session")
        assert not state["agent_profile"]["new_agents_md"]
        assert state["agent_profile"]["signals"][0]["occurrences"] == 1
    asyncio.run(w.ingest("another-session", chat(STAMP + 100), metadata=dict(is_final=True)))
    assert "Use concise replies" in rpc(service, "memory_session")["agent_profile"]["new_agents_md"]
    p.overrides["_ProfileUpdateReply"] = dict(
        candidates=[
            profile_candidate(
                persistence="explicit",
                evidence="Invented user instruction",
                patch=dict(action="add", section="Invalid", old_text="", new_text="Bad rule"),
            )
        ]
    )
    asyncio.run(w.ingest("no-evidence", chat(STAMP + 200), metadata=dict(is_final=True)))
    assert "Bad rule" not in rpc(service, "memory_session")["agent_profile"]["new_agents_md"]


def test_backend_shutdown_finishes_durable_tail_and_recall(service, tmp_path):
    pytest.importorskip("opendde_harness")
    from protea.integrations.harness import HarnessBackend

    token = tmp_path / "token"
    token.write_text("test")
    backend = HarnessBackend(
        SimpleNamespace(
            config=dict(
                project_id="p", base_url="http://127.0.0.1:9999", token_file=str(token), case_summary_mode="llm"
            ),
            services=SimpleNamespace(agent_id="a", user_id="u", provider=Provider(), model="fixture"),
        )
    )
    backend._rpc = lambda op, args=None, owner="agent": rpc(service, op, args, owner)

    async def run():
        await backend.start()
        assert await backend.store("pending", chat())
        assert rpc(service, "memory_sessions")[0]["session_id"] == "pending"
        await backend.stop()
        assert rpc(service, "memory_sessions") == []
        recalled = await backend.recall("concise replies", user_id="u")
        assert recalled and all(row.metadata["owner_type"] == "user" for row in recalled)
        await backend.stop()

    asyncio.run(run())


def test_retired_native_skill_leaves_search_but_keeps_history(service):
    meta = dict(is_final=True, memory_type="design_case", target="T", protocol="p")
    asyncio.run(writer(service, Provider()).ingest("first", trajectory(), metadata=meta))
    skill = rpc(service, "memory_records", dict(memory_type="agent_skill"))[0]
    p = Provider(
        {
            "_SkillExtractReply": dict(
                operations=[dict(action="update", index=0, data=dict(confidence=0.01))],
                update_note="Retire unsupported strategy",
            )
        }
    )
    asyncio.run(writer(service, p).ingest("retire", trajectory(STAMP + 20), metadata=meta))
    assert rpc(service, "memory_records", dict(memory_type="agent_skill")) == []
    assert rpc(service, "memory_search", dict(query="verify correction", memory_type="agent_skill")) == []
    retired = rpc(service, "memory_get", dict(memory_id=skill["logical_id"]))
    assert retired["retired"] is True
    assert retired["data"]["confidence"] == 0.01


@pytest.mark.parametrize("after_publication", [False, True])
def test_uncertain_commit_recovers_without_reextracting(service, monkeypatch, after_publication):
    provider = Provider()
    native = service.archive._memory
    original_put = native.put_many
    original_read = service.archive._read
    calls_at_failure = []

    def put(frames, **kwargs):
        if not after_publication and frames[0]["label"] == "memory_commit":
            calls_at_failure.append(len(provider.calls))
            raise OSError("injected before publication")
        return original_put(frames, **kwargs)

    def read(uri, **kwargs):
        row = original_read(uri, **kwargs)
        if after_publication and row["kind"] == "memory_commit":
            calls_at_failure.append(len(provider.calls))
            raise OSError("injected lost acknowledgement")
        return row

    monkeypatch.setattr(native, "put_many", put)
    monkeypatch.setattr(service.archive, "_read", read)
    result = asyncio.run(writer(service, provider).ingest("recover", chat(), metadata=dict(is_final=True)))
    assert result["status"] == "completed"
    assert calls_at_failure == [len(provider.calls)]
    assert rpc(service, "memory_jobs") == [
        dict(
            id=result["id"],
            session_id="recover",
            status="completed",
            needs_attention=False,
            incomplete_cases=[],
            budget_pending=[],
        )
    ]
    assert len(service.archive.records("agent", "a", "memory_commit")) == 1
    assert len(result["records"]) == sum(
        len(service.archive.records(owner, ident, "memory")) for owner, ident in service.identities.items()
    )
