"""Additive, audited resource-only amendment to the frozen H34b runtime.

No model, input, seed, budget, evidence, or learning function is changed.
Original waiting controller and phase receipts remain at their original paths.
"""
from __future__ import annotations

# Native workers keep their registered legacy imports in a separate process.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    if (len(_sys.argv)<2 or _sys.argv[1]!="run-panel"):
        _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
        __package__ = "protein_memory.workflows.h34"
    else:
        import types as _types
        __package__ = "_protea_native_workflow"
        _namespace = _types.ModuleType(__package__)
        _namespace.__path__ = [str(_Path(__file__).resolve().parent)]
        _sys.modules.setdefault(__package__, _namespace)

import argparse
import hashlib
import inspect
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import textwrap

ROOT = Path('/data/tyy/protea-h34b-20261012')
CONFIG_SHA = '7457657eaab2a0a63b483e1e43a991eac819ca0d58505b2ebe147c3e1b98815b'
MIN_FREE_MIB = 24000 + 8192
FOLDER = 'scheduler-shared07-v1'
GPUS = ['GPU-99bf8661-abf7-9539-ee5e-691431d28769', 'GPU-cc00ed7e-b910-5c9d-4f9c-5681e3da4337']
ORIGINAL_GPUS = ['GPU-4dbe634d-c1c6-5d2d-db19-8b8e8f4f858e', 'GPU-aab4463d-8329-86af-4b53-af0fd5deb180']
PLACEMENT = ROOT / 'amendments/shared-admission07-v1/PLACEMENT.json'


def placement():
    value = json.loads(PLACEMENT.read_text())
    if (socket.gethostname() != 'zkln-07' or value['host'] != 'zkln-07'
            or value['gpu_uuids'] != GPUS or value['original_gpu_uuids'] != ORIGINAL_GPUS
            or value['experiment_sha256'] != CONFIG_SHA
            or hashlib.sha256((ROOT / 'EXPERIMENT.json').read_bytes()).hexdigest() != CONFIG_SHA):
        raise ValueError('Resource placement differs from explicit amendment')
    return value


def select_placement_gpu(reg, requested):
    placement()
    if reg['gpu_uuids'] != ORIGINAL_GPUS or requested not in GPUS:
        raise ValueError('GPU is outside the approved replacement inventory')
    return requested


def admit(sample):
    for key in ('used_mib', 'free_mib'):
        if type(sample.get(key)) is not int or sample[key] < 0:
            raise ValueError('Invalid memory telemetry')
    return dict(sample, admitted=sample['free_mib'] >= MIN_FREE_MIB,
                admission_policy='shared-free-memory-v1', min_free_mib=MIN_FREE_MIB,
                baseline_required_mib=24000, additional_margin_mib=8192,
                exclusive_device_required=False)


def transform(function, replacements):
    source = textwrap.dedent(inspect.getsource(function))
    original = source
    for before, after in replacements:
        if source.count(before) != 1:
            raise ValueError('Unexpected source shape: ' + before)
        source = source.replace(before, after, 1)
    namespace = {}
    exec(compile(source, str(Path(__file__).resolve()) + ':' + function.__qualname__, 'exec'),
         function.__globals__, namespace)
    receipt = dict(function=function.__qualname__, replacements=replacements,
                   original_sha256=hashlib.sha256(original.encode()).hexdigest(),
                   effective_sha256=hashlib.sha256(source.encode()).hexdigest())
    return namespace[function.__name__], receipt


