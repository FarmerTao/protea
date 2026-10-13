"""H18 immutable source and one owned GPU lease per common-prefix seed queue."""
import argparse,fcntl,hashlib,json,os,subprocess,time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOT=Path('/data/tyy/protea-replay-dream-h18-20261008')
RUNTIME=ROOT/'runtime-science'
INHERITED=Path('/data/tyy/protea-structure-factorial-h12b-20261007/runtime-science-v1')
PY='/data/tyy/protea-diffusion-loop-20261003/local-memory-runtime/laya-venv/bin/python'
SEEDS=(129,130,131)
GPUS=('GPU-1ff44b4a-0ada-17dc-f50a-c30a2300d596','GPU-4b61613d-f396-13c5-5b03-6e184232c536','GPU-6c8be731-9da3-9bec-7c19-f96f1fd36159')
WORK=ROOT
ARMS=('evidence_review','replay_dream')
def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def environment():
    env=os.environ.copy();env.update(PYTHONDONTWRITEBYTECODE='1',TMPDIR=str(ROOT/'scratch'),PROTEA_CONFIG_PATH=str(ROOT/'private-runtime.json'),MKL_THREADING_LAYER='GNU',OMP_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1',MKL_NUM_THREADS='1',
      H18_ROOT=str(ROOT),H18_DURABLE_ROOT=str(ROOT),PROTEIN_MEMORY_LAYA_URL='http://127.0.0.1:8092',PROTEIN_MEMORY_LAYA_TIMEOUT='120',
      PYTHONPATH=f'{RUNTIME}:/data/tyy/protea-multimodal-trial-h17-20261008/runtime-science-05:/data/tyy/protea-dream-action-feedback-h14-20261008/runtime-science:{INHERITED}:/data/tyy/protea-multimodal-trial-h17-20261008/science-deps:/data/tyy/dev/release/OpenDDE-Harness',OPENDDE_HARNESS_NODE='/data/tyy/protea-diffusion-loop-20261003/runtime/node-v22.20.0')
    return env

def verify(reg):
    if reg['target']!='PDL1' or reg['seed'] not in SEEDS or reg['comparisons_per_round']!=2:raise ValueError('H18 target/seed/pair registration differs')
    if reg['model']!='deepseek/deepseek-v4-flash' or reg['protocol_schema']!='h18-complete-common-prefix-v1':raise ValueError('Wrong model/protocol')
    if (reg['model_completion_limit'],reg['provider_call_limit'],reg['per_call_limit'])!=(100000,36,8000):raise ValueError('Expanded model budget')
    if (reg.get('background_model_limit'),reg.get('background_output_limit'),reg.get('background_job_limit'),reg.get('background_per_job_calls'))!=(120,120000,3,40):raise ValueError('Background limits differ')
    if reg['kind']=='common_prefix':
        if reg['arm']!='common_prefix' or reg['rounds']!=2:raise ValueError('Prefix registration differs')
        expected=ROOT/'prefix'/f'h18-s{reg["seed"]}-common-prefix'
    elif reg['kind']=='scientific':
        if reg['arm'] not in ARMS or reg['rounds']!=10:raise ValueError('Arm registration differs')
        expected=ROOT/'science'/f'h18-s{reg["seed"]}-{reg["arm"]}'
        if Path(reg['prefix_output'])!=ROOT/'prefix'/f'h18-s{reg["seed"]}-common-prefix':raise ValueError('Wrong prefix')
    else:raise ValueError('Unknown H18 kind')
    if reg['identity']!=expected.name or Path(reg['output'])!=expected:raise ValueError('Wrong once-only identity/output')
    if reg['gpu_uuid']!=GPUS[SEEDS.index(reg['seed'])]:raise ValueError('Wrong seed lease')
    for source in reg['sources']:
        if digest(source['path'])!=source['sha256']:raise ValueError('Frozen source changed: '+source['path'])

