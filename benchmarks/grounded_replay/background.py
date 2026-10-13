"""Private asynchronous trajectory Dream. No protein executor imported or invoked."""
import argparse,asyncio,json,os,subprocess,time
from pathlib import Path
from protein_memory.memory.trajectory_dream import DreamQueue,improve,encoded
from .core import CATALOG,REFERENCE,proposal
from .durable import append
PROTOCOL='h19-recorded-dependency-tree-v1'

def queue(folder):return DreamQueue(Path(folder)/'background/queue','private',PROTOCOL)

def tree_for(reg,controller,ri,history):
 from .run import episode,model_view
 fs=[f for f in controller.history if f['round']<=2] if ri==2 else [f for f in controller.history if f['round']==ri]
 visible,_=model_view(reg,controller,{'episode':episode(fs)})
 nodes=[]
 for f,e in zip(fs,visible['episode']):
  for label in ['original','changed']:
   row=f[label];nodeid=e['pair_id']+'-'+label
   obs={'metrics':e[label].get('metrics'),'error':row.get('error'),'status':row['status']}
   if label=='changed':
    prep=json.loads((Path(f['original']['design']['mpnn_input_path'])/'input.json').read_text()) if f['original'].get('design') else {}
    changedprep=json.loads((Path(f['changed']['design']['mpnn_input_path'])/'input.json').read_text()) if f['changed'].get('design') else {}
    obs['canonical_pair_facts']={'same_backbone_within_pair':prep.get('input_sha256')==changedprep.get('input_sha256') if prep and changedprep else None,'backbone_id':prep.get('input_sha256','unavailable_failed_original'),'parameter_changes':f['action']['parameter_changes'],'original_configuration':f['before_configuration'],'changed_configuration':f['after_configuration'],'protocol':'H19 frozen structural proxy'}
   if label=='changed':obs['paired_evidence']=e
   nodes.append({'id':nodeid,'parent_id':'root' if label=='original' else e['pair_id']+'-original',
     'status':row['status'],'utility':f[label+'_utility'],'cost':1.,
     'action':{'label':label,'action_id':f['action_id'] if label=='changed' else 'reference','configuration':f['before_configuration'] if label=='original' else f['after_configuration']},'observation':obs})
 return {'id':f'round-{ri:02d}','scope':'private','protocol':PROTOCOL,'complete':True,'direction':'higher','initial_utility':0.,
   'initial_observation':{'task':'PDL1 structural proxy','catalog':CATALOG,'reference':REFERENCE,
     'dependency_semantics':'original from fixed-source generated backbone; changed depends on same backbone and original probabilities. Not sequence ancestry.',
     **({'retrieved_history':history} if ri==2 else {})},'nodes':nodes}

def submit(reg,folder,controller,ri,history):
 t=tree_for(reg,controller,ri,history)
 receipt=queue(folder).submit([t],budget=2,candidates=1,max_calls=80)
 append(folder/'background-events.jsonl',{'round':ri,'at':time.time(),**receipt})
 return receipt

class Agent:
 def __init__(self,folder,budget):
  from opendde_harness.cli._helpers import load_runtime_config,make_provider
  from .accounting import attach
  from .launch import ROOT
  runtime=load_runtime_config(str(ROOT/'private-runtime.json'),None);self.model=runtime.agents.defaults.model
  self.provider=make_provider(runtime);self.call=attach(self.provider,budget,folder,'PDL1-background');self.loop=asyncio.new_event_loop();self.job_calls=0;self.budget=budget
 def close(self):
  from opendde_harness.providers.pi_service import shutdown_service
  try:self.loop.run_until_complete(shutdown_service())
  finally:self.loop.close()
 def ask(self,phase,payload,contract):
  if self.job_calls>=80:raise RuntimeError('Per-job80callcap exhausted')
  data=encoded(payload)
  if len(data.encode())>240000:raise ValueError('Input exceeds240kbytes; no truncation')
  self.job_calls+=1
  response=self.loop.run_until_complete(self.call(messages=[{'role':'system','content':'Trajectory analysis. Return ONLY a JSON object. When the contract is JSON Schema, emit an instance, never the schema itself. No extra fields. Required contract: '+encoded(contract)+'. No extra fields, no invented outcomes, no tools. Skills advisory, not proven effects.'},{'role':'user','content':data}],model=self.model,tools=[],max_tokens=4000,reasoning_effort='off'))
  value=json.loads(response.content)
  if not isinstance(value,dict):raise ValueError('Expected JSON object')
  return value

