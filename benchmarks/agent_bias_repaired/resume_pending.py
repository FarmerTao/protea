"""One operational environment repair; never rerun an allocated trajectory."""
import argparse
import json
import os
import signal
import subprocess
import time
from pathlib import Path
from benchmarks.agent_bias_repaired.guard import ROOT,PY,run,digest,verify,seal

def main():
    p=argparse.ArgumentParser();p.add_argument('--worker',action='store_true');a=p.parse_args()
    cohort=json.loads((ROOT/'cohort.json').read_text())
    first=json.loads(Path(cohort['registrations'][0]['path']).read_text())
    s=json.loads((Path(first['output'])/'run-status.json').read_text())
    if s['status']!='completed' or s['slots']!=40:raise ValueError('Original first trajectory must finish')
    if not a.worker:
        claim=ROOT/'environment-resume.claim'
        fd=os.open(claim,os.O_CREAT|os.O_EXCL|os.O_WRONLY);os.write(fd,str(time.time()).encode());os.close(fd)
        old=json.loads((ROOT/'scheduler-handle.json').read_text())['pid']
        proc=Path(f'/proc/{old}/cmdline')
        if b'benchmarks.agent_bias_repaired.schedule' not in proc.read_bytes():raise ValueError('Original controller identity mismatch')
        status=Path(f'/proc/{old}/status').read_text()
        if 'T (stopped)' not in status:raise ValueError('Original controller must already be stopped')
        # Only this paused owner controller; its child is already a naturally completed zombie.
        os.kill(old,signal.SIGKILL)
        seal(first,0)
        with (ROOT/'queue-events.jsonl').open('a') as f:
            f.write(json.dumps({'identity':first['identity'],'status':'terminal','exit_code':0,
                'validity':'infrastructure_failure','error':'MKL_THREADING_LAYER inherited INTEL after readiness numpy import','at':time.time()})+'\n')
        env=os.environ.copy();env['MKL_THREADING_LAYER']='GNU'
        with (ROOT/'environment-resume.log').open('ab') as log:
            child=subprocess.Popen([PY,str(Path(__file__).resolve()),'--worker'],cwd=ROOT/'runtime',env=env,
                stdout=log,stderr=log,stdin=subprocess.DEVNULL,start_new_session=True)
        record={'pid':child.pid,'at':time.time(),'original_scheduler_pid':old,
            'remaining_registrations':9,'allocated_first_not_repeated':True,
            'operations_source_sha256':digest(__file__),'MKL_THREADING_LAYER':'GNU'}
        (ROOT/'environment-resume-handle.json').write_text(json.dumps(record,indent=2));print(json.dumps(record));return
    if os.environ.get('MKL_THREADING_LAYER')!='GNU':raise ValueError('Environment repair absent')
    for ref in cohort['registrations'][1:]:
        if digest(ref['path'])!=ref['sha256']:raise ValueError('Frozen registration changed')
        reg=json.loads(Path(ref['path']).read_text());verify(reg)
        if Path(reg['output']).exists():raise ValueError('Allocated trajectory cannot be repeated')
        code=run(ref['path'])
        with (ROOT/'queue-events.jsonl').open('a') as f:
            f.write(json.dumps({'identity':reg['identity'],'status':'terminal','exit_code':code,'at':time.time(),'execution_environment':'GNU MKL repair'})+'\n')
    (ROOT/'scheduler-completed.json').write_text(json.dumps({'at':time.time(),'status':'completed_with_infrastructure_failure'}))

if __name__=='__main__':main()
