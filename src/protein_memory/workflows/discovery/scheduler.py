"""H34 native wave scheduler. Importing this module never launches a worker."""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.discovery"


import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import threading
import time

from .common import append, digest, read, sha, status, utcnow, verify_sources
from ..protein.infrastructure import native
from ..protein.infrastructure import processes

CAPS = {'backbone': 40, 'mpnn': 400, 'fold': 400}
MAX_CONCURRENT_GPUS = 2
MAX_LEASE_WAIT_SECONDS = 21600
TRAINING_INPUTS_PER_ROUND = 3
TRAINING_INPUTS_PER_LINEAGE = 5 * TRAINING_INPUTS_PER_ROUND
STOPS = ('STOP', 'STOP_REQUESTED', 'stop-requested.json')
THREAD_VARS = ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'NUMEXPR_NUM_THREADS')


class SchedulerFailure(RuntimeError):
    pass


class StopRequested(SchedulerFailure):
    pass


def check_stop(root):
    if any((Path(root) / name).exists() for name in STOPS):
        raise StopRequested('H34 stop requested')


def _learning_digest(value):
    # The learning module uses the JSON default ensure_ascii=True.
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def verify_learning(root, receipt):
    expected = Path(root) / 'FROZEN_LEARNING.json'
    if not isinstance(receipt, dict) or Path(receipt.get('path', '')).resolve() != expected.resolve():
        raise ValueError('Heldout requires hash-bound root/FROZEN_LEARNING.json')
    value = read(native.verify(receipt))
    if (value.get('schema') not in ('protein-memory-two-lineage-learning-v2', 'h34-two-lineage-learning-v1')
            or value.get('evaluation_ready') is not True or value.get('rounds') != 5
            or value.get('evaluation_feedback_used') is not False
            or len(value.get('lineages', {})) != 2):
        raise ValueError('Both five-round learning lineages must be frozen')
    groups, contexts = set(), set()
    for name, lineage in value['lineages'].items():
        gs, cs = lineage.get('training_groups', []), lineage.get('training_context_ids', [])
        snapshots = lineage.get('snapshots', [])
        if (lineage.get('status') != 'learning_complete' or lineage.get('lineage_id') != name
                or lineage.get('source_count') != TRAINING_INPUTS_PER_LINEAGE or lineage.get('rounds_completed') != 5
                or lineage.get('evaluation_feedback_used') is not False or len(snapshots) != 5
                or len(gs) != TRAINING_INPUTS_PER_LINEAGE or len(set(gs)) != TRAINING_INPUTS_PER_LINEAGE
                or len(cs) != TRAINING_INPUTS_PER_LINEAGE or len(set(cs)) != TRAINING_INPUTS_PER_LINEAGE
                or any(not isinstance(x, str) or not x for x in gs + cs)
                or groups.intersection(gs) or contexts.intersection(cs)):
            raise ValueError('Frozen training source groups or contexts are not independent')
        prior = set()
        hashes = []
        for round_id, snapshot in enumerate(snapshots, 1):
            current = set(snapshot.get('training_groups', []))
            if (snapshot.get('status') != 'frozen' or snapshot.get('lineage_id') != name
                    or snapshot.get('round_id') != round_id
                    or snapshot.get('training_count') != TRAINING_INPUTS_PER_ROUND * round_id
                    or len(snapshot.get('training_groups', [])) != TRAINING_INPUTS_PER_ROUND * round_id
                    or len(current) != TRAINING_INPUTS_PER_ROUND * round_id or not prior <= current <= set(gs)
                    or set(snapshot.get('source_panel_hashes', {})) != current
                    or snapshot.get('evaluation_feedback_used') is not False
                    or snapshot.get('snapshot_sha256') != _learning_digest(
                        {k: v for k, v in snapshot.items() if k != 'snapshot_sha256'})):
                raise ValueError('Frozen cumulative learning snapshot changed')
            prior = current
            hashes.append(snapshot['snapshot_sha256'])
        if value.get('snapshots_sha256', {}).get(name) != hashes:
            raise ValueError('Frozen snapshot hash index changed')
        groups.update(gs)
        contexts.update(cs)
    return value


