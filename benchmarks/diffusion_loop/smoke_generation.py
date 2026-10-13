"""One bounded, seeded BoltzGen generation witness; NOT benchmark launcher."""
from __future__ import annotations
import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import time


def main():
    p=argparse.ArgumentParser();p.add_argument('--gpu-uuid',required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--config',type=Path,required=True);p.add_argument('--python',required=True);p.add_argument('--seed',type=int,default=61002);a=p.parse_args()
    if (a.output/'status.json').exists():raise RuntimeError('Smoke already attempted; no restart')
    a.output.mkdir(parents=True,exist_ok=True)
    with (a.output.parent/'gpu-smoke.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        samples=[]
        for _ in range(3):
            raw=subprocess.check_output(['nvidia-smi','-i',a.gpu_uuid,'--query-gpu=memory.used,utilization.gpu','--format=csv,noheader,nounits'],text=True).strip();mem,util=map(int,raw.split(','));samples.append({'time':time.time(),'used_mib':mem,'utilization':util})
            if mem>=500 or util!=0:raise RuntimeError('GPU occupied; do not use transient idle shared GPU')
            time.sleep(2)
        env=dict(os.environ,CUDA_VISIBLE_DEVICES=a.gpu_uuid,HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',WANDB_MODE='disabled',PYTHONDONTWRITEBYTECODE='1')
        code='import sys;from pytorch_lightning import seed_everything;seed_everything(int(sys.argv[1]),workers=True);from boltzgen.resources.main import main;main(sys.argv[2],[])'
        state={'status':'running','kind':'generation_only_smoke','seed':a.seed,'gpu':a.gpu_uuid,'samples':samples,'started_at':time.time()}
        (a.output/'status.json').write_text(json.dumps(state,indent=2))
        with (a.output/'generation.log').open('w') as log:
            try:
                result=subprocess.run([a.python,'-c',code,str(a.seed),str(a.config)],env=env,stdout=log,stderr=subprocess.STDOUT,timeout=900)
                state.update(status='completed' if result.returncode==0 else 'failed',returncode=result.returncode)
            except subprocess.TimeoutExpired:
                state.update(status='failed',error='timeout_900_seconds')
        state['finished_at']=time.time();(a.output/'status.json').write_text(json.dumps(state,indent=2))

if __name__=='__main__':main()
