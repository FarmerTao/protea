"""Synthetic scheduler fixtures only. No native models, remote work, or GPUs."""
import copy
import fcntl
import json
from pathlib import Path
import signal
import subprocess
from unittest.mock import patch

import pytest
from protein_memory.workflows.h34 import h34_native as native
from protein_memory.workflows.h34 import h34_scheduler as scheduler


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))
    return native.ref(path)


@pytest.fixture
def study(tmp_path):
    root = tmp_path / 'synthetic-study'
    root.mkdir()
    sources = [native.ref(Path(scheduler.__file__)), native.ref(Path(native.__file__)),
               native.ref(Path(scheduler.processes.__file__)),
               native.ref(Path(scheduler.__file__).with_name('h34_common.py'))]
    manifest = dict(schema=native.SOURCE_SCHEMA, scientific_started=False, root=str(root),
                    targets=[dict(target=t) for t in native.TARGETS], receipts=[],
                    source_files=[], model_assets=[], runtime_paths=['/synthetic/runtime'])
    reg = dict(schema=native.REG_SCHEMA, root=str(root), inputs=native.study_inputs(),
               scope=native.SCOPE, protocol=native.PROTOCOL,
               limits=scheduler.CAPS, per_input_limits=native.PER_INPUT, catalog=native.ACTIONS,
               reference=native.REFERENCE, sampling_steps=350,
               source_manifest=manifest, source_manifest_receipt=write(root / 'sources.json', manifest),
               excluded_groups=[], excluded_groups_receipt=write(root / 'excluded.json', []),
               gpu_uuids=['GPU-synthetic-' + str(i) for i in range(2)])
    return dict(root=str(root), python='/synthetic/python', sources=sources,
                native_registration=write(root / 'native-registration.json', reg),
                lease_root=str(tmp_path / 'synthetic-leases'), worker_timeout_seconds=10,
                lease_wait_seconds=6,
                native_environment=dict(PYTHONPATH='/synthetic/runtime', MKL_THREADING_LAYER='GNU',
                                        TMPDIR=str(root / 'scratch'),
                                        **{k: '1' for k in scheduler.THREAD_VARS}))


def learning(study):
    lineages = {}
    for name in ('lineage-0', 'lineage-1'):
        groups = [name + '-group-' + str(i) for i in range(15)]
        snapshots = []
        for r in range(1, 6):
            snap = dict(status='frozen', lineage_id=name, round_id=r, training_count=r * 3,
                        training_groups=groups[:r * 3], evaluation_feedback_used=False,
                        source_panel_hashes={g: 'synthetic' for g in groups[:r * 3]})
            snap['snapshot_sha256'] = scheduler._learning_digest(snap)
            snapshots.append(snap)
        lineages[name] = dict(status='learning_complete', lineage_id=name, source_count=15,
                             rounds_completed=5, snapshots=snapshots, training_groups=groups,
                             training_context_ids=[name + '-context-' + str(i) for i in range(15)],
                             evaluation_feedback_used=False)
    value = dict(schema='h34-two-lineage-learning-v1', lineages=lineages, evaluation_ready=True,
                 rounds=5, evaluation_feedback_used=False,
                 snapshots_sha256={k: [s['snapshot_sha256'] for s in v['snapshots']]
                                  for k, v in lineages.items()})
    return write(Path(study['root']) / 'FROZEN_LEARNING.json', value)


def test_synthetic_frozen_configuration(study):
    assert len(scheduler.verify_study(study, 'training')['inputs']) == 40
    with pytest.raises(ValueError, match='Heldout requires'):
        scheduler.verify_study(study, 'heldout')
    receipt = learning(study)
    assert scheduler.verify_study(study, 'heldout', receipt)


@pytest.mark.parametrize('gpus', [
    ['GPU-synthetic-0'],
    ['GPU-synthetic-0', 'GPU-synthetic-0'],
    ['GPU-synthetic-0', 'GPU-synthetic-1', 'GPU-synthetic-2'],
    ['GPU-synthetic-0', 'GPU-synthetic-1', 'GPU-synthetic-2', 'GPU-synthetic-3'],
])
def test_resource_correction_requires_exactly_two_distinct_registered_gpus(study, gpus):
    reg = native.read(study['native_registration']['path'])
    reg['gpu_uuids'] = gpus
    study['native_registration'] = write(Path(study['native_registration']['path']), reg)
    with pytest.raises(ValueError, match='Exactly two frozen'):
        scheduler.run_phase(study, 'training')
    assert not (Path(study['root']) / 'scheduler/training/phase-launch-claim.json').exists()


