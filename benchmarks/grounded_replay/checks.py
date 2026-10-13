import argparse,json,os
from pathlib import Path

def main(stage):
 root=Path(os.environ['H19_ROOT']);root.mkdir(parents=True,exist_ok=True)
 assert str(root).startswith('/data/')
 shape={'synthetic':True,'scientific':False,'prefixes':3,'arms':6,'logical_slots':480,'physical_pair_limit':228,'refold_limit':348,'backbone_limit':120}
 (root/'CPU_SMOKE_F0.json').write_text(json.dumps(shape))
 if stage=='F0':print('F0 passed: CPU fixture only');return
 from . import durable
 import builtins
 assert builtins.open is durable.patched and durable.ROOT==str(root)
 from .accounting import attach
 from benchmarks.agent_structure_factorial.budget import ModelBudget
 import asyncio,types,unittest.mock
 f=root/'CPU_SMOKE_IO.json';f.write_text('{"old":true}')
 implicit=root/'CPU_SMOKE_IMPLICIT.cif'
 handle=durable.Buffered(implicit,'w');handle.write('fixture');del handle
 assert implicit.read_text()=='fixture'
 durable.Buffered(implicit,'w').write('temporary handle fixture')
 assert implicit.read_text()=='temporary handle fixture'
 fdpath=root/'CPU_SMOKE_FD.bin'
 with durable.Buffered(fdpath,'wb') as handle:os.write(handle.fileno(),b'fd fixture')
 assert fdpath.read_bytes()==b'fd fixture'
 import numpy as np
 z=root/'CPU_SMOKE_ARRAY.npz'
 with durable.Buffered(z,'wb') as handle:np.savez_compressed(handle,probs=np.ones((2,3)))
 with np.load(z) as data:assert data['probs'].shape==(2,3)
 original=durable.os.replace;calls=[]
 def transient(a,b):
  calls.append(1)
  if len(calls)==1:raise OSError(5,'injected EIO')
  return original(a,b)
 with unittest.mock.patch.object(durable.os,'replace',transient):durable.publish(f,b'{"new":true}')
 assert json.loads(f.read_text())=={'new':True} and len(calls)==2
 def permanent(a,b):raise OSError(5,'injected persistent EIO')
 with unittest.mock.patch.object(durable.os,'replace',permanent),unittest.mock.patch.object(durable,'RETRY',(0,0)):
  try:durable.publish(f,b'{"partial":true}')
  except OSError:pass
  else:raise AssertionError('failure swallowed')
 assert json.loads(f.read_text())=={'new':True}
 class Provider:
  count=0
  async def chat(self,**kw):
   self.count+=1;return types.SimpleNamespace(content='{}',finish_reason='stop',usage={'completion_tokens':112})
 p=Provider();b=ModelBudget(200000,72,8000);folder=root/'CPU_SMOKE_ACCOUNT';folder.mkdir(exist_ok=True)
 wrapped=attach(p,b,folder,'engineering-only')
 from . import accounting
 original_append=accounting.append
 def fail_projection(path,obj):
  if Path(path).name=='provider-outputs.jsonl':raise OSError(5,'injected projection failure')
  original_append(path,obj)
 with unittest.mock.patch.object(accounting,'append',fail_projection):
  try:asyncio.run(wrapped(max_tokens=8000,messages=[]))
  except OSError:pass
  else:raise AssertionError('projection error swallowed')
 assert b.completion_tokens==112 and b.calls==1 and b.blocked and p.count==1
 events=[json.loads(x) for x in (folder/'model-transactions.jsonl').read_text().splitlines()]
 assert events[-1]['budget']['completion_tokens']==112
 p2=Provider();b2=ModelBudget(200000,72,8000);wrapped2=attach(p2,b2,folder,'precall-failure')
 with unittest.mock.patch.object(accounting,'append',side_effect=OSError(5,'precall persistence failure')):
  try:asyncio.run(wrapped2(max_tokens=8000,messages=[]))
  except durable.PersistenceError:pass
  else:raise AssertionError('precall persistence failure swallowed')
 assert p2.count==0 and b2.blocked
 if stage=='F1':print('F0/F1 passed: injected EIO retries, no partial publication,112token charged before failed projection');return
 from protein_memory.memory.trajectory_dream import replay,improve,compile_policies
 from .core import CATALOG
 from .background import PROTOCOL
 def tree(tid):
  return {'id':tid,'scope':'private','protocol':PROTOCOL,'complete':True,'direction':'higher','initial_utility':0.,'initial_observation':{'catalog':CATALOG},'nodes':[
    {'id':'o','parent_id':'root','status':'completed','utility':.1,'cost':1.,'action':{'label':'original'},'observation':{}},
    {'id':'c','parent_id':'o','status':'completed','utility':.2,'cost':1.,'action':{'label':'changed'},'observation':{'canonical_pair_facts':{'backbone_id':'fixture-'+tid},'paired_evidence':{'action_id':'a3','action':{'parameter_changes':{'mode':{'before':'none','after':'plausible_alternative'},'strength':{'before':0,'after':.5},'site_scope':{'before':'all_cdr','after':'contact_cdr'}}},'reward':.1,'original_utility':.1,'changed_utility':.2}}}]}
 t=tree('dev');held=tree('heldout')
 def choose(skills,view):
  assert view['available_continuations'] and 'REAL AVAILABLE' in view['instruction']
  return {'action':'continue','node_id':view['available_continuations'][0]['node_id'],'reason':'fixture'}
 rr=replay(t,[],choose,budget=2);assert rr['revealed_nodes']==2 and rr['provider_requests']==2
 class Agent:
  def ask(self,phase,payload,contract):
   if phase=='propose':
    assert [x['id'] for x in payload['development_trajectories']]==['dev'] and 'heldout:c' not in payload['canonical_evidence']
    return {'candidates':[{'id':'candidate','policies':[{'action_id':'a3','evidence_ids':['dev:c'],'stance':'explore'}]}]}
   if phase=='select':
    assert payload['eligible_ids']==['incumbent'];return {'candidate_id':'incumbent','reason':'tie'}
   return choose(payload['skills'],payload)
 report=improve([t,held],[],[],Agent(),budget=2,candidates=1)
 assert report['selected']['id']=='incumbent' and len(report['replays'])==4
 assert all(x['revealed_nodes']==2 for x in report['replays'])
 from protein_memory.memory.trajectory_dream import policy_facts
 facts=policy_facts([t]);skill=compile_policies([{'action_id':'a3','evidence_ids':['dev:c'],'stance':'explore'}],facts,CATALOG)[0]
 assert 'strength' in skill['steps'][1] and 'fixture-dev' in skill['steps'][1]
 try:compile_policies([{'action_id':'a3','evidence_ids':['dev:c'],'stance':'prefer'}],facts,CATALOG)
 except ValueError:pass
 else:raise AssertionError('single observation cannot support prefer')
 # The five historical invalid outputs stay invalid under the new strict candidate contract.
 old=Path('/data/tyy/protea-replay-dream-h18-20261008/science');bad=0
 for arm in old.glob('*replay_dream'):
  outputs=[json.loads(x) for x in (arm/'background/provider-outputs.jsonl').read_text().splitlines()];cursor=0
  for line in (arm/'background/jobs.jsonl').read_text().splitlines():
   job=json.loads(line);response=outputs[cursor]['response']['content'];cursor+=job['job_calls']
   if job['status']!='failed':continue
   class Bad(Agent):
    def ask(self,phase,payload,contract):return json.loads(response)
   try:improve([t,held],[],[],Bad(),budget=2,candidates=1)
   except ValueError:bad+=1
   else:raise AssertionError('historical malformed response accepted')
 assert bad==5
 from .background import queue,snapshot
 class Positive(Agent):
  def ask(self,phase,payload,contract):
   if phase=='select':
    assert 'candidate' in payload['eligible_ids'];return {'candidate_id':'candidate','reason':'fixture heldout gain'}
   if phase=='replay_action' and not payload['skills'] and len(payload['observed'])>1:
    return {'action':'stop','node_id':None,'reason':'fixture baseline stop'}
   return super().ask(phase,payload,contract)
 class Judge:
  def judge(self,*args):return {'provider':'laya','answers':{'decision':{'choice':'dream'}},'fixture':True}
 folder=root/('CPU_POSITIVE_QUEUE_'+str(__import__('time').time_ns()));q=queue(folder);q.submit([t,held],budget=2,candidates=1,max_calls=80)
 receipt=q.work_once(judgment=Judge(),agent=Positive());assert receipt['status']=='completed' and receipt['revision']==1,receipt
 load=snapshot(folder,4);assert load['revision']==1 and len(load['skills'])==1 and 'Program-derived' in load['skills'][0]['steps'][1]
 if stage=='F2':print('F0/F1/F2 passed: durable I/O + transaction + explicit continuations + heldout isolation + tie rejection + grounded policy rendering +5oldfailures; fixtures only');return
 raise NotImplementedError(stage)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--stage',default='F0');main(p.parse_args().stage)
