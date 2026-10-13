"""Freeze all three plans only after real smoke/calibration/history/HTTP artifacts."""
import argparse
import hashlib
import json
from pathlib import Path
from registration_validation import validate_static

def ref(path):
    p=Path(path).resolve();return {'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}

def main():
    p=argparse.ArgumentParser()
    for name in ('root','gpu-uuid','memory-preflight','config','preparation','smoke') :p.add_argument('--'+name,required=True)
    a=p.parse_args();root=Path(a.root);out=root/'registrations'
    if out.exists():raise RuntimeError('Scientific registration already exists')
    code=Path(__file__).parent;protocol=json.loads((code/'science-protocol.json').read_text())
    expected=json.loads((Path(a.preparation)/'smoke-expected.json').read_text());http=json.loads(Path(a.memory_preflight).read_text())
    base={'resource_policy':{'shared':True,'min_free_mib':24000},'status':'frozen','kind':'scientific_diffusion_loop','rounds':4,'agent_steps':14,'sources':expected['runtime_sources'],'history':ref(root/'historical-memory/history.json'),'population':ref(root/'calibration/population.json'),'backend':ref(Path(a.preparation)/'backend.json'),'protocol':protocol,'agent_model':'deepseek/deepseek-v4-flash','tool_seeds':{'generate_backbone':list(range(91000,91008)),'design_sequence':list(range(92000,92016)),'refold_sequence':list(range(93000,93016))},'smoke_expected_manifest':ref(Path(a.preparation)/'smoke-expected.json'),'smoke_receipt':ref(Path(a.smoke)/'smoke-receipt.json'),'production_memory_preflight':ref(a.memory_preflight),'service_sources_digest':http['service_sources_digest'],'memory_url':http['memory_url'],'gpu_uuid':a.gpu_uuid,'lease_directory':str(root/'leases'),'history_store':{'base_url':http['memory_url'],'scope':'diffusion-calibration-20261003','app_id':'protein-design','agent_id':'protea-diffusion-calibration-20261003'},'node_runtime':ref(root/'runtime/node-v22.20.0')}
    shared={k:base[k] for k in ('history','population','backend','protocol','agent_model','tool_seeds','history_store')}
    shared.update(identities=[f'protea-diffusion-loop-20261003-{x}' for x in ('none','text','full')],calibration_budget={'generate':4,'mpnn':8,'refold':8},calibration_receipt=ref(root/'calibration/calibration.json'))
    out.mkdir();(out/'shared.json').write_text(json.dumps(shared,indent=2));base['shared_manifest']=ref(out/'shared.json')
    try:
        for arm in ('none','text','full'):
            identity=f'protea-diffusion-loop-20261003-{arm}'
            plan=dict(base,arm=arm,identity=identity,output=str(root/'scientific'/arm),expected_memory_scope=http['scientific_identities'][identity]['scope'])
            validate_static(plan)
            (out/(arm+'.json')).write_text(json.dumps(plan,indent=2))
        (out/'complete.json').write_text(json.dumps({'status':'frozen','order':['none','text','full'],'science_started':False}))
    except BaseException as exc:
        (out/'freeze-error.json').write_text(json.dumps({'error_type':type(exc).__name__}));raise
if __name__=='__main__':main()
