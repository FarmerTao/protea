"""One owned GPU lease, fresh resource checks, no process eviction or restart."""
import argparse
import fcntl
import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

PY = '/data/tyy/protea-diffusion-loop-20261003/local-memory-runtime/laya-venv/bin/python'
ROOT = Path('/data/tyy/protea-policy-memory-h11-20261006')

def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def validate_registration(r, smoke):
    if r['arm'] not in ('strong_text','typed_memory','typed_dream') or r['target'] not in ('PDL1',):
        raise ValueError('Unregistered arm/target')
    if smoke:
        if r['kind']!='engineering_excluded' or (r['rounds'],r['comparisons_per_round'])!=(1,1) or '/engineering/' not in r['output']:
            raise ValueError('Science output cannot use smoke mode')
    elif (r['kind']!='h11-policy-memory-pilot' or r['status']!='frozen' or
          (r['rounds'],r['comparisons_per_round'])!=(10,2) or r['seed'] not in (108,109,110)):
        raise ValueError('Unregistered scientific budget')
    if r.get('completion_token_limit')!=100000 or r.get('provider_call_limit')!=36 or r.get('model')!='deepseek/deepseek-v4-flash':
        raise ValueError('Unregistered model budget')
    if not r.get('sources'):
        raise ValueError('Missing frozen source manifest')

def verify(reg):
    for row in reg.get('sources', []):
        if digest(row['path']) != row['sha256']:
            raise ValueError('Frozen source changed: '+row['path'])

def seal(r,code):
    output=Path(r['output']);output.mkdir(parents=True,exist_ok=True)
    path=output/'run-status.json'
    try:state=json.loads(path.read_text())
    except (FileNotFoundError,json.JSONDecodeError):state={}
    if code!=0 or state.get('status') not in ('completed','failed'):
        state.update(status='failed',identity=r['identity'],failure_stage='worker_exit',exit_code=code)
    ledger=output/'evaluation-slots.jsonl'
    rows=[json.loads(x) for x in ledger.read_text().splitlines()] if ledger.exists() else []
    seen={x['slot'] for x in rows}
    with ledger.open('a') as stream:
        for i in range(1,r['rounds']*r['comparisons_per_round']*2+1):
            if i not in seen:stream.write(json.dumps({'slot':i,'status':'not_attempted','origin':'guard_terminal_remainder','evidence_id':r['identity']+':slot'+str(i)})+'\n')
    state['scored_slots']=sum(x.get('status')=='completed' for x in rows)
    state['all_slots_scored']=state['scored_slots']==r['rounds']*r['comparisons_per_round']*2
    state['evaluation_validity']='has_scored_outputs' if state['scored_slots'] else 'no_scored_outputs'
    state.update(worker_exit_code=code,slots=r['rounds']*r['comparisons_per_round']*2,guard_sealed_at=time.time())
    path.write_text(json.dumps(state,indent=2))

def run(path, smoke=False):
    r = json.loads(Path(path).read_text())
    validate_registration(r,smoke)
    if Path(r['output']).exists():
        raise ValueError('Original output exists; never restart')
    verify(r)
    lease=Path('/data/tyy/protea-diffusion-loop-20261003/leases')/(r['gpu_uuid']+'.lock')
    with lease.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        samples=[]
        for _ in range(3):
            raw=subprocess.check_output(['nvidia-smi','--id='+r['gpu_uuid'],
                '--query-gpu=memory.free,memory.used,utilization.gpu','--format=csv,noheader,nounits'],text=True,timeout=10)
            free,used,util=map(int,raw.strip().split(','))
            samples.append({'at':time.time(),'free_mib':free,'used_mib':used,'utilization':util})
            if free<24000:raise RuntimeError('Insufficient remaining memory; no eviction')
            time.sleep(2)
        receipt=ROOT/'resources'/f'{r["identity"]}.json'
        receipt.parent.mkdir(exist_ok=True)
        receipt.write_text(json.dumps(samples,indent=2))
        env=os.environ.copy()
        env['MKL_THREADING_LAYER']='GNU'
        env['OMP_NUM_THREADS']='1'
        env['OPENBLAS_NUM_THREADS']='1'
        env['MKL_NUM_THREADS']='1'
        env['PROTEA_LEASE_IDENTITY']=r['identity']
        env['PYTHONPATH']=str(ROOT/'runtime-science')+':/home/zkln/.opendde_harness/protea/antibody-panel-20261004/science-deps:/data/tyy/dev/release/OpenDDE-Harness'
        env['OPENDDE_HARNESS_NODE']='/data/tyy/protea-diffusion-loop-20261003/runtime/node-v22.20.0'
        cmd=[PY,'-m','benchmarks.agent_policy_memory.run','--registration',str(path),
             '--config','/home/zkln/.opendde_harness/config.json']
        if smoke:cmd+=['--smoke']
        process=subprocess.Popen(cmd,cwd=ROOT/'runtime-science',env=env)
        (ROOT/'handles').mkdir(exist_ok=True)
        (ROOT/'handles'/f'{r["identity"]}.json').write_text(json.dumps({'pid':process.pid,'at':time.time(),'registration':str(path)}))
        code=process.wait()
        seal(r,code)
        verify(r)
        return code

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('registration');p.add_argument('--smoke',action='store_true')
    a=p.parse_args();raise SystemExit(run(a.registration,a.smoke))
