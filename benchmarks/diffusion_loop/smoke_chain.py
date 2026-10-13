"""Bounded actual parent-conditioned GPU chain; separate from calibration/efficacy."""
import argparse
import asyncio
import fcntl
import hashlib
import json
from pathlib import Path
from backends import create_backend
from run import gpu_idle
from registration_validation import digest,read_ref


def ref(path,**extra):
    path=Path(path);return {'path':str(path.resolve()),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),**extra}

def write(path,obj):path.write_text(json.dumps(obj,indent=2));return ref(path)

async def execute(config,expected_path,output,gpu,reuse_generation=None):
    if output.exists():raise RuntimeError('Smoke already attempted; no restart')
    expected=json.loads(expected_path.read_text());cfg=json.loads(config.read_text())
    if expected.get('runtime_backend_sha256')!=digest(cfg):raise ValueError('Frozen backend mismatch')
    run_id=expected['run_id'];lock_path=output.parent/'leases'/(gpu+'.lock');lock_path.parent.mkdir(parents=True,exist_ok=True)
    with lock_path.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);samples=gpu_idle(gpu,shared=True,min_free_mib=24000)
        output.mkdir();(output/'resource-samples.json').write_text(json.dumps(samples,indent=2));backend=create_backend(config,output/'tools',gpu)
        state={'status':'running','kind':'preparation_only','budget':{'generate':2,'mpnn':1,'refold':1},'scientific':False}
        write(output/'status.json',state)
        try:
            gid=run_id+':generate';sid=run_id+':sequence';rid=run_id+':refold'
            if reuse_generation is None:
                initial=await backend.generate_calibration_backbone(run_id+':initial',81000)
                generated=await backend.generate_backbone(gid,{'strategy':'redesign_A_41_60','parent_structure':initial['structure_path'],'parent_sha256':initial['structure_sha256'],'seed':81001})
                generation_folder=backend.folder(gid)
            else:
                reuse=json.loads(Path(reuse_generation).read_text())
                initial,generated=reuse['initial'],reuse['generated']
                for item in (initial,generated):
                    if ref(item['structure_path'])['sha256']!=item['structure_sha256']:raise ValueError('Reused artifact changed')
                if generated['parent_sha256']!=initial['structure_sha256']:raise ValueError('Reused parent mismatch')
                generation_folder=Path(reuse['execution_directory'])
                if read_ref(reuse['generation_execution']).get('status')!='completed':raise ValueError('Original generation not completed')
                if reuse['config']!=expected['stages']['generate_backbone']['config']:raise ValueError('Original generation config not preserved')
                backend.artifacts[gid]=generated
                state['new_attempt_budget']={'generate':0,'mpnn':1,'refold':1}
                state['reused_generation']=ref(reuse_generation)
            designed=await backend.design_sequence(sid,{'parent':gid,'temperature':0.2,'seed':82000})
            folded=await backend.refold_sequence(rid,{'parent':sid,'seed':83000})
            g=ref(generated['structure_path'],role='backbone');s=ref(designed['sequence_path'],role='sequence',record_index=1);f=ref(folded['structure_path'],role='refold')
            native=json.loads(Path(folded['validation_manifest']).read_text());confidence=native['confidence'];c=dict(confidence['artifact'],role='confidence')
            stages=[]
            for name,call_id,inputs,outputs in [('generate_backbone',gid,[ref(initial['structure_path'],role='parent')],[g]),('design_sequence',sid,[dict(g,producer_call_id=gid)],[s]),('refold_sequence',rid,[dict(s,producer_call_id=sid)],[f,c])]:
                frozen=expected['stages'][name];read_ref(frozen['config'])
                if name=='generate_backbone':
                    request=ref(generated['request_path']);raw=json.loads((generation_folder/'configure-execution.json').read_text());argv=raw['argv']
                    inference=json.loads((generation_folder/'generate-execution.json').read_text())
                    if inference['status']!='completed':raise ValueError('Generation inference failed')
                elif name=='design_sequence':
                    request=ref(backend.folder(sid)/'backbone.pdb');raw=json.loads((backend.folder(sid)/'mpnn-execution.json').read_text());argv=raw['argv']
                else:request=native['request'];raw={};argv=[]
                execution={'stage':name,'call_id':call_id,'run_id':run_id,'status':'completed','exit_code':0,'request_sha256':request['sha256'],'config_sha256':frozen['config']['sha256'],'model_digest':digest(frozen['model']),'input_artifacts':inputs,'output_artifacts':outputs,'argv':argv,'device':{'type':'cuda','uuid':gpu}}
                if name=='refold_sequence':
                    execution.update(options_sha256=request['options']['sha256'],invocation={'kind':'python_api','callable':'StructurePredictor.predict_batch','inputs':[{'A':designed['sequence']}],'request_sha256':request['sha256'],'fold_config':ref(folded['fold_config_path'])})
                else:execution['underlying_execution']=raw
                manifest={'schema_version':1,'stage':name,'call_id':call_id,'run_id':run_id,'status':'completed','model':frozen['model'],'config':frozen['config'],'request':request,'input_artifacts':inputs,'output_artifacts':outputs,'execution':write(output/(name+'-execution.json'),execution)}
                if name=='refold_sequence':manifest['confidence']=confidence
                stages.append(write(output/(name+'-manifest.json'),manifest))
            receipt={'schema_version':1,'kind':'real_gpu_tool_chain','status':'passed','run_id':run_id,'frozen_manifest_sha256':digest(expected),'stage_manifests':stages}
            candidate=output/'receipt-candidate.json';write(candidate,receipt)
            await backend.command([cfg['python'],cfg['validator'],'smoke',candidate,expected_path],output,'strict-smoke-validation',90)
            candidate.rename(output/'smoke-receipt.json');state.update(status='completed',strict_validation='passed')
        except BaseException as exc:
            state.update(status='failed',error_type=type(exc).__name__);raise
        finally:write(output/'status.json',state)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--config',type=Path,required=True);p.add_argument('--expected',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--gpu-uuid',required=True);p.add_argument('--reuse-generation',type=Path);a=p.parse_args()
    asyncio.run(execute(a.config,a.expected,a.output,a.gpu_uuid,a.reuse_generation))