def verify_study(study, phase, learning_receipt=None):
    if phase not in ('training', 'heldout'):
        raise ValueError('Phase must be training or heldout')
    root = Path(study['root'])
    if not root.is_absolute() or not Path(study['python']).is_absolute():
        raise ValueError('Absolute root and native Python paths required')
    lease_wait = study.get('lease_wait_seconds', 600)
    if (study.get('worker_timeout_seconds', 7200) <= 0
            or type(lease_wait) not in (int, float) or not 0 <= lease_wait <= MAX_LEASE_WAIT_SECONDS):
        raise ValueError('Invalid worker timeout or lease wait; lease wait must be within 0..21600 seconds')
    sources = study['sources']
    required = [Path(__file__).resolve(), Path(native.__file__).resolve(),
                Path(processes.__file__).resolve(),
                Path(__file__).with_name('common.py').resolve()]
    if not all(str(p) in {str(Path(r['path']).resolve()) for r in sources} for p in required):
        raise ValueError('Scheduler, common, native, and process ownership source receipts required')
    verify_sources(sources)
    receipt = study['native_registration']
    if Path(receipt['path']).resolve() != (root / 'native-registration.json').resolve():
        raise ValueError('Native registration must belong to this study root')
    reg = read(native.verify(receipt))
    if (reg.get('schema') != native.REG_SCHEMA or reg.get('root') != str(root)
            or (reg.get('scope'), reg.get('protocol')) != (native.SCOPE, native.PROTOCOL)
            or reg.get('inputs') != native.study_inputs() or reg.get('limits') != CAPS
            or reg.get('per_input_limits') != native.PER_INPUT
            or reg.get('catalog') != native.ACTIONS or reg.get('reference') != native.REFERENCE
            or reg.get('sampling_steps') != 350):
        raise ValueError('Registration differs from frozen H34 inputs or caps')
    gpus = study.get('gpu_uuids', reg['gpu_uuids'])
    if (gpus != reg['gpu_uuids'] or len(gpus) != MAX_CONCURRENT_GPUS or len(set(gpus)) != MAX_CONCURRENT_GPUS
            or any(not re.fullmatch(r'GPU-[A-Za-z0-9-]+', x) for x in gpus)):
        raise ValueError('Exactly two frozen GPU UUIDs required')
    manifest = reg['source_manifest']
    if (read(native.verify(reg['source_manifest_receipt'])) != manifest
            or read(native.verify(reg['excluded_groups_receipt'])) != reg['excluded_groups']):
        raise ValueError('Embedded native sources changed')
    native.validate_manifest(manifest)
    env = study['native_environment']
    if (env.get('PYTHONPATH') != os.pathsep.join(manifest['runtime_paths'])
            or env.get('MKL_THREADING_LAYER') != 'GNU'
            or env.get('TMPDIR') != str(root / 'scratch')
            or any(str(env.get(k)) != '1' for k in THREAD_VARS)):
        raise ValueError('Native worker environment differs from frozen runtime')
    if phase == 'heldout':
        verify_learning(root, learning_receipt)
    return reg


def native_counts(root, reg, phase):
    path = Path(root) / 'native-reservations.jsonl'
    totals, selected, seen = dict.fromkeys(CAPS, 0), dict.fromkeys(CAPS, 0), set()
    specs = {x['id']: x for x in reg['inputs']}
    per_input = {key: dict.fromkeys(CAPS, 0) for key in specs}
    for line in path.read_text().splitlines() if path.exists() else []:
        row = json.loads(line)
        kind, input_id, call_id = row['kind'], row['input_id'], row['call_id']
        if (kind not in CAPS or input_id not in specs or call_id in seen
                or row.get('charged_before_call') is not True):
            raise ValueError('Invalid native reservation ledger')
        seen.add(call_id)
        totals[kind] += 1
        per_input[input_id][kind] += 1
        if specs[input_id]['split'] == phase:
            selected[kind] += 1
        if totals[kind] > CAPS[kind] or per_input[input_id][kind] > native.PER_INPUT[kind]:
            raise ValueError('Native reservation cap exceeded')
    return dict(native_counts=totals, phase_native_counts=selected,
                native_counts_source=str(path), counts_are_charged_reservations=True)


