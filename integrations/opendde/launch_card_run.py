"""Launch one pre-registered ten-step experiment on the existing Harness host."""

import argparse
import copy
import fcntl
import hashlib
import json
import os
import sqlite3
import subprocess
import time
import uuid
from pathlib import Path

from opendde_harness.config.opendde_harness import load_opendde_harness_config
from opendde_harness.plugin.protein_design.core.contracts import TaskSnapshot, TaskState, WorkflowConfig
from opendde_harness.plugin.protein_design.core.detached import TaskFileStore


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def select_slot(plan, slot, task_root):
    slots = plan["runs"]
    if not 0 <= slot < len(slots):
        raise ValueError("Unregistered slot")
    if len({r["identity"] for r in slots}) != len(slots) or len({r["directory"] for r in slots}) != len(slots):
        raise ValueError("Each run needs an independent identity and directory")
    for row in slots[:slot]:
        previous = Path(row["directory"])
        manifest = read(previous / "manifest.json")
        state = read(task_root / manifest["task_id"] / "snapshot.json")
        if state["status"] not in {"completed", "failed", "cancelled"} or not (previous / "audit.json").exists():
            raise ValueError("Earlier registered runs must be terminal and audited, including failures")
    if Path(slots[slot]["directory"]).exists():
        raise ValueError("Run already reserved; do not silently restart or resample")
    for path in task_root.glob("*/snapshot.json"):
        if read(path).get("status") in {"queued", "pending", "running", "starting"}:
            raise ValueError("Another experiment is active")
    return slots[slot]


def configure(source_workflow, source_config, identity):
    workflow, config = copy.deepcopy(source_workflow), copy.deepcopy(source_config)
    workflow.update(
        cycles=10, candidates_per_cycle=1, cycle_retry_limit=0, skip_failed_cycles=False, post_filter_enabled=False
    )
    workflow.setdefault("metadata", {}).pop("task_id", None)
    config.setdefault("memory", {}).update(agentId=identity, backend="protea")
    config["memory"].pop("agent_id", None)
    config["plugins"]["config"]["protea"]["evolution"].update(
        enabled=True, dream_enabled=False, feedback_style="facts-only"
    )
    return workflow, config


def launch(plan_path, slot, base):
    plan = read(plan_path)
    task_root = base / "protein_design"
    with (base / "protea/.experiment-launch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        row = select_slot(plan, slot, task_root)
        source_workflow = task_root / plan["source_task"] / "workflow.json"
        if digest(source_workflow) != plan["source_workflow_sha256"]:
            raise ValueError("Source workflow changed after registration")
        runner = Path(plan["runner"])
        sources = {str(runner): plan["runner_sha256"], **plan["source_sha256"]}
        if any(digest(Path(path)) != expected for path, expected in sources.items()):
            raise ValueError("Source code changed after registration")
        card = read(Path(row["card_path"])) if row.get("card_path") else None
        if card is not None and hashlib.sha256(card["content"].encode()).hexdigest() != card.get("content_sha256"):
            raise ValueError("Card content hash mismatch")
        if (card["content_sha256"] if card else None) != row.get("card_sha256"):
            raise ValueError("Unregistered treatment card")
        database = base / "protea/memory/protein/evidence.sqlite3"
        with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as db:
            if any(
                json.loads(scope)[-1] == row["identity"]
                for (scope,) in db.execute("SELECT DISTINCT scope FROM memories")
            ):
                raise ValueError("Memory identity is not fresh")
        values, config = configure(read(source_workflow), read(Path(plan["private_config_source"])), row["identity"])
        workflow = WorkflowConfig.model_validate(values)
        directory = Path(row["directory"])
        directory.mkdir(parents=True, exist_ok=False)
        private = directory / "config.json"
        with os.fdopen(os.open(private, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as stream:
            json.dump(config, stream)
        parsed = load_opendde_harness_config(private)
        if parsed.memory.agent_id != row["identity"] or str(parsed.agents.defaults.model) != plan["model"]:
            raise ValueError("Parsed identity or model differs from registration")
        if card:
            (directory / "frozen_card.json").write_text(json.dumps(card, indent=2) + "\n")
        identifier = uuid.uuid4().hex
        store = TaskFileStore(task_root)
        snapshot = TaskSnapshot(task_id=identifier, status=TaskState.QUEUED, target=workflow.target, total_cycles=10)
        root = store.create(identifier, workflow, snapshot)
        archive = directory / "code_snapshot"
        archive.mkdir()
        for index, path in enumerate(sources):
            (archive / f"{index:02d}-{Path(path).name}").write_bytes(Path(path).read_bytes())
        (directory / "registration.json").write_bytes(plan_path.read_bytes())
        manifest = {
            "task_id": identifier,
            "expected_agent_id": row["identity"],
            "condition": row["condition"],
            "registered_slot": slot,
            "registered_pair": row["pair"],
            "registration_sha256": digest(plan_path),
            "created_at": time.time(),
            "card_sha256": row.get("card_sha256"),
            "model": plan["model"],
            "workflow_sha256": digest(root / "workflow.json"),
            "runner_sha256": plan["runner_sha256"],
            "source_sha256": plan["source_sha256"],
            "fold_seed": workflow.fold_options.get("seeds"),
            "parent_sampler_seed": workflow.seed,
            "new_candidates": 10,
            "initial_fold_separate": True,
            "maximum_physical_folds": 11,
            "runtime_code_changes": False,
            "production_card_publication": False,
        }
        (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        command = [
            str(base / "protea/venv/bin/python"),
            "-u",
            str(runner),
            "--task-id",
            identifier,
            "--task-root",
            str(task_root),
            "--config",
            str(private),
            "--output",
            str(directory / "results"),
        ]
        if card:
            command += ["--card", str(directory / "frozen_card.json")]
        try:
            with (root / "worker.log").open("ab", buffering=0) as log:
                process = subprocess.Popen(
                    command,
                    cwd=plan["harness_repo"],
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                    close_fds=True,
                )
        except Exception:
            store.write_snapshot(
                snapshot.model_copy(update={"status": TaskState.FAILED, "error": "worker spawn failed"})
            )
            raise
        store.write_pid(identifier, process.pid)
        return {
            "task_id": identifier,
            "pid": process.pid,
            "directory": str(directory),
            "identity": row["identity"],
            "status": "spawned_not_yet_verified",
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registration", type=Path, required=True)
    parser.add_argument("--slot", type=int, required=True)
    parser.add_argument("--base", type=Path, default=Path.home() / ".opendde_harness")
    args = parser.parse_args()
    try:
        result = launch(args.registration, args.slot, args.base)
    except Exception as exc:
        # Private model configuration errors can include credential values.
        print(
            json.dumps(
                {"launched": False, "error_type": type(exc).__name__, "action": "inspect state; no automatic retry"}
            )
        )
        raise SystemExit(1) from None
    print(json.dumps(result))
