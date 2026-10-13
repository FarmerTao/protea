"""Launch guards and private-config isolation; no process or model is launched."""

import copy
import importlib.util
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("opendde_harness")
spec = importlib.util.spec_from_file_location(
    "launch_card_run", Path(__file__).parents[1] / "integrations/opendde/launch_card_run.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def config():
    return {
        "private_value": "sentinel-only",
        "memory": {"agent_id": "old"},
        "plugins": {
            "config": {"protea": {"evolution": {"enabled": False, "dream_enabled": True, "feedback_style": "old"}}}
        },
    }


def plan(tmp):
    return {
        "runs": [
            {
                "identity": f"identity-{i}",
                "directory": str(tmp / f"run-{i}"),
                "pair": i // 2,
                "condition": c,
                "card_path": None,
                "card_sha256": None,
            }
            for i, c in enumerate(["A", "B"])
        ]
    }


def test_configuration_preserves_inputs_and_private_provider_settings():
    source, private = {"cycles": 20, "seed": 42, "metadata": {"task_id": "old", "other": 1}}, config()
    before = copy.deepcopy((source, private))
    workflow, prepared = module.configure(source, private, "fresh")
    assert (source, private) == before
    assert workflow["cycles"] == 10 and workflow["candidates_per_cycle"] == 1 and workflow["seed"] == 42
    assert workflow["metadata"] == {"other": 1}
    assert prepared["private_value"] == private["private_value"]
    assert prepared["memory"] == {"agentId": "fresh", "backend": "protea"}
    assert prepared["plugins"]["config"]["protea"]["evolution"] == {
        "enabled": True,
        "dream_enabled": False,
        "feedback_style": "facts-only",
    }


def test_active_task_and_reserved_directory_prevent_duplicate_launch(tmp_path):
    value, tasks = plan(tmp_path), tmp_path / "tasks"
    write(tasks / "active/snapshot.json", {"status": "running"})
    with pytest.raises(ValueError, match="active"):
        module.select_slot(value, 0, tasks)
    write(tasks / "active/snapshot.json", {"status": "completed"})
    Path(value["runs"][0]["directory"]).mkdir()
    with pytest.raises(ValueError, match="reserved"):
        module.select_slot(value, 0, tasks)


@pytest.mark.parametrize("terminal", ["completed", "failed"])
def test_fixed_order_requires_prior_audit_and_keeps_failures(tmp_path, terminal):
    value, tasks = plan(tmp_path), tmp_path / "tasks"
    first = Path(value["runs"][0]["directory"])
    write(first / "manifest.json", {"task_id": "first"})
    write(tasks / "first/snapshot.json", {"status": terminal})
    with pytest.raises(ValueError, match="audited"):
        module.select_slot(value, 1, tasks)
    write(first / "audit.json", {"status": terminal})
    assert module.select_slot(value, 1, tasks) == value["runs"][1]


def test_registered_identities_are_unique(tmp_path):
    value = plan(tmp_path)
    value["runs"][1]["identity"] = value["runs"][0]["identity"]
    with pytest.raises(ValueError, match="independent"):
        module.select_slot(value, 0, tmp_path / "tasks")


def launch_fixture(tmp, monkeypatch, *, spawn_failure=False):
    base = tmp / "base"
    (base / "protea/memory/protein").mkdir(parents=True)
    with sqlite3.connect(base / "protea/memory/protein/evidence.sqlite3") as db:
        db.execute("CREATE TABLE memories(scope TEXT)")
    source = base / "protein_design/source/workflow.json"
    write(source, {"cycles": 10})
    private = base / "private-source.json"
    write(private, config())
    runner = tmp / "runner.py"
    runner.write_text("# synthetic fixture, never executed\n")
    value = plan(tmp)
    value.update(
        source_task="source",
        source_workflow_sha256=module.digest(source),
        runner=str(runner),
        runner_sha256=module.digest(runner),
        source_sha256={},
        private_config_source=str(private),
        model="fixture-model",
        harness_repo=str(tmp),
    )
    registration = tmp / "registration.json"
    write(registration, value)
    monkeypatch.setattr(
        module.WorkflowConfig,
        "model_validate",
        lambda x: SimpleNamespace(target="fixture-target", fold_options={"seeds": [42]}, seed=42),
    )
    monkeypatch.setattr(
        module,
        "load_opendde_harness_config",
        lambda p: SimpleNamespace(
            memory=SimpleNamespace(agent_id=json.loads(p.read_text())["memory"]["agentId"]),
            agents=SimpleNamespace(defaults=SimpleNamespace(model="fixture-model")),
        ),
    )
    calls = []

    class Store:
        def __init__(self, root):
            self.root = root

        def create(self, ident, workflow, snapshot):
            root = self.root / ident
            write(root / "workflow.json", {"cycles": 10})
            write(root / "snapshot.json", snapshot.model_dump(mode="json"))
            return root

        def write_pid(self, ident, pid):
            (self.root / ident / "worker.pid").write_text(str(pid))

        def write_snapshot(self, snapshot):
            write(self.root / snapshot.task_id / "snapshot.json", snapshot.model_dump(mode="json"))

    def spawn(command, **kwargs):
        calls.append(command)
        if spawn_failure:
            raise OSError("synthetic spawn failure")
        return SimpleNamespace(pid=123)

    monkeypatch.setattr(module, "TaskFileStore", Store)
    monkeypatch.setattr(module.subprocess, "Popen", spawn)
    return registration, base, value, calls


def test_launch_records_manifest_and_private_file_mode_without_exposing_config(tmp_path, monkeypatch):
    registration, base, value, calls = launch_fixture(tmp_path, monkeypatch)
    result = module.launch(registration, 0, base)
    directory = Path(value["runs"][0]["directory"])
    assert len(calls) == 1 and result["status"] == "spawned_not_yet_verified"
    assert (directory / "config.json").stat().st_mode & 0o777 == 0o600
    manifest = json.loads((directory / "manifest.json").read_text())
    assert manifest["new_candidates"] == 10 and manifest["maximum_physical_folds"] == 11
    assert "sentinel-only" not in json.dumps(manifest) + json.dumps(result)
    assert manifest["registration_sha256"] == module.digest(registration)


def test_spawn_failure_preserves_failed_snapshot_and_reserved_run(tmp_path, monkeypatch):
    registration, base, value, calls = launch_fixture(tmp_path, monkeypatch, spawn_failure=True)
    with pytest.raises(OSError):
        module.launch(registration, 0, base)
    directory = Path(value["runs"][0]["directory"])
    manifest = json.loads((directory / "manifest.json").read_text())
    assert (
        json.loads((base / "protein_design" / manifest["task_id"] / "snapshot.json").read_text())["status"] == "failed"
    )
    with pytest.raises(ValueError, match="reserved"):
        module.launch(registration, 0, base)
    assert len(calls) == 1
