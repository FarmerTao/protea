"""Once-only sequential dispatch on one acquired GPU; no failed-arm replacement."""
import argparse
import json
import subprocess
import sys
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--config',required=True);a=p.parse_args()
if not (a.root/'registrations/complete.json').is_file():raise RuntimeError('All plans must be frozen')
marker=a.root/'dispatch.json'
with marker.open('x') as f:json.dump({'status':'running','arms':[]},f)
results=[]
try:
    for arm in ('none','text','full'):
        result=subprocess.run([sys.executable,str(Path(__file__).with_name('run.py')),'--registration',str(a.root/'registrations'/(arm+'.json')),'--config',a.config],timeout=21600)
        results.append({'arm':arm,'returncode':result.returncode})
        marker.write_text(json.dumps({'status':'running','arms':results}))
finally:marker.write_text(json.dumps({'status':'finished_dispatch','arms':results}))
