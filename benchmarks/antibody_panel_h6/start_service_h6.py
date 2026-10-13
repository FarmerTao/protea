from pathlib import Path
import os,shutil,socket,subprocess,json,time
ROOT=Path('/data/tyy/protea-h6-design-20261005');rt=ROOT/'runtime'
runtime=Path('/data/tyy/protea-diffusion-loop-20261003/local-memory-runtime');port=18830
with socket.socket() as s:
 if s.connect_ex(('127.0.0.1',port))==0:raise RuntimeError('Existing port; no restart')
r=ROOT/'context-memory';r.mkdir(exist_ok=False);m=r/'memory';m.mkdir()
(m/'everos.toml').write_text('[llm]\nmodel="harness-model-service"\napi_key="harness-placeholder-not-a-key"\nbase_url="http://harness-model-service.invalid"\n[multimodal]\nmodel="harness-model-service"\napi_key="harness-placeholder-not-a-key"\nbase_url="http://harness-model-service.invalid"\n')
shutil.copy2(runtime/'memory-venv/lib/python3.12/site-packages/everos/config/default_ome.toml',m/'ome.toml')
env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=str(rt)+':/data/tyy/dev/release/OpenDDE-Harness',CUDA_VISIBLE_DEVICES='',OMP_NUM_THREADS='4',OPENDDE_HARNESS_NODE='/data/tyy/protea-diffusion-loop-20261003/runtime/node-v22.20.0',PROTEIN_MEMORY_LAYA_URL='http://127.0.0.1:8093',PROTEIN_MEMORY_ARTIFACT_ROOTS=str(ROOT)+':/home/zkln/.opendde_harness/protea/antibody-panel-20261004',PROTEIN_MEMORY_FOLDSEEK='/home/zkln/.opendde_harness/protea/antibody-panel-20261004/tools/foldseek-official-avx2/foldseek/bin/foldseek')
with (r/'service.log').open('x') as f:
 p=subprocess.Popen([str(runtime/'memory-venv/bin/python'),'-m','opendde_harness.plugin.memory.protea.server','--root',str(m),'--config',str(Path.home()/'.opendde_harness/config.json'),'--port',str(port)],cwd=rt,env=env,stdout=f,stderr=f,stdin=subprocess.DEVNULL,start_new_session=True)
d={'pid':p.pid,'port':port,'started_at':time.time(),'root':str(m),'runtime':str(rt)}
(r/'startup.json').write_text(json.dumps(d,indent=2));print(json.dumps(d))
