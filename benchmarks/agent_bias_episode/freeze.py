"""Freeze one prospective cohort after real readiness verification."""
import hashlib
import json
import shutil
from pathlib import Path
from .guard import ROOT, digest
from .preflight import check

def main():
    if (ROOT/'cohort.json').exists():raise ValueError('Cohort exists; cannot re-register')
    witness=ROOT/'engineering/a1'
    gate=check(witness)
    generation=ROOT/'generation-contract-v1/result.json'
    if json.loads(generation.read_text())['status']!='completed':raise ValueError('Generation contract not ready')
    gate['generation_contract_sha256']=digest(generation)
    (ROOT/'preflight.json').write_text(json.dumps(gate,indent=2))
    old=Path('/data/tyy/protea-h6-design-20261005/registrations/antibody-panel-H6-v1-PDL1-diffusion_cdr_generation-s101-strong_text.json')
    inherited=json.loads(old.read_text())
    refs={}
    for row in inherited['sources']:
        if '/protea-h6-design-20261005/runtime/' in row['path']:continue
        if digest(row['path'])!=row['sha256']:raise ValueError('Inherited fixed dependency changed: '+row['path'])
        refs[row['path']]=row
    paths=list((ROOT/'runtime-science').rglob('*.py'))+[ROOT/'PROTOCOL.md',ROOT/'ENVIRONMENT.md',ROOT/'README.md',
        Path('/data/public_repo/AureZoo/vendor/proteinmpnn/protein_mpnn_run.py'),
        Path('/data/public_repo/AureZoo/vendor/bindinggym_infer/baselines/protein_mpnn/protein_mpnn_utils.py')]
    for p in paths:
        refs[str(p)]={'path':str(p),'sha256':digest(p)}
    sources=sorted(refs.values(),key=lambda x:x['path'])
    registrations=[]
    directory=ROOT/'registrations';directory.mkdir(exist_ok=False)
    for index,target in enumerate(('PDL1','HER2','EGFR','IL7RA','TNF')):
        arms=('strong_text','full_protein') if index%2==0 else ('full_protein','strong_text')
        for arm in arms:
            identity=f'h9-agent-bias-{target}-s106-{arm}'
            r={'status':'frozen','kind':'h9-agent-bias-episode-pilot','identity':identity,
               'target':target,'arm':arm,'seed':106,'rounds':10,'comparisons_per_round':2,
               'model':'deepseek/deepseek-v4-flash',
               'gpu_uuid':('GPU-1ff44b4a-0ada-17dc-f50a-c30a2300d596' if arm=='strong_text' else 'GPU-4b61613d-f396-13c5-5b03-6e184232c536'),
               'output':str(ROOT/'runs'/identity),'sources':sources}
            p=directory/(identity+'.json');p.write_text(json.dumps(r,indent=2))
            registrations.append({'path':str(p),'sha256':digest(p)})
    cohort={'status':'frozen','kind':'h9-agent-bias-episode-pilot','seed':106,'max_refold_slots':400,
        'engineering_witness':str(witness),'history':'same frozen H4 five cases per target',
        'registrations':registrations,'source_count':len(sources)}
    (ROOT/'cohort.json').write_text(json.dumps(cohort,indent=2))
    print(json.dumps({'cohort_sha256':digest(ROOT/'cohort.json'),'runs':10,'sources':len(sources)}))

if __name__=='__main__':main()
