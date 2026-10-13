"""Registered twenty-candidate procedural Dream pilot, running from the main repo."""
import argparse
import asyncio
import hashlib
import json
import time
from pathlib import Path
from budget import BudgetOrchestrator, CardSession, save
from initial_evidence import InitialEvidenceSession
from session import ProceduralSession
import sys
sys.path.insert(0, '/data/tyy/dev/protein_memory/benchmarks/agent_memory')
from history_session import HistoricalSession
from protein_memory.adapters.quality_evidence import QualityRemoteStore
import protein_memory.remote as remote
# Install the opt-in observation adapter before Harness constructs its backend.
remote.RemoteMemoryStore = QualityRemoteStore
RemoteMemoryStore = QualityRemoteStore
from protein_memory.adapters.exact_evidence import EvidenceSession


def build_advisory(session, store, task, output, plan):
    return ProceduralSession(HistoricalSession(CardSession(session,directory=output,card=None),plan=plan,directory=output),store=store,task=task,directory=output,enabled=plan["dream_enabled"],algorithm=plan["dream_algorithm"],terminal_cutoff=20)


async def run(args):
    from opendde_harness.plugin.protein_design.core.detached import TaskFileStore
    from opendde_harness.plugin.protein_design.servers import worker
    plan = json.loads(args.registration.read_text())
    assert plan['task_id'] == args.task_id
    for path, sha in plan['sources'].items():
        assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == sha, 'Registered source changed'
    task = args.task_root/args.task_id
    workflow = TaskFileStore(args.task_root).read_workflow(args.task_id)
    assert workflow.cycles == 20 and workflow.candidates_per_cycle == 1 and not workflow.post_filter_enabled
    assert workflow.minimize and workflow.objective_key == 'loss'
    output = args.output
    assert not (output/'run_status.json').exists(), 'Do not restart an existing pilot'
    status = {'status':'running','task_id':args.task_id,'started_at':time.time()}
    save(output/'run_status.json', status)
    store = RemoteMemoryStore(base_url=plan['memory_url'], scope='CRLF2', app_id='protein-design',agent_id=plan['identity'],timeout=360)
    old_phases, old_orchestrator = worker.ProteinDesignPhases, worker.DesignOrchestrator
    sessions = []
    def factory(session, compute, memory, **kwargs):
        assert {'protrek_sequence_search','protrek_structure_search'}.issubset(session._disabled_tools)
        advisory = build_advisory(session, store, task, output, plan)
        sessions.append(advisory)
        prepared = InitialEvidenceSession(EvidenceSession(advisory,task=task,directory=output),memory=memory,workflow=workflow,task=task,ledger=output/'fold_ledger.json')
        return old_phases(prepared,compute,memory,**kwargs)
    worker.ProteinDesignPhases = factory
    worker.DesignOrchestrator = lambda *a,**kw:BudgetOrchestrator(*a,directory=output,**kw)
    try:
        snapshot = await worker.run_task(args.task_id,args.task_root,args.config)
        status.update(status=str(snapshot.status),cycle=snapshot.cycle,error_present=bool(snapshot.error))
        for s in sessions:await s.finish(str(snapshot.status)=='completed')
    except BaseException as exc:
        status.update(status='failed',error_type=type(exc).__name__)
        raise
    finally:
        worker.ProteinDesignPhases,worker.DesignOrchestrator = old_phases,old_orchestrator
        status['finished_at']=time.time();save(output/'run_status.json',status)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--task-id',required=True)
    for name in ('task-root','config','output','registration'):parser.add_argument('--'+name,type=Path,required=True)
    asyncio.run(run(parser.parse_args()))
