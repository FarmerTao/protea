"""One Harbor-owned trial; launch exactly once, preserve unknown outcomes."""
import signal,traceback
from resources import *
arm=sys.argv[1];assert arm in ('control','memory')
d=R/'seed-46'/arm
cancelled=False
def cancel(*_):
 global cancelled
 cancelled=True
signal.signal(signal.SIGTERM,cancel)
signal.signal(signal.SIGINT,cancel)
parent=os.getppid()
def alive(pid):
 p=Path('/proc')/str(pid)/'cmdline'
 return p.exists() and bool(p.read_bytes())
def stop_task():
 from opendde_harness.plugin.protein_design.core.detached import TaskFileStore
 for p in (d/'tasks').glob('*/snapshot.json'):
  snapshot=json.loads(p.read_text())
  if snapshot['status'] not in ['completed','failed','stopped']:
   TaskFileStore(d/'tasks').request_stop(snapshot['task_id'])
def cleanup(snapshot):
 # Do not terminate workers with unknown in-flight calls or queues.
 for _ in range(120):
  ws=list((d/'tasks').glob('*/worker.json'))
  if not any(alive(json.loads(w.read_text())['pid']) for w in ws):break
  time.sleep(2)
 else:
  save(d/'cleanup.json',dict(status='pending',reason='scientific worker still alive'));return
 a=json.loads((d/'assignment.json').read_text())
 for _ in range(360):
  q=health(a['port']).get('workers',{}).get('queue',{})
  status=rpc(d,'status') if arm=='memory' else {}
  jobs=status.get('native_memory',{}).get('jobs',[])+status.get('dream_jobs',[])
  pending=[j for j in jobs if j.get('status') in ['queued','running','running_or_interrupted','claimed','pending']]
  if not pending and not q.get('running') and not q.get('queued'):break
  time.sleep(10)
 else:
  save(d/'cleanup.json',dict(status='pending',reason='queue not drained',memory=status));return
 save(d/'final-memory-status.json',status)
 for name in ['dream-worker','memory-server']:
  p=d/(name+'.pid')
  if p.exists() and alive(int(p.read_text())):
   pid=int(p.read_text())
   assert str(d).encode() in (Path('/proc')/str(pid)/'cmdline').read_bytes()
   os.kill(pid,signal.SIGTERM)
 info=json.loads(run(['docker','inspect',a['container']]).stdout)[0]
 assert info['Config']['Labels']['protea.study']==R.name
 run(['docker','stop','-t','15',a['container']],timeout=30)
 save(d/'cleanup.json',dict(status='closed',at=time.time(),container=a['container']))
def main():
 verify_source()
 assert json.loads((R/'preflight.json').read_text())['status']=='passed'
 assert (R/'witness.json').exists(),'independent environment witness required'
 marker=d/'launch-attempt.json'
 with marker.open('x') as f:json.dump(dict(at=time.time(),harbor_parent=parent,driver_pid=os.getpid()),f)
 if arm=='memory':
  service(d,'dream-worker',[PY,'-m','protea.memory.mv2_dream','--config',str(d/'config.json'),'--state',str(d/'dream')])
 env={**ENV,'OPENDDE_HARNESS_PROTEIN_DESIGN_ROOT':str(d/'tasks'),'OPENDDE_HARNESS_TRACING':'1','OPENDDE_HARNESS_TRACING_DIR':str(d/'traces')}
 # A timeout is an unknown launch outcome: never retry this command.
 result=subprocess.run([PY,CLI,'protein-design','start','--config',str(d/'design.yaml'),'--opendde-config',str(d/'config.json'),'--json'],env=env,cwd=R,capture_output=True,text=True,timeout=180)
 (d/'launch.stdout').write_text(result.stdout);(d/'launch.stderr').write_text(result.stderr)
 if result.returncode:raise RuntimeError('Harness start failed; inspect launch.stderr')
 last=None
 while True:
  if cancelled or os.getppid()!=parent:stop_task()
  paths=list((d/'tasks').glob('*/snapshot.json'))
  if len(paths)!=1:raise RuntimeError('Expected one task snapshot')
  p=paths[0];s=json.loads(p.read_text());digest=hashlib.sha256(p.read_bytes()).hexdigest()
  if digest!=last:
   with (d/'history.jsonl').open('a') as f:f.write(json.dumps(dict(at=time.time(),snapshot=s))+'\n')
   last=digest
  save(d/'progress.json',{k:s.get(k) for k in ['task_id','status','cycle','total_cycles','phase','error']})
  if s['status'] in ['completed','failed','stopped']:break
  worker=p.parent/'worker.json'
  if worker.exists() and not alive(json.loads(worker.read_text())['pid']):raise RuntimeError('Scientific worker exited without terminal snapshot')
  time.sleep(15)
 save(d/'final-snapshot.json',s)
 best=s.get('best_candidate') or {}
 save(d/'result.json',dict(arm=arm,seed=46,target_cycles=30,status=s['status'],cycles=s.get('cycle'),best_objective=best.get('objective'),task_id=s['task_id'],actual_bill='unknown; provider receipts retained',snapshot_sha256=last))
 cleanup(s)
if __name__=='__main__':
 try:main()
 except BaseException:
  (d/'driver-error.txt').write_text(traceback.format_exc())
  stop_task()
  # Preserve resources and receipts for diagnosis; no paid retry.
  raise
