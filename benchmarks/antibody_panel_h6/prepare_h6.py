"""Prepare once-only isolated runtime; no scientific process launch."""
from pathlib import Path
import shutil,json,hashlib,os
REPO=Path('/data/tyy/dev/protein_memory')
ROOT=Path('/data/tyy/protea-h6-design-20261005')
OLD=Path('/home/zkln/.opendde_harness/protea/antibody-panel-20261004/science-H5-137-v1')
def ref(p):return {'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
ROOT.mkdir(exist_ok=False)
rt=ROOT/'runtime'
rt.mkdir()
for name,src in [('benchmarks',REPO/'benchmarks'),('protein_memory',REPO/'src/protein_memory')]:
    shutil.copytree(src,rt/name,symlinks=True,ignore=shutil.ignore_patterns('__pycache__','*.pyc','*.log'))
# Explicitly overlay new implementation only INSIDE the new runtime snapshot.
for module in ('context_dream','experience_packets'):
    shutil.copy2(rt/f'protein_memory/memory/{module}_h6.py',rt/f'protein_memory/memory/{module}.py')
shutil.copy2(REPO/'benchmarks/antibody_panel_h6/PROTOCOL-design.md',ROOT/'PROTOCOL.md')
shutil.copy2(OLD/'calibration-controls.jsonl',ROOT/'calibration-controls.jsonl')
# Freeze all Python imports, referenced immutable source/history files and model metadata.
old=json.loads(next((OLD/'registrations').glob('*.json')).read_text())
assets=[]
for x in old['sources']:
    p=Path(x['path'])
    if p.suffix!='.py' and p.is_file():assets.append(ref(p))
for p in sorted(rt.rglob('*.py')):assets.append(ref(p))
unique={x['path']:x for x in assets}
(ROOT/'runtime-manifest.json').write_text(json.dumps({'sources':list(unique.values()),'node_runtime':old['node_runtime'],'runtime':str(rt),'h6_overlays':['context_dream','experience_packets']},indent=2))
(ROOT/'logs').mkdir();(ROOT/'runs').mkdir();(ROOT/'preflight').mkdir()
print(json.dumps({'root':str(ROOT),'sources':len(unique),'scientific_runs':0}))