def install():
    from . import h34_scheduler as scheduler
    from . import h34_experiment as experiment
    from . import h34_report as report
    config, registration = experiment.configuration(ROOT / 'EXPERIMENT.json')
    placement()
    if hashlib.sha256((ROOT / 'EXPERIMENT.json').read_bytes()).hexdigest() != CONFIG_SHA:
        raise ValueError('Original registration changed')
    edits = []
    for owner, attribute, replacements in [
        (scheduler, 'acquire_wave', [("sample['idle']", "sample['admitted']"),
                                    ("event='idle_sample'", "event='shared_memory_sample'"),
                                    ("GPU busy; no eviction", "Insufficient free GPU memory; no eviction")]),
        (scheduler, 'run_phase', [("root / 'scheduler' / phase", "root / 'scheduler-shared07-v1' / phase")]),
        (scheduler, '_launch', [("str(Path(native.__file__).resolve())", "_resource_worker_path")]),
        (experiment.PanelBank, 'load_phase', [('self.root / "scheduler" / phase', 'self.root / "scheduler-shared07-v1" / phase')]),
        (report, 'acquisition', [("root/'scheduler'/phase", "root/'scheduler-shared07-v1'/phase")]),
    ]:
        new, receipt = transform(getattr(owner, attribute), replacements)
        setattr(owner, attribute, new)
        edits.append(receipt)
    original_sample = scheduler.gpu_sample
    scheduler.gpu_sample = lambda uuid: admit(original_sample(uuid))
    original_verify = scheduler.verify_study
    def placed_study(study, phase, learning_receipt=None):
        placement()
        original = original_verify(study, phase, learning_receipt)
        if original['gpu_uuids'] != ORIGINAL_GPUS:
            raise ValueError('Original GPU registration changed')
        return dict(original, gpu_uuids=GPUS)
    scheduler.verify_study = placed_study
    scheduler._resource_worker_path = str(Path(__file__).resolve())
    experiment.run_phase = scheduler.run_phase
    return config, dict(registration, gpu_uuids=GPUS), edits


def require_zero_calls():
    forbidden = ['native-reservations.jsonl', 'seen-native.jsonl', 'learning-claim.json',
                 'FROZEN_LEARNING.json', 'evaluation-claim.json']
    for name in forbidden:
        p = ROOT / name
        if p.exists() and (not p.is_file() or p.stat().st_size):
            raise ValueError('Scientific work already exists: ' + name)
    if any((ROOT / 'sealed-native').glob('**/*')):
        raise ValueError('Native artifacts already exist')
    if any((ROOT / 'scheduler').glob('**/*.launch-claim.json')):
        raise ValueError('A native launch was already claimed')


def validate_handoff():
    from .h34_common import read
    from .h34_processes import process_identity
    from . import h34_native as native
    audit_path = ROOT / 'amendments/shared-admission-v1/HANDOFF.json'
    audit = read(audit_path)
    if audit.get('status') != 'zero_call_waiter_closed' or audit.get('config_sha256') != CONFIG_SHA:
        raise ValueError('Unverified resource handoff')
    for receipt in audit['receipts']:
        native.verify(receipt)
    # Old identities belong to zkln-08. Their clean closure is bound by the
    # host-08 handoff audit, never by comparing unrelated host-07 PID numbers.
    placement()
    phase = read(ROOT / 'scheduler/training/phase-result.json')
    if (phase['status'] != 'stopped' or phase['completed_inputs'] or phase['active_inputs']
            or phase['cleanup_errors'] or not phase['all_resources_released']
            or not phase['leases_closed'] or any(phase['native_counts'].values())):
        raise ValueError('Prior waiter is not cleanly closed')
    if any((ROOT / x).exists() for x in ('STOP', 'STOP_REQUESTED', 'stop-requested.json')):
        raise ValueError('Stop remains requested')
    return native.ref(audit_path)