def gpu_sample(gpu_uuid):
    result = subprocess.run(['nvidia-smi', '--id=' + gpu_uuid,
                             '--query-gpu=uuid,memory.used,memory.free',
                             '--format=csv,noheader,nounits'],
                            check=True, capture_output=True, text=True, timeout=15)
    fields = [x.strip() for x in result.stdout.strip().split(',')]
    if len(fields) != 3 or fields[0] != gpu_uuid:
        raise SchedulerFailure('GPU sample identity mismatch')
    used, free = map(int, fields[1:])
    return dict(gpu_uuid=gpu_uuid, used_mib=used, free_mib=free,
                idle=used < 500 and free >= 24000, sampled_at=utcnow())


def _release_leases(leases, events, wave):
    errors = []
    for lease in leases:
        if lease['handle'].closed:
            continue
        try:
            # Do not LOCK_UN: the child inherits the same open file description,
            # so an unexpectedly surviving worker must retain its shared lease.
            lease['handle'].close()
        except Exception as exc:
            errors.append(str(exc))
        try:
            append(events, dict(event='lease_released', wave=wave,
                                gpu_uuid=lease['gpu_uuid'], released_at=utcnow(),
                                local_descriptor_closed=lease['handle'].closed))
        except Exception as exc:
            errors.append(str(exc))
    return errors


def acquire_wave(study, gpus, folder, wave, state):
    root, lease_root = Path(study['root']), Path(study['lease_root'])
    lease_root.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + study.get('lease_wait_seconds', 600)
    events = folder / 'leases.jsonl'
    while True:
        leases, admitted = [], False
        reason = 'shared lease busy'
        try:
            check_stop(root)
            for gpu in gpus:
                quarantine = lease_root / (gpu + '.quarantine.json')
                if quarantine.exists():
                    state.setdefault('gpu_quarantines', []).append(str(quarantine))
                    state['manual_action_required'] = True
                    raise SchedulerFailure('GPU quarantined; manual owned-resource verification required: ' + gpu)
                handle = (lease_root / (gpu + '.lock')).open('a')
                lease = dict(handle=handle, gpu_uuid=gpu, samples=[])
                leases.append(lease)  # Includes a descriptor whose flock fails.
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if quarantine.exists():
                    state.setdefault('gpu_quarantines', []).append(str(quarantine))
                    state['manual_action_required'] = True
                    raise SchedulerFailure('GPU quarantined; manual owned-resource verification required: ' + gpu)
                append(events, dict(event='lease_acquired', wave=wave, gpu_uuid=gpu,
                                    owner_pid=os.getpid(), acquired_at=utcnow(),
                                    lock_path=str(lease_root / (gpu + '.lock'))))
            for sample_index in range(3):
                check_stop(root)
                for lease in leases:
                    sample = gpu_sample(lease['gpu_uuid'])
                    lease['samples'].append(sample)
                    append(events, dict(event='idle_sample', wave=wave, **sample))
                    if not sample['idle']:
                        raise BlockingIOError('GPU busy; no eviction')
                if sample_index < 2:
                    time.sleep(2)
            admitted = True
            return leases
        except BlockingIOError as exc:
            reason = str(exc) or reason
        finally:
            if not admitted:
                with cleanup_handlers():
                    errors = _release_leases(leases, events, wave)
                if errors:
                    state['cleanup_errors'].extend(errors)
                    raise SchedulerFailure('Lease release failed: ' + '; '.join(errors))
        state.update(status='waiting_for_gpu', reason=reason, wave=wave, updated_at=utcnow())
        status(folder / 'controller.json', state)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise SchedulerFailure('GPU lease wait expired without eviction')
        time.sleep(min(2, remaining))


