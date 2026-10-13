"""Freeze concrete preparation manifest before GPU inference; no inference here."""
import argparse
import hashlib
import json
from pathlib import Path
from registration_validation import digest,REQUIRED_SOURCES

def ref(path):
    p=Path(path);return {'path':str(p.resolve()),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}

def main():
    p=argparse.ArgumentParser();p.add_argument('--backend',type=Path,required=True);p.add_argument('--model-sources',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if a.output.exists():raise RuntimeError('Manifest already frozen; do not overwrite')
    backend=json.loads(a.backend.read_text());sources=json.loads(a.model_sources.read_text())
    if set(sources)!={'generate_backbone','design_sequence','refold_sequence'}:raise ValueError('Three actual model-source sets required')
    root=Path(__file__).parent;code={}
    for name in REQUIRED_SOURCES:
        path=root/name if name!='typed_dream.py' else root.parents[1]/'src/protein_memory/memory/typed_dream.py'
        code[str(path)]=ref(path)['sha256']
    for path in root.glob('*.py'):code[str(path)]=ref(path)['sha256']
    spec=[('generate_backbone','boltzgen','boltzgen1_diverse',backend['generator_checkpoint']),('design_sequence','proteinmpnn','soluble_v48_020',backend['mpnn_weights']),('refold_sequence','opendde','opendde_v1',backend['opendde_refold']['checkpoint_path'])]
    stages={}
    for stage,engine,name,checkpoint in spec:
        if not sources[stage]:raise ValueError('Empty producer-source contract')
        stages[stage]={'model':{'backend':engine,'name':name,'checkpoint':ref(checkpoint),'source_files':[ref(x) for x in sources[stage]]},'config':ref(a.backend)}
    manifest={'schema_version':1,'run_id':'protea-diffusion-smoke-20261003','length':100,'runtime_backend_sha256':digest(backend),'runtime_sources':code,'stages':stages,'confidence':backend['validated_refold_manifest']['confidence']}
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(manifest,indent=2))
if __name__=='__main__':main()
