import copy

from protein_memory.experiment_manifest import build_manifest


def test_isolated_arms_pair_but_model_or_budget_changes_do_not(tmp_path):
    (tmp_path / "source.py").write_text("version = 1")
    config = {
        "design": {
            "output_path": "/one",
            "n_cycles": 3,
            "memory": {"enabled": False, "task_id": "a", "retrieval_limit": 5},
        },
        "llm": {"model_name": "m", "api_key": "do-not-export"},
        "fold": {"model": "f"},
        "target": {"name": "T"},
        "initial_binders": [{"sequence": "AAAA"}],
    }

    def manifest(cfg, arm):
        return build_manifest(
            cfg,
            host_source=tmp_path,
            memory_source=tmp_path,
            arm=arm,
            run_id=arm,
            seed=42,
            family="family",
            split="dev",
        )

    baseline = manifest(config, "none")
    changed = copy.deepcopy(config)
    changed["design"]["output_path"] = "/two"
    changed["design"]["memory"].update(enabled=True, task_id="b")
    memory = manifest(changed, "dual")
    for field in ("agent_digest", "tool_digest", "initial_state_digest"):
        assert memory[field] == baseline[field]
    assert "do-not-export" not in str(memory)
    changed["design"]["n_cycles"] = 6
    assert manifest(changed, "dual")["agent_digest"] != baseline["agent_digest"]
    changed = copy.deepcopy(config)
    changed["fold"]["model"] = "other"
    assert manifest(changed, "dual")["tool_digest"] != baseline["tool_digest"]
    changed = copy.deepcopy(config)
    changed["llm"]["model_name"] = "other"
    assert manifest(changed, "dual")["agent_digest"] != baseline["agent_digest"]
