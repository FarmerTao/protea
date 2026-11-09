import json,sys,time
from pathlib import Path
from resources import *
verify_source()
results={}
for arm in ['control','memory']:
 d=R/'seed-46'/arm
 a=json.loads((d/'assignment.json').read_text())
 compute(a['container'],a['port'],a['uuid'],d/'compute-output')
 kernel=run(['docker','exec',a['container'],'/root/miniconda3/bin/python','-c','import torch; torch.manual_seed(42); x=torch.randn(8,8,device="cuda"); assert torch.isfinite(x@x).all(); print(torch.__version__,torch.cuda.get_device_name())']).stdout
 val=run([PY,CLI,'protein-design','validate','--config',str(d/'design.yaml'),'--opendde-config',str(d/'config.json'),'--json'])
 (d/'validation.json').write_text(val.stdout)
 probe="from pathlib import Path; from opendde_harness.cli._helpers import load_runtime_config,make_lazy_provider; from opendde_harness.config.opendde_harness import load_opendde_harness_config; from opendde_harness.cli._plugin_stack import build_plugin_registry,maybe_build_memory_backend; import sys; p=Path(sys.argv[1]); runtime=load_runtime_config(str(p));cfg=load_opendde_harness_config(p);backend=maybe_build_memory_backend(runtime.workspace_path,cfg,registry=build_plugin_registry(cfg),provider=make_lazy_provider(runtime),model=runtime.agents.defaults.model);assert (backend is not None)==(sys.argv[2]=='memory');print(type(backend).__module__,type(backend).__name__)"
 backend=run([PY,'-c',probe,str(d/'config.json'),arm]).stdout
 results[arm]=dict(cuda=kernel,backend=backend,port=a['port'])
d=R/'seed-46/memory'
service(d,'memory-server',[MPY,'-m','protea.server','--root',str(d/'archive'),'--project',R.name,'--user-id','default','--agent-id','default','--model-dir',str(R/'models/bge-small-en-v1.5'),'--token-file',str(d/'token'),'--port','21630','--artifact-root',str(R)])
for _ in range(60):
 try:
  status=rpc(d,'status');assert status['total_cases']==status['total_skills']==0
  save(d/'initial-memory-status.json',status);break
 except OSError:time.sleep(1)
else:raise RuntimeError('Memory startup failed')
save(R/'preflight.json',dict(status='passed',model_calls=0,fold_calls=0,results=results))
print(json.dumps(results))
