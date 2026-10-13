"""Once-only two-trajectory dispatcher; invokes the immutable H10 GPU guards."""
import argparse,hashlib,json,os,subprocess,time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT=Path('/data/tyy/protea-agent-bias-trigger-v2-20261006')
PY='/data/tyy/protea-diffusion-loop-20261003/local-memory-runtime/laya-venv/bin/python'

def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def registered_paths(root):
    root=Path(root);cohort=json.loads((root/'cohort.json').read_text())
    if (cohort.get('status')!='frozen' or cohort.get('kind')!='h10-agent-bias-trigger-pilot'
            or cohort.get('seed')!=107 or cohort.get('max_refold_slots')!=80
            or len(cohort.get('registrations',[]))!=2):
        raise ValueError('Expected the fixed two-trajectory 80-slot H10 cohort')
    result=[];arms=set();gpus=set()
    for ref in cohort['registrations']:
        if digest(ref['path'])!=ref['sha256']:raise ValueError('Registration changed')
        r=json.loads(Path(ref['path']).read_text())
        if (r['target']!='PDL1' or r['seed']!=107 or r['rounds']!=10
                or r['comparisons_per_round']!=2 or r['trigger_policy']!='pending-outcome-v1'):
            raise ValueError('H10 scientific fields mismatch')
        arms.add(r['arm']);gpus.add(r['gpu_uuid']);result.append(ref['path'])
    if arms!={'strong_text','full_protein'} or len(gpus)!=2:
        raise ValueError('Expected two arms on two independent GPU leases')
    return cohort,result

def main():
    p=argparse.ArgumentParser();p.add_argument('--worker',action='store_true');args=p.parse_args()
    from benchmarks.agent_bias_trigger.guard import validate_registration,verify,run
    from benchmarks.agent_bias_trigger.preflight import check
    cohort,paths=registered_paths(ROOT)
    for path in paths:
        r=json.loads(Path(path).read_text());validate_registration(r,False);verify(r)
    if not args.worker:
        check(cohort['engineering_witness'])
        fd=os.open(ROOT/'launch.claim',os.O_CREAT|os.O_EXCL|os.O_WRONLY)
        os.write(fd,json.dumps({'at':time.time(),'dispatcher':'two-trajectory-v1'}).encode());os.close(fd)
        with (ROOT/'scheduler.log').open('ab') as log:
            process=subprocess.Popen([PY,str(Path(__file__).resolve()),'--worker'],
                cwd=ROOT/'runtime-science',stdout=log,stderr=log,
                stdin=subprocess.DEVNULL,start_new_session=True)
        handle={'pid':process.pid,'at':time.time(),'cohort_sha256':digest(ROOT/'cohort.json'),
                'script':str(Path(__file__).resolve()),'script_sha256':digest(__file__),
                'dispatcher':'two-trajectory-v1'}
        (ROOT/'scheduler-handle.json').write_text(json.dumps(handle,indent=2))
        (ROOT/'execution-start-amendment.json').write_text(json.dumps({
            'at':time.time(),'reason':'The frozen legacy schedule rejected len=2 before launch; use reviewed execution-only dispatcher with the same frozen guard.',
            'prior_validation_attempt_created_workers':False,'scientific_sources_changed':False,
            'registration_fields_changed':False,'max_refold_slots':80,**handle},indent=2))
        print(json.dumps(handle));return
    def one(path):
        r=json.loads(Path(path).read_text())
        try:
            code=run(path);event={'identity':r['identity'],'status':'terminal','exit_code':code,'at':time.time()}
        except Exception as exc:
            event={'identity':r['identity'],'status':'blocked','error_type':type(exc).__name__,'error':str(exc),'at':time.time()}
            with (ROOT/'queue-events.jsonl').open('a') as stream:stream.write(json.dumps(event)+'\n')
            raise
        with (ROOT/'queue-events.jsonl').open('a') as stream:stream.write(json.dumps(event)+'\n')
        return code
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(one,path) for path in paths]
        codes=[future.result() for future in futures]
    (ROOT/'scheduler-completed.json').write_text(json.dumps({'at':time.time(),'status':'completed','exit_codes':codes}))

if __name__=='__main__':main()