def process_identity(pid):
    """Read stable Linux process identity without trusting PID alone."""
    try:
        stat = (Path('/proc') / str(pid) / 'stat').read_text()
        fields = stat.rsplit(')', 1)[1].split()
        cmdline = (Path('/proc') / str(pid) / 'cmdline').read_bytes().split(b'\0')
        return dict(pid=pid, start_ticks=int(fields[19]), pgid=int(fields[2]),
                    session_id=int(fields[3]), process_state=fields[0],
                    cmdline=[x.decode(errors='replace') for x in cmdline if x])
    except (FileNotFoundError, ProcessLookupError):
        return None


def owned_members(slot):
    proc, saved = slot['process'], slot.get('identity')
    leader = process_identity(proc.pid)
    if saved and leader and (leader['start_ticks'] != saved['start_ticks']
                            or leader['pgid'] != proc.pid or leader['session_id'] != proc.pid
                            or (leader['process_state'] != 'Z' and leader['cmdline'] != saved['cmdline'])):
        raise SchedulerFailure('Refusing cleanup: saved process identity no longer matches')
    if saved is None and leader:
        # Popen owns an unreaped child; this also covers an exception between
        # Popen and writing the launch receipt.
        if proc.returncode is not None or leader['pgid'] != proc.pid or leader['session_id'] != proc.pid:
            raise SchedulerFailure('Refusing cleanup: process session ownership unverified')
        slot['identity'] = saved = leader
    if saved is None:
        if proc.poll() is None:
            raise SchedulerFailure('Unable to inspect owned running child')
        return []
    members = []
    for path in Path('/proc').iterdir():
        if not path.name.isdigit():
            continue
        row = process_identity(int(path.name))
        if (row and row['pgid'] == proc.pid and row['session_id'] == proc.pid
                and row['start_ticks'] >= saved['start_ticks'] and row['process_state'] != 'Z'):
            members.append(row)
    return members


def cleanup_slot(slot, folder, reason):
    proc = slot.get('process')
    if proc is None:
        slot['cleanup_complete'] = True
        return []
    errors = []
    try:
        members = owned_members(slot)
        if members:
            try:
                append(folder / 'launches.jsonl', dict(event='owned_cleanup', input_id=slot['input_id'],
                       pid=proc.pid, reason=reason, members=members, recorded_at=utcnow()))
            except Exception as exc:
                # A broken log must never prevent termination of an owned child.
                errors.append('Cleanup receipt: ' + str(exc))
            os.killpg(proc.pid, signal.SIGTERM)
            deadline = time.monotonic() + 35
            while owned_members(slot) and time.monotonic() < deadline:
                time.sleep(.2)
            if owned_members(slot):
                os.killpg(proc.pid, signal.SIGKILL)
                deadline = time.monotonic() + 5
                while owned_members(slot) and time.monotonic() < deadline:
                    time.sleep(.2)
        proc.wait(timeout=5)
        if owned_members(slot):
            raise SchedulerFailure('Owned process group still running after cleanup')
    except ProcessLookupError:
        try:
            proc.wait(timeout=5)
        except Exception as exc:
            errors.append(str(exc))
    except Exception as exc:
        errors.append(str(exc))
    try:
        resources = processes.cleanup_owned(slot['ownership_dir'], grace_seconds=35)
        slot['resource_cleanup'] = resources
        if not resources['complete']:
            errors.extend(resources['errors'] or ['Owned native resources remain unverified'])
    except Exception as exc:
        errors.append('Owned native resource cleanup: ' + str(exc))
    slot['cleanup_complete'] = not errors
    return errors


@contextmanager
def cleanup_handlers():
    """A repeated stop signal must not interrupt release of the remaining slots."""
    previous = {}
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGTERM, signal.SIGINT):
            previous[signum] = signal.signal(signum, signal.SIG_IGN)
    try:
        yield
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


