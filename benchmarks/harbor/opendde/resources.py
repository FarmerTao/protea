"""Isolated paired study launcher and bounded health guardian."""
from __future__ import annotations
import argparse,fcntl,hashlib,json,os,signal,socket,subprocess,sys,time
from pathlib import Path
from urllib.request import Request,urlopen
import yaml
R=Path(os.environ["PROTEA_BENCHMARK_RUN_ROOT"]).resolve()
OLD=Path('/data/tyy/protea/experiments/il6-learning-restart-20261104-r25')
PY='/data/tyy/dev/opendde_harness/.venv/bin/python'
MPY='/data/tyy/dev/protein_memory/.venv/bin/python'
CLI='/data/tyy/dev/opendde_harness/.venv/bin/ddeharness'
HOST=socket.gethostname().split('.')[0]
STATE=R/'monitor'/HOST
STATE.mkdir(parents=True,exist_ok=True)
CONTAINER='canonical-control-duplicate-fixed-20261107-'+HOST
PLAN={}
ENV={**os.environ,'PYTHONPATH':f'{R}/source/harness:{R}/source/protea/src',
 'OPENDDE_HARNESS_NODE':'/home/zkln/.opendde_harness/runtime/node-v22.23.2-linux-x64/bin/node',
 'PROTEA_FOLDSEEK':str(R/'tools/foldseek/bin/foldseek'),
 'PROTEA_MMSEQS':str(R/'tools/mmseqs/bin/mmseqs'),
 'PROTEA_EMBEDDING_DIR':str(R/'models/bge-small-en-v1.5'),
 'PROTEA_STAGE_TIMEOUT_SECONDS':'600','PROTEA_STALL_ROOT':str(STATE/'stalls'),
 'OMP_NUM_THREADS':'4','OPENBLAS_NUM_THREADS':'4','MKL_NUM_THREADS':'4'}

def save(path,data):
    tmp=path.with_name(path.name+'.tmp');tmp.write_text(json.dumps(data,indent=2));os.replace(tmp,path)

def run(args,timeout=120,env=None):
    return subprocess.run(args,cwd=R,env=env or ENV,text=True,capture_output=True,timeout=timeout,check=True)

def verify_source():
    rows=json.loads((R/'source-manifest.json').read_text())
    for name,sha in rows.items():
        if hashlib.sha256((R/'source'/name).read_bytes()).hexdigest()!=sha:raise RuntimeError('Frozen source changed: '+name)

def health(port=20405):
    with urlopen(f'http://127.0.0.1:{port}/health',timeout=20) as response:return json.load(response)

def compute(name=CONTAINER,port=20405,gpu_uuid=None,output=None):
    existing=subprocess.run(['docker','inspect',name],capture_output=True,text=True)
    if existing.returncode==0:
        info=json.loads(existing.stdout)[0]
        if (info['Config'].get('Labels') or {}).get('protea.study')!=R.name:raise RuntimeError('Container ownership mismatch')
        if not info['State']['Running']:raise RuntimeError('Owned compute exited; inspect before restarting')
        if gpu_uuid and not any(gpu_uuid in (q.get('DeviceIDs') or []) for q in info['HostConfig'].get('DeviceRequests',[])):raise RuntimeError('Existing owned compute is bound to a different GPU')
        return
    with socket.socket() as s:s.bind(('127.0.0.1',port))
    old=json.loads((OLD/'migration/compute-template.json').read_text())[0]
    args=['docker','run','-d','--name',name,'--label','protea.study='+R.name,'--gpus',('device='+gpu_uuid if gpu_uuid else 'all'),'--ipc','host','-p',f'127.0.0.1:{port}:8080','-w','/tmp','--entrypoint','/bin/bash']
    for m in old['Mounts']:args+=['-v',m['Source']+':'+m['Destination']+('' if m['RW'] else ':ro')]
    overrides={'PROTEIN_DESIGN_OUTPUT_PATH':str(output or R/'compute-output'/HOST),'PYTHONPATH':f'{R}/source/harness:/data/tyy/cache/zkln-02-opendde-runtime/runtime-code/0.0.4-6cd7954a5e3533930922:/data/tyy/cache/zkln-02-opendde-runtime/runtime-code/0.0.4-6cd7954a5e3533930922/external/opendde:/opt/protenix:/opt/developability/vendor_python:/opt/developability/src',
      'STRUCTPRED_OPENDDE_MODEL_NAME':'opendde_v1',
      'STRUCTPRED_OPENDDE_CODE_DIR':'/data/tyy/cache/zkln-02-opendde-runtime/runtime-code/0.0.4-6cd7954a5e3533930922/external/opendde',
      'OPENDDE_HARNESS_WEIGHTS_DIR':str(R/'weights'),'STRUCTPRED_OPENDDE_COMMON_DIR':'/data/tyy/agent_benchmark/harness/opendde_data/common',
      'OPENDDE_HARNESS_COMPUTE_IDLE_SECONDS':'0','OPENDDE_HARNESS_PROTEIN_DESIGN_MAX_CONCURRENT':'4',
      'OPENDDE_HARNESS_PROTEIN_SOLUBLE_MPNN_WEIGHTS_PATH':'/data/tyy/protea/experiments/il6-r5-preflight/solublempnn_v_48_020.pt',
      'OMP_NUM_THREADS':'4','OPENBLAS_NUM_THREADS':'4','MKL_NUM_THREADS':'4'}
    for value in old['Config']['Env']:
        if value.partition('=')[0] not in overrides:args+=['-e',value]
    for key,value in overrides.items():args+=['-e',key+'='+value]
    args+=['sha256:e8e9cf6f002d535145dff6cafc9aebb42506f566d4fcbfaf192f8b8f68ce604f','-lc','exec /root/miniconda3/bin/python -m uvicorn opendde_harness.plugin.protein_design.servers.api:create_app --factory --host 0.0.0.0 --port 8080']
    result=run(args);save(STATE/(name+'.json'),{'container':name,'id':result.stdout.strip(),'started_at':time.time()})
    for _ in range(30):
        try:
            if health(port).get('status')=='ok':return
        except OSError:pass
        time.sleep(2)
    raise RuntimeError('Owned compute did not become healthy')


def rpc(d,operation,args=None):
    conf=json.loads((d/'config.json').read_text())['plugins']['config']['protea']
    request=Request(conf['base_url']+'/rpc',data=json.dumps({'project':conf['project_id'],'owner_type':'agent','owner_id':'default','operation':operation,'arguments':args or {}}).encode(),headers={'Content-Type':'application/json','Authorization':'Bearer '+(d/'token').read_text().strip()})
    with urlopen(request,timeout=30) as response:return json.load(response)['result']

def service(d,name,args):
    marker=d/(name+'.pid')
    if marker.exists():
        pid=int(marker.read_text())
        if Path(f'/proc/{pid}/cmdline').exists():return
        raise RuntimeError(f'{name} exited; diagnose paid receipts before recovery')
    with (d/(name+'.log')).open('a') as output:
        p=subprocess.Popen(args,cwd=R,env={**ENV,'OPENDDE_HARNESS_TRACING':'1','OPENDDE_HARNESS_TRACING_DIR':str(d/'traces')},stdout=output,stderr=subprocess.STDOUT,start_new_session=True)
    marker.write_text(str(p.pid));time.sleep(1)
    if p.poll() is not None:raise RuntimeError(name+' failed at startup')
