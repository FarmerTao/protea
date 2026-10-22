"""Once-only H34 campaign: acquire, learn, acquire final inputs, evaluate, report."""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.discovery"


import argparse
import os
from pathlib import Path
import signal
import subprocess
import sys

from .common import exclusive, status, utcnow
from .experiment import configuration
from ..protein.infrastructure.processes import process_identity
from ..protein.infrastructure import native


def run(path):
    config,_=configuration(path)
    root=Path(config['root']); code=Path(__file__).parent
    folder=root/'campaign'; folder.mkdir(exist_ok=True)
    exclusive(folder/'campaign.claim.json',dict(config=native.ref(path),identity=process_identity(os.getpid()),started_at=utcnow()))
    def stop(signum,frame):
        marker=root/'STOP_REQUESTED'
        if not marker.exists():
            native.exclusive(marker,dict(signal=signum,requested_at=utcnow()))
    for signum in (signal.SIGTERM,signal.SIGINT): signal.signal(signum,stop)
    phases=['acquire-training','learn','acquire-heldout','evaluate','report']
    records=[]
    for phase in phases:
        if (root/'STOP_REQUESTED').exists() or (root/'STOP').exists(): break
        configuration(path)
        script='h34_postprocess.py' if phase=='report' else 'h34_experiment.py'
        command=[sys.executable,str(code/script),'--config',str(path)]
        if phase!='report': command.append(phase)
        with (folder/(phase+'.log')).open('x') as log:
            process=subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT)
            record=dict(phase=phase,command=command,identity=process_identity(process.pid),started_at=utcnow())
            exclusive(folder/(phase+'.launch.json'),record)
            status(folder/'controller.json',dict(status='running',phase=phase,phases=records,active=record))
            record['returncode']=process.wait()
            record['finished_at']=utcnow()
        records.append(record)
        exclusive(folder/(phase+'.result.json'),record)
        if record['returncode']!=0: break
    complete=len(records)==len(phases) and all(r['returncode']==0 for r in records)
    result=dict(schema='protein-memory-campaign-terminal-v2',status='complete' if complete else 'incomplete',
                phases=records,finished_at=utcnow(),scientific_reruns=False)
    exclusive(folder/'terminal.json',result)
    status(folder/'controller.json',result)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',required=True)
    args=parser.parse_args()
    result=run(args.config)
    print(native.canonical(result))
    raise SystemExit(0 if result['status']=='complete' else 2)
