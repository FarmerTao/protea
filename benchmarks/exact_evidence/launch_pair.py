"""One locked pair admission; independent Agent scopes, unchanged serial Fold queue."""

import fcntl
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time
import uuid
from pathlib import Path

from opendde_harness.config.opendde_harness import load_opendde_harness_config
from opendde_harness.plugin.protein_design.core.contracts import TaskSnapshot, TaskState, WorkflowConfig
from opendde_harness.plugin.protein_design.core.detached import TaskFileStore

sys.path.insert(0, "/home/zkln/.opendde_harness/protea/dream-matched-20260929/release")
from launch_resources import check

b = Path.home() / ".opendde_harness"
repo = Path("/data/tyy/dev/protein_memory")
root = b / "protea/exact-evidence-20260929"
def read(p):
    return json.loads(Path(p).read_text())
def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def main():
    with (b / "protea/.experiment-launch.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert not root.exists(), "Pair attempt already reserved; never relaunch"
        active = [
            p.parent.name
            for p in (b / "protein_design").glob("*/snapshot.json")
            if read(p).get("status") in {"pending", "queued", "running", "starting"}
        ]
        assert not active, "Unexpected active experiment"
        old = read(b / "protea/procedural-live-20260929/registration.json")
        for p, h in old["sources"].items():
            assert sha(p) == h, "Source changed"
        basecfg = read(b / "protea/procedural-live-20260929/run/config.json")
        resources = check(basecfg)
        from opendde_harness.plugin.protein_design.servers import local_service as ls

        state = ls.read_state()
        health = ls.service_health(state["url"], basecfg["plugins"]["config"]["protein-design"]["compute_token"])
        assert health and health["workers"]["queue"] == {"max_concurrent": 1, "running": 0, "queued": 0}
        source = read(b / "protea/dream-matched-20260929/registration.json")
        wf = read(b / "protein_design" / source["source_task"] / "workflow.json")
        wf.update(
            cycles=10, candidates_per_cycle=1, cycle_retry_limit=0, skip_failed_cycles=False, post_filter_enabled=False
        )
        wf.setdefault("metadata", {}).pop("task_id", None)
        workflow = WorkflowConfig.model_validate(wf)
        assert workflow.seed == 42 and workflow.fold_options["seeds"] == [973520]
        runner = repo / "benchmarks/exact_evidence/live_run.py"
        root.mkdir()
        prepared = []
        store = TaskFileStore()
        for arm in ("legacy", "exact"):
            identity = "protea-exact-evidence-20260929-" + arm
            task = uuid.uuid5(uuid.NAMESPACE_URL, identity).hex
            assert not (b / "protein_design" / task).exists()
            with sqlite3.connect(Path(old["database"]).resolve().as_uri() + "?mode=ro", uri=True) as db:
                assert not any(
                    json.loads(s)[-1] == identity for (s,) in db.execute("SELECT DISTINCT scope FROM memories")
                )
            out = root / arm
            out.mkdir()
            cfg = json.loads(json.dumps(basecfg))
            cfg["memory"]["agentId"] = identity
            cfg["memory"].pop("agent_id", None)
            private = out / "config.json"
            with os.fdopen(os.open(private, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                json.dump(cfg, f)
            parsed = load_opendde_harness_config(private)
            assert parsed.memory.agent_id == identity and str(parsed.agents.defaults.model) == old["model"]
            sources = {
                **old["sources"],
                str(runner): sha(runner),
                str(Path(__file__).resolve()): sha(__file__),
                str(repo / "src/protein_memory/adapters/exact_evidence.py"): sha(
                    repo / "src/protein_memory/adapters/exact_evidence.py"
                ),
                str(repo / "benchmarks/exact_evidence/PROTOCOL.md"): sha(
                    repo / "benchmarks/exact_evidence/PROTOCOL.md"
                ),
            }
            plan = {
                **old,
                "task_id": task,
                "identity": identity,
                "condition": arm,
                "sources": sources,
                "created_at": time.time(),
                "cycles": 10,
                "max_folds": 11,
                "new_candidate_budget": 10,
                "maximum_physical_folds": 11,
                "dream_cutoffs": [],
                "parallel_agents": 2,
                "fold_concurrency": 1,
                "resources": resources,
                "resource_check": resources,
                "window": None,
            }
            reg = out / "registration.json"
            reg.write_text(json.dumps(plan, indent=2))
            prepared.append((task, identity, out, private, reg))
        launches = []
        for task, identity, out, private, reg in prepared:
            try:
                store.create(
                    task,
                    workflow,
                    TaskSnapshot(task_id=task, status=TaskState.QUEUED, target=workflow.target, total_cycles=10),
                )
                env = dict(os.environ)
                env["PYTHONPATH"] = str(repo / "src") + ":" + str(repo / "integrations/opendde/procedural")
                command = [
                    str(b / "protea/venv/bin/python"),
                    "-u",
                    str(runner),
                    "--task-id",
                    task,
                    "--task-root",
                    str(b / "protein_design"),
                    "--config",
                    str(private),
                    "--output",
                    str(out / "results"),
                    "--registration",
                    str(reg),
                ]
                with (b / "protein_design" / task / "worker.log").open("ab") as log:
                    p = subprocess.Popen(
                        command,
                        env=env,
                        cwd=str(repo),
                        stdout=log,
                        stderr=log,
                        stdin=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                launches.append(
                    {
                        "task_id": task,
                        "identity": identity,
                        "pid": p.pid,
                        "directory": str(out),
                        "status": "spawned_unverified",
                    }
                )
                (root / "launch-results.json").write_text(json.dumps(launches, indent=2))
                store.write_pid(task, p.pid)
            except BaseException as exc:
                # Keep any already spawned PID; never replace a failed arm.
                if not any(x["task_id"] == task for x in launches):
                    if (b / "protein_design" / task / "snapshot.json").exists():
                        snap = store.read_snapshot(task)
                        snap.status = TaskState.FAILED
                        snap.error = "Launch failed: " + type(exc).__name__
                        store.write_snapshot(snap)
                (out / "launch-failure.json").write_text(
                    json.dumps({"error_type": type(exc).__name__, "task_id": task, "time": time.time()})
                )
                raise
        print(json.dumps(launches))


if __name__ == "__main__":
    main()