def test_resource_correction_rejects_a_different_two_gpu_assignment(study):
    study['gpu_uuids'] = ['GPU-synthetic-0', 'GPU-unregistered']
    with pytest.raises(ValueError, match='Exactly two frozen'):
        scheduler.verify_study(study, 'training')


@pytest.mark.parametrize('seconds', [-1, 21600.01, 21601, float('inf'), float('nan'), True])
def test_resource_correction_rejects_lease_wait_outside_six_hour_cap_before_claim(study, seconds):
    study['lease_wait_seconds'] = seconds
    with pytest.raises(ValueError, match='lease wait must be within 0..21600'):
        scheduler.run_phase(study, 'training')
    assert not (Path(study['root']) / 'scheduler/training/phase-launch-claim.json').exists()


@pytest.mark.parametrize('seconds', [0, 21600])
def test_resource_correction_accepts_lease_wait_boundaries(study, seconds):
    study['lease_wait_seconds'] = seconds
    assert scheduler.verify_study(study, 'training')['limits'] == {'backbone': 40, 'mpnn': 400, 'fold': 400}
    assert study['worker_timeout_seconds'] == 10


@pytest.mark.parametrize('mutation', ['contexts', 'groups', 'rounds', 'hash', 'ready'])
def test_synthetic_learning_gate_rejects_incomplete_or_changed(study, mutation):
    receipt = learning(study)
    value = native.read(receipt['path'])
    first, second = value['lineages'].values()
    if mutation == 'contexts': second['training_context_ids'][0] = first['training_context_ids'][0]
    if mutation == 'groups': second['training_groups'][0] = first['training_groups'][0]
    if mutation == 'rounds': second['rounds_completed'] = 4
    if mutation == 'hash': second['snapshots'][2]['training_count'] = 99
    if mutation == 'ready': value['evaluation_ready'] = False
    receipt = write(Path(receipt['path']), value)
    with pytest.raises(ValueError): scheduler.verify_study(study, 'heldout', receipt)


def test_synthetic_source_drift_and_ledger(study):
    reg = scheduler.verify_study(study, 'training')
    root = Path(study['root'])
    row = dict(kind='backbone', input_id=reg['inputs'][0]['id'], call_id='synthetic-call',
               charged_before_call=True)
    (root / 'native-reservations.jsonl').write_text(json.dumps(row) + '\n')
    assert scheduler.native_counts(root, reg, 'training')['native_counts']['backbone'] == 1
    study['sources'][0]['sha256'] = 'changed'
    with pytest.raises(ValueError, match='Registered source changed'):
        scheduler.verify_study(study, 'training')


class SyntheticClock:
    def __init__(self):
        self.value = 0
        self.sleeps = []
        self.on_sleep = None

    def monotonic(self):
        return self.value

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.value += seconds
        if self.on_sleep:
            self.on_sleep()


class SyntheticWorkers:
    """In-memory Popen replacement; generated panels are explicitly synthetic."""
    def __init__(self, study, clock):
        self.study, self.clock = study, clock
        self.workers, self.signals, self.launch_times = [], [], []
        self.fail_launch = None
        self.fail_exit = None
        self.duration = 1
        self.maximum_parallel = 0
        self.on_launch = None

    def popen(self, command, **kwargs):
        if len(self.workers) == self.fail_launch:
            raise OSError('synthetic Popen failure')
        worker = SyntheticProcess(self, command, kwargs)
        self.workers.append(worker)
        self.launch_times.append(self.clock.value)
        self.maximum_parallel = max(self.maximum_parallel,
                                    sum(w.returncode is None for w in self.workers))
        assert kwargs['start_new_session'] is True
        assert kwargs['pass_fds']
        assert kwargs['env']['CUDA_VISIBLE_DEVICES'] == command[-1]
        assert kwargs['env']['PYTHONPATH'] == '/synthetic/runtime'
        assert kwargs['env']['PROTEA_LEASE_FD'] == str(kwargs['pass_fds'][0])
        assert kwargs['env']['PROTEA_OWNERSHIP_DIR'].endswith('/owned/' + worker.input_id)
        assert not Path(kwargs['env']['PROTEA_OWNERSHIP_DIR']).exists()
        if self.on_launch:
            self.on_launch(worker)
        return worker

    def identity(self, pid):
        worker = next(w for w in self.workers if w.pid == pid)
        if worker.returncode is not None:
            return None
        return dict(pid=pid, start_ticks=1000 + pid, pgid=pid, session_id=pid,
                    process_state='S', cmdline=worker.command)

    def members(self, slot):
        worker = slot['process']
        return [self.identity(worker.pid)] if worker.poll() is None else []

    def killpg(self, pid, signum):
        worker = next(w for w in self.workers if w.pid == pid)
        self.signals.append((pid, signum))
        worker.returncode = -signum