@contextmanager
def interrupt_handlers():
    def stop(signum, _frame):
        raise StopRequested('Controller received signal ' + str(signum))
    previous = {}
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGTERM, signal.SIGINT):
            previous[signum] = signal.signal(signum, stop)
    try:
        yield
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def _launch(study, phase, spec, lease, folder, wave, slots):
    command = [study['python'], str(Path(native.__file__).resolve()), 'run-panel',
               '--registration', study['native_registration']['path'],
               '--input-id', spec['id'], '--gpu-uuid', lease['gpu_uuid']]
    env = os.environ.copy()
    env.update({k: str(v) for k, v in study['native_environment'].items()})
    env['CUDA_VISIBLE_DEVICES'] = lease['gpu_uuid']
    ownership_dir = folder / 'owned' / spec['id']
    env['PROTEA_OWNERSHIP_DIR'] = str(ownership_dir)
    env['PROTEA_LEASE_FD'] = str(lease['handle'].fileno())
    receipt = dict(schema='protein-memory-native-launch-v2', phase=phase, input_id=spec['id'], wave=wave,
                   gpu_uuid=lease['gpu_uuid'], command=command,
                   ownership_dir=str(ownership_dir),
                   registration=study['native_registration'], attempted_at=utcnow())
    native.exclusive(folder / (spec['id'] + '.launch-claim.json'), receipt)
    slot = dict(input_id=spec['id'], lease=lease, process=None, log=None, identity=None,
                ownership_dir=ownership_dir,
                started=time.monotonic(), cleanup_complete=False)
    slots.append(slot)  # Ownership precedes every fallible operation after claim.
    slot['log'] = (folder / (spec['id'] + '.log')).open('xb')
    proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=slot['log'],
                            stderr=subprocess.STDOUT, env=env, cwd=study['root'],
                            start_new_session=True, pass_fds=(lease['handle'].fileno(),))
    slot['process'] = proc
    slot['identity'] = process_identity(proc.pid)
    if slot['identity'] is None:
        raise SchedulerFailure('Started worker has no readable process identity')
    elif (slot['identity']['pgid'] != proc.pid or slot['identity']['session_id'] != proc.pid
          or slot['identity']['cmdline'] != command):
        raise SchedulerFailure('Started worker identity differs from isolated command')
    append(folder / 'launches.jsonl', dict(receipt, event='worker_started', pid=proc.pid,
                                         identity=slot['identity'], started_at=utcnow()))


def _check_panel(root, spec):
    path = Path(root) / 'sealed-native' / spec['id'] / 'panel.json'
    panel = read(path)
    if (panel.get('schema') != native.PANEL_SCHEMA or panel.get('input') != spec
            or panel.get('status') not in ('complete', 'original_unavailable')):
        raise SchedulerFailure('Worker produced invalid native panel: ' + spec['id'])
    native.verify_saved(panel)
    rows = native.Budget(dict(root=str(root)), spec['id']).counts()
    if panel.get('counts') != rows:
        raise SchedulerFailure('Native panel/reservation counts differ')
    return dict(input_id=spec['id'], panel=native.ref(path), native_status=panel['status'],
                counts=rows)


def _wait_wave(study, reg, phase, specs, slots, folder, state):
    pending = {slot['input_id']: slot for slot in slots}
    while pending:
        check_stop(study['root'])
        for spec in specs:
            if spec['id'] not in pending:
                continue
            slot = pending[spec['id']]
            code = slot['process'].poll()
            if code is None:
                if time.monotonic() - slot['started'] >= study.get('worker_timeout_seconds', 7200):
                    raise SchedulerFailure('Native worker timeout: ' + spec['id'])
                continue
            append(folder / 'launches.jsonl', dict(event='worker_exited', input_id=spec['id'],
                                                returncode=code, exited_at=utcnow()))
            if code != 0:
                raise SchedulerFailure('Native worker exited ' + str(code) + ': ' + spec['id'])
            if owned_members(slot):
                raise SchedulerFailure('Native worker left running descendants: ' + spec['id'])
            result = _check_panel(study['root'], spec)
            state['completed_inputs'].append(result)
            del pending[spec['id']]
        state.update(updated_at=utcnow(), active_inputs=list(pending))
        status(folder / 'controller.json', state)
        if pending:
            time.sleep(.5)


