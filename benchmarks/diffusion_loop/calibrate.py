"""Fixed preparation budget, once-only; no efficacy/Agent/Dream claims."""
import argparse
import asyncio
import fcntl
import hashlib
import json
from pathlib import Path
from backends import create_backend
from run import gpu_idle


def ref(path):
    return {'path':str(path),'sha256':hashlib.sha256(Path(path).read_bytes()).hexdigest()}

async def execute(config,output,gpu,seeds):
    if output.exists():raise RuntimeError('Calibration cannot restart or replace outcomes')
    if {k:len(v) for k,v in seeds.items()}!={'generate':4,'mpnn':8,'refold':8}:raise ValueError('Fixed calibration seeds required')
    if any(type(v) is not int or not 0<=v<2**31 for values in seeds.values() for v in values):raise ValueError('Invalid calibration seed')
    lock_path=output.parent/'leases'/(gpu+'.lock');lock_path.parent.mkdir(parents=True,exist_ok=True)
    with lock_path.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);samples=gpu_idle(gpu,shared=True,min_free_mib=24000)
        output.mkdir();(output/'resource-samples.json').write_text(json.dumps(samples,indent=2));backend=create_backend(config,output/'tools',gpu)
        ledger={'kind':'real_gpu_calibration','status':'running','budget':{'generate':4,'mpnn':8,'refold':8},'sequence_slots':[],'backbone_slots':[]};population={}
        def save():
            (output/'calibration.json').write_text(json.dumps(ledger,indent=2));(output/'population.json').write_text(json.dumps(population,indent=2))
        save()
        try:
            for b in range(4):
                bid=f'calibration:backbone:{b}';generation=None
                try:
                    generation=await backend.generate_calibration_backbone(bid,seeds['generate'][b]);ledger['backbone_slots'].append(dict(attempt_id=bid,**generation))
                except Exception as exc:ledger['backbone_slots'].append({'attempt_id':bid,'status':'failed','error_type':type(exc).__name__})
                for j in range(2):
                    idx=2*b+j;sid=f'calibration:sequence:{idx}';rid=f'calibration:refold:{idx}';row={'attempt_id':rid,'status':'failed'}
                    if generation is None:row['failed_stage']='upstream_generation'
                    else:
                        try:
                            sequence=await backend.design_sequence(sid,{'parent':bid,'temperature':0.2,'seed':seeds['mpnn'][idx]})
                            result=await backend.refold_sequence(rid,{'parent':sid,'seed':seeds['refold'][idx]})
                            row.update(status='completed',evaluation_manifest=ref(result['validation_manifest']),sequence=sequence['sequence'],structure_path=result['structure_path'],structure_sha256=result['structure_sha256'],plddt_0_100=result['plddt_0_100'],ca_rmsd=result['ca_rmsd'],quality_pass=result['quality_pass'])
                            population[rid]=dict(row)
                        except Exception as exc:row.update(failed_stage='sequence_or_refold',error_type=type(exc).__name__)
                    ledger['sequence_slots'].append(row);save()
            ledger['status']='completed' if population else 'task_construction_failed'
        finally:
            # Interrupted unattempted slots are retained, never silently replenished.
            backbones={x['attempt_id'] for x in ledger['backbone_slots']}
            for idx in range(4):
                bid=f'calibration:backbone:{idx}'
                if bid not in backbones:ledger['backbone_slots'].append({'attempt_id':bid,'status':'not_attempted'})
            present={x['attempt_id'] for x in ledger['sequence_slots']}
            for idx in range(8):
                rid=f'calibration:refold:{idx}'
                if rid not in present:ledger['sequence_slots'].append({'attempt_id':rid,'status':'not_attempted'})
            if ledger['status']=='running':ledger['status']='interrupted'
            save()

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--config',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--gpu-uuid',required=True);p.add_argument('--seeds',type=Path,required=True);a=p.parse_args()
    asyncio.run(execute(a.config,a.output,a.gpu_uuid,json.loads(a.seeds.read_text())))
