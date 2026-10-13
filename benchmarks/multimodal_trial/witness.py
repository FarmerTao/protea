"""One excluded native Dream/Design/review witness; zero new protein folds."""
import asyncio
import fcntl
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path
from . import run
from .core import Controller
from .campaign import native_components, model_session
from .launch import ROOT
from benchmarks.multimodal_replay.integration import load_history
from benchmarks.agent_structure_factorial.budget import ModelBudget

GPU='GPU-942ca8f7-f090-b977-5000-6659a256b295'

async def main():
    folder=ROOT/'engineering/native-e2';folder.mkdir(exist_ok=False)
    result={'identity':'h17-engineering-native-e2','scientific':False,'started_at':time.time(),
            'max_new_model_calls':3,'max_new_folds':0,'new_folds':0,'engineering_data_enters_prefix':False}
    session=None;budget=ModelBudget(100000,36,8000)
    try:
        lockpath=Path('/data/tyy/protea-diffusion-loop-20261003/leases')/(GPU+'.lock')
        with lockpath.open('a') as lease:
            fcntl.flock(lease,fcntl.LOCK_EX|fcntl.LOCK_NB)
            used=int(subprocess.check_output(['nvidia-smi','--id='+GPU,'--query-gpu=memory.used','--format=csv,noheader,nounits'],text=True).strip())
            if used>=500:raise RuntimeError('Engineering GPU busy; no eviction')
            code="import torch,json;torch.manual_seed(126);x=torch.randn(8,8,device='cuda');y=x@x;torch.cuda.synchronize();assert torch.isfinite(y).all();print(json.dumps({'status':'passed','shape':list(y.shape),'device':torch.cuda.get_device_name(),'sum':y.sum().item(),'seed':126}))"
            env=os.environ.copy();env['CUDA_VISIBLE_DEVICES']=GPU
            p=subprocess.run(['/home/zhangjx/anaconda3/envs/boltzgen/bin/python','-c',code],env=env,text=True,capture_output=True,timeout=60)
            (folder/'kernel.stdout').write_text(p.stdout);(folder/'kernel.stderr').write_text(p.stderr)
            if p.returncode:raise RuntimeError('Warm GPU kernel witness failed')
            result['kernel']=json.loads(p.stdout.strip().splitlines()[-1])
        source=Path('/data/tyy/protea-positive-combo-h15-20261008/engineering/native-e2/feedback.jsonl')
        rows=[json.loads(x) for x in source.read_text().splitlines()];assert len(rows)==1
        observed=rows[0];assert all(observed[k]['status']=='completed' for k in ('original','changed'))
        result['excluded_old_engineering_source']={'path':str(source),'sha256':hashlib.sha256(source.read_bytes()).hexdigest()}
        ctl=Controller(904);ctl.observe(observed)
        reg={'identity':result['identity'],'seed':904,'gpu_uuid':GPU,'model':'deepseek/deepseek-v4-flash','arm':'native_dream'}
        backend,_=native_components(reg,folder,ROOT)
        session,design_profile,dream_profile=model_session(reg,folder,budget)
        history=load_history(ROOT/'retrieval-inputs')
        await run.dream(reg,folder,ctl,2,session,dream_profile,budget,history)
        if not ctl.proposals:raise RuntimeError('Native Dream returned no executable recommendation; witness preserved')
        binding=ctl.choose(3,reg['identity']+':r3:c1')
        assert binding['origin']=='dream_planned_test'
        actual=await run.design(reg,folder,ctl,binding,backend,history,session,design_profile,budget)
        if actual.get('agent_action_id')!=binding['action_id']:raise RuntimeError('Native locked Design failed')
        from opendde_harness.plugin.protein_design.agents.profiles import AgentProfile,AgentRole
        from .core import DreamResponse
        review_profile=AgentProfile(AgentRole.REFLECTION,run.REVIEW_PROMPT,DreamResponse,(),(),1,max_tokens=8000)
        before=len(ctl.proposals)
        await run.dream(reg,folder,ctl,2,session,review_profile,budget,history,evidence_only=True)
        assert len(ctl.proposals)==before and budget.calls==3
        (folder/'controller.json').write_text(json.dumps(ctl.checkpoint(),indent=2))
        result.update(status='passed',native_recommendations=len(ctl.proposals),locked_action=actual['action_id'],
                      review_did_not_schedule=True,retained_item_failures=len(ctl.failures))
    except Exception as exc:
        result.update(status='failed',error_type=type(exc).__name__,error=str(exc)[:1500]);raise
    finally:
        if session:await session.close()
        result.update(finished_at=time.time(),new_model_calls=budget.calls,model_budget=budget.snapshot())
        (folder/'witness-result.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result))

if __name__=='__main__':asyncio.run(main())