class SyntheticProcess:
    def __init__(self, pool, command, kwargs):
        self.pool, self.command, self.kwargs = pool, command, kwargs
        self.pid = 8000 + len(pool.workers)
        self.returncode = None
        self.started = pool.clock.value
        self.duration = pool.duration
        self.input_id = command[command.index('--input-id') + 1]

    def poll(self):
        if self.returncode is None and self.pool.clock.value - self.started >= self.duration:
            self.returncode = 9 if self.input_id == self.pool.fail_exit else 0
            if self.returncode == 0:
                root = Path(self.pool.study['root'])
                reg = native.read(self.pool.study['native_registration']['path'])
                spec = next(x for x in reg['inputs'] if x['id'] == self.input_id)
                counts = {k: 1 for k in scheduler.CAPS}
                for kind in scheduler.CAPS:
                    scheduler.append(root / 'native-reservations.jsonl', dict(
                        kind=kind, input_id=self.input_id, call_id=self.input_id + ':' + kind,
                        charged_before_call=True, synthetic_fixture=True))
                write(root / 'sealed-native' / self.input_id / 'panel.json', dict(
                    schema=native.PANEL_SCHEMA, input=spec, status='complete', counts=counts,
                    receipts=[], synthetic_fixture=True))
        return self.returncode

    def wait(self, timeout=None):
        result = self.poll()
        if result is None:
            raise subprocess.TimeoutExpired(self.command, timeout)
        return result


@pytest.fixture
def synthetic_runtime(study, monkeypatch):
    clock = SyntheticClock()
    pool = SyntheticWorkers(study, clock)
    samples = []
    def sample(gpu):
        samples.append((clock.value, gpu))
        return dict(gpu_uuid=gpu, used_mib=0, free_mib=25000, idle=True, sampled_at='synthetic')
    monkeypatch.setattr(scheduler.time, 'monotonic', clock.monotonic)
    monkeypatch.setattr(scheduler.time, 'sleep', clock.sleep)
    monkeypatch.setattr(scheduler, 'gpu_sample', sample)
    monkeypatch.setattr(scheduler.subprocess, 'Popen', pool.popen)
    monkeypatch.setattr(scheduler, 'process_identity', pool.identity)
    monkeypatch.setattr(scheduler, 'owned_members', pool.members)
    monkeypatch.setattr(scheduler.os, 'killpg', pool.killpg)
    return pool, clock, samples


def assert_released(study, pool, result):
    assert result['all_resources_released']
    assert all(p.returncode is not None for p in pool.workers)
    assert all(p.kwargs['stdout'].closed for p in pool.workers)
    root = Path(study['lease_root'])
    for path in root.glob('*.lock'):
        with path.open('a') as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_synthetic_training_waves_claims_and_accounting(study, synthetic_runtime):
    pool, clock, samples = synthetic_runtime
    result = scheduler.run_phase(study, 'training')
    assert result['status'] == 'complete'
    assert len(pool.workers) == 30 and pool.maximum_parallel == 2
    assert len(result['completed_inputs']) == 30
    assert result['native_counts'] == {'backbone': 30, 'mpnn': 30, 'fold': 30}
    assert result['completed_training_rounds'] == [1, 2, 3, 4, 5]
    assert len(samples) == 90
    offset = 0
    for width in [2, 2, 2] * 5:
        rounds = [samples[offset + j * width][0] for j in range(3)]
        assert rounds[1] - rounds[0] == rounds[2] - rounds[1] == 2
        offset += width * 3
    assert_released(study, pool, result)
    with pytest.raises(FileExistsError):
        scheduler.run_phase(study, 'training')
    assert len(pool.workers) == 30


