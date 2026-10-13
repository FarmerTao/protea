"""Once-only fixed ten-trajectory queue. Failed trajectories are retained."""
import argparse
import json
import os
import subprocess
import time
from pathlib import Path
from .guard import ROOT,PY,digest,run,verify,validate_registration
from .preflight import check

def main():
    p=argparse.ArgumentParser();p.add_argument('--worker',action='store_true');a=p.parse_args()
    cohort=json.loads((ROOT/'cohort.json').read_text())
    if cohort['status']!='frozen' or len(cohort['registrations'])!=10:raise ValueError('Incomplete cohort')
    for ref in cohort['registrations']:
        if digest(ref['path'])!=ref['sha256']:raise ValueError('Registration changed')
        reg=json.loads(Path(ref['path']).read_text());validate_registration(reg,False);verify(reg)
    if not a.worker:
        check(cohort['engineering_witness'])
        fd=os.open(ROOT/'launch.claim',os.O_CREAT|os.O_EXCL|os.O_WRONLY)
        os.write(fd,json.dumps({'at':time.time()}).encode());os.close(fd)
        with (ROOT/'scheduler.log').open('ab') as log:
            child=subprocess.Popen([PY,'-m','benchmarks.agent_bias_episode.schedule','--worker'],
                cwd=ROOT/'runtime-science',stdout=log,stderr=log,stdin=subprocess.DEVNULL,start_new_session=True)
        record={'pid':child.pid,'at':time.time(),'cohort_sha256':digest(ROOT/'cohort.json')}
        (ROOT/'scheduler-handle.json').write_text(json.dumps(record,indent=2));print(json.dumps(record));return
    from concurrent.futures import ThreadPoolExecutor
    lanes={}
    for ref in cohort['registrations']:
        reg=json.loads(Path(ref['path']).read_text())
        lanes.setdefault(reg['gpu_uuid'],[]).append(ref)
    def lane(refs):
        for ref in refs:
            reg=json.loads(Path(ref['path']).read_text())
            try:
                code=run(ref['path'])
                record={'identity':reg['identity'],'status':'terminal','exit_code':code,'at':time.time()}
            except Exception as exc:
                record={'identity':reg['identity'],'status':'blocked','error_type':type(exc).__name__,'error':str(exc),'at':time.time()}
                with (ROOT/'queue-events.jsonl').open('a') as f:f.write(json.dumps(record)+'\n')
                raise
            with (ROOT/'queue-events.jsonl').open('a') as f:f.write(json.dumps(record)+'\n')
    if len(lanes)!=2:raise ValueError('Expected two registered GPU lanes')
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(lane,refs) for refs in lanes.values()]
        for future in futures:future.result()
    (ROOT/'scheduler-completed.json').write_text(json.dumps({'at':time.time(),'status':'completed'}))

if __name__=='__main__':main()
