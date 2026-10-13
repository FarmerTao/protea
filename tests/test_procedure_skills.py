"""Synthetic lifecycle/grounding checks, not biological benefit tests."""

import pytest
from test_procedural_dream import now
from test_procedural_dream import setup as setup

from protein_memory.memory.procedure_skills import validate_proposal


def fake(payload):
    rows = payload["observations"]
    return dict(
        action="revise",
        title="Compare position-specific alternatives",
        when_to_use=["Use only after reading the current parent and legal positions."],
        steps=[
            "Compare observed edits on the same parent, including failed positions.",
            "Suggest a legal untested alternative; a failure elsewhere is not a residue-class ban.",
        ],
        preserve=["Preserve task constraints and the evaluation protocol."],
        stop_or_revise=["Reconsider this hypothesis when the next evaluated result does not improve."],
        limitations=["No independent benefit established."],
        scope="same_protocol_hypothesis",
        supporting_ids=[r["evidence_id"] for r in rows if r["delta"] < 0],
        counterexample_ids=[r["evidence_id"] for r in rows if r["delta"] >= 0],
        considered_evidence_ids=[r["evidence_id"] for r in rows],
        reason="Compare actual locations, not residue categories.",
    ), dict(model="synthetic", usage={})


def call(m, ids):
    return m.evolve("dream", task_id="task", child_ids=ids, as_of=now(), algorithm="procedure-v3")


def test_generated_body_and_counterexamples_reach_agent(setup):
    m, obs, root, good, bad, _ = setup
    calls = []

    def gen(p):
        calls.append(p)
        return fake(p)

    m.evolution.procedure_generator = gen
    a = call(m, [good, bad])
    ident = a["skills"][0]["id"]
    new = obs("new", "AYYS", 1.9, root)
    offered = m.evolve("procedural_advice", parent_id=new, intervention="adjust_loop")
    assert any(x["child_loss"] >= x["parent_loss"] for x in offered["items"][0]["facts"])
    assert offered["items"][0]["relation"] == "new_background_hypothesis"
    assert "Compare observed edits" in offered["text"]
    assert offered["selected_action"] is None
    assert m.get(ident)["governance"]["state"] == "candidate"
    assert call(m, [good, bad])["skills"] == [] and len(calls) == 1
    assert m.evolve("consolidate") is not None
    assert len(calls) == 1