def test_synthetic_heldout_ten_workers_after_freeze(study, synthetic_runtime):
    pool, _, samples = synthetic_runtime
    result = scheduler.run_phase(study, 'heldout', learning(study))
    assert result['status'] == 'complete' and len(pool.workers) == 10
    assert pool.maximum_parallel == 2
    assert len(samples) == 30
    receipts = [json.loads(line) for line in (Path(study['root']) / 'scheduler/heldout/waves.jsonl').read_text().splitlines()]
    assert len(receipts) == 5
    assert all(r['event'] == 'wave_complete' and len(r['input_ids']) == 2 for r in receipts)
    assert_released(study, pool, result)


def test_synthetic_training_round_barrier_precedes_next_original(study, synthetic_runtime):
    pool, _, _ = synthetic_runtime
    reg = native.read(study['native_registration']['path'])
    specs = {s['id']: s for s in reg['inputs']}
    def verify_prior_round(worker):
        current_round = specs[worker.input_id]['round']
        earlier = [w for w in pool.workers if specs[w.input_id]['round'] < current_round]
        assert len(earlier) == (current_round - 1) * 6
        assert all(w.returncode == 0 for w in earlier)
        if specs[worker.input_id]['lineage'] == 1 and specs[worker.input_id]['seed'] % 1000 == 2:
            worker.duration = 3  # Synthetic slow final input must hold the boundary.
    pool.on_launch = verify_prior_round
    result = scheduler.run_phase(study, 'training')
    assert result['status'] == 'complete'
    planned_waves = scheduler.phase_waves(reg, 'training')
    assert [len(p['specs']) for p in planned_waves] == [2] * 15
    assert [p['round_complete'] for p in planned_waves] == [False, False, True] * 5
    for planned in planned_waves:
        assert len({s['round'] for s in planned['specs']}) == 1
    receipts = [json.loads(x) for x in (Path(study['root']) / 'scheduler/training/waves.jsonl').read_text().splitlines()]
    assert [r['event'] for r in receipts] == ['wave_complete', 'wave_complete', 'wave_complete', 'training_round_complete'] * 5
    boundaries = [r for r in receipts if r['event'] == 'training_round_complete']
    assert [r['training_round'] for r in boundaries] == [1, 2, 3, 4, 5]
    assert all(len(r['input_ids']) == 6 for r in boundaries)
    assert_released(study, pool, result)


def test_synthetic_old_ten_input_learning_receipt_is_rejected(study):
    receipt = learning(study)
    value = native.read(receipt['path'])
    for lineage in value['lineages'].values():
        lineage['source_count'] = 10
        lineage['training_groups'] = lineage['training_groups'][:10]
        lineage['training_context_ids'] = lineage['training_context_ids'][:10]
    receipt = write(Path(receipt['path']), value)
    with pytest.raises(ValueError, match='training source groups or contexts'):
        scheduler.verify_learning(study['root'], receipt)


@pytest.mark.parametrize('failure', ['popen', 'exit', 'timeout', 'stop', 'interrupt', 'source'])
def test_synthetic_failure_cleans_started_slots_and_stops_next_wave(study, synthetic_runtime, failure):
    pool, clock, _ = synthetic_runtime
    if failure == 'popen': pool.fail_launch = 1
    if failure == 'exit': pool.fail_exit = native.study_inputs()[0]['id']
    if failure == 'timeout': pool.duration = 999
    if failure == 'stop':
        def stopped(worker):
            if len(pool.workers) == 2:
                (Path(study['root']) / 'STOP').touch()
        pool.on_launch = stopped
    if failure == 'interrupt':
        def interrupted():
            if pool.workers:
                clock.on_sleep = None
                raise KeyboardInterrupt('synthetic interrupt')
        clock.on_sleep = interrupted
    if failure == 'source':
        def changed(worker):
            study['sources'][0]['sha256'] = 'synthetic source drift'
        pool.on_launch = changed
    result = scheduler.run_phase(study, 'training')
    assert result['status'] in ('infrastructure_failure', 'stopped')
    assert 0 < len(pool.workers) <= 2
    assert_released(study, pool, result)


def test_synthetic_busy_gpu_never_launches_or_kills(study, synthetic_runtime, monkeypatch):
    pool, clock, _ = synthetic_runtime
    monkeypatch.setattr(scheduler, 'gpu_sample', lambda gpu: dict(gpu_uuid=gpu, used_mib=500,
                       free_mib=30000, idle=False, sampled_at='synthetic'))
    result = scheduler.run_phase(study, 'training')
    assert result['status'] == 'infrastructure_failure'
    assert 'lease wait expired' in result['error']
    assert not pool.workers and not pool.signals
    assert clock.value == 6
    assert_released(study, pool, result)