def freeze():
    old=Path('/data/tyy/protea-multimodal-trial-h17-20261008/registrations-05/h17-s126-common-prefix.json')
    refs={r['path']:r for r in json.loads(old.read_text())['sources']}
    for row in refs.values():
        if digest(row['path'])!=row['sha256']:raise ValueError('Sealed inherited source changed: '+row['path'])
    harness=Path('/data/tyy/dev/release/OpenDDE-Harness/opendde_harness')
    files=list(RUNTIME.rglob('*.py'))+list((harness/'providers').rglob('*.py'))+list((ROOT/'assets').rglob('*'))+list((ROOT/'science-deps').rglob('*'))
    files=[p for p in files if p.is_file()]
    files += [harness/'cli/_helpers.py',harness/'plugin/protein_design/agents/profiles.py']
    files += [RUNTIME/name for name in ('PROTOCOL.md','ENVIRONMENT.md','environment-spec.json')]
    files += [ROOT/'private-runtime.json']
    files += [p for p in (ROOT/'retrieval-inputs').rglob('*') if p.is_file() and '-tmp/' not in str(p)]
    for p in files:
        if '__pycache__' not in str(p):refs[str(p)]={'path':str(p),'sha256':digest(p)}
    sources=sorted(refs.values(),key=lambda r:r['path']);regdir=ROOT/'registrations-05';regdir.mkdir(exist_ok=False);groups=[]
    for seed,gpu in zip(SEEDS,GPUS):
        prefix=ROOT/'prefix'/f'h18-s{seed}-common-prefix';paths=[]
        offset=SEEDS.index(seed)%2;order=ARMS[offset:]+ARMS[:offset]
        for kind,arm,rounds in [('common_prefix','common_prefix',2),*[('scientific',a,10) for a in order]]:
            identity=prefix.name if kind=='common_prefix' else f'h18-s{seed}-{arm}'
            reg={'identity':identity,'kind':kind,'arm':arm,'seed':seed,'target':'PDL1','model':'deepseek/deepseek-v4-flash','rounds':rounds,'comparisons_per_round':2,'gpu_uuid':gpu,'output':str(prefix if kind=='common_prefix' else ROOT/'science'/identity),'prefix_output':str(prefix),'sources':sources,'protocol_schema':'h18-complete-common-prefix-v1','reward':'admission_gated_pair_iptm_delta','background_model_limit':120,'background_output_limit':120000,'background_job_limit':3,'background_per_job_calls':40,'model_completion_limit':100000,'provider_call_limit':36,'per_call_limit':8000}
            verify(reg);path=regdir/(identity+'.json');path.write_text(json.dumps(reg,indent=2));paths.append(str(path))
        groups.append(paths)
    cohort={'groups':groups,'scientific_arms':6,'shared_prefixes':3,'logical_slots':240,'physical_prefix_pairs':12,'max_backbones':60,'max_physical_refolds':168,'max_original_samples':60,'max_changed_samples':108,'source_count':len(sources),'physical_pairs':108,'max_native_calls':477,'max_design_calls':108,'max_dream_calls':360,'max_review_calls':9,'max_reflection_calls':369,'max_laya_calls':54,'max_background_jobs':18,'execution_host':'zkln-05','result_storage':'server /data only'}
    with (ROOT/'cohort-05.json').open('x') as stream:json.dump(cohort,stream,indent=2)
    print(json.dumps(cohort))

def seal(reg,code,stage=None):
    folder=Path(reg['output']);folder.mkdir(parents=True,exist_ok=True);path=folder/'run-status.json'
    status=json.loads(path.read_text()) if path.exists() else {}
    if code or status.get('status') not in ('completed','failed'):status.update(status='failed',failure_stage=stage or 'worker_exit')
    rows_path=folder/'evaluation-slots.jsonl';rows=[json.loads(x) for x in rows_path.read_text().splitlines()] if rows_path.exists() else []
    seen={x['slot'] for x in rows};total=reg['rounds']*4
    from .run import append
    for slot in range(1,total+1):
        if slot not in seen:append(rows_path,{'slot':slot,'status':'not_attempted','origin':'terminal_remainder','evidence_id':reg['identity']+':slot'+str(slot)})
    status.update(identity=reg['identity'],worker_exit_code=code,guard_sealed_at=time.time(),slots=total,scored=sum(x['status']=='completed' for x in rows),failed=sum(x['status']=='failed' for x in rows),not_attempted=total-len(rows))
    path.write_text(json.dumps(status,indent=2))

