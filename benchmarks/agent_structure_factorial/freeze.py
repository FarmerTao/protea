import argparse,json,time
from pathlib import Path
from .config import ROOT,RUNTIME,ARMS,SEEDS,GPUS,ORDERS
from .guard import digest
def sources():
    old=Path('/data/tyy/protea-policy-memory-h11-20261006')
    previous=json.loads(next((old/'registrations').glob('*.json')).read_text())
    refs={r['path']:r for r in previous['sources'] if not r['path'].startswith(str(old)+'/')}
    for r in refs.values():
        if digest(r['path'])!=r['sha256']:raise ValueError('Inherited dependency changed: '+r['path'])
    files=list((RUNTIME).rglob('*.py'))+[RUNTIME/n for n in ('PROTOCOL.md','ENVIRONMENT.md','EXPERIMENT_PLAN.md','environment-spec.json')]
    for p in files:refs[str(p)]={'path':str(p),'sha256':digest(p)}
    return sorted(refs.values(),key=lambda r:r['path'])
def registration(seed,arm,gpu,engineering=False):
    identity='h12-engineering-a1' if engineering else f'h12b-PDL1-s{seed}-{arm}'
    return {'status':'frozen','kind':'engineering_excluded' if engineering else 'h12b-structure-factorial',
        'identity':identity,'target':'PDL1','arm':arm,'seed':seed,'gpu_uuid':gpu,
        'rounds':1 if engineering else 10,'comparisons_per_round':1 if engineering else 2,
        'model':'deepseek/deepseek-v4-flash','completion_token_limit':100000,'provider_call_limit':36,
        'dream_rounds':[2,5,8],'output':str(ROOT/('engineering' if engineering else 'runs')/identity),'sources':sources()}
def main(engineering=False):
    if engineering:raise RuntimeError('H12b inherits sealed kernel witness; no further engineering refolds')
    from .witness import check
    check()
    d=ROOT/'registrations';d.mkdir(exist_ok=False);rows=[]
    for seed,gpu in zip(SEEDS,GPUS):
        for arm in ARMS:
            r=registration(seed,arm,gpu);p=d/(r['identity']+'.json');p.write_text(json.dumps(r,indent=2))
            rows.append({'path':str(p),'sha256':digest(p),'seed':seed,'arm':arm})
    cohort={'kind':'h12b-structure-factorial','status':'frozen','at':time.time(),'seeds':SEEDS,'arms':ARMS,
        'orders':ORDERS,'registrations':rows,'max_logical_slots':600,'max_unique_backbones':60,
        'max_shared_baseline_refolds':180,'max_candidate_refolds':300,'max_physical_refolds':480,
        'history':'fixed five H4 PDL1 cases; no H11 result ingestion','engineering_refolds_excluded_inherited':2,'engineering_witness_root':'/data/tyy/protea-structure-factorial-h12-20261007',
        'query':'fixed source','metric':'fixed40 admitted best-so-far mean; cached baselines count once per logical use'}
    with (ROOT/'cohort.json').open('x') as f:json.dump(cohort,f,indent=2)
    print(json.dumps({'registered':15,'logical_slots':600,'sha256':digest(ROOT/'cohort.json')}))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--engineering',action='store_true');a=p.parse_args();main(a.engineering)
