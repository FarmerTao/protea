import asyncio
import json
from types import SimpleNamespace

import pytest

from tests.test_synthesis_budget import make_backend


@pytest.mark.parametrize(
    "mode",
    ["accept", "reject", "correct", "incomplete", "wait", "numeric_correct", "numeric_reject", "numeric_incomplete"],
)
def test_structured_cluster_generation_audit_and_durable_receipt(tmp_path, mode):
    b, records, _ = make_backend(tmp_path)
    rpc = b._rpc

    def wrapped(op, args=None, **kw):
        if op == "cases":
            return [
                dict(
                    id=i,
                    case_kind="protein_design",
                    target="IL6",
                    protocol="p",
                    outcome=dict(direction="lower", objective=score, scoring_status="recorded"),
                )
                for i, score in [("a", 2.101), ("b", 1.85)]
            ]
        return rpc(op, args, **kw)

    b._rpc = wrapped

    class Provider:
        calls = 0
        reviews = 0
        proposals = 0

        async def chat(self, **kw):
            self.calls += 1
            name = kw["tools"][0]["function"]["name"]
            if name == "emit_skill":
                self.proposals += 1
                if self.proposals > 1:
                    feedback = json.loads(kw["messages"][-1]["content"])
                    assert feedback["rejection"]["passed"] is False
                    assert feedback["rejected_proposal"]["limitation"] == "Prospective test required"
                    if mode in {"incomplete", "numeric_incomplete"}:
                        return SimpleNamespace(content="", tool_calls=[], finish_reason="length", usage={})
                value = dict(
                    hypothesis="Compare recorded scores",
                    applicability="Same objective",
                    test_steps=["Test selecting parents using the explicit scoring direction"],
                    evidence_ids=["a", "b"],
                    limitation="Prospective test required",
                )
                if mode.startswith("numeric") and (self.proposals == 1 or mode == "numeric_reject"):
                    value["hypothesis"] = "Use the score 1.85 as a cutoff"
                if self.proposals > 1 and mode == "wait":
                    value["test_steps"] = []
            else:
                self.reviews += 1
                reject = mode not in {"accept", "numeric_correct"} and (self.reviews == 1 or mode == "reject")
                request = json.loads(kw["messages"][-1]["content"])
                value = dict(
                    reviews=[
                        dict(
                            statement_id=r["id"],
                            verdict="reject" if reject else "hypothesis",
                            reason="Fixture verdict",
                            evidence_ids=[],
                        )
                        for r in request["payload"]["statements"]
                    ]
                )
            return SimpleNamespace(content=json.dumps(value), tool_calls=[], finish_reason="stop", usage={})

    provider = Provider()
    if mode in {"incomplete", "numeric_incomplete"}:
        with pytest.raises(RuntimeError, match="Incomplete corrected"):
            asyncio.run(b.consolidate(provider=provider, model="fixture"))
    else:
        asyncio.run(b.consolidate(provider=provider, model="fixture"))
    expected = {
        "accept": 2,
        "reject": 4,
        "correct": 4,
        "incomplete": 3,
        "wait": 3,
        "numeric_correct": 3,
        "numeric_reject": 2,
        "numeric_incomplete": 2,
    }[mode]
    assert provider.calls == expected
    receipt = records["results"][-1]["provider_receipt"]
    if mode != "accept":
        assert receipt["initial_rejection"]["evidence_audit"]["passed"] is False
        if mode.startswith("numeric"):
            assert receipt["initial_rejection"]["evidence_audit_provider"] is None
            assert receipt["initial_rejection"]["evidence_audit"]["stage"] == "structured_policy_validation"
        else:
            assert receipt["initial_rejection"]["evidence_audit_provider"]["finish_reason"] == "stop"
        assert records["results"][0]["phase"] == "correcting_rejected_policy"
    assert bool(records["published"]) is (mode in {"accept", "correct", "numeric_correct"})
    assert records["results"][-1]["status"] == (
        "completed"
        if mode in {"accept", "correct", "numeric_correct"}
        else "failed"
        if mode in {"incomplete", "numeric_incomplete"}
        else "skipped"
    )
    if mode == "correct":
        assert receipt["evidence_audit_provider"]["finish_reason"] == "stop"
    asyncio.run(b.consolidate(provider=provider, model="fixture"))
    assert provider.calls == expected  # Claimed work is never blindly attempted again.


def test_record_cycle_saves_direction_and_only_linked_parent(tmp_path, monkeypatch):
    b, _, _ = make_backend(tmp_path)
    try:
        import opendde_harness.plugin.protein_design.core.runtime as runtime

        monkeypatch.setattr(runtime, "evaluation_protocol_id", lambda cfg: "p")
    except ModuleNotFoundError:
        import protein_memory.integrations.harness as h_mod

        monkeypatch.setattr(h_mod, "protocol_id", lambda cfg: "p")
    saved = []

    def rpc(op, args=None, **kw):
        if op == "get":
            return next((c for c in saved if c["id"] == args["id"]), None)
        if op == "remember":
            saved.append(args["case"])
            return dict(id=args["case"]["id"])
        raise AssertionError(op)

    b._rpc = rpc
    cfg = SimpleNamespace(
        target="IL6", minimize=True, objective_key="loss", design_type="minibinder", hotspots=[], fixed_residues={}
    )
    parent = dict(candidate_id="p", sequence="AAAA", objective=1.7563)
    child = dict(candidate_id="c", parent_id="p", sequence="AAAC", objective=2.0212, gate_passed=False)
    other = dict(child, candidate_id="d", parent_id="different")
    asyncio.run(b.record_cycle(task_id="t", cycle=1, config=cfg, parent=parent, candidates=[child], skill_id="s"))
    assert saved[1]["outcome"]["direction"] == "lower"
    assert saved[1]["outcome"]["parent_objective"] == 1.7563
    assert saved[1]["outcome"]["gate_passed"] is False
    with pytest.raises(ValueError, match="verified parent sequence"):
        asyncio.run(b.record_cycle(task_id="t", cycle=1, config=cfg, parent=parent, candidates=[other], skill_id="s"))
    assert len(saved) == 2

    asyncio.run(b.record_cycle(task_id="t", cycle=2, config=cfg, parent=child, candidates=[], skill_id="s"))
    assert len(saved) == 2  # Reuse as a parent preserves its original recorded lineage.