def phase_waves(reg, phase):
    """A new training round cannot share a wave with the preceding round."""
    specs = [spec for spec in reg['inputs'] if spec['split'] == phase]
    rounds = sorted({spec['round'] for spec in specs}) if phase == 'training' else [None]
    waves = []
    for round_id in rounds:
        current = [spec for spec in specs if spec['round'] == round_id]
        for offset in range(0, len(current), MAX_CONCURRENT_GPUS):
            waves.append(dict(round_id=round_id, specs=current[offset:offset + MAX_CONCURRENT_GPUS],
                              round_complete=offset + MAX_CONCURRENT_GPUS >= len(current)))
    return waves


def quarantine_unverified(study, phase, slots, state):
    """Publish before lease closure; only a human can clear quarantine."""
    for slot in slots:
        if slot.get('cleanup_complete'):
            continue
        gpu = slot['lease']['gpu_uuid']
        marker = Path(study['lease_root']) / (gpu + '.quarantine.json')
        state['manual_action_required'] = True
        value = dict(schema='protein-memory-gpu-quarantine-v2', gpu_uuid=gpu, study_root=study['root'],
                     phase=phase, input_id=slot['input_id'], ownership_dir=str(slot['ownership_dir']),
                     cleanup=slot.get('resource_cleanup'), cleanup_errors=state['cleanup_errors'],
                     manual_action='Verify all exact owned resources are gone before manually removing this marker',
                     quarantined_at=utcnow())
        try:
            native.exclusive(marker, value)
        except FileExistsError:
            pass  # Preserve the first quarantine record; presence remains fail-closed.
        state.setdefault('gpu_quarantines', []).append(str(marker))


