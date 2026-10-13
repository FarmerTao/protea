"""Freeze a two-arm, one-target mechanism-activation pilot after real readiness."""
import json
from pathlib import Path
from .guard import ROOT,digest
from .preflight import check

def main():
    if (ROOT/'cohort.json').exists():raise ValueError('Cohort already frozen')
    old=Path('/data/tyy/protea-agent-bias-episode-20261006')
    probe=Path('/data/tyy/protea-dream-trigger-repair-20261006/engineering/live-dream-v1')
    p=json.loads((probe/'result.json').read_text())
    if p['status']!='completed' or p['skills_saved']<1 or not p['dedup_no_second_laya_call']:
        raise ValueError('Live Laya-Dream-candidate-dedup readiness missing')
    records=[json.loads(x) for x in (probe/'laya.jsonl').read_text().splitlines()]
    positive=[x for x in records if x['event']=='response' and x.get('decision')=='review'
              and x['result'].get('provider')=='laya' and x['result'].get('context_complete') is True]
    if len(positive)!=1:raise ValueError('Expected one actual Laya-triggered Dream')
    # Numerical adapter unchanged: recheck the already completed real GPU witness.
    gate=check(old/'engineering/a1')
    gate.update(live_dream_result_sha256=digest(probe/'result.json'),
                laya_trigger_sha256=digest(probe/'laya.jsonl'),
                trigger_policy='pending-outcome-v1',new_engineering_refolds=0)
    (ROOT/'preflight.json').write_text(json.dumps(gate,indent=2))
    previous=json.loads(next((old/'registrations').glob('*.json')).read_text())
    refs={r['path']:r for r in previous['sources'] if not r['path'].startswith(str(old)+'/')}
    for row in refs.values():
        if digest(row['path'])!=row['sha256']:raise ValueError('Inherited dependency changed')
    paths=list((ROOT/'runtime-science').rglob('*.py'))+[ROOT/'PROTOCOL.md',ROOT/'ENVIRONMENT.md',ROOT/'README.md']
    for path in paths:refs[str(path)]={'path':str(path),'sha256':digest(path)}
    sources=sorted(refs.values(),key=lambda x:x['path']);registrations=[]
    directory=ROOT/'registrations';directory.mkdir(exist_ok=False)
    for arm,gpu in [('strong_text','GPU-1ff44b4a-0ada-17dc-f50a-c30a2300d596'),
                    ('full_protein','GPU-4b61613d-f396-13c5-5b03-6e184232c536')]:
        identity=f'h10-agent-bias-PDL1-s107-{arm}'
        run={'status':'frozen','kind':'h10-agent-bias-trigger-pilot','identity':identity,
             'target':'PDL1','arm':arm,'seed':107,'rounds':10,'comparisons_per_round':2,
             'model':'deepseek/deepseek-v4-flash','gpu_uuid':gpu,'trigger_policy':'pending-outcome-v1',
             'output':str(ROOT/'runs'/identity),'sources':sources}
        path=directory/(identity+'.json');path.write_text(json.dumps(run,indent=2))
        registrations.append({'path':str(path),'sha256':digest(path)})
    cohort={'status':'frozen','kind':'h10-agent-bias-trigger-pilot','seed':107,'target':'PDL1',
            'registered_at_before_start':True,'max_refold_slots':80,'comparison_unit':'two contemporaneous arms, one target and one seed',
            'engineering_witness':str(old/'engineering/a1'),'live_dream_witness':str(probe),
            'history':'same frozen H4 five cases for PDL1; probe candidate is not imported',
            'source_count':len(sources),'registrations':registrations,
            'purpose':'prospective mechanism activation and optional Skill use; no general efficacy confirmation'}
    (ROOT/'cohort.json').write_text(json.dumps(cohort,indent=2))
    print(json.dumps({'cohort_sha256':digest(ROOT/'cohort.json'),'runs':2,'sources':len(sources),'max_refold_slots':80}))

if __name__=='__main__':main()
