"""Once-only three-GPU scheduler: each arm runs seeds 108,109,110 in order."""
import concurrent.futures,json,os,subprocess,time
from pathlib import Path
from .guard import ROOT,PY,digest,seal

def seal_unstarted(r,code):
    output=Path(r['output'])
    if (output/'run-status.json').exists():return
    seal(r,code)
    p=output/'run-status.json';state=json.loads(p.read_text())
    if not (ROOT/'handles'/(r['identity']+'.json')).exists():state['failure_stage']='guard_before_worker'
    p.write_text(json.dumps(state,indent=2))
    (output/'registration.json').write_text(json.dumps(r,indent=2))

def queue(arm,registrations):
    events=[]
    for row in registrations:
        path=Path(row['path']);r=json.loads(path.read_text())
        if r['arm']!=arm:continue
        if digest(path)!=row['sha256']:raise ValueError('Frozen registration changed')
        identity=r['identity'];logpath=ROOT/'logs'/(identity+'.log')
        env=os.environ.copy();env['PYTHONPATH']=str(ROOT/'runtime-science')+':/home/zkln/.opendde_harness/protea/antibody-panel-20261004/science-deps:/data/tyy/dev/release/OpenDDE-Harness'
        with logpath.open('x') as log:
            p=subprocess.Popen([PY,'-m','benchmarks.agent_policy_memory.guard',str(path)],
                cwd=ROOT/'runtime-science',env=env,stdout=log,stderr=subprocess.STDOUT)
            event={'identity':identity,'controller_pid':p.pid,'started_at':time.time(),'registration':str(path)}
            (ROOT/'controllers'/(identity+'.json')).write_text(json.dumps(event,indent=2))
            code=p.wait()
            seal_unstarted(r,code)
            event.update(exit_code=code,finished_at=time.time());events.append(event)
            (ROOT/'controllers'/(identity+'.json')).write_text(json.dumps(event,indent=2))
    return events

def main():
    cohort=json.loads((ROOT/'cohort.json').read_text())
    claim=ROOT/'science-schedule-claim.json'
    with claim.open('x') as stream:json.dump({'pid':os.getpid(),'at':time.time(),'cohort_sha256':digest(ROOT/'cohort.json')},stream)
    for name in ('logs','controllers'):(ROOT/name).mkdir(exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        futures=[executor.submit(queue,arm,cohort['registrations']) for arm in cohort['arms']]
        events=[item for future in futures for item in future.result()]
    (ROOT/'schedule-result.json').write_text(json.dumps({'status':'terminal','events':events,'finished_at':time.time()},indent=2))

if __name__=='__main__':main()