def review_improve(development,validation,incumbent,agent,**kw):
 if len(development+validation)<2:return {'selected':{'id':'incumbent','skills':[]},'selection':{'reason':'await distinct chronological heldout block'},'validation':'insufficient_blocks','new_fold_calls':0,'new_mpnn_calls':0}
 episodes=[n['observation']['paired_evidence'] for t in development for n in t['nodes'] if 'paired_evidence' in n['observation']]
 raw=agent.ask('evidence_review',{'episode':episodes,'catalog':CATALOG,'legal_evidence_ids':[e['pair_id'] for e in episodes],
   'instructions':'No recommendations. Up to4lessons only. Finding uses cited same-action rewards: missing=>service_incomplete; n<2=>insufficient_evidence; positive and negative=>mixed_signs; else mean>0=>positive_mean else nonpositive_mean. Include failures and negative examples.'},
   {'recommendations':[],'lessons':[{'action_id':'catalogID','evidence_ids':['exact pair alias'],'finding':'one of service_incomplete insufficient_evidence mixed_signs positive_mean nonpositive_mean'}]})
 if raw.get('recommendations'):raise ValueError('Baseline cannot propose tests')
 bound=proposal(raw,episodes,'PDL1-paired-design',int(development[-1]['id'].split('-')[1]))
 return {'selected':{'id':'incumbent','skills':[]},'selection':{'reason':'evidence-only review'},'validation':'retrospective_only','review_bound':bound,'new_fold_calls':0,'new_mpnn_calls':0}

def start(reg,folder):
 from .launch import PY,RUNTIME
 env=os.environ.copy();cmd=[PY,'-m','benchmarks.grounded_replay.background','--folder',str(folder),'--arm',reg['arm']]
 (folder/'background').mkdir(exist_ok=True)
 with (folder/'background/worker.log').open('x') as log:p=subprocess.Popen(cmd,env=env,cwd=RUNTIME,stdout=log,stderr=subprocess.STDOUT)
 (folder/'background/handle.json').write_text(json.dumps({'pid':p.pid,'argv':cmd,'started_at':time.time()}))
 return p

def snapshot(folder,ri):
 q=queue(folder);current=q.current();reviews=[];failures=[]
 for job in q.status():
  result=json.loads(job['result']) if job['result'] else {}
  if job['status']=='failed':failures.append(result)
  p=q.root/job['id']/'replay.json'
  if p.exists():
   replay=json.loads(p.read_text())
   if 'review_bound' in replay:reviews.append(replay['review_bound'])
 value={'round':ri,'at':time.time(),**current,'evidence_reviews':reviews,'background_errors':failures,'jobs_seen':[{'id':j['id'],'status':j['status']} for j in q.status()]}
 append(folder/'skills-loaded.jsonl',value);return value

def work(folder,arm):
 from benchmarks.agent_structure_factorial.budget import ModelBudget
 import protein_memory.memory.trajectory_dream as module
 folder=Path(folder);q=queue(folder);budget=ModelBudget(240000,240,4000);agent=Agent(folder/'background',budget);analyses=0
 if arm=='evidence_review':module.improve=review_improve
 try:
  while True:
   jobs=[j for j in q.status() if j['status']=='queued']
   if not jobs:
    if (folder/'background/foreground.done').exists():break
    time.sleep(.5);continue
   if analyses>=3 or not budget.available():
    with q.db() as db:db.execute('UPDATE jobs SET status=?,result=? WHERE status=?',('not_attempted_budget',encoded({'status':'not_attempted_budget'}),'queued'))
    continue
   agent.job_calls=0;result=q.work_once(agent=agent)
   if agent.job_calls:analyses+=1
   append(folder/'background/jobs.jsonl',{'at':time.time(),**result,'job_calls':agent.job_calls,'analysis_jobs_used':analyses,'budget':budget.snapshot()})
 finally:
  (folder/'background/worker-final.json').write_text(json.dumps({'at':time.time(),'budget':budget.snapshot(),'analyses':analyses,'jobs':q.status()}))
  agent.close()
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--folder',required=True);p.add_argument('--arm',required=True);a=p.parse_args();work(a.folder,a.arm)
