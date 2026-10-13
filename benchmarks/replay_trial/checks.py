import argparse,json,os
from pathlib import Path

def main(stage):
 root=Path(os.environ['H18_ROOT']);root.mkdir(parents=True,exist_ok=True)
 assert str(root).startswith('/data/')
 shape={'synthetic':True,'scientific':False,'prefixes':3,'arms':6,'logical_slots':240,'physical_pair_limit':108,'refold_limit':168,'backbone_limit':60}
 (root/'CPU_SMOKE_F0.json').write_text(json.dumps(shape))
 if stage=='F0':print('F0 passed: CPU fixture only');return
 from . import durable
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
 p=Provider();b=ModelBudget();folder=root/'CPU_SMOKE_ACCOUNT';folder.mkdir(exist_ok=True)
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
 p2=Provider();b2=ModelBudget();wrapped2=attach(p2,b2,folder,'precall-failure')
 with unittest.mock.patch.object(accounting,'append',side_effect=OSError(5,'precall persistence failure')):
  try:asyncio.run(wrapped2(max_tokens=8000,messages=[]))
  except durable.PersistenceError:pass
  else:raise AssertionError('precall persistence failure swallowed')
 assert p2.count==0 and b2.blocked
 if stage=='F1':print('F0/F1 passed: injected EIO retries, no partial publication,112token charged before failed projection');return
 from .background import queue,snapshot,PROTOCOL
 t={'id':'fixture','scope':'private','protocol':PROTOCOL,'complete':True,'direction':'higher','initial_utility':0.,'initial_observation':{'fixture':True},'nodes':[{'id':'old','parent_id':'root','status':'completed','utility':.1,'cost':1.,'action':{'label':'original'},'observation':{}},{'id':'changed','parent_id':'old','status':'completed','utility':.2,'cost':1.,'action':{'label':'changed'},'observation':{'fixture':True}}]}
 folder=root/('CPU_SMOKE_QUEUE_'+str(__import__('time').time_ns()));q=queue(folder)
 q.submit([t],budget=2,candidates=1,max_calls=40)
 skill={'id':'fixture','title':'Fixture only','when_to_use':'engineering','steps':['preserve adverse evidence'],'evidence_ids':['fixture:changed'],'counterexamples':[],'limitations':'Not scientific'}
 class Judge:
  def judge(self,*args):return {'provider':'laya','answers':{'decision':{'choice':'dream'}},'fixture':True}
 class Agent:
  def ask(self,phase,payload,contract):
   if phase=='propose':return {'candidates':[{'id':'candidate','skills':[skill]}]}
   if phase=='select':return {'candidate_id':'candidate','reason':'fixture transport check'}
   return {'action':'continue','parent_id':payload['available_parents'][-1],'reason':'fixture'}
 result=q.work_once(judgment=Judge(),agent=Agent());assert result['status']=='completed' and result['revision']==1
 loaded=snapshot(folder,3);assert loaded['skills']==[skill] and loaded['revision']==1
 before=loaded.copy();q.submit([{**t,'id':'fixture2'}],budget=2,candidates=1,max_calls=40);assert loaded==before
 assert result['new_fold_calls']==0 and result['new_mpnn_calls']==0
 if stage=='F2':print('F0/F1/F2 passed: durable I/O + transaction + offline replay + atomic Skill round snapshot; fixtures only');return
 raise NotImplementedError(stage)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--stage',default='F0');main(p.parse_args().stage)
