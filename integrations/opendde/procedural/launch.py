"""One-shot, locked launcher for the user's new implementation pilot."""
import copy,fcntl,hashlib,json,os,subprocess,sys,time,uuid,urllib.request
from pathlib import Path
b=Path.home()/'.opendde_harness';repo=Path('/data/tyy/dev/protein_memory');root=b/'protea/procedural-live-20260929'
sys.path.insert(0,str(b/'protea/dream-matched-20260929/release'))
from launch_resources import check
from opendde_harness.config.opendde_harness import load_opendde_harness_config
from opendde_harness.plugin.protein_design.core.contracts import TaskSnapshot,TaskState,WorkflowConfig
from opendde_harness.plugin.protein_design.core.detached import TaskFileStore

def read(p):return json.loads(Path(p).read_text())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
with (b/'protea/.experiment-launch.lock').open('a') as lock:
 fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 assert not (root/'launch-result.json').exists() and not (root/'run').exists(),'Already attempted; inspect'
 assert not any(read(p).get('status') in {'queued','pending','running','starting'} for p in (b/'protein_design').glob('*/snapshot.json'))
 source=read(b/'protea/dream-matched-20260929/registration.json')
 cfg=read(source['private_config_source']);wf=read(b/'protein_design'/source['source_task']/'workflow.json')
 identity='protea-procedural-20-20260929';task=uuid.uuid5(uuid.NAMESPACE_URL,identity).hex
 wf.update(cycles=20,candidates_per_cycle=1,cycle_retry_limit=0,skip_failed_cycles=False,post_filter_enabled=False)
 wf.setdefault('metadata',{}).pop('task_id',None)
 cfg.setdefault('memory',{}).update(agentId=identity,backend='protea');cfg['memory'].pop('agent_id',None)
 cfg['plugins']['config']['protea'].update(base_url='http://127.0.0.1:18794')
 cfg['plugins']['config']['protea']['evolution'].update(enabled=True,dream_enabled=False,feedback_style='facts-only',strategy_policy='procedural-dream-v1')
 tools=cfg.setdefault('tools',{});tools['disabledTools']=sorted(set(tools.get('disabledTools',[]))|set(tools.pop('disabled_tools',[]))|{'protrek_sequence_search','protrek_structure_search'})
 resource=check(cfg)
 cap=json.load(urllib.request.urlopen('http://127.0.0.1:18794/api/v2/memory/protein/capabilities',timeout=20))
 assert 'procedural_advice' in json.dumps(cap)
 workflow=WorkflowConfig.model_validate(wf);assert workflow.seed==42 and workflow.fold_options.get('seeds')==[973520]
 sources={str(p):sha(p) for p in (repo/'src/protein_memory').rglob('*.py')}
 sources.update({str(p):sha(p) for p in (repo/'integrations/opendde/procedural').glob('*.py')})
 sources.update({p:sha(p) for p in source['source_sha256'] if p.startswith('/data/tyy/dev/release/OpenDDE-Harness/')})
 plan={'created_at':time.time(),'task_id':task,'identity':identity,'new_candidate_budget':20,'maximum_physical_folds':21,'dream_cutoffs':[10,20],'window':15,'memory_url':'http://127.0.0.1:18794','database':str(root/'memory/protein/evidence.sqlite3'),'sources':sources,'resource_check':resource,'fold_seed':workflow.fold_options['seeds'],'parent_seed':workflow.seed,'independent_confirmation':False,'model':source['model'],'agent_action_override':False}
 out=root/'run';out.mkdir();private=out/'config.json'
 with os.fdopen(os.open(private,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'w') as f:json.dump(cfg,f)
 parsed=load_opendde_harness_config(private);assert parsed.memory.agent_id==identity and str(parsed.agents.defaults.model)==plan['model']
 assert parsed.plugins.config['protea']['base_url']==plan['memory_url']
 registration=root/'registration.json';assert not registration.exists();registration.write_text(json.dumps(plan,indent=2)+'\n')
 store=TaskFileStore();store.create(task,workflow,TaskSnapshot(task_id=task,status=TaskState.QUEUED,target=workflow.target,total_cycles=20))
 runner=repo/'integrations/opendde/procedural/run.py';env=dict(os.environ);env['PYTHONPATH']=str(repo/'src')+':'+str(runner.parent)
 command=[str(b/'protea/venv/bin/python'),'-u',str(runner),'--task-id',task,'--task-root',str(b/'protein_design'),'--config',str(private),'--output',str(out/'results'),'--registration',str(registration)]
 with (b/'protein_design'/task/'worker.log').open('ab') as log:
  process=subprocess.Popen(command,env=env,cwd=str(repo),stdout=log,stderr=log,stdin=subprocess.DEVNULL,start_new_session=True)
 store.write_pid(task,process.pid)
 result={'task_id':task,'pid':process.pid,'directory':str(out),'identity':identity,'status':'spawned_unverified'}
 (root/'launch-result.json').write_text(json.dumps(result));print(json.dumps(result))
