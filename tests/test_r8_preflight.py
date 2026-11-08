"""R8 Pre-flight Checklist: 4 mandatory gate tests before launching a live campaign."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from types import SimpleNamespace

import pytest

from protea.integrations.harness import HarnessBackend, normalize_harness_candidate
from protea.memory.mv2_dream import execute
from protea.memory.structured_skills import (
    build_evidence_summary,
    render,
    verify_skill_semantics,
)
from protea.memory.trajectory_dream import NativeAgent, evidence_facts
from protea.memory.watchdog import StallWatchdog
from tests.test_mv2_dream import Agent, rpc, service, tree  # noqa: F401


def test_1_harness_candidate_ingestion_contract():
    """Gate 1 (Anti-R6): Nested Harness Candidate JSON parses parent_id, gate, direction, and objective."""
    nested = {
        "cycle": 3,
        "skill_id": "cdr3-loop-repack",
        "candidate": {
            "id": "cand_15",
            "sequence": "EVQLVESGGGLVQPGGSLRLSCAASGFTFS",
            "structure_path": "/tmp/cand_15.pdb",
            "mutations": [{"chain_id": "H", "position": 42, "from_aa": "A", "to_aa": "V"}],
        },
        "lineage": {"parent_id": "cand_12", "root_id": "seed_0"},
        "evaluation": {"metrics": {"loss": 1.842, "iptm": 0.78}},
        "gate": {"passed": False, "reason": "cdr_contact_fraction_below_threshold"},
    }
    norm = normalize_harness_candidate(nested, objective_key="loss", minimize=True)
    assert norm["candidate_id"] == "cand_15"
    assert norm["parent_id"] == "cand_12"
    assert norm["objective"] == 1.842
    assert norm["direction"] == "lower"
    assert norm["gate_passed"] is False
    assert norm["gate_reason"] == "cdr_contact_fraction_below_threshold"
    assert norm["mutations"][0]["position"] == 42

    with pytest.raises(ValueError, match="SchemaError"):
        normalize_harness_candidate({"lineage": {"parent_id": "cand_12"}})


def test_2_dream_reverse_polarity_and_overstatement_blocked():
    """Gate 2 (Anti-R5): Block reverse-polarity improvement claims on worse/failed records, allow residue IDs."""
    t = tree()
    t["initial_utility"] = 2.50  # root
    # Node 'a' is better than root (2.02 < 2.50) but worse than parent if parent is 'b' (1.75)
    t["nodes"] = [
        dict(
            id="cand_12",
            parent_id="root",
            status="completed",
            utility=1.7563,
            cost=1.0,
            observation=dict(sequence="AAAA", gate_passed=True),
            action={},
        ),
        dict(
            id="cand_15",
            parent_id="cand_12",
            status="completed",
            utility=2.0212,
            cost=1.0,
            observation=dict(sequence="AACC", gate_passed=False, gate_reason="contact_gate_failed"),
            action={},
        ),
    ]
    facts = evidence_facts([t])
    ref = "run@c4:cand_15"
    summary = build_evidence_summary([ref], facts)
    assert summary["vs_parent"]["worse"] == 1
    assert summary["vs_root"]["better"] == 1
    assert summary["gate_status"]["not_passed"] == 1
    assert summary["edit_isolation"] == "joint_edits_only"
    assert summary["counterexample_ids"] == [ref]

    # 1. Poisoned reverse-polarity claim ("improved on paper") -> facts_accurate = False
    bad_polarity = verify_skill_semantics(
        ["Candidate improved on paper despite failing the contact gate"], [ref], facts
    )
    assert bad_polarity["facts_accurate"] is False
    assert bad_polarity["publication_status"] == "rejected"

    # 2. Overstated hard ban on joint edits -> inference_not_overstated = False
    bad_overstate = verify_skill_semantics(["Mutations at position 3 and 4 are strictly forbidden"], [ref], facts)
    assert bad_overstate["inference_not_overstated"] is False
    assert bad_overstate["publication_status"] == "rejected"

    # 3. Honest observation + residue positions (42, 58) without decimal score rewrite -> passes!
    good_proposal = dict(
        id="isolate-joint-edits",
        hypothesis="Test single-site mutations at Res 3 and Res 4 separately",
        applicability="When joint mutations degrade loss vs direct parent",
        observation_prose="Joint mutations at positions 3 and 4 remained better than root but worsened loss vs parent and did not pass gate",
        test_steps=["Split joint edits and test position 3 and position 4 individually"],
        evidence_ids=[ref],
        limitation="Joint edit only; single-site effect is unvalidated",
    )
    rendered = render(good_proposal, facts)
    assert "Res 3" in rendered["title"]


def test_3_stall_watchdog_dumps_exact_stack(tmp_path):
    """Capture the exact blocking line without discarding completed work."""
    with StallWatchdog(
        tmp_path,
        stage="STAGE_1_CTX_PREP",
        timeout=0.15,
        flight_info={"request_id": "req-42", "phase": "context_prep"},
    ) as monitor:
        time.sleep(0.5)

    assert monitor._stalled_dir.is_dir()
    stacks = (monitor._stalled_dir / "python_stacks.txt").read_text()
    inflight = json.loads((monitor._stalled_dir / "inflight.json").read_text())
    assert "test_3_stall_watchdog_dumps_exact_stack" in stacks
    assert "time.sleep(0.5)" in stacks
    assert inflight["flight_info"]["request_id"] == "req-42"


def test_4a_native_agent_initializes_without_deadlock(tmp_path, host_stub, monkeypatch):
    """Gate 4a: the first provider call acquires no lock twice (regression: R7 stall)."""
    receipt_file = tmp_path / "provider.jsonl"
    agent = NativeAgent(receipt_file, max_calls=5)
    agent.runtime_config = str(tmp_path / "dummy.yaml")

    class FakeProvider:
        async def chat(self, **kwargs):
            return SimpleNamespace(
                model="mock-dream",
                content='{"decision": "dream", "reason": "smoke"}',
                tool_calls=[],
                finish_reason="stop",
                truncated=False,
                usage={"total_tokens": 12},
            )

    helpers = sys.modules["opendde_harness.cli._helpers"]
    monkeypatch.setattr(
        helpers,
        "load_runtime_config",
        lambda p, _: SimpleNamespace(agents=SimpleNamespace(defaults=SimpleNamespace(model="m"))),
    )
    monkeypatch.setattr(helpers, "make_provider", lambda r: FakeProvider())

    with StallWatchdog(tmp_path, stage="NATIVE_AGENT_INIT", timeout=2.0):
        res = agent.ask("dream_trigger", {"hello": "world"}, {"decision": "str", "reason": "str"})
    assert res["decision"] == "dream"
    agent.loop.close()


def test_4b_checkpoint_smoke_loop(service, tmp_path):  # noqa: F811
    """Gate 4b: trajectory -> checkpoint -> Dream -> published skill, using the real host identity."""
    # The host owns Harness evaluator identity, so this test needs the real package.
    pytest.importorskip("opendde_harness.plugin.protein_design.core.runtime")
    token = tmp_path / "token"
    token.write_text("x" * 48)
    backend = HarnessBackend(
        SimpleNamespace(
            config=dict(
                project_id="project",
                base_url="http://127.0.0.1:18815",
                token_file=str(token),
                evolution={"enabled": True, "min_new_steps": 2},
            ),
            services=SimpleNamespace(user_id="u", agent_id="a"),
        )
    )
    backend._rpc = lambda op, args=None, **kw: rpc(service, op, args)
    cfg = SimpleNamespace(
        target="IL6",
        objective_key="loss",
        minimize=True,
        fold_backend="opendde",
        fold_options={"seeds": [1]},
        quality_check_enabled=True,
        quality_check_threshold=0.5,
        seed=42,
        design_type="antibody",
        cycles=2,
        metadata={},
    )
    records = [
        {"candidate_id": "seed", "parent_id": None, "objective": 2.0, "cycle": -1, "sequence": "EVQLAA"},
        {
            "candidate_id": "c1",
            "parent_id": "seed",
            "objective": 1.8,
            "cycle": 0,
            "sequence": "EVQLAS",
            "gate_passed": True,
        },
        {
            "candidate_id": "c2",
            "parent_id": "seed",
            "objective": 2.2,
            "cycle": 0,
            "sequence": "EVQLAD",
            "gate_passed": False,
        },
    ]
    asyncio.run(backend.record_trajectory(task_id="smoke", config=cfg, records=records))
    cp = asyncio.run(
        backend.checkpoint_distillation(
            task_id="smoke", cycle=0, config=cfg, task_dir=tmp_path, snapshot=SimpleNamespace(task_id="smoke", cycle=0)
        )
    )
    assert cp["status"] == "queued"
    claim = rpc(service, "dream_claim", {"request_id": "smoke-claim"})
    done = rpc(service, "dream_finish", {"job_id": cp["job_id"], "outcome": execute(claim, Agent())})
    assert done["status"] == "completed"
    skills = service.extracted.records("agent", memory_type="agent_skill", protocol=claim["job"]["protocol"])
    assert len(skills) == 1 and skills[0]["data"]["status"] == "advisory"