def campaign(config, edits):
    from .h34_common import exclusive, read, status, utcnow
    from .h34_processes import process_identity
    from . import h34_native as native
    require_zero_calls()
    handoff = validate_handoff()
    folder = ROOT / 'campaign-shared07-v1'
    folder.mkdir(exist_ok=True)
    exclusive(folder / 'campaign.claim.json', dict(config=native.ref(ROOT / 'EXPERIMENT.json'),
              amendment=native.ref(Path(__file__)), handoff=handoff, edits=edits,
              placement=native.ref(PLACEMENT), host=socket.gethostname(),
              identity=process_identity(os.getpid()), started_at=utcnow(),
              resumed_after_zero_scientific_calls=True, scientific_reruns=False))
    def stop(signum, frame):
        marker = ROOT / 'STOP_REQUESTED'
        if not marker.exists():
            exclusive(marker, dict(signal=signum, requested_at=utcnow()))
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, stop)
    phases = ['acquire-training', 'learn', 'acquire-heldout', 'evaluate', 'report']
    records = []
    for phase in phases:
        if any((ROOT / x).exists() for x in ('STOP', 'STOP_REQUESTED', 'stop-requested.json')):
            break
        command = [sys.executable, str(Path(__file__).resolve()), phase]
        with (folder / (phase + '.log')).open('x') as log:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
            record = dict(phase=phase, command=command, identity=process_identity(process.pid), started_at=utcnow())
            exclusive(folder / (phase + '.launch.json'), record)
            status(folder / 'controller.json', dict(status='running', phase=phase, phases=records, active=record))
            record['returncode'] = process.wait()
            record['finished_at'] = utcnow()
        records.append(record)
        exclusive(folder / (phase + '.result.json'), record)
        if record['returncode']:
            break
    complete = len(records) == len(phases) and all(x['returncode'] == 0 for x in records)
    result = dict(schema='h34-campaign-terminal-v1', status='complete' if complete else 'incomplete',
                  phases=records, scientific_reruns=False, finished_at=utcnow(),
                  resource_amendment=native.ref(Path(__file__)), handoff=handoff)
    exclusive(folder / 'terminal.json', result)
    status(folder / 'controller.json', result)
    return result


def main():
    if len(sys.argv) > 1 and sys.argv[1] == 'run-panel':
        if __package__ != '_protea_native_workflow':
            os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]])
        # Native workers must not import the canonical feature/learning package
        # before their unchanged legacy runtime imports.
        from . import h34_native as native
        from .h34_common import verify_sources
        placement()
        verify_sources(native.read(ROOT / 'EXPERIMENT.json')['sources'])
        claim = native.read(ROOT / 'campaign-shared07-v1/campaign.claim.json')
        native.verify(claim['amendment']); native.verify(claim['placement'])
        native.select_gpu = select_placement_gpu
        native.main()
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['preflight', 'campaign', 'acquire-training', 'learn', 'acquire-heldout', 'evaluate', 'report'])
    args = parser.parse_args()
    config, reg, edits = install()
    from . import h34_native as native
    if args.mode == 'preflight':
        from . import h34_scheduler as scheduler
        require_zero_calls()
        result = dict(status='passed', source_edits=edits, scientific_calls=0,
                      min_free_mib=MIN_FREE_MIB, gpu_samples=[scheduler.gpu_sample(g) for g in reg['gpu_uuids']])
    elif args.mode == 'campaign':
        result = campaign(config, edits)
    else:
        # Every child is tied to the one additive controller claim and frozen amendment bytes.
        claim = native.read(ROOT / 'campaign-shared07-v1/campaign.claim.json')
        native.verify(claim['amendment'])
        native.verify(claim['placement'])
        if claim['edits'] != json.loads(json.dumps(edits)):
            raise ValueError('Resource amendment transform mismatch')
        if args.mode == 'report':
            from . import h34_postprocess
            result = h34_postprocess.run(ROOT / 'EXPERIMENT.json')
        else:
            from . import h34_experiment
            result = h34_experiment.run(ROOT / 'EXPERIMENT.json', args.mode)
    print(native.canonical(dict(status=result.get('status', 'complete'), mode=args.mode,
                                **({'preflight': result} if args.mode == 'preflight' else {}))))
    return 2 if result.get('status') == 'incomplete' else 0


if __name__ == '__main__':
    raise SystemExit(main())