def test_synthetic_shared_flock_blocks_without_eviction(study, synthetic_runtime):
    pool, _, _ = synthetic_runtime
    lease_root = Path(study['lease_root'])
    lease_root.mkdir()
    with (lease_root / 'GPU-synthetic-0.lock').open('a') as occupied:
        fcntl.flock(occupied, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = scheduler.run_phase(study, 'training')
    assert not pool.workers and not pool.signals
    assert result['status'] == 'infrastructure_failure'
    assert_released(study, pool, result)


def test_synthetic_ownership_rejects_reused_pid(monkeypatch):
    saved = dict(pid=44, start_ticks=100, pgid=44, session_id=44, cmdline=['old'], process_state='S')
    newer = dict(saved, start_ticks=200, cmdline=['unrelated'])
    monkeypatch.setattr(scheduler, 'process_identity', lambda pid: newer)
    process = type('SyntheticProcess', (), {'pid': 44})()
    with pytest.raises(scheduler.SchedulerFailure, match='Refusing cleanup'):
        scheduler.owned_members(dict(process=process, identity=saved))


def test_synthetic_gpu_thresholds_and_identity(monkeypatch):
    class Result:
        stdout = 'GPU-test, 499, 24000\n'
    monkeypatch.setattr(scheduler.subprocess, 'run', lambda *args, **kwargs: Result())
    assert scheduler.gpu_sample('GPU-test')['idle']
    Result.stdout = 'GPU-test, 500, 24000\n'
    assert not scheduler.gpu_sample('GPU-test')['idle']
    Result.stdout = 'GPU-test, 0, 23999\n'
    assert not scheduler.gpu_sample('GPU-test')['idle']
    with pytest.raises(scheduler.SchedulerFailure, match='identity mismatch'):
        scheduler.gpu_sample('GPU-other')


def test_synthetic_failure_after_popen_still_owns_child(study, synthetic_runtime, monkeypatch):
    pool, _, _ = synthetic_runtime
    original = scheduler.process_identity
    calls = 0
    def failed_identity_once(pid):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise OSError('synthetic proc read failure after Popen')
        return original(pid)
    monkeypatch.setattr(scheduler, 'process_identity', failed_identity_once)
    result = scheduler.run_phase(study, 'training')
    assert result['status'] == 'infrastructure_failure'
    assert len(pool.workers) == 1 and pool.signals
    assert_released(study, pool, result)
    receipts = [json.loads(line) for line in (Path(study['root']) /
                'scheduler/training/launches.jsonl').read_text().splitlines()]
    assert any(r['event'] == 'worker_finalized' and r['pid'] == pool.workers[0].pid for r in receipts)


def test_synthetic_sources_rechecked_after_admission(study, synthetic_runtime):
    pool, clock, _ = synthetic_runtime
    def change_during_admission():
        if clock.value == 4:
            study['sources'][0]['sha256'] = 'synthetic change during idle samples'
    clock.on_sleep = change_during_admission
    result = scheduler.run_phase(study, 'training')
    assert result['status'] == 'infrastructure_failure' and not pool.workers
    assert_released(study, pool, result)


def test_synthetic_stop_before_any_worker(study, synthetic_runtime):
    pool, _, _ = synthetic_runtime
    (Path(study['root']) / 'STOP_REQUESTED').touch()
    result = scheduler.run_phase(study, 'training')
    assert result['status'] == 'stopped' and not pool.workers
    assert_released(study, pool, result)


def test_synthetic_signal_handlers_restore_and_stop():
    prior = signal.getsignal(signal.SIGTERM)
    with scheduler.interrupt_handlers():
        handler = signal.getsignal(signal.SIGTERM)
        with pytest.raises(scheduler.StopRequested):
            handler(signal.SIGTERM, None)
        with scheduler.cleanup_handlers():
            assert signal.getsignal(signal.SIGTERM) == signal.SIG_IGN
        assert signal.getsignal(signal.SIGTERM) is handler
    assert signal.getsignal(signal.SIGTERM) is prior


def test_synthetic_ledger_rejects_duplicate_charged_calls(study):
    reg = scheduler.verify_study(study, 'training')
    row = dict(kind='backbone', input_id=reg['inputs'][0]['id'], call_id='synthetic-duplicate',
               charged_before_call=True)
    (Path(study['root']) / 'native-reservations.jsonl').write_text((json.dumps(row) + '\n') * 2)
    with pytest.raises(ValueError, match='Invalid native reservation ledger'):
        scheduler.native_counts(study['root'], reg, 'training')


def test_synthetic_cleanup_receipt_failure_does_not_prevent_termination(study, synthetic_runtime, monkeypatch):
    pool, _, _ = synthetic_runtime
    pool.duration = 999  # Both active slots time out and must be terminated.
    real_append = scheduler.append
    def broken_cleanup_log(path, value):
        if value.get('event') == 'owned_cleanup':
            raise OSError('synthetic cleanup log failure')
        return real_append(path, value)
    monkeypatch.setattr(scheduler, 'append', broken_cleanup_log)
    result = scheduler.run_phase(study, 'training')
    assert result['status'] == 'infrastructure_failure'
    assert all(p.returncode is not None for p in pool.workers)
    assert len(pool.signals) == 2
    assert result['cleanup_errors']


def test_synthetic_proc_identity_and_session_membership(tmp_path, monkeypatch):
    proc_root = tmp_path / 'synthetic-proc'
    def process(pid, parent, group, session, ticks, state='S'):
        path = proc_root / str(pid)
        path.mkdir(parents=True)
        fields = [state, str(parent), str(group), str(session)] + ['0'] * 15 + [str(ticks)]
        (path / 'stat').write_text(str(pid) + ' (synthetic worker) ' + ' '.join(fields))
        (path / 'cmdline').write_bytes(b'/synthetic/python\0synthetic-worker.py\0')
    process(44, 1, 44, 44, 100)
    process(45, 44, 44, 44, 101)
    process(46, 1, 46, 46, 99)  # Another owner's session must be excluded.
    process(47, 44, 44, 44, 102, state='Z')
    real_path = Path
    monkeypatch.setattr(scheduler, 'Path', lambda value: proc_root if value == '/proc' else real_path(value))
    identity = scheduler.process_identity(44)
    assert identity['start_ticks'] == 100
    assert identity['cmdline'] == ['/synthetic/python', 'synthetic-worker.py']
    worker = type('SyntheticProcess', (), {'pid': 44, 'returncode': None})()
    members = scheduler.owned_members(dict(process=worker, identity=identity))
    assert {p['pid'] for p in members} == {44, 45}


def test_synthetic_native_resource_verification_precedes_lease_release(study, synthetic_runtime, monkeypatch):
    pool, _, _ = synthetic_runtime
    checked = []
    def verify_resources(folder, grace_seconds):
        identity = Path(folder).name
        worker = next(p for p in pool.workers if p.input_id == identity)
        assert worker.returncode is not None
        assert grace_seconds == 35
        gpu = worker.command[-1]
        with (Path(study['lease_root']) / (gpu + '.lock')).open('a') as probe:
            with pytest.raises(BlockingIOError):
                fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        checked.append(identity)
        return dict(complete=True, errors=[], launch_count=0, container_count=0, removed_container_ids=[])
    monkeypatch.setattr(scheduler.processes, 'cleanup_owned', verify_resources)
    result = scheduler.run_phase(study, 'training')
    assert result['status'] == 'complete' and len(checked) == 30
    assert_released(study, pool, result)


def test_synthetic_unverified_container_blocks_subsequent_wave(study, synthetic_runtime, monkeypatch):
    pool, _, _ = synthetic_runtime
    checks = []
    def failed_cleanup(folder, grace_seconds):
        checks.append(str(folder))
        return dict(complete=False, errors=['synthetic exact container removal unverified'])
    monkeypatch.setattr(scheduler.processes, 'cleanup_owned', failed_cleanup)
    result = scheduler.run_phase(study, 'training')
    assert result['status'] == 'infrastructure_failure'
    assert not result['all_resources_released']
    assert result['leases_closed'] and result['manual_action_required']
    assert len(pool.workers) == len(checks) == 2
    assert all(p.returncode is not None for p in pool.workers)
    assert result['cleanup_errors']
    markers = list(Path(study['lease_root']).glob('*.quarantine.json'))
    assert len(markers) == 2
    unchanged = {p: p.read_bytes() for p in markers}
    # A separate otherwise valid phase cannot readmit even synthetic idle GPUs.
    blocked = scheduler.run_phase(study, 'heldout', learning(study))
    assert blocked['status'] == 'infrastructure_failure'
    assert 'quarantined' in blocked['error'] and blocked['manual_action_required']
    assert len(pool.workers) == 2
    assert {p: p.read_bytes() for p in markers} == unchanged
