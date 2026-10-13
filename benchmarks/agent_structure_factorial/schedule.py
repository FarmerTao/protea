"""Once-only seed queues, each GPU runs fixed counterbalanced five-arm order."""
import concurrent.futures,json,os,subprocess,time
from pathlib import Path
from .config import ROOT,RUNTIME,PY,SEEDS,ORDERS
from .guard import digest,seal,verify
def queue(seed,rows):
    events=[]
    for arm in ORDERS[seed]:
        row=next(x for x in rows if x['seed']==seed and x['arm']==arm)
        path=Path(row['path']);r=json.loads(path.read_text())
        if digest(path)!=row['sha256']:raise ValueError('Registration changed')
        verify(r)
        identity=r['identity'];env=os.environ.copy()
        env['PYTHONPATH']=str(RUNTIME)+':/home/zkln/.opendde_harness/protea/antibody-panel-20261004/science-deps:/data/tyy/dev/release/OpenDDE-Harness'
        env['PYTHONDONTWRITEBYTECODE']='1'
        with (ROOT/'logs'/(identity+'.log')).open('x') as log:
            p=subprocess.Popen([PY,'-m','benchmarks.agent_structure_factorial.guard',str(path)],cwd=RUNTIME,env=env,stdout=log,stderr=subprocess.STDOUT)
            event={'identity':identity,'seed':seed,'arm':arm,'controller_pid':p.pid,'started_at':time.time()}
            receipt=ROOT/'controllers'/(identity+'.json');receipt.write_text(json.dumps(event,indent=2))
            code=p.wait();seal(r,code)
            (Path(r['output'])/'registration.json').write_text(json.dumps(r,indent=2))
            event.update(exit_code=code,finished_at=time.time());receipt.write_text(json.dumps(event,indent=2));events.append(event)
    return events
def main():
    cohort=json.loads((ROOT/'cohort.json').read_text())
    with (ROOT/'science-schedule-claim.json').open('x') as f:json.dump({'pid':os.getpid(),'at':time.time(),'cohort_sha256':digest(ROOT/'cohort.json')},f)
    for n in ('controllers','logs'):(ROOT/n).mkdir(exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures=[pool.submit(queue,seed,cohort['registrations']) for seed in SEEDS]
        events=[x for future in futures for x in future.result()]
    (ROOT/'schedule-result.json').write_text(json.dumps({'status':'terminal','events':events,'finished_at':time.time()},indent=2))
if __name__=='__main__':main()
