"""Dedicated experimental worker for static versus exact-parent evidence.

The registration freezes the entire structured card, not just its generic text.
This entry point reuses the fixed-ten budget without editing that frozen runner.
"""

import argparse
import asyncio
import functools
import hashlib
import json
from pathlib import Path

import compile_contrast_card
import memory_card_run as base
import parent_context_session
from opendde_harness.plugin.protein_design.core.contracts import TaskState
from opendde_harness.plugin.protein_design.servers import worker


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def payload_sha(card):
    data = json.dumps(
        card, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    return hashlib.sha256(data).hexdigest()


def registered_binding(args):
    directory = args.output.resolve().parent
    registration = directory / "registration.json"
    plan = json.loads(registration.read_text())
    manifest = json.loads((directory / "manifest.json").read_text())
    if (
        manifest["task_id"] != args.task_id
        or sha(registration) != manifest["registration_sha256"]
    ):
        raise ValueError("Task or registration mismatch")
    row = plan["runs"][manifest["registered_slot"]]
    if (
        Path(row["directory"]).resolve() != directory
        or row["identity"] != manifest["expected_agent_id"]
        or row["condition"] != manifest["condition"]
    ):
        raise ValueError("Registered experimental slot mismatch")
    mode = row.get("parent_context_mode")
    if mode not in {"static", "exact_parent"}:
        raise ValueError("Unregistered parent-context condition")
    if args.card is None or args.card.resolve() != directory / "frozen_card.json":
        raise ValueError("Expected the archived treatment card")
    card = base.load_card(args.card)
    if (
        not card.get("observations")
        or payload_sha(card) != row.get("card_payload_sha256")
        or card["content_sha256"] != row["card_sha256"]
        or card["content_sha256"] != manifest["card_sha256"]
    ):
        raise ValueError("Structured treatment changed or observations absent")
    sources = plan["source_sha256"]
    required = [
        base.__file__,
        compile_contrast_card.__file__,
        parent_context_session.__file__,
    ]
    if any(sources.get(str(Path(p).resolve())) != sha(Path(p)) for p in required):
        raise ValueError("Required experimental source absent or changed")
    if (
        Path(plan["runner"]).resolve() != Path(__file__).resolve()
        or sha(Path(__file__)) != plan["runner_sha256"]
    ):
        raise ValueError("Experimental runner changed")
    return card, mode


async def run(args):
    store = base.TaskFileStore(args.task_root)
    if (args.output / "binding.json").exists() or (
        args.output / "run_status.json"
    ).exists():
        raise ValueError("Existing attempt cannot be restarted")
    # Preserve process-local classes even when the underlying worker raises.
    original = (
        base.CardSession,
        base.load_card,
        worker.ProteinDesignPhases,
        worker.DesignOrchestrator,
    )
    try:
        card, mode = registered_binding(args)
        base.save(
            args.output / "binding.json",
            {
                "condition": mode,
                "card_payload_sha256": payload_sha(card),
                "card_content_sha256": card["content_sha256"],
                "action_override": False,
                "maximum_physical_folds": 11,
            },
        )
        base.CardSession = functools.partial(
            parent_context_session.ParentContextSession, mode=mode
        )
        # Use the already verified object; do not re-read mutable treatment data.
        base.load_card = lambda path: card
        await base.run(args)
    except BaseException as exc:
        snapshot = store.read_snapshot(args.task_id, reconcile=False)
        if snapshot.status in {TaskState.QUEUED, TaskState.RUNNING}:
            store.write_snapshot(
                snapshot.model_copy(
                    update={"status": TaskState.FAILED, "error": type(exc).__name__}
                )
            )
        raise
    finally:
        (
            base.CardSession,
            base.load_card,
            worker.ProteinDesignPhases,
            worker.DesignOrchestrator,
        ) = original


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--task-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--card", type=Path, required=True)
    asyncio.run(run(parser.parse_args()))
