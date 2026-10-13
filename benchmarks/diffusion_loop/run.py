"""Once-only registered diffusion Agent runner. Draft registrations are rejected."""
import argparse
import asyncio
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time

from agent_loop import run_agent,verify_smoke
from backends import create_backend
from memory_adapter import create_memory
from registration_validation import validate_static


def checked_json(ref):
    path=Path(ref['path'])
    if hashlib.sha256(path.read_bytes()).hexdigest()!=ref['sha256']:raise RuntimeError('Registered asset changed')
    return json.loads(path.read_text())


def gpu_idle(uuid, *, shared=True, min_free_mib=24000):
    """User-authorized sharing: protect free memory, record existing utilization."""
    if min_free_mib<24000:raise ValueError('At least24GiB free-memory floor required')
    samples=[]
    for _ in range(3):
        line=subprocess.check_output(['nvidia-smi','--id='+uuid,'--query-gpu=memory.used,utilization.gpu,memory.free','--format=csv,noheader,nounits'],text=True,timeout=10).strip()
        used,util,free=map(int,line.split(','))
        samples.append({'at':time.time(),'used_mib':used,'utilization_percent':util,'free_mib':free,'shared_authorized':shared})
        if free<min_free_mib or (not shared and (used>500 or util!=0)):
            raise RuntimeError('Registered GPU lacks protected free memory')
        time.sleep(2)
    return samples


async def execute(plan,config_path):
    if plan.get('status')!='frozen' or plan.get('kind')!='scientific_diffusion_loop':raise RuntimeError('Draft is not a scientific registration')
    if plan['arm'] not in ('none','text','full'):raise ValueError('Unknown arm')
    if plan.get('rounds')!=4:raise ValueError('Unregistered round budget')
    history,population,backend_cfg=validate_static(plan)
    node=plan['node_runtime']
    if hashlib.sha256(Path(node['path']).read_bytes()).hexdigest()!=node['sha256']:raise RuntimeError('Node runtime changed')
    os.environ['OPENDDE_HARNESS_NODE']=node['path']
    for parent in population.values():
        manifest=checked_json(parent['evaluation_manifest'])
        if manifest.get('refold')!={'path':parent['structure_path'],'sha256':parent['structure_sha256']}:
            raise RuntimeError('P0 evaluation does not bind selected structure')
        raw=subprocess.check_output([backend_cfg['python'],backend_cfg['validator'],'refold',parent['evaluation_manifest']['path'],'--sequence',parent['sequence']],text=True,timeout=90)
        actual=json.loads(raw)
        if abs(actual['plddt_mean_0_100']-parent['plddt_0_100'])>1e-8 or abs(actual['ca_rmsd_angstrom']-parent['ca_rmsd'])>1e-8:
            raise RuntimeError('P0 stored metrics differ from independent artifact validation')
    verify_smoke(Path(plan['smoke_receipt']['path']),expected_manifest=backend_cfg['smoke_expected_manifest'],scientific_python=backend_cfg['python'])
    if hashlib.sha256(Path(plan['smoke_receipt']['path']).read_bytes()).hexdigest()!=plan['smoke_receipt']['sha256']:raise RuntimeError('Smoke receipt changed')
    output=Path(plan['output'])
    if output.exists():raise RuntimeError('No restart or replacement of existing scientific output')
    lock_path=Path(plan['lease_directory'])/(plan['gpu_uuid']+'.lock');lock_path.parent.mkdir(parents=True,exist_ok=True)
    with lock_path.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        samples=gpu_idle(plan['gpu_uuid'],shared=plan['resource_policy']['shared'],min_free_mib=plan['resource_policy']['min_free_mib'])
        output.mkdir(exist_ok=False)
        (output/'resource-samples.json').write_text(json.dumps(samples,indent=2))
        (output/'registration.json').write_text(json.dumps(plan,indent=2))
        backend=create_backend(plan['backend']['path'],output/'tools',plan['gpu_uuid'])
        memory=create_memory(plan['memory_url'],plan['identity'],plan['arm'],history,plan['protocol'],output/'memory',plan['history_store'],plan['expected_memory_scope'])
        from opendde_harness.cli._helpers import load_runtime_config,make_provider
        runtime=load_runtime_config(str(config_path),None)
        runtime.agents.defaults.model=plan['agent_model']
        provider=make_provider(runtime)
        original_chat=provider.chat_with_retry
        async def recorded_chat(*args,**kwargs):
            with (output/'provider-inputs.jsonl').open('a') as f:f.write(json.dumps({'identity':plan['identity'],'args':args,'kwargs':kwargs},default=str)+'\n')
            result=await original_chat(*args,**kwargs)
            value=result.model_dump() if hasattr(result,'model_dump') else vars(result)
            with (output/'provider-outputs.jsonl').open('a') as f:f.write(json.dumps({'identity':plan['identity'],'response':value},default=str)+'\n')
            return result
        provider.chat_with_retry=recorded_chat
        await run_agent(provider,plan['agent_model'],backend,memory,output,plan['tool_seeds'],plan['arm'],identity=plan['identity'],population=population,smoke_receipt=Path(plan['smoke_receipt']['path']))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--registration',type=Path,required=True);parser.add_argument('--config',type=Path,required=True)
    args=parser.parse_args();asyncio.run(execute(json.loads(args.registration.read_text()),args.config))
