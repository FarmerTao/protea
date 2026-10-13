from pathlib import Path
import os,json,socket,subprocess,shutil,time
root=Path.home()/'.opendde_harness/protea/antibody-panel-20261004/context-memory-panel-v1';repo=Path('/data/tyy/dev/protein_memory')
runtime=Path('/data/tyy/protea-diffusion-loop-20261003/local-memory-runtime');port=18827
with socket.socket() as s:assert s.connect_ex(('127.0.0.1',port))!=0
root.mkdir(parents=True,exist_ok=False);mem=root/'memory';mem.mkdir()
(mem/'everos.toml').write_text('[llm]\nmodel="harness-model-service"\napi_key="harness-placeholder-not-a-key"\nbase_url="http://harness-model-service.invalid"\n[multimodal]\nmodel="harness-model-service"\napi_key="harness-placeholder-not-a-key"\nbase_url="http://harness-model-service.invalid"\n')
shutil.copy2(runtime/'memory-venv/lib/python3.12/site-packages/everos/config/default_ome.toml',mem/'ome.toml')
env=dict(os.environ,PYTHONPYCACHEPREFIX=str(root/'pycache'),PYTHONPATH=str(repo/'src')+':/data/tyy/dev/release/OpenDDE-Harness',OPENDDE_HARNESS_NODE='/data/tyy/protea-diffusion-loop-20261003/runtime/node-v22.20.0',CUDA_VISIBLE_DEVICES='',OMP_NUM_THREADS='4',PROTEIN_MEMORY_LAYA_URL='http://127.0.0.1:8093',PROTEIN_MEMORY_ARTIFACT_ROOTS=str(root.parent),PROTEIN_MEMORY_FOLDSEEK=str(root.parent/'tools/foldseek-official-avx2/foldseek/bin/foldseek'))
cmd=[str(runtime/'memory-venv/bin/python'),'-m','opendde_harness.plugin.memory.protea.server','--root',str(mem),'--config',str(Path.home()/'.opendde_harness/config.json'),'--port',str(port)]
with (root/'service.log').open('w') as log:p=subprocess.Popen(cmd,env=env,cwd=repo,stdout=log,stderr=log,stdin=subprocess.DEVNULL,start_new_session=True)
receipt=dict(pid=p.pid,port=port,root=str(root),started_at=time.time(),scientific=False,role='isolated prospective panel memory service; no scientific run yet',config_origin='existing host configuration; credentials not exported')
(root/'startup.json').write_text(json.dumps(receipt,indent=2));print(json.dumps(receipt))
