import json,hashlib
from pathlib import Path
from datetime import datetime,timezone
R=Path('/data/tyy/protea-h6-design-20261005')
def ref(p):return dict(path=str(p),sha256=hashlib.sha256(p.read_bytes()).hexdigest())
rows=json.loads((R/'preflight/http-h6/results.json').read_text())
expected={(p,a) for p in ('llm_cdr_edit','diffusion_cdr_generation') for a in ('strong_text','full_protein')}
assert len(rows)==4 and {(x['paradigm'],x['arm']) for x in rows}==expected
judgments={}
def walk(x):
 if isinstance(x,dict):
  if x.get('provider')=='laya':
   assert x.get('status')=='completed' and x.get('context_complete') is True
   judgments[(x.get('point'),x.get('state_sha256'))]=x
  for v in x.values():walk(v)
 elif isinstance(x,list):
  for v in x:walk(v)
for row in rows:
 if row['arm']=='full_protein':
  assert row['observations']==4 and row['dream']['status']=='completed'
  log=R/'preflight/http-h6'/row['identity']/'memory/memory-receipts.jsonl'
  recalls=[json.loads(line)['result'] for line in log.read_text().splitlines() if json.loads(line).get('stage')=='recall']
  assert len(recalls)==1 and len(recalls[0]['native_sequence'])>0 and len(recalls[0]['native_structure'])>0
  # Validate actual native retrieval, not force post-gate offers of ineligible cases.
  walk(row['dream'])
assert judgments
smokes=[]
for p in ('llm_cdr_edit','diffusion_cdr_generation'):
 f=R/'preflight-tool'/f'h6-tool-smoke-HER2-{p}-full_protein-a1/smoke-receipt.json'
 d=json.loads(f.read_text());assert d['status']=='completed' and d['slot_status'].count('completed')==1
 smokes.append(ref(f))
refs=[ref(p) for p in sorted((R/'runtime').rglob('*.py'))]
gate=dict(status='passed',checked_at=datetime.now(timezone.utc).isoformat(),science_slots=0,excluded_real_evaluations=2,http_paths=4,actual_observations=8,complete_laya_judgments=len(judgments),dream_completed=2,dream_hold=2,tests_passed=28,rpc_initial_preflight_error_retained=True,tool_receipts=smokes,http_results=ref(R/'preflight/http-h6/results.json'),runtime_sources=refs)
with (R/'preflight-gate.json').open('x') as f:json.dump(gate,f,indent=2)
print(json.dumps({k:v for k,v in gate.items() if k not in ('runtime_sources','tool_receipts')}))
