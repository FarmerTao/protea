"""Excluded once-only native engineering witness; no scientific scores."""
import asyncio,fcntl,json,os,time
from pathlib import Path
from .launch import ROOT,PY,environment
from .core import Controller
from .campaign import native_components,model_session
from .run import seed_for,design,execute_pair
from .background import queue,tree_for,Agent,review_improve
from benchmarks.agent_structure_factorial.budget import ModelBudget

async def witness():
 folder=ROOT/'engineering/native-e4';folder.mkdir(parents=True,exist_ok=False)
 gpu='GPU-29046477-76f7-ef4e-1e5f-cae927a2ef1a'
 reg={'identity':'h18-engineering-native-e4','seed':129,'gpu_uuid':gpu,'arm':'replay_dream','kind':'engineering','model':'deepseek/deepseek-v4-flash','output':str(folder)}
 (folder/'registration.json').write_text(json.dumps(reg));state={'status':'running','scientific':False,'started_at':time.time()}
 (folder/'status.json').write_text(json.dumps(state))
 try:
  import subprocess
  lease=Path('/data/tyy/protea-diffusion-loop-20261003/leases')/(gpu+'.lock')
  with lease.open('a') as lock:
   fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
   value=subprocess.check_output(['nvidia-smi','--id='+gpu,'--query-gpu=memory.used','--format=csv,noheader,nounits'],text=True)
   if int(value.strip())>=500:raise RuntimeError('GPU busy')
   backend,bank=native_components(reg,folder,ROOT);ctl=Controller(seed_for(129,'PDL1',0,0,'action_selection'));budget=ModelBudget()
   session,profile,_=model_session(reg,folder,budget)
   b=ctl.choose(1,reg['identity']+':r1:c1');b=ctl.bind_agent(b,'a9');b['origin']='engineering_forced'
   b=await design(reg,folder,ctl,b,backend,{},session,profile,budget)
   if b['action_id']!='a9':raise ValueError('Locked engineering action differs')
   f=await execute_pair(reg,bank,backend,b,1,1,folder);ctl.observe(f)
   if any(f[x]['status']!='completed' for x in ['original','changed']):raise RuntimeError('Native pair failed; preserved '+json.dumps({x:f[x].get('error') for x in ['original','changed']}))
   await session.close()
  q=queue(folder);tree=tree_for(reg,ctl,2,{})
  q.submit([tree],budget=2,candidates=1,max_calls=40)
  bg=folder/'background';bg.mkdir(exist_ok=True)
  agent=Agent(bg,ModelBudget(120000,120,4000))
  # Native background work requires a separate event loop thread.
  result=await asyncio.to_thread(q.work_once,agent=agent)
  if result['status']=='wait':
   from protein_memory.memory.trajectory_dream import improve
   report=await asyncio.to_thread(improve,[tree],[],[],agent,budget=2,candidates=1)
   (folder/'direct-engineering-replay.json').write_text(json.dumps(report));state['direct_replay_after_laya_wait']=True
  elif result['status']!='completed':raise RuntimeError('Native Dream failure '+json.dumps(result))
  review=await asyncio.to_thread(review_improve,[tree],[],[],agent)
  (folder/'review-witness.json').write_text(json.dumps(review))
  state.update(status='completed',dream=result,foreground_budget=budget.snapshot(),background_budget=agent.budget.snapshot(),new_backbones=1,new_mpnn=2,new_refolds=2)
 except Exception as exc:
  state.update(status='failed',error_type=type(exc).__name__,error=str(exc));raise
 finally:
  state['finished_at']=time.time();(folder/'status.json').write_text(json.dumps(state,indent=2));print(json.dumps(state),flush=True)
if __name__=='__main__':asyncio.run(witness())