def test_real_revision_reads_old_steps_and_keeps_all_evidence(setup):
    m, obs, root, good, bad, _ = setup
    calls = []

    def gen(p):
        calls.append(p)
        result, meta = fake(p)
        if p["previous_skill"]:
            result["steps"] = ["Narrow the proposal after comparing the new failed location."]
        return result, meta

    m.evolution.procedure_generator = gen
    a = call(m, [good])["skills"][0]
    b = call(m, [bad])["skills"][0]
    assert b["skill_id"] == a["skill_id"] and b["version"] == 2
    assert calls[1]["previous_skill"]["steps"] != b["procedure"]["steps"]
    assert len(calls[1]["observations"]) == 2
    assert m.get(a["id"])["governance"]["state"] == "archived"
    assert len(m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop")["items"]) == 1


def test_bad_generation_preserved_not_retried(setup):
    m, obs, root, good, bad, _ = setup
    calls = []

    def gen(p):
        calls.append(p)
        v, meta = fake(p)
        v["supporting_ids"] = [bad]
        return v, meta

    m.evolution.procedure_generator = gen
    assert call(m, [good, bad])["status"] == "failed"
    assert call(m, [good, bad])["status"] == "failed" and len(calls) == 1
    assert not m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop")["items"]


def test_hold_does_not_fabricate_skill(setup):
    m, obs, root, good, bad, _ = setup

    def gen(p):
        x, r = fake(p)
        x["action"] = "hold"
        return x, r

    m.evolution.procedure_generator = gen
    assert call(m, [good, bad])["skills"] == []


def test_withdrawn_sources_and_task_binding(setup):
    m, obs, root, good, bad, _ = setup
    m.evolution.procedure_generator = fake
    call(m, [good, bad])
    other = m.evolve(
        "observe",
        run_id="other:root",
        target="T",
        conditions={"assay": "a"},
        evaluation=m.get(root)["metadata"]["evolution"]["evaluation"],
        scores={"loss": 2.0},
        experiment_group="other",
        sequence="AYYA",
    )["record"]["id"]
    assert not m.evolve("procedural_advice", parent_id=other, intervention="adjust_loop")["items"]
    m.manage("archive", memory_id=bad, reason="Withdraw source")
    assert not m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop")["items"]


def test_exact_scope_and_budget(setup):
    m, obs, root, good, bad, _ = setup

    def gen(p):
        v, r = fake(p)
        v["scope"] = "exact_parents"
        return v, r

    m.evolution.procedure_generator = gen
    call(m, [good, bad])
    new = obs("new", "AYYS", 1.9, root)
    assert not m.evolve("procedural_advice", parent_id=new, intervention="adjust_loop")["items"]
    assert not m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop", max_bytes=0)["items"]


def test_unknown_future_and_duplicate_inputs(setup):
    m, obs, root, good, bad, _ = setup
    m.evolution.procedure_generator = fake
    for ids in ([good, good], ["missing"]):
        with pytest.raises((ValueError, KeyError)):
            call(m, ids)
    with pytest.raises(ValueError):
        m.evolve("dream", task_id="task", child_ids=[good], as_of="2999-01-01T00:00:00+00:00", algorithm="procedure-v3")


def test_schema_rejects_omitted_failure():
    p, _ = fake({"observations": [{"evidence_id": "x", "delta": 1}]})
    p["counterexample_ids"] = []
    with pytest.raises(ValueError):
        validate_proposal(p, [{"evidence_id": "x", "delta": 1}])


def test_uncommitted_new_version_not_visible(setup, monkeypatch):
    m, obs, root, good, bad, _ = setup
    m.evolution.procedure_generator = fake
    first = call(m, [good])["skills"][0]

    def broken(*a, **kw):
        raise RuntimeError("interrupted before family commit")

    monkeypatch.setattr(m.governance, "manage", broken)
    with pytest.raises(RuntimeError):
        call(m, [bad])
    assert call(m, [bad])["status"] == "reserved_incomplete"
    offered = m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop")
    assert [x["skill_id"] for x in offered["items"]] == [first["id"]]


def test_native_client_contract_without_external_call(monkeypatch):
    import asyncio

    from everalgo.llm.types import ChatResponse, Usage
    from everos.component.llm import client

    from protein_memory.memory.procedure_skills import Procedure, _native_generate

    payload = {"observations": [{"evidence_id": "x", "delta": 1.0}]}
    proposal, _ = fake(payload)

    class LocalClient:
        async def chat(self, messages, **kwargs):
            assert kwargs["response_format"] is None
            assert "observations" in messages[1].content
            return ChatResponse(
                content="",
                model="synthetic",
                finish_reason="stop",
                parsed=Procedure.model_validate(proposal),
                usage=Usage(prompt_tokens=10, completion_tokens=20),
            )

    monkeypatch.setattr(client, "get_llm_client", lambda: LocalClient())
    value, receipt = asyncio.run(_native_generate(payload))
    assert value == proposal and receipt["usage"]["completion_tokens"] == 20


def test_twenty_observations_fit_default_advice_and_include_old_template(setup):
    m, obs, root, good, bad, _ = setup
    ids = [good, bad] + [obs("extra" + str(i), "AYFA", 2.2 + i / 100, root) for i in range(18)]
    m.evolve("dream", task_id="task", child_ids=ids[:15], as_of=now())
    calls = []

    def gen(payload):
        calls.append(payload)
        return fake(payload)

    m.evolution.procedure_generator = gen
    call(m, ids)
    assert calls[0]["legacy_skill_context"]
    offered = m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop")
    assert offered["items"] and "procedure" in offered["items"][0]
    assert len(offered["items"][0]["facts"]) == 20
    assert offered["bytes"] <= 6000


@pytest.mark.parametrize("action", ["retain", "hold"])
def test_retained_body_still_exposes_new_counterexample(setup, action):
    m, obs, root, good, bad, _ = setup
    m.evolution.procedure_generator = fake
    first = call(m, [good])["skills"][0]

    def gen(payload):
        p, r = fake(payload)
        p["action"] = action
        p["steps"] = ["This proposed new text must not replace the retained body."]
        return p, r

    m.evolution.procedure_generator = gen
    out = call(m, [bad])
    second = out["skills"][0]
    assert second["procedure"]["steps"] == first["procedure"]["steps"]
    assert second["version"] == 2 and not out["updates"][0]["text_changed"]
    offered = m.evolve("procedural_advice", parent_id=root, intervention="adjust_loop")
    assert len(offered["items"][0]["facts"]) == 2
    assert any(r["child_loss"] > r["parent_loss"] for r in offered["items"][0]["facts"])


def test_invalid_generation_keeps_received_content_and_cost(setup):
    m, obs, root, good, bad, _ = setup

    def gen(payload):
        p, _ = fake(payload)
        p["supporting_ids"] = [bad]
        return p, {"model": "synthetic", "usage": {"completion_tokens": 19}}

    m.evolution.procedure_generator = gen
    out = call(m, [good, bad])
    assert out["status"] == "failed" and out["rejected_proposal"]["supporting_ids"] == [bad]
    assert out["generation"]["usage"]["completion_tokens"] == 19


def test_received_truncation_retains_usage(monkeypatch):
    import asyncio

    from everalgo.llm.types import ChatResponse, Usage
    from everos.component.llm import client

    from protein_memory.memory.procedure_skills import _native_generate

    class LocalClient:
        async def chat(self, *args, **kwargs):
            return ChatResponse(
                content="partial",
                model="synthetic",
                finish_reason="length",
                usage=Usage(prompt_tokens=10, completion_tokens=30),
            )

    monkeypatch.setattr(client, "get_llm_client", lambda: LocalClient())
    with pytest.raises(ValueError) as err:
        asyncio.run(_native_generate({}))
    assert err.value.generation["usage"]["completion_tokens"] == 30
    assert err.value.rejected_proposal == "partial"