def run_phase(study, phase, learning_receipt=None):
    """Run a claimed phase once; return durable status and reservation accounting."""
    reg = verify_study(study, phase, learning_receipt)
    root = Path(study['root'])
    folder = root / 'scheduler' / phase
    folder.mkdir(parents=True, exist_ok=True)
    (root / 'scratch').mkdir(parents=True, exist_ok=True)
    native.exclusive(folder / 'phase-launch-claim.json', dict(
        schema='protein-memory-phase-launch-claim-v2', phase=phase, study_sha256=digest(study),
        native_registration=study['native_registration'], learning_receipt=learning_receipt,
        controller_pid=os.getpid(), claimed_at=utcnow()))
    state = dict(schema='protein-memory-scheduler-status-v2', phase=phase, status='claimed',
                 completed_inputs=[], active_inputs=[], started_at=utcnow(),
                 native_counts=None, phase_native_counts=None,
                 native_counts_source=str(root / 'native-reservations.jsonl'),
                 all_resources_released=False, leases_closed=False, cleanup_errors=[],
                 gpu_quarantines=[], manual_action_required=False)
    all_slots, all_leases = [], []
    with interrupt_handlers():
        try:
            status(folder / 'controller.json', state)
            for wave, planned in enumerate(phase_waves(reg, phase), 1):
                wave_specs = planned['specs']
                leases, slots = [], []
                try:
                    check_stop(root)
                    verify_study(study, phase, learning_receipt)
                    native_counts(root, reg, phase)
                    state.update(status='admitting_wave', wave=wave, training_round=planned['round_id'],
                                 updated_at=utcnow())
                    leases = acquire_wave(study, reg['gpu_uuids'][:len(wave_specs)], folder, wave, state)
                    all_leases.extend(leases)
                    # Admission can wait minutes; verify again at the actual boundary.
                    verify_study(study, phase, learning_receipt)
                    state.update(status='running_wave', wave=wave, updated_at=utcnow())
                    for spec, lease in zip(wave_specs, leases):
                        check_stop(root)
                        _launch(study, phase, spec, lease, folder, wave, slots)
                    _wait_wave(study, reg, phase, wave_specs, slots, folder, state)
                    verify_study(study, phase, learning_receipt)
                    state.update(native_counts(root, reg, phase))
                    append(folder / 'waves.jsonl', dict(event='wave_complete', wave=wave,
                                                       training_round=planned['round_id'],
                                                       input_ids=[s['id'] for s in wave_specs],
                                                       recorded_at=utcnow()))
                finally:
                    all_slots.extend(slots)
                    with cleanup_handlers():
                        for slot in slots:
                            state['cleanup_errors'].extend(cleanup_slot(slot, folder, 'wave cleanup'))
                            try:
                                if slot.get('log') is not None:
                                    slot['log'].close()
                            except Exception as exc:
                                state['cleanup_errors'].append('Log release: ' + str(exc))
                                slot['cleanup_complete'] = False
                            try:
                                proc = slot.get('process')
                                append(folder / 'launches.jsonl', dict(
                                    event='worker_finalized', input_id=slot['input_id'],
                                    pid=proc.pid if proc else None, identity=slot.get('identity'),
                                    returncode=proc.returncode if proc else None,
                                    launched=proc is not None, cleanup_complete=slot['cleanup_complete'],
                                    resource_cleanup=slot.get('resource_cleanup'),
                                    log_closed=slot.get('log') is None or slot['log'].closed,
                                    recorded_at=utcnow()))
                            except Exception as exc:
                                state['cleanup_errors'].append('Final launch receipt: ' + str(exc))
                                slot['cleanup_complete'] = False
                        quarantine_unverified(study, phase, slots, state)
                        state['cleanup_errors'].extend(_release_leases(leases, folder / 'leases.jsonl', wave))
                if state['cleanup_errors']:
                    raise SchedulerFailure('Owned resource cleanup failed')
                if phase == 'training' and planned['round_complete']:
                    state.setdefault('completed_training_rounds', []).append(planned['round_id'])
                    append(folder / 'waves.jsonl', dict(event='training_round_complete',
                           training_round=planned['round_id'], recorded_at=utcnow(),
                           input_ids=[s['id'] for s in reg['inputs'] if s['split'] == phase
                                      and s['round'] == planned['round_id']]))
            check_stop(root)
            verify_study(study, phase, learning_receipt)
            state['status'] = 'complete'
        except (KeyboardInterrupt, StopRequested) as exc:
            state.update(status='stopped', error_type=type(exc).__name__, error=str(exc))
        except Exception as exc:
            state.update(status='infrastructure_failure', error_type=type(exc).__name__, error=str(exc))
        finally:
            try:
                verify_study(study, phase, learning_receipt)
            except Exception as exc:
                state.update(status='infrastructure_failure', source_verification_error=str(exc))
            try:
                state.update(native_counts(root, reg, phase))
            except Exception as exc:
                state.update(status='infrastructure_failure', accounting_error=str(exc))
            state.update(all_resources_released=(not state['cleanup_errors']
                         and all(x['handle'].closed for x in all_leases)
                         and all(s.get('process') is None or s.get('cleanup_complete') for s in all_slots)
                         and all(s.get('log') is None or s['log'].closed for s in all_slots)),
                         leases_closed=all(x['handle'].closed for x in all_leases),
                         active_inputs=[s['input_id'] for s in all_slots
                                        if s.get('process') and not s.get('cleanup_complete')],
                         finished_at=utcnow())
            status(folder / 'controller.json', state)
            native.exclusive(folder / 'phase-result.json', state)
    return state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--phase', choices=('training', 'heldout'), required=True)
    parser.add_argument('--learning-receipt', type=Path,
                        help='JSON file containing {path, sha256} for FROZEN_LEARNING.json')
    args = parser.parse_args()
    value = run_phase(read(args.config), args.phase,
                      read(args.learning_receipt) if args.learning_receipt else None)
    print(json.dumps(value, sort_keys=True))
    return 0 if value['status'] == 'complete' and value['all_resources_released'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
