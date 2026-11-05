import asyncio
from types import SimpleNamespace

import pytest

from protein_memory.integrations.harness import HarnessBackend
from protein_memory.memory.mv2_dream import execute
from tests.test_mv2_dream import Agent, rpc, service  # noqa: F401


def test_harness_records_and_dream_reads_only_mv2(service, tmp_path):  # noqa: F811
    pytest.importorskip("opendde_harness.plugin.protein_design.core.runtime")  # host-owned protocol identity
    from unittest.mock import patch

    from protein_memory.integrations.harness import protocol_id
    from protein_memory.server import LocalService
    from tests import test_mv2_dream

    cfg = _config(cycles=30, metadata={})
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
    rows = [_record("seed", None, 2.0, -1), _record("child", "seed", 1.9, 0), _record("failed", "child", None, 1)]
    with patch("sqlite3.connect", side_effect=AssertionError("SQLite forbidden")):
        asyncio.run(backend.record_trajectory(task_id="task", config=cfg, records=rows))
        asyncio.run(backend.record_trajectory(task_id="task", config=cfg, records=rows))
        tree = rpc(service, "trajectory_tree", {"session_id": "task"})["tree"]
        assert len(tree["nodes"]) == 2
        assert tree["nodes"][1]["parent_id"] == "a1"
        assert tree["nodes"][1]["status"] == "failed"
        assert tree["protocol"] == protocol_id(cfg)
        result = asyncio.run(
            backend.checkpoint_distillation(
                task_id="task", cycle=4, config=cfg, task_dir=tmp_path, snapshot=SimpleNamespace()
            )
        )
        assert result["status"] == "queued"
        claim = rpc(service, "dream_claim", {"request_id": "test-claim"})
        done = rpc(service, "dream_finish", {"job_id": result["job_id"], "outcome": execute(claim, Agent())})
        assert done["status"] == "completed"
        assert rpc(service, "dream_verify", {"job_id": result["job_id"]})["ok"]
        with pytest.raises(ValueError, match="count mismatch"):
            rpc(service, "trajectory_submit", {"session_id": "task", "expected_steps": 3})
        changed = [*rows[:2], dict(rows[2], parent_id="missing")]
        with pytest.raises(ValueError, match="parent"):
            asyncio.run(backend.record_trajectory(task_id="task", config=cfg, records=changed))
    assert not (tmp_path / "search_history.json").exists()
    root = service.root if hasattr(service, "root") else service.archive.root
    service.close()
    again = LocalService(
        root, project="project", user_id="u", agent_id="a", embedder=test_mv2_dream.Fixture(), artifact_roots=[tmp_path]
    )
    try:
        with patch("sqlite3.connect", side_effect=AssertionError("SQLite forbidden")):
            assert rpc(again, "trajectory_tree", {"session_id": "task"})["tree"] == tree
    finally:
        again.close()


def _config(**overrides):
    values = {
        "target": "fixture-target",
        "objective_key": "loss",
        "minimize": True,
        "fold_backend": "opendde",
        "fold_options": {"seeds": [1], "use_msa": False},
        "design_type": "antibody",
        "target_chain_ids": ["A"],
        "binder_chains": {"D": "EVQL"},
        "target_chains": {"A": {"sequence": "MKTA"}},
        "cycles": 2,
        "quality_check_enabled": True,
        "quality_check_threshold": 0.5,
        "seed": 42,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _record(candidate_id, parent_id, objective, cycle, **extra):
    record = {
        "candidate_id": candidate_id,
        "parent_id": parent_id,
        "objective": objective,
        "cycle": cycle,
        "sequence": "EVQLAA",
        "metrics": {"loss": objective},
        "skill_id": "cdr-point-mutation",
        "mutations": [{"chain_id": "D", "position": 3, "from_aa": "A", "to_aa": "S"}],
        "gate_passed": True,
        "gate_reason": "cdr_contact_fraction_passed",
        "population_action": "retained",
    }
    record.update(extra)
    return record


def test_full_30_cycle_budget_keeps_all_240_nodes(service, tmp_path):  # noqa: F811
    pytest.importorskip("opendde_harness.plugin.protein_design.core.runtime")  # host-owned protocol identity
    cfg = _config(cycles=30, metadata={})
    token = tmp_path / "token"
    token.write_text("x" * 48)
    backend = HarnessBackend(
        SimpleNamespace(
            config=dict(project_id="project", base_url="http://127.0.0.1:18815", token_file=str(token)),
            services=SimpleNamespace(user_id="u", agent_id="a"),
        )
    )
    backend._rpc = lambda op, args=None, **kw: rpc(service, op, args)
    rows = [_record("seed", None, 2.0, -1, sequence="A" * 125)]
    rows += [
        _record(f"c{i:04d}", "seed", 1.9, i // 8, sequence="A" * 124 + "G", structure_path="/long/path/" * 40)
        for i in range(240)
    ]
    asyncio.run(backend.record_trajectory(task_id="full", config=cfg, records=rows))
    tree = rpc(service, "trajectory_tree", {"session_id": "full"})["tree"]
    assert len(tree["nodes"]) == 240
    assert rpc(service, "trajectory_submit", {"session_id": "full", "expected_steps": 240})["status"] == "queued"
    assert service.trajectory.steps("full")[0]["observation"]["structure_path"] == "/long/path/" * 40
