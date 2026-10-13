"""One immutable evidence analysis per scheduled event; no protein calls."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import subprocess
import time
from .durable import append, PersistenceError
from .evidence import bounded_json, statistics
from .plans import Analysis, curate
from .core import CATALOG


def submit(reg,folder,controller,ri,history):
    from .run import episode,model_view
    if ri not in (4,10,16):raise ValueError('Unregistered background event')
    root=folder/'background';root.mkdir(exist_ok=True)
    from .interface_skills import clean_records
    raw_records=episode(controller.history)
    payload={'episode':clean_records(raw_records),'common_memory':history,'catalog':CATALOG}
    payload['all_action_statistics']=statistics(payload['episode'])
    payload,_=model_view(reg,controller,payload)
    # Alias evidence before persistence so later jobs cannot see private arm IDs.
    from .interface_skills import clean_records
    binding_records=[{**raw,'pair_id':public['pair_id']} for raw,public in zip(raw_records,payload['episode'])]
    event={'round':ri,'submitted_at':time.time(),'payload':payload,'binding_records':binding_records}
    path=root/f'event-{ri:02d}.json'
    with path.open('x') as f:f.write(json.dumps(event,ensure_ascii=False,allow_nan=False))
    append(folder/'background-events.jsonl',{'round':ri,'path':str(path),'at':time.time()})


def snapshot(folder,ri):
    p=folder/'background/current.json'
    value=json.loads(p.read_text()) if p.exists() else {'revision':0,'plans':[],'observations':[],'errors':[]}
    append(folder/'skills-loaded.jsonl',{'round':ri,'at':time.time(),'memory':value})
    return value


def start(reg,folder):
    from .launch import PY,RUNTIME
    root=folder/'background';root.mkdir(exist_ok=True)
    cmd=[PY,'-m','benchmarks.sla_memory.background','--folder',str(folder),'--mode',reg['background_mode']]
    with (root/'worker.log').open('x') as log:
        child=subprocess.Popen(cmd,cwd=RUNTIME,env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT)
    (root/'handle.json').write_text(json.dumps({'pid':child.pid,'argv':cmd,'started_at':time.time()}))
    return child


async def work(folder,mode):
    from benchmarks.agent_structure_factorial.budget import ModelBudget
    from opendde_harness.cli._helpers import load_runtime_config,make_provider
    from opendde_harness.plugin.protein_design.agents.profiles import AgentProfile,AgentRole
    from .launch import ROOT
    from .session import TaskStructuredSession
    from .accounting import attach
    folder=Path(folder);root=folder/'background'
    budget=ModelBudget(12000,3,4000)
    config=load_runtime_config(str(ROOT/'private-runtime.json'),None)
    provider=make_provider(config);attach(provider,budget,root,'PDL1-background')
    session=TaskStructuredSession(provider,config.agents.defaults.model,root)
    prompt='''Analyze the complete recorded protein design trajectory. Return observations and plans. Each observation has action_id and evidence_ids containing ALL records of that same action including failures. Up to4observations. Program computes facts, not you. Each plan has action_id, evidence_ids, comparison_action_id=reference, condition, hypothesis, measurement=paired_admission_utility, interface_evidence_id=one cited pair ID with available pre-action interface. Up to2plans. Plans are prospective UNVERIFIED tests, never measured counterfactual successes. Ground conditions in observed protein context and include contradictions. No execution, no tools, no extra fields.'''
    if mode=='review':prompt+=' Plans MUST be empty; summarize evidence only.'
    elif mode!='plans':raise ValueError('Unregistered background mode')
    profile=AgentProfile(AgentRole.REFLECTION,prompt,Analysis,(),(),1,max_tokens=4000)
    memory={'revision':0,'plans':[],'observations':[],'errors':[]};processed=[]
    try:
        while True:
            pending=[p for p in sorted(root.glob('event-[0-9][0-9].json')) if p.name not in processed]
            if not pending:
                if (root/'foreground.done').exists():break
                await asyncio.sleep(.5);continue
            path=pending[0];processed.append(path.name)
            claim=root/(path.stem+'.claim')
            with claim.open('x') as f:f.write(str(time.time()))
            event=json.loads(path.read_text());receipt={'round':event['round'],'started_at':time.time(),'input_path':str(path)}
            try:
                if not budget.available():raise RuntimeError('Background budget unavailable')
                from .interface_skills import provider_memory
                incumbent=provider_memory(memory)
                incumbent['plan_library']=[{k:v for k,v in p.items() if k!='interface_ref'} for p in memory.get('plan_library',[])]
                payload={**event['payload'],'incumbent':incumbent}
                response=await session.run(profile,bounded_json(payload))
                memory,curation=curate(response.model_dump(),event['binding_records'],memory,CATALOG,mode=='plans')
                receipt.update(status='completed',raw=response.model_dump(),curation=curation,memory=memory)
                memory['published_at']=time.time();memory['source_round']=event['round']
                (root/'current.json').write_text(bounded_json(memory))
            except PersistenceError:raise
            except Exception as exc:
                err={'round':event['round'],'error_type':type(exc).__name__,'error':str(exc)}
                memory['errors'].append(err);receipt.update(status='failed',**err)
                (root/'current.json').write_text(bounded_json(memory))
            receipt.update(finished_at=time.time(),budget=budget.snapshot(),new_fold_calls=0,new_mpnn_calls=0)
            (root/(path.stem+'-result.json')).write_text(json.dumps(receipt,indent=2))
            append(root/'jobs.jsonl',receipt)
    finally:
        (root/'worker-final.json').write_text(json.dumps({'processed':processed,'budget':budget.snapshot(),'finished_at':time.time()}))
        await session.close()

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--folder',required=True);parser.add_argument('--mode',required=True)
    args=parser.parse_args();asyncio.run(work(args.folder,args.mode))
