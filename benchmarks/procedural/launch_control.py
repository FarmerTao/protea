"""Admit one reference alongside the named pilot; Fold stays server-serialized."""
import fcntl,hashlib,json,os,sqlite3,subprocess,sys,time,uuid
from pathlib import Path
from opendde_harness.config.opendde_harness import load_opendde_harness_config
from opendde_harness.plugin.protein_design.core.contracts import TaskSnapshot,TaskState,WorkflowConfig
from opendde_harness.plugin.protein_design.core.detached import TaskFileStore
from opendde_harness.plugin.protein_design.servers import local_service as ls

b=Path.home()/'.opendde_harness';repo=Path('/data/tyy/dev/protein_memory');root=b/'protea/procedural-reference-20260929'
read=lambda p:json.loads(Path(p).read_text())
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
with (b/'protea/.experiment-launch.lock').open('a') as lock:
 fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 assert not root.exists(),'Attempt already reserved; inspect, no relaunch'
 old=read(b/'protea/procedural-live-20260929/registration.json');pilot=old['task_id']
 for p,h in old['sources'].items():assert sha(p)==h,'Pilot source changed'
 active=[p.parent.name for p in (b/'protein_design').glob('*/snapshot.json') if read(p).get('status') in {'queued','pending','running','starting'}]
 assert set(active).issubset({pilot}),'Unexpected task; max two admitted'
 cfg=read(b/'protea/procedural-live-20260929/run/config.json')
 service=ls.read_state();assert service['code_id']=='9f8eb4c41946d090ac55be313b07b40f3fae1e29b90f3b4386d44db6a2dc1707'
 h=ls.service_health(service['url'],cfg['plugins']['config']['protein-design']['compute_token']);assert h and h['status']=='ok'
 w=h['workers'];assert w['queue']=={'max_concurrent':1,'running':0,'queued':0},'Wait for an idle Fold admission point'
 assert {x['task_id'] for x in w['task_leases']}.issubset({pilot}) and all(not x.get('jobs') for x in w['gpu_leases'])
 gpu=subprocess.check_output(['nvidia-smi','--id=6','--query-gpu=uuid,memory.free','--format=csv,noheader,nounits'],text=True).strip().split(',')
 assert gpu[0].strip()=='GPU-7b842767-722f-cde7-5c9e-b9f8afa724bf' and int(gpu[1])>=24000
 identity='protea-procedural-reference-20260929';task=uuid.uuid5(uuid.NAMESPACE_URL,identity).hex
 with sqlite3.connect(Path(old['database']).resolve().as_uri()+'?mode=ro',uri=True) as db:
  assert not any(json.loads(s)[-1]==identity for (s,) in db.execute('SELECT DISTINCT scope FROM memories'))
 source=read(b/'protea/dream-matched-20260929/registration.json')
 wf=read(b/'protein_design'/source['source_task']/'workflow.json')
 wf.update(cycles=20,candidates_per_cycle=1,cycle_retry_limit=0,skip_failed_cycles=False,post_filter_enabled=False);wf.setdefault('metadata',{}).pop('task_id',None)
 workflow=WorkflowConfig.model_validate(wf);assert workflow.seed==old['parent_seed'] and workflow.fold_options['seeds']==old['fold_seed']
 cfg['memory']['agentId']=identity;cfg['memory'].pop('agent_id',None)
 root.mkdir();out=root/'run';out.mkdir();private=out/'config.json'
 with os.fdopen(os.open(private,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as f:json.dump(cfg,f)
 parsed=load_opendde_harness_config(private);assert parsed.memory.agent_id==identity and str(parsed.agents.defaults.model)==old['model']
 runner=repo/'benchmarks/procedural/control_run.py';plan={**old,'task_id':task,'identity':identity,'created_at':time.time(),'condition':'ordinary_memory_no_dream','comparison':'exploratory reference, not a randomized common-prefix benchmark','sources':{**old['sources'],str(runner):sha(runner),str(Path(__file__).resolve()):sha(__file__)},'parallel_agent_limit':2,'fold_max_concurrent':1}
 registration=root/'registration.json';registration.write_text(json.dumps(plan,indent=2)+'\n')
 store=TaskFileStore();assert not (b/'protein_design'/task).exists();store.create(task,workflow,TaskSnapshot(task_id=task,status=TaskState.QUEUED,target=workflow.target,total_cycles=20))
 env=dict(os.environ);env['PYTHONPATH']=str(repo/'src')+':'+str(repo/'integrations/opendde/procedural')
 command=[str(b/'protea/venv/bin/python'),'-u',str(runner),'--task-id',task,'--task-root',str(b/'protein_design'),'--config',str(private),'--output',str(out/'results'),'--registration',str(registration)]
 with (b/'protein_design'/task/'worker.log').open('ab') as log:
  p=subprocess.Popen(command,env=env,cwd=str(repo),stdout=log,stderr=log,stdin=subprocess.DEVNULL,start_new_session=True)
 store.write_pid(task,p.pid);result={'task_id':task,'pid':p.pid,'directory':str(out),'identity':identity,'status':'spawned_unverified'}
 (root/'launch-result.json').write_text(json.dumps(result));print(json.dumps(result))
