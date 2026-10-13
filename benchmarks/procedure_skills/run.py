"""Three-arm fixed-history experiment; ten candidates per arm, serial Fold service."""

import argparse
import asyncio
import hashlib
import json
import time
from pathlib import Path

from budget import BudgetOrchestrator, CardSession, save
from initial_evidence import InitialEvidenceSession
from session import FrozenProcedureSession

from protein_memory.adapters.exact_evidence import EvidenceSession


class TenFoldBudget(BudgetOrchestrator):
    async def _fold_cycle(self, *args, **kwargs):
        if len(self.ledger) >= 11:
            raise ValueError("Initial + ten Fold budget exhausted")
        return await super()._fold_cycle(*args, **kwargs)


async def run(args):
    from opendde_harness.plugin.protein_design.core.detached import TaskFileStore
    from opendde_harness.plugin.protein_design.servers import worker

    plan = json.loads(args.registration.read_text())
    assert plan["task_id"] == args.task_id
    for path, sha in plan["sources"].items():
        assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == sha, "Registered source changed"
    card = json.loads(Path(plan["card_path"]).read_text())
    assert hashlib.sha256(Path(plan["card_path"]).read_bytes()).hexdigest() == plan["card_file_sha256"]
    task = args.task_root / args.task_id
    workflow = TaskFileStore(args.task_root).read_workflow(args.task_id)
    assert workflow.cycles == 10 and workflow.candidates_per_cycle == 1 and not workflow.post_filter_enabled
    output = args.output
    assert not (output / "run_status.json").exists(), "Never restart a reserved experiment"
    status = dict(status="running", task_id=args.task_id, started_at=time.time())
    save(output / "run_status.json", status)
    original_phases, original_orchestrator = worker.ProteinDesignPhases, worker.DesignOrchestrator

    def factory(session, compute, memory, **kwargs):
        assert {"protrek_sequence_search", "protrek_structure_search"}.issubset(session._disabled_tools)
        wrapped = FrozenProcedureSession(
            CardSession(session, directory=output, card=None), task=task, directory=output, card=card, workflow=workflow
        )
        prepared = InitialEvidenceSession(
            EvidenceSession(wrapped, task=task, directory=output),
            memory=memory,
            workflow=workflow,
            task=task,
            ledger=output / "fold_ledger.json",
        )
        return original_phases(prepared, compute, memory, **kwargs)

    worker.ProteinDesignPhases = factory
    worker.DesignOrchestrator = lambda *a, **kw: TenFoldBudget(*a, directory=output, **kw)
    try:
        snapshot = await worker.run_task(args.task_id, args.task_root, args.config)
        status.update(status=str(snapshot.status), cycle=snapshot.cycle, error_present=bool(snapshot.error))
    except BaseException as exc:
        status.update(status="failed", error_type=type(exc).__name__)
        raise
    finally:
        worker.ProteinDesignPhases, worker.DesignOrchestrator = original_phases, original_orchestrator
        status["finished_at"] = time.time()
        save(output / "run_status.json", status)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--task-id", required=True)
    for name in ("task-root", "config", "output", "registration"):
        p.add_argument("--" + name, type=Path, required=True)
    asyncio.run(run(p.parse_args()))
