"""Execution-only amendment: drain the original H9 cohort on three extra GPUs."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import time

ROOT = Path('/data/tyy/protea-agent-bias-episode-20261006')
AMEND = ROOT / 'execution-amendments' / 'parallel-20261006'
PY = '/data/tyy/protea-diffusion-loop-20261003/local-memory-runtime/laya-venv/bin/python'
BINDINGS = {
    'h9-agent-bias-IL7RA-s106-full_protein': 'GPU-56897672-b162-90c3-fcc2-b8dbd556b971',
    'h9-agent-bias-TNF-s106-strong_text': 'GPU-e6a97657-6527-4ed2-e460-a42590797621',
    'h9-agent-bias-TNF-s106-full_protein': 'GPU-a946ed57-5407-c3aa-8980-3083fd70a206',
}

def read(path):
    return json.loads(Path(path).read_text())

def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2))

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def start_ticks(pid):
    return Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[19]

def verify_binding(original, derived):
    if {k: v for k, v in original.items() if k != 'gpu_uuid'} != {k: v for k, v in derived.items() if k != 'gpu_uuid'}:
        raise ValueError('Only the execution GPU may change')
    if derived['gpu_uuid'] != BINDINGS[original['identity']]:
        raise ValueError('Unexpected execution GPU')

def worker():
    from benchmarks.agent_bias_episode.guard import verify, validate_registration
    cohort_path = ROOT / 'cohort.json'
    cohort = read(cohort_path)
    if len(cohort['registrations']) != 10 or cohort['status'] != 'frozen':
        raise ValueError('Expected the original frozen ten-trajectory cohort')
    originals = {}
    for ref in cohort['registrations']:
        if digest(ref['path']) != ref['sha256']:
            raise ValueError('Original registration changed')
        reg = read(ref['path'])
        validate_registration(reg, False)
        verify(reg)
        originals[reg['identity']] = (ref, reg)
    old = read(ROOT / 'scheduler-handle.json')
    pid = old['pid']
    command = Path(f'/proc/{pid}/cmdline').read_bytes().replace(b'\0', b' ').decode()
    if 'benchmarks.agent_bias_episode.schedule --worker' not in command:
        raise ValueError('Original scheduler identity mismatch')
    ticks = start_ticks(pid)
    stopped = False
    watchdog = None
    guards = {}
    receipt = {'at': time.time(), 'kind': 'execution_concurrency_amendment',
               'cohort_sha256': digest(cohort_path), 'original_scheduler': old,
               'bindings': BINDINGS, 'scientific_fields_changed': [], 'guards': guards,
               'reason': 'User authorized parallel pending jobs across available GPUs, excluding host 10'}
    try:
        # Only pause the dispatcher. Its active scientific child processes keep running.
        os.kill(pid, signal.SIGSTOP)
        stopped = True
        watchdog_code = "import os,signal,time;from pathlib import Path;time.sleep(45);p=int(__import__('sys').argv[1]);t=__import__('sys').argv[2];s=Path(f'/proc/{p}/stat');os.kill(p,signal.SIGCONT) if s.exists() and s.read_text().rsplit(')',1)[1].split()[19]==t else None"
        watchdog = subprocess.Popen([PY, '-c', watchdog_code, str(pid), ticks],
                                    stdin=subprocess.DEVNULL, start_new_session=True)
        for identity, gpu in BINDINGS.items():
            ref, reg = originals[identity]
            if Path(reg['output']).exists() or (ROOT / 'handles' / (identity + '.json')).exists():
                raise ValueError('Pending trajectory already started: ' + identity)
            lease = Path('/data/tyy/protea-diffusion-loop-20261003/leases') / (gpu + '.lock')
            with lease.open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                free = int(subprocess.check_output(['nvidia-smi', '--id=' + gpu,
                    '--query-gpu=memory.free', '--format=csv,noheader,nounits'], text=True, timeout=10).strip())
                if free < 24000:
                    raise ValueError('Insufficient remaining GPU memory')
            derived = dict(reg, gpu_uuid=gpu)
            verify_binding(reg, derived)
            target = AMEND / 'registrations' / (identity + '.json')
            target.parent.mkdir(exist_ok=True)
            write(target, derived)
            log = AMEND / (identity + '.log')
            with log.open('ab') as stream:
                child = subprocess.Popen([PY, '-m', 'benchmarks.agent_bias_episode.guard', str(target)],
                    cwd=ROOT / 'runtime-science', stdout=stream, stderr=stream, stdin=subprocess.DEVNULL)
            guards[identity] = {'pid': child.pid, 'registration': str(target),
                                'registration_sha256': digest(target), 'gpu_uuid': gpu}
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if all(Path(originals[i][1]['output']).exists() and
                   (ROOT / 'handles' / (i + '.json')).exists() for i in guards):
                break
            for item in guards.values():
                if not Path(f'/proc/{item["pid"]}').exists():
                    raise RuntimeError('A new guard exited before worker initialization')
            time.sleep(1)
        else:
            raise TimeoutError('New workers did not initialize within the bounded dispatcher pause')
        receipt['initialized'] = True
    except Exception as exc:
        receipt['initialization_error'] = {'type': type(exc).__name__, 'message': str(exc)}
        raise
    finally:
        if stopped and Path(f'/proc/{pid}').exists() and start_ticks(pid) == ticks:
            os.kill(pid, signal.SIGCONT)
            receipt['original_dispatcher_resumed_at'] = time.time()
        if watchdog is not None:
            watchdog.terminate()
            watchdog.wait()
        write(AMEND / 'receipt.json', receipt)
    # The old lanes later stop at their existing-output protection. Each new
    # guard retains the original sealing and GPU lease lifecycle.
    codes = {}
    for identity, item in guards.items():
        _, status = os.waitpid(item['pid'], 0)
        codes[identity] = os.waitstatus_to_exitcode(status)
    write(AMEND / 'guards-completed.json', {'at': time.time(), 'exit_codes': codes})
    while True:
        states = [read(Path(r['output']) / 'run-status.json') if (Path(r['output']) / 'run-status.json').exists()
                  else {'status': 'queued'} for _, r in originals.values()]
        if all(s['status'] in ('completed', 'failed') and s.get('guard_sealed_at') for s in states):
            break
        time.sleep(10)
    for _, reg in originals.values():
        verify(reg)
    write(AMEND / 'completed.json', {'at': time.time(), 'status': 'completed',
          'cohort_sha256': digest(cohort_path), 'ten_original_trajectories_sealed': True,
          'additional_scientific_trajectories': 0, 'new_guard_exit_codes': codes})

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--worker', action='store_true')
    args = parser.parse_args()
    if args.worker:
        worker()
        return
    AMEND.mkdir(parents=True, exist_ok=True)
    fd = os.open(AMEND / 'launch.claim', os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    os.write(fd, json.dumps({'at': time.time()}).encode())
    os.close(fd)
    env = os.environ.copy()
    env['PYTHONPATH'] = str(ROOT / 'runtime-science') + ':/home/zkln/.opendde_harness/protea/antibody-panel-20261004/science-deps:/data/tyy/dev/release/OpenDDE-Harness'
    with (AMEND / 'controller.log').open('ab') as stream:
        child = subprocess.Popen([PY, str(Path(__file__).resolve()), '--worker'],
            cwd=ROOT / 'runtime-science', env=env, stdout=stream, stderr=stream,
            stdin=subprocess.DEVNULL, start_new_session=True)
    handle = {'pid': child.pid, 'at': time.time(), 'script': str(Path(__file__).resolve()),
              'script_sha256': digest(__file__), 'cohort_sha256': digest(ROOT / 'cohort.json')}
    write(AMEND / 'controller-handle.json', handle)
    print(json.dumps(handle))

if __name__ == '__main__':
    main()
