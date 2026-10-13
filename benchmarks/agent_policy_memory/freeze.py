"""Freeze nine new trajectories after real engineering and documentation readiness."""
import json
from pathlib import Path
from .guard import ROOT,digest
from .witness import check
GPUS=['GPU-1ff44b4a-0ada-17dc-f50a-c30a2300d596','GPU-4b61613d-f396-13c5-5b03-6e184232c536','GPU-6c8be731-9da3-9bec-7c19-f96f1fd36159']

def sources():
    old=Path('/data/tyy/protea-agent-bias-trigger-v2-20261006')
    previous=json.loads(next((old/'registrations').glob('*.json')).read_text())
    refs={r['path']:r for r in previous['sources'] if not r['path'].startswith(str(old)+'/')}
    for row in refs.values():
        if digest(row['path'])!=row['sha256']:raise ValueError('Inherited dependency changed')
    paths=list((ROOT/'runtime-science').rglob('*.py'))+[ROOT/'PROTOCOL.md',ROOT/'ENVIRONMENT.md',ROOT/'README.md',ROOT/'environment-spec.json',ROOT/'EXPERIMENT_PLAN.md']
    for path in paths:refs[str(path)]={'path':str(path),'sha256':digest(path)}
    return sorted(refs.values(),key=lambda x:x['path'])

def engineering():
    directory=ROOT/'engineering';directory.mkdir(exist_ok=True)
    r={'status':'registered','kind':'engineering_excluded','identity':'h11-policy-engineering-a1','target':'PDL1',
       'arm':'typed_dream','seed':901,'rounds':1,'comparisons_per_round':1,'model':'deepseek/deepseek-v4-flash',
       'gpu_uuid':GPUS[0],'completion_token_limit':100000,'provider_call_limit':36,
       'output':str(directory/'a1'),'sources':sources()}
    p=directory/'a1-registration.json'
    if p.exists():raise ValueError('Engineering registration already exists; do not overwrite')
    p.write_text(json.dumps(r,indent=2));print(str(p))

def main():
    if (ROOT/'cohort.json').exists():raise ValueError('Cohort already frozen')
    check();src=sources();directory=ROOT/'registrations';directory.mkdir(exist_ok=False);registrations=[]
    for seed in (108,109,110):
        for arm,gpu in zip(('strong_text','typed_memory','typed_dream'),GPUS):
            identity=f'h11-policy-PDL1-s{seed}-{arm}'
            r={'status':'frozen','kind':'h11-policy-memory-pilot','identity':identity,'target':'PDL1','arm':arm,
               'seed':seed,'rounds':10,'comparisons_per_round':2,'model':'deepseek/deepseek-v4-flash',
               'gpu_uuid':gpu,'completion_token_limit':100000,'provider_call_limit':36,
               'dream_rounds':[2,5,8],'trigger_policy':'pending-outcome-v1',
               'output':str(ROOT/'runs'/identity),'sources':src}
            p=directory/(identity+'.json');p.write_text(json.dumps(r,indent=2))
            registrations.append({'path':str(p),'sha256':digest(p)})
    cohort={'status':'frozen','kind':'h11-policy-memory-pilot','registered_at_before_start':True,
        'seeds':[108,109,110],'arms':['strong_text','typed_memory','typed_dream'],'max_refold_slots':360,
        'engineering_refold_slots_excluded':2,'history':'fixed H4 five PDL1 cases only; no H10 or engineering candidates',
        'source_count':len(src),'registrations':registrations,'purpose':'exploratory paired three-seed memory ablation'}
    (ROOT/'cohort.json').write_text(json.dumps(cohort,indent=2))
    print(json.dumps({'runs':9,'max_refold_slots':360,'cohort_sha256':digest(ROOT/'cohort.json')}))

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--engineering',action='store_true');a=p.parse_args()
    engineering() if a.engineering else main()
