"""Bounded fixed-position ProteinMPNN witness; no scientific rerun."""
import concurrent.futures,fcntl,json,os,subprocess,time
from pathlib import Path
ROOT=Path('/data/tyy/protea-antibody-panel-20261003/mpnn-witness-v2')
LEASE=Path('/data/tyy/protea-diffusion-loop-20261003/leases')
PY='/home/zhangjx/anaconda3/envs/boltzgen/bin/python'
WORKER='/data/tyy/dev/protein_memory/benchmarks/diffusion_loop/mpnn_compat_worker.py'
def run(pair):
 target,index=pair;out=ROOT/target;result={'scientific':False,'target':target,'status':'checking','pid':os.getpid()};lock=None
 status=out/'mpnn-status.json'
 if status.exists():raise RuntimeError('Existing witness; do not restart')
 try:
  prep=json.loads((out/'input.json').read_text());gpu=subprocess.check_output(['nvidia-smi','-i',str(index),'--query-gpu=uuid','--format=csv,noheader'],text=True).strip()
  lock=(LEASE/(gpu+'.lock')).open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  free=int(subprocess.check_output(['nvidia-smi','-i',gpu,'--query-gpu=memory.free','--format=csv,noheader,nounits'],text=True).strip())
  if free<12000:raise RuntimeError('Insufficient spare GPU memory')
  cmd=[PY,WORKER,'--pdb_path',prep['pdb_path'],'--pdb_path_chains',' '.join(prep['designed_chains']),'--fixed_positions_jsonl',str(out/'fixed.json'),'--out_folder',str(out/'output'),'--num_seq_per_target','1','--sampling_temp','0.1','--seed',str(88200+index),'--path_to_model_weights','/data/tyy/opendde-harness-v1-assets/weights/soluble_mpnn','--model_name','solublempnn_v_48_020']
  result.update(status='running',command=cmd,gpu_uuid=gpu,free_mib=free,started_at=time.time());status.write_text(json.dumps(result,indent=2))
  with (out/'mpnn.log').open('w') as log:
   proc=subprocess.Popen(cmd,env=dict(os.environ,CUDA_VISIBLE_DEVICES=gpu),stdout=log,stderr=subprocess.STDOUT)
   result['child_pid']=proc.pid;status.write_text(json.dumps(result,indent=2))
   try:code=proc.wait(timeout=600)
   except subprocess.TimeoutExpired:
    proc.terminate()
    try:proc.wait(timeout=10)
    except subprocess.TimeoutExpired:proc.kill();proc.wait()
    raise RuntimeError('Owned witness timed out')
  result.update(status='completed_validation_pending' if code==0 else 'failed',exit_code=code)
 except Exception as e:result.update(status='failed',error=type(e).__name__+': '+str(e))
 finally:
  result['finished_at']=time.time();status.write_text(json.dumps(result,indent=2))
  if lock:lock.close()
 return result
if __name__=='__main__':
 with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:results=list(pool.map(run,enumerate([]))) if False else list(pool.map(run,[(t,i) for i,t in enumerate(['PDL1','HER2','EGFR','IL7RA','TNF'])]))
 (ROOT/'mpnn-report.json').write_text(json.dumps(results,indent=2))
