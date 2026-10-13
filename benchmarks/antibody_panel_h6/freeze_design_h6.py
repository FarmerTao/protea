"""Freeze all60 matched rows once, after independent integration preflight."""
import json,hashlib
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path('/data/tyy/protea-h6-design-20261005')
BASE=Path('/home/zkln/.opendde_harness/protea/antibody-panel-20261004')
GPUS=['GPU-56897672-b162-90c3-fcc2-b8dbd556b971','GPU-e6a97657-6527-4ed2-e460-a42590797621']
def ref(p):return {'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
def main():
 if (ROOT/'cohort.json').exists():raise RuntimeError('Already frozen')
 gate=json.loads((ROOT/'preflight-gate.json').read_text())
 if gate['status']!='passed':raise RuntimeError('Preflight failed')
 manifest=json.loads((ROOT/'runtime-manifest.json').read_text())
 # Preserve prior immutable assets, current independent runtime, external Harness imports.
 sources={r['path']:r for r in manifest['sources']}
 old=json.loads(next((BASE/'science-H5-137-v1/registrations').glob('*.json')).read_text())
 for r in old['sources']:
  p=Path(r['path'])
  if '/OpenDDE-Harness/' in str(p):sources[str(p)]=ref(p)
 for p in sorted((ROOT/'runtime').rglob('*.py')):sources[str(p)]=ref(p)
 for r in sources.values():
  if ref(Path(r['path']))!=r:raise RuntimeError('Snapshot changed since preparation: '+r['path'])
 rows=[];pair=0
 for target in ['PDL1','HER2','EGFR','IL7RA','TNF']:
  for paradigm in ['llm_cdr_edit','diffusion_cdr_generation']:
   for seed in [101,102,103]:
    arms=['strong_text','full_protein'] if seed%2 else ['full_protein','strong_text']
    for arm in arms:
     identity=f'antibody-panel-H6-v1-{target}-{paradigm}-s{seed}-{arm}'
     rows.append(dict(identity=identity,target=target,paradigm=paradigm,seed=seed,arm=arm,gpu_uuid=GPUS[pair%2],output=str(ROOT/'runs'/identity)))
    pair+=1
 cohort=dict(status='frozen',kind='antibody-panel-context-H6-v1',created_at=datetime.now(timezone.utc).isoformat(),history_manifest_sha256='9aa38157e271bbd173e63c05468ea1cc88fb2666ebb241aaaeff88e2c65ea1bc',history_records=25,runs=rows,primary='H5 original-antigen-admitted A40; development proxy',rounds=10,slots_per_round=4,max_scientific_evaluations=2400,preflight_gate=ref(ROOT/'preflight-gate.json'),protocol=ref(ROOT/'PROTOCOL.md'),resources='host05 GPUs2/3; same-pair GPU; user authorized colocation',failed_slot_replacement=False,source_manifest=list(sources.values()))
 (ROOT/'cohort.json').write_text(json.dumps(cohort,indent=2));(ROOT/'registrations').mkdir(exist_ok=False)
 for row in rows:
  run=dict(status='frozen',kind=cohort['kind'],cohort_manifest=ref(ROOT/'cohort.json'),**row,rounds=10,slots_per_round=4,model='deepseek/deepseek-v4-flash',node_runtime=manifest['node_runtime'],sources=list(sources.values()),protocol_ref=ref(ROOT/'PROTOCOL.md'),calibration_ref=ref(ROOT/'calibration-controls.jsonl'))
  (ROOT/'registrations'/(row['identity']+'.json')).write_text(json.dumps(run,indent=2))
 print(json.dumps(dict(cohort=ref(ROOT/'cohort.json'),rows=60,sources=len(sources))))
if __name__=='__main__':main()
