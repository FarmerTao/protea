"""Excluded, once-only native acceptance: two real pairs, max four model calls."""
import argparse,asyncio,fcntl,json,os,time
from pathlib import Path
from . import run
from .campaign import model_session
from .core import Controller
from .backend import configure
from .lineage import Pool,LocalBank
from .local_backend import LocalBiasBackend
from .plans import Analysis,curate

async def witness(folder,gpu):
    from benchmarks.agent_bias_trigger.backend import BiasBackend
    from .bank import SharedBank
    from benchmarks.agent_structure_factorial.budget import ModelBudget
    from opendde_harness.plugin.protein_design.agents.profiles import AgentProfile,AgentRole
    configure();folder.mkdir(parents=True,exist_ok=False)
    reg={'identity':folder.name,'seed':141,'kind':'engineering','arm':'engineering','model':'deepseek/deepseek-v4-flash','gpu_uuid':gpu,'memory_mode':'conditioned'}
    budget=ModelBudget(200000,72,8000);controller=Controller(141)
    backend=BiasBackend(target='PDL1',output=folder/'tools',gpu_uuid=gpu)
    bank=SharedBank(folder/'shared-bank',backend)
    session,profile,_=model_session(reg,folder,budget)
    import hashlib,socket
    code=Path(__file__).parent
    receipt={'code_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in code.glob('*.py')},'host':socket.gethostname(),'science':False,'status':'running','started_at':time.time(),'caps':{'backbone':1,'mpnn':4,'refold':4,'model':4}}
    try:
        observed=await run.preobserve(reg,bank,1,1,folder)
        binding=controller.choose(1,reg['identity']+':r1:c1')
        binding=await run.design(reg,folder,controller,binding,backend,{},session,profile,budget,observed)
        value=await run.execute_pair(reg,bank,backend,binding,1,1,folder,observed);controller.observe(value)
        if any(value[k]['status']!='completed' for k in ('original','changed')):raise ValueError('Native initial pair failed')
        records=run.episode(controller.history);memory={}
        for mode in ('review','plans'):
            instruction='Analyze recorded structural-proxy evidence. Return observations (action_id, all same-action evidence_ids) and plans. Up to4observations. '
            instruction+=('plans must be empty.' if mode=='review' else 'For this engineering integration witness propose at least1 and at most2 UNVERIFIED plans with action_id,evidence_ids,comparison_action_id MUST be the literal string "reference" (never a catalog action),condition,hypothesis,measurement=paired_admission_utility,interface_evidence_id=one cited pair with a real original interface. No invented reward.')
            pr=AgentProfile(AgentRole.REFLECTION,instruction,Analysis,(),(),1,max_tokens=4000)
            from .interface_skills import clean_records
            raw=await session.run(pr,json.dumps({'episode':clean_records(records),'catalog':run.CATALOG}))
            m,check=curate(raw.model_dump(),records,memory,run.CATALOG,mode=='plans')
            receipt[mode]={'memory':m,'curation':check}
            if mode=='plans':memory=m
        if not memory.get('plan_library'):raise ValueError('No valid real plan to exercise downstream loading')
        (folder/'background').mkdir(exist_ok=True)
        (folder/'background/current.json').write_text(json.dumps(memory))
        from .background import snapshot
        loaded=snapshot(folder,2)
        if loaded!=memory:raise ValueError('Published plan snapshot differs')
        pool=Pool([value['original'],value['changed']],1)
        local=LocalBiasBackend(target='PDL1',output=folder/'local-tools',gpu_uuid=gpu)
        lb=LocalBank(folder/'local-bank',local,pool)
        obs=await run.preobserve(reg,lb,2,1,folder)
        b=controller.choose(2,reg['identity']+':r2:c1')
        b=await run.design(reg,folder,controller,b,local,{'automatic_background_memory':loaded},session,profile,budget,obs)
        retrieval=json.loads((folder/'skill-retrieval/r2-c1/retrieval.json').read_text())
        if retrieval['status']!='completed' or not retrieval.get('selected_ids'):raise ValueError('No real interface Skill retrieval exposure in witness')
        receipt['interface_skill_retrieval']=retrieval
        child=await run.execute_pair(reg,lb,local,b,2,1,folder,obs);controller.observe(child)
        if any(child[k]['status']!='completed' for k in ('original','changed')):raise ValueError('Native local pair failed')
        receipt['lineage']=lb.observe(2,1,child['original'],child['changed'])
        decisions=[json.loads(l) for l in (folder/'agent-decisions.jsonl').read_text().splitlines()]
        if any(x['status']!='completed' for x in decisions):raise ValueError('Engineering Design fallback is not acceptance')
        if budget.calls!=4:raise ValueError('Engineering native call count differs')
        receipt['status']='passed'
    except Exception as exc:
        receipt.update(status='failed',error_type=type(exc).__name__,error=str(exc));raise
    finally:
        receipt.update(finished_at=time.time(),budget=budget.snapshot())
        (folder/'receipt.json').write_text(json.dumps(receipt,indent=2));await session.close()

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--identity',required=True);p.add_argument('--gpu',required=True);a=p.parse_args()
    if not a.identity.startswith('h20-engineering-'):raise ValueError('Engineering identity required')
    from .launch import CAMPAIGN_ROOT
    import subprocess
    lease=Path('/data/tyy/protea-diffusion-loop-20261003/leases')/(a.gpu+'.lock')
    with lease.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        for _ in range(3):
            raw=subprocess.check_output(['nvidia-smi','--id='+a.gpu,'--query-gpu=memory.free,memory.used','--format=csv,noheader,nounits'],text=True)
            free,used=map(int,raw.strip().split(','))
            if used>=500 or free<24000:raise RuntimeError('GPU busy; no eviction/no native start')
            time.sleep(2)
        asyncio.run(witness(CAMPAIGN_ROOT/'engineering'/a.identity,a.gpu))
