"""Fixed-budget experiment with an explicitly frozen, target-local history pool.

The existing launcher archives the entire common card, including its pool. Only
this process is wrapped; the ordinary worker and prior registrations stay fixed.
"""

import argparse
import asyncio
import functools
import hashlib
import json
from pathlib import Path

import memory_card_run as base
import parent_experience_pool
import parent_pool_session
from opendde_harness.plugin.protein_design.core.contracts import TaskState
from opendde_harness.plugin.protein_design.servers import worker


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def payload_sha(card):
    return hashlib.sha256(json.dumps(card, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def registered_binding(args):
    directory = args.output.resolve().parent
    registration = directory / "registration.json"
    plan = json.loads(registration.read_text())
    manifest = json.loads((directory / "manifest.json").read_text())
    if manifest["task_id"] != args.task_id or sha(registration) != manifest["registration_sha256"]:
        raise ValueError("Task or registration mismatch")
    row = plan["runs"][manifest["registered_slot"]]
    if (
        Path(row["directory"]).resolve() != directory
        or row["identity"] != manifest["expected_agent_id"]
        or row["condition"] != manifest["condition"]
    ):
        raise ValueError("Registered experimental slot mismatch")
    mode = row.get("parent_pool_mode")
    if mode not in {"control", "exact_parent"}:
        raise ValueError("Unregistered pool condition")
    if args.card is None or args.card.resolve() != directory / "frozen_card.json":
        raise ValueError("Expected the archived common card and pool")
    card = base.load_card(args.card)
    packet = card["experience_pool"]
    if (
        not packet["pool"]
        or payload_sha(card) != row.get("card_payload_sha256")
        or parent_experience_pool.digest_pool(packet["pool"]) != packet["pool_sha256"]
        or card["content_sha256"] != row["card_sha256"]
        or card["content_sha256"] != manifest["card_sha256"]
    ):
        raise ValueError("Registered common card or history pool changed")
    sources = plan["source_sha256"]
    required = [base.__file__, parent_experience_pool.__file__, parent_pool_session.__file__]
    if any(sources.get(str(Path(p).resolve())) != sha(Path(p)) for p in required):
        raise ValueError("Required experimental source absent or changed")
    if Path(plan["runner"]).resolve() != Path(__file__).resolve() or sha(Path(__file__)) != plan["runner_sha256"]:
        raise ValueError("Experimental runner changed")
    workflow_path = args.task_root / args.task_id / "workflow.json"
    workflow = json.loads(workflow_path.read_text())
    if (
        sha(workflow_path) != manifest["workflow_sha256"]
        or workflow["target"] != packet["target"]
        or workflow["reflection_interval"] != 1
    ):
        raise ValueError("Expected frozen target and synchronous completed-fold history")
    return card, mode


async def run(args):
    store = base.TaskFileStore(args.task_root)
    if (args.output / "binding.json").exists() or (args.output / "run_status.json").exists():
        raise ValueError("Existing attempt cannot be restarted")
    original = (base.CardSession, base.load_card, worker.ProteinDesignPhases, worker.DesignOrchestrator)
    try:
        card, mode = registered_binding(args)
        packet = card["experience_pool"]
        base.save(
            args.output / "binding.json",
            {
                "condition": mode,
                "card_payload_sha256": payload_sha(card),
                "card_content_sha256": card["content_sha256"],
                "source_pool_sha256": packet["pool_sha256"],
                "action_override": False,
                "maximum_physical_folds": 11,
                "history_reader": "completed_task_fold_ledger_prefix",
            },
        )
        base.CardSession = functools.partial(
            parent_pool_session.ParentPoolSession,
            mode=mode,
            frozen_pool=packet,
            seen_child_sha256=functools.partial(
                parent_pool_session.seen_from_fold_ledger, args.output / "fold_ledger.json"
            ),
        )
        base.load_card = lambda path: card
        await base.run(args)
    except BaseException as exc:
        snapshot = store.read_snapshot(args.task_id, reconcile=False)
        if snapshot.status in {TaskState.QUEUED, TaskState.RUNNING}:
            store.write_snapshot(snapshot.model_copy(update={"status": TaskState.FAILED, "error": type(exc).__name__}))
        raise
    finally:
        base.CardSession, base.load_card, worker.ProteinDesignPhases, worker.DesignOrchestrator = original


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--task-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--card", type=Path, required=True)
    asyncio.run(run(parser.parse_args()))
