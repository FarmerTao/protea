"""Synthetic isolated HTTP/Laya fixture; never a scientific design observation."""
from pathlib import Path
import json,hashlib,datetime,sqlite3
from protein_memory.remote import RemoteMemoryStore
ROOT=Path.home()/'.opendde_harness/protea/antibody-panel-20261004/context-memory-v7b';out=ROOT/'http-preflight';out.mkdir(exist_ok=False)
identity='context-http-cache-engineering-20261004'
m=RemoteMemoryStore(base_url='http://127.0.0.1:18825',scope='context-engineering',app_id='protein-design-engineering',agent_id=identity,timeout=600)
conditions={'engineering_fixture':True}
c=dict(schema_version=1,mode='de_novo',target='synthetic-interface-test',evaluation_protocol='synthetic-not-scientific',experimental_conditions=conditions,fixed_regions=[],redesign_regions=[],interface_constraints={},initial_state=None,parent=None,consumed_inputs=[])
p=dict(schema_version=2,operation='context_conditioned_design_batch',evaluation_protocol=c['evaluation_protocol'],allowed_parameters={'temperature':[.1,.2]},samples_per_batch=1,artifact_roots=[str(out)],purpose='Synthetic API fixture; no protein outcome, zero GPU calls')
records=[]
for i,temp in enumerate([.1,.2]):
 e=dict(attempt_id='synthetic-'+str(i),context=c,operation=p['operation'],parameters={'temperature':temp},requested_count=1,slots=[dict(slot_id=str(i),status='failed',score=None,quality_pass=False,error_type='SyntheticEngineeringFixture',stage='input_validation' if i==0 else 'output_validation')])
 r=out/('receipt-'+str(i)+'.json');r.write_text(json.dumps({'batch':e,'consumed_inputs':[],'sample_artifacts':{}}))
 e['receipt']={'path':str(r),'sha256':hashlib.sha256(r.read_bytes()).hexdigest()}
 records.append(m.evolve('observe_context',task_id=identity,target=c['target'],conditions=conditions,protocol=p,episode=e));print('observed',i,flush=True)
(out/'records.json').write_text(json.dumps(records,indent=2))
r=m.evolve('dream',task_id=identity,child_ids=[x['id'] for x in records],as_of=datetime.datetime.now(datetime.timezone.utc).isoformat(),algorithm='procedure-v7')
(out/'dream.json').write_text(json.dumps(r,indent=2));print('dream',r.get('status'),r.get('error_type'),flush=True)
a=m.evolve('context_procedural_advice',task_id=identity,protocol_hash=records[0]['metadata']['context_evolution']['protocol_hash'],context=c,conditions=conditions,parameters={'temperature':.1})
(out/'advice.json').write_text(json.dumps(a,indent=2))
with sqlite3.connect(ROOT/'memory/protein/evidence.sqlite3') as db:rows=db.execute('SELECT scope,task,id FROM pm_context_designs WHERE task=?',(identity,)).fetchall()
assert len(rows)==2 and {x[2] for x in rows}=={x['id'] for x in records} and len({x[0] for x in rows})==1 and rows[0][0]==a['scope']
summary=dict(at=datetime.datetime.now(datetime.timezone.utc).isoformat(),scientific=False,actual_scope=rows[0][0],record_count=2,dream_status=r.get('status'),error_type=r.get('error_type'),skills=len(r.get('skills',[])),offered=len(a['items']),review=r.get('review'),grouping=r.get('grouping'),new_gpu_calls=0,real_judgment_calls=True)
(out/'summary.json').write_text(json.dumps(summary,indent=2));print(json.dumps(summary),flush=True)
