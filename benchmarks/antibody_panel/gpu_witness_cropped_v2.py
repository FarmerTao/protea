"""One bounded, non-scientific antibody generator witness per fixed target."""
import concurrent.futures
import fcntl
import json
import os
from pathlib import Path
import subprocess
import time

ROOT = Path.home() / '.opendde_harness/protea/antibody-panel-20261004'
OLD = Path('/data/tyy/protea-diffusion-loop-20261003')
PYTHON = '/home/zhangjx/anaconda3/envs/boltzgen/bin/python'
WORKER = '/data/tyy/dev/protein_memory/benchmarks/diffusion_loop/model_worker.py'


def run(item):
    target, index = item
    output = ROOT / 'gpu-witness-cropped-v2' / target
    output.mkdir(parents=True, exist_ok=False)
    receipt = {'target': target, 'pid': os.getpid(), 'scientific': False,
               'status': 'checking', 'started_at': time.time(), 'model_calls': 0}
    lock = None
    try:
        raw = subprocess.check_output(['nvidia-smi', '--query-gpu=index,uuid,memory.free', '--format=csv,noheader,nounits'], text=True)
        gpu = next(line.split(',') for line in raw.splitlines() if int(line.split(',')[0]) == index)
        uuid = gpu[1].strip()
        lock = (OLD / 'leases' / (uuid + '.lock')).open('a')
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        samples = []
        for _ in range(3):
            free = int(subprocess.check_output(['nvidia-smi', '-i', uuid, '--query-gpu=memory.free', '--format=csv,noheader,nounits'], text=True).strip())
            samples.append(free)
            if free < 32000:
                raise RuntimeError('Insufficient fresh spare memory')
            time.sleep(1)
        config = ROOT / 'configure-cropped-v1' / target / 'configured/config/design.yaml'
        if list(config.parents[1].glob('intermediate_designs/*.cif')):
            raise RuntimeError('Existing generation output; no restart')
        cmd = [PYTHON, WORKER, 'generate', str(config), str(88100 + index)]
        receipt.update(gpu_uuid=uuid, free_mib=samples, command=cmd, status='running', model_calls=1)
        (output / 'status.json').write_text(json.dumps(receipt, indent=2))
        env = dict(os.environ, CUDA_VISIBLE_DEVICES=uuid)
        env['PATH'] = str(Path(PYTHON).parent) + ':' + env.get('PATH', '')
        with (output / 'generate.log').open('w') as log:
            proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env)
            receipt['child_pid'] = proc.pid
            (output / 'status.json').write_text(json.dumps(receipt, indent=2))
            try:
                code = proc.wait(timeout=900)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                raise RuntimeError('Owned engineering process exceeded 900 seconds')
        files = list(config.parents[1].glob('intermediate_designs/*.cif'))
        receipt.update(exit_code=code, generated_files=[str(p) for p in files],
                       status='generator_completed_validation_pending' if code == 0 and len(files) == 1 else 'failed')
    except Exception as exc:
        receipt.update(status='failed', error=type(exc).__name__ + ': ' + str(exc))
    finally:
        receipt['finished_at'] = time.time()
        (output / 'status.json').write_text(json.dumps(receipt, indent=2))
        if lock is not None:
            lock.close()
    return receipt


if __name__ == '__main__':
    (ROOT / 'gpu-witness-cropped-v2').mkdir(exist_ok=False)
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(run, [('PDL1', 3), ('IL7RA', 4), ('TNF', 5)]))
    (ROOT / 'gpu-witness-cropped-v2/report.json').write_text(json.dumps(results, indent=2))
