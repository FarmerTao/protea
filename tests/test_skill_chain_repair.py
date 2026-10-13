import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from benchmarks.agent_bias_v1.run import Trial
from protein_memory.memory.design_bias import Ledger, Proposal


class BudgetedLaya:
    def __init__(self):
        self.requests = []

    def judge(self, point, state, questions):
        self.requests.append((point, state))
        if len(json.dumps(state).encode()) > 2400:
            return {"provider": "rules", "status": "judgment_error", "error_code": "context_budget_exceeded"}
        choice = "review" if point == "bias_episode_review" else "allow"
        return {
            "provider": "laya",
            "status": "completed",
            "context_complete": True,
            "answers": {"decision": {"choice": choice}},
        }


def test_real_failed_packet_reaches_generation_and_records_candidate(tmp_path):
    fixture = Path("/data/tyy/dev/protein_memory/artifacts/skill-chain-repair-20261005/failed-review.json")
    facts = json.loads(fixture.read_text())["request"]["state"]["new_pairs"]
    t = object.__new__(Trial)
    t.rows = facts
    t.skills = []
    t.active = None
    t.version_counter = 0
    t.round = 2
    t.context_hash = "ctx"
    t.identity = "isolated-test"
    t.folder = tmp_path
    t.ledger = Ledger(tmp_path / "events.sqlite3", t.identity, t.context_hash)
    t.laya = BudgetedLaya()
    t.backend = SimpleNamespace(
        target="PDL1", cdr_positions={"A": {30}}, history_prep={"mapping": {"A": [{"index": 30, "redesign": True}]}}
    )

    class Generator:
        called = False

        async def run(self, profile, prompt, **kwargs):
            self.called = True
            assert json.loads(prompt)["comparisons"] == facts  # full generator evidence not truncated
            return Proposal(
                action="propose",
                title="test",
                rationale="speculative paired trial",
                expected_result="check paired score",
                contradiction="worse",
                supporting_ids=[facts[0]["evidence_id"]],
                counterexample_ids=[],
                positions=[{"chain": "A", "position": 30, "weights": {"D": 2.0}}],
            )

    g = Generator()
    with patch.object(Trial, "compact", staticmethod(lambda x: x)):
        asyncio.run(t.dream(g, None, [x["evidence_id"] for x in facts], {}))
    assert g.called and len(t.ledger.read("skill")) == 1
    assert t.active["status"] == "candidate"
    assert all("binder_sequences" not in json.dumps(state) for _, state in t.laya.requests)


def test_structure_staging_keeps_bytes_and_cannot_fallback(tmp_path):
    from protein_memory.adapters import structure_staging

    source = tmp_path / "new-root" / "query.cif"
    source.parent.mkdir()
    source.write_bytes(b"data_test\n# same structure\n")
    allowed = tmp_path / "allowed"

    class Server:
        def recall(self, **kwargs):
            p = Path(kwargs["structure_path"])
            assert p.is_relative_to(allowed)
            assert p.read_bytes() == source.read_bytes()
            return [{"id": "unchanged-hit"}]

    client = structure_staging.StagedStructureStore(Server(), allowed, tmp_path / "receipts.jsonl")
    assert client.recall(mode="structure", structure_path=str(source)) == [{"id": "unchanged-hit"}]
    receipt = json.loads((tmp_path / "receipts.jsonl").read_text().splitlines()[-1])
    assert receipt["source_path"] == str(source.resolve())
    assert receipt["sha256"]
    Path(receipt["staged_path"]).write_bytes(b"corrupt")
    import pytest

    with pytest.raises(ValueError):
        client.recall(mode="structure", structure_path=str(source))


def test_review_error_never_becomes_hold_or_permission(tmp_path):
    t = object.__new__(Trial)
    t.folder = tmp_path
    t.round = 2
    t.ledger = Ledger(tmp_path / "e.db", "i", "c")

    class Broken:
        def judge(self, *args):
            return {
                "provider": "rules",
                "status": "judgment_error",
                "http_status": 422,
                "error_code": "context_budget_exceeded",
            }

    t.laya = Broken()
    import pytest

    with pytest.raises(RuntimeError, match="context_budget_exceeded"):
        asyncio.run(
            t.judge(
                "bias_episode_review",
                {"new_pairs": [], "completed": 0, "existing_versions": 0},
                {"review": "review", "hold": "hold", "uncertain": "uncertain"},
            )
        )
    assert not t.ledger.read("skill")


def test_candidate_claim_chunks_all_must_agree():
    from protein_memory.memory.bias_review import combine, packets

    state = {
        "same_context": True,
        "positions": [],
        "rationale": "条件不确定。" * 250,
        "expected_result": "test within budget",
    }
    chunks = packets("bias_candidate_trial", state)
    rebuilt = "".join(v["claim"] for v, _ in chunks if v["claim_field"] == "rationale")
    assert rebuilt == state["rationale"]
    assert combine("bias_candidate_trial", ["allow", "uncertain"]) == "uncertain"
    assert combine("bias_candidate_trial", ["allow", "reject"]) == "reject"
    assert combine("bias_episode_review", ["hold", "review"]) == "review"


def test_pair_summary_keeps_failures_and_evidence_mapping():
    from protein_memory.memory.bias_review import packets

    facts = [
        {
            "evidence_id": "raw:1",
            "pair_id": "p",
            "label": "baseline",
            "status": "completed",
            "pair_iptm": 0.2,
            "binder_sequences": {"A": "AAA"},
            "original_antigen_admission": {"admitted": False, "reason": "clash"},
        },
        {"evidence_id": "raw:2", "pair_id": "p", "label": "candidate", "status": "failed", "failure_stage": "refold"},
    ]
    view, source = packets("bias_episode_review", {"new_pairs": facts, "completed": 1, "existing_versions": 0})[0]
    assert view["same_sequence"] is None
    assert [x["status"] for x in view["outcomes"]] == ["completed", "failed"]
    assert view["outcomes"][0]["admitted"] is False
    assert set(source["evidence_ids"].values()) == {"raw:1", "raw:2"}


def test_uncertain_review_is_not_reported_as_hold(tmp_path):
    t = object.__new__(Trial)
    t.folder = tmp_path
    t.round = 2
    t.rows = []
    t.skills = []
    t.ledger = Ledger(tmp_path / "u.db", "i", "c")

    async def uncertain(*args):
        return "uncertain"

    t.judge = uncertain
    asyncio.run(t.dream(None, None, [], {}))
    assert t.ledger.read("dream")[-1]["status"] == "uncertain"
