"""Ten new candidates; frozen optional replay advice, no action override."""

import argparse
import asyncio
import hashlib
import json
import time
from pathlib import Path

from budget import BudgetOrchestrator, CardSession, save
from initial_evidence import InitialEvidenceSession

from protein_memory.adapters.exact_evidence import EvidenceSession


class TenBudget(BudgetOrchestrator):
    async def _fold_cycle(self, task_id, config, candidates, *, stop_event=None):
        if len(self.ledger) >= 11:
            raise ValueError("Eleven Fold budget exhausted")
        return await super()._fold_cycle(task_id, config, candidates, stop_event=stop_event)


async def run(args):
    from opendde_harness.plugin.protein_design.core.detached import TaskFileStore
    from opendde_harness.plugin.protein_design.servers import worker

    output = args.output
    assert not (output / "run_status.json").exists(), "Never restart"
    status = {"status": "running", "task_id": args.task_id, "started_at": time.time()}
    save(output / "run_status.json", status)
    try:
        plan = json.loads(args.registration.read_text())
        assert plan["task_id"] == args.task_id
        for p, h in plan["sources"].items():
            assert hashlib.sha256(Path(p).read_bytes()).hexdigest() == h, "Source changed"
        workflow = TaskFileStore(args.task_root).read_workflow(args.task_id)
        assert workflow.cycles == 10 and workflow.candidates_per_cycle == 1
        assert not workflow.post_filter_enabled and workflow.minimize and workflow.objective_key == "loss"
        old = worker.ProteinDesignPhases

        def factory(session, compute, memory, **kwargs):
            assert {"protrek_sequence_search", "protrek_structure_search"}.issubset(session._disabled_tools)
            advisory = CardSession(session, directory=output, card=None)
            if plan["condition"] == "exact":
                advisory = EvidenceSession(advisory, task=args.task_root / args.task_id, directory=output)
            else:
                assert plan["condition"] == "legacy"
            prepared = InitialEvidenceSession(
                advisory,
                memory=memory,
                workflow=workflow,
                task=args.task_root / args.task_id,
                ledger=output / "fold_ledger.json",
            )
            return old(prepared, compute, memory, **kwargs)

        worker.ProteinDesignPhases = factory
        worker.DesignOrchestrator = lambda *a, **kw: TenBudget(*a, directory=output, **kw)
        snapshot = await worker.run_task(args.task_id, args.task_root, args.config)
        status.update(status=str(snapshot.status), cycle=snapshot.cycle, error_present=bool(snapshot.error))
    except BaseException as exc:
        status.update(status="failed", error_type=type(exc).__name__)
        raise
    finally:
        status["finished_at"] = time.time()
        save(output / "run_status.json", status)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--task-id", required=True)
    for k in ("task-root", "config", "output", "registration"):
        p.add_argument("--" + k, type=Path, required=True)
    asyncio.run(run(p.parse_args()))