def seed_queue(paths):
    regs=[json.loads(Path(p).read_text()) for p in paths]
    for reg in regs:
        verify(reg)
        if Path(reg['output']).exists():raise ValueError('Original output exists; never restart '+reg['identity'])
    try:return run_seed_queue(paths)
    except Exception as exc:
        results=[]
        for reg in regs:
            if not Path(reg['output']).exists():
                seal(reg,1,'queue_preflight_or_guard_failure')
                results.append({'identity':reg['identity'],'exit_code':1,'started':False,
                                'error_type':type(exc).__name__,'error':str(exc)})
        if not results:raise
        return results

def run_seed_queue(paths):
    regs=[json.loads(Path(p).read_text()) for p in paths]
    for reg in regs:
        verify(reg)
        if Path(reg['output']).exists():raise ValueError('Original output exists; never restart '+reg['identity'])
    gpu=regs[0]['gpu_uuid'];lease=Path('/data/tyy/protea-diffusion-loop-20261003/leases')/(gpu+'.lock')
    with lease.open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);samples=[]
        for _ in range(3):
            raw=subprocess.check_output(['nvidia-smi','--id='+gpu,'--query-gpu=memory.free,memory.used,utilization.gpu','--format=csv,noheader,nounits'],text=True,timeout=10)
            free,used,util=map(int,raw.strip().split(','));samples.append({'at':time.time(),'free_mib':free,'used_mib':used,'utilization':util})
            if used>=500 or free<24000:raise RuntimeError('GPU busy; no eviction')
            time.sleep(2)
        (ROOT/'resources').mkdir(exist_ok=True);(ROOT/'resources'/f'seed-{regs[0]["seed"]}.json').write_text(json.dumps(samples,indent=2));results=[]
        for index,(path,reg) in enumerate(zip(paths,regs)):
            if index and results[0]['exit_code']!=0:
                seal(reg,1,'common_prefix_failed');results.append({'identity':reg['identity'],'exit_code':1,'started':False});continue
            env=environment();env['PROTEA_LEASE_IDENTITY']=reg['identity'];log=ROOT/'logs'/(reg['identity']+'.log');log.parent.mkdir(exist_ok=True)
            with log.open('x') as stream:
                cmd=[PY,'-m','benchmarks.replay_trial.run','--registration',path]
                process=subprocess.Popen(cmd,cwd=RUNTIME,env=env,stdout=stream,stderr=subprocess.STDOUT)
                (ROOT/'handles').mkdir(exist_ok=True);(ROOT/'handles'/(reg['identity']+'.json')).write_text(json.dumps({'pid':process.pid,'argv':cmd,'at':time.time()}));code=process.wait()
            seal(reg,code);verify(reg);results.append({'identity':reg['identity'],'exit_code':code,'started':True})
        return results

def schedule():
    ready=json.loads((ROOT/'READY.json').read_text())
    if ready.get('status')!='passed':raise RuntimeError('Prelaunch checks/witness incomplete')
    cohort=json.loads((ROOT/'cohort-05.json').read_text())
    if digest(ROOT/'cohort-05.json')!=ready['cohort_sha256']:raise ValueError('Cohort changed after READY')
    with (ROOT/'launch.claim').open('x') as f:f.write(json.dumps({'pid':os.getpid(),'at':time.time()}))
    state={'pid':os.getpid(),'status':'running','started_at':time.time()};(ROOT/'controller.json').write_text(json.dumps(state,indent=2))
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:results=list(pool.map(seed_queue,cohort['groups']))
        state.update(status='failed' if any(r['exit_code'] for group in results for r in group) else 'completed',results=results)
    except Exception as exc:state.update(status='failed',error_type=type(exc).__name__,error=str(exc));raise
    finally:state['finished_at']=time.time();(ROOT/'controller.json').write_text(json.dumps(state,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('command',choices=['freeze','schedule']);a=p.parse_args()
    if a.command=='freeze':freeze()
    else:schedule()
