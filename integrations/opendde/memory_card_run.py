"""Fixed-ten-candidate comparison of facts-only versus a frozen offline card.

This optional integration wraps only its own worker process. Model and evaluation
settings are supplied by an independently saved, private Harness configuration.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import time
from pathlib import Path

from opendde_harness.plugin.protein_design.core.detached import TaskFileStore
from opendde_harness.plugin.protein_design.core.orchestrator import DesignOrchestrator


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str) + "\n")
    tmp.replace(path)


def load_card(path):
    if path is None:
        return None
    card = json.loads(path.read_text())
    content = card.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Empty card is not a treatment; use no card for the control")
    if hashlib.sha256(content.encode()).hexdigest() != card.get("content_sha256"):
        raise ValueError("Frozen card hash mismatch")
    return card


class CardSession:
    def __init__(self, original, *, directory, card):
        self.original = original
        self.directory = directory
        self.card = card
        self.calls = 0

    async def run(self, profile, prompt, **kwargs):
        if str(profile.role) != "design":
            return await self.original.run(profile, prompt, **kwargs)
        number = self.calls
        self.calls += 1
        actual = prompt
        if self.card is not None:
            actual += "\n\nOffline memory candidate (unvalidated advice):\n" + self.card["content"]
        context = kwargs.get("tool_context")
        metadata = getattr(context, "metadata", {})
        skills = kwargs.get("skills", ())
        visible = {
            "system_prompt": self.original._system_message(profile),
            "prompt": self.original._user_message(actual, skills),
            "tools": self.original._definitions(profile, bool(skills)),
            "model": self.original._model,
            "max_tokens": metadata.get("llm_max_tokens", profile.max_tokens),
        }
        folder = self.directory / "design_calls" / f"{number:03d}"
        save(folder / "input.json", visible)
        record = {
            "call": number,
            "cycle": metadata.get("cycle"),
            "card_sha256": self.card["content_sha256"] if self.card else None,
            "base_prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
            "input_sha256": hashlib.sha256(json.dumps(visible, sort_keys=True).encode()).hexdigest(),
            "status": "started",
        }
        save(folder / "call.json", record)
        started = time.monotonic()
        try:
            result = await self.original.run(profile, actual, **kwargs)
            record.update(status="completed", seconds=time.monotonic() - started)
            save(folder / "output.json", result.model_dump(mode="json") if hasattr(result, "model_dump") else result)
            return result
        except Exception as exc:
            record.update(status="failed", seconds=time.monotonic() - started, error_type=type(exc).__name__)
            raise
        finally:
            save(folder / "call.json", record)


class BudgetOrchestrator(DesignOrchestrator):
    def __init__(self, *args, directory, **kwargs):
        super().__init__(*args, **kwargs)
        self.directory = directory
        self.ledger = []

    async def _fold_cycle(self, task_id, config, candidates, *, stop_event=None):
        if len(candidates) != 1 or len(self.ledger) >= 11:
            raise ValueError("Budget: one initial fold plus ten single-candidate folds")
        record = {
            "index": len(self.ledger),
            "candidate_id": candidates[0]["candidate_id"],
            "requested_sequence_sha256": hashlib.sha256(candidates[0]["sequence"].encode()).hexdigest(),
            "status": "submitted",
        }
        self.ledger.append(record)
        save(self.directory / "fold_ledger.json", self.ledger)
        try:
            result = await super()._fold_cycle(task_id, config, candidates, stop_event=stop_event)
            if len(result) != 1:
                raise ValueError("Unexpected fold result count")
            candidate = result[0]
            actual = hashlib.sha256(candidate.sequence.encode()).hexdigest()
            if actual != record["requested_sequence_sha256"]:
                raise ValueError("Evaluated sequence differs from the requested candidate")
            structure = Path(candidate.structure_path) if candidate.structure_path else None
            record.update(
                status="completed",
                loss=candidate.objective,
                evaluated_sequence_sha256=actual,
                structure_sha256=hashlib.sha256(structure.read_bytes()).hexdigest()
                if structure and structure.is_file()
                else None,
            )
            return result
        except Exception as exc:
            record.update(status="failed", error_type=type(exc).__name__)
            raise
        finally:
            save(self.directory / "fold_ledger.json", self.ledger)


async def run(args):
    from opendde_harness.plugin.protein_design.servers import worker

    workflow = TaskFileStore(args.task_root).read_workflow(args.task_id)
    if workflow.cycles != 10 or workflow.candidates_per_cycle != 1 or workflow.post_filter_enabled:
        raise ValueError("Expected ten steps, one candidate each, no post-filter")
    if not workflow.minimize or workflow.objective_key != "loss":
        raise ValueError("Unexpected objective")
    card = load_card(args.card)
    directory = args.output.resolve()
    if (directory / "run_status.json").exists():
        raise ValueError("Existing run must be inspected rather than restarted")
    status = {
        "status": "running",
        "task_id": args.task_id,
        "started_at": time.time(),
        "card_sha256": card["content_sha256"] if card else None,
        "condition": "frozen-card" if card else "facts-only",
    }
    save(directory / "run_status.json", status)
    original_phases = worker.ProteinDesignPhases

    def phases_factory(session, compute, memory, **kwargs):
        wrapped = CardSession(session, directory=directory, card=card)
        return original_phases(wrapped, compute, memory, **kwargs)

    worker.ProteinDesignPhases = phases_factory
    worker.DesignOrchestrator = lambda *a, **kw: BudgetOrchestrator(*a, directory=directory, **kw)
    try:
        snapshot = await worker.run_task(args.task_id, args.task_root, args.config)
        status.update(status=str(snapshot.status), cycle=snapshot.cycle, error_present=bool(snapshot.error))
        if str(snapshot.status) != "completed":
            raise RuntimeError("Worker did not complete; preserve the failure")
    except BaseException as exc:
        status.update(status="failed", error_type=type(exc).__name__)
        raise
    finally:
        status["finished_at"] = time.time()
        save(directory / "run_status.json", status)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--task-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--card", type=Path)
    asyncio.run(run(parser.parse_args()))
