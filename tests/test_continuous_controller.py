"""Synthetic persistence and lane-isolation checks; no model/native calls."""
import copy
import fcntl
import importlib
import json
from pathlib import Path

import pytest

from protein_memory.memory.iterative_distillation import start_loop
from protein_memory.memory.two_path_distillation import read, write_new
from test_iterative_distillation import panels
from test_two_path_distillation import record


@pytest.fixture
def controller(tmp_path, monkeypatch):
    module = importlib.import_module('protein_memory.workflows.distillation.continuous')
    source, bootstrap, service = (tmp_path / name for name in ('source', 'bootstrap', 'service'))
    d, v, c = panels()
    registrations, completed, normalized = [], [], {}

    def add(row):
        row = copy.deepcopy(row)
        receipt = dict(path=f'synthetic/{row["id"]}.json', sha256=f'synthetic-{row["id"]}')
        registrations.append(copy.deepcopy(row))
        completed.append(dict(input_id=row['id'], panel=receipt))
        row['source_receipt'] = receipt
        normalized[receipt['path']] = row
        return row

    d, v = [add(r) for r in d], [add(r) for r in v]

    def persist_source():
        for path, value in (
            (source / 'native-registration.json', dict(inputs=registrations)),
            (source / 'scheduler-shared07-v1/training/phase-result.json', dict(completed_inputs=completed)),
        ):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(value))

    checked_ids = []

    def checked(receipt):
        row = normalized[receipt['path']]
        checked_ids.append(row['id'])
        original = next(r for r in registrations if r['id'] == row['id'])
        return dict(input=copy.deepcopy(original))

    monkeypatch.setattr(module, 'checked', checked)
    monkeypatch.setattr(module, 'normalize', lambda panel, receipt: copy.deepcopy(normalized[receipt['path']]))
    persist_source()
    write_new(bootstrap / 'PREPARED.json', dict(source_root=str(source), catalog={},
              partitions=dict(validation=[r['id'] for r in v], audit=['audit'])))
    write_new(bootstrap / 'DISCOVERY.json', d)
    write_new(bootstrap / 'VALIDATION_INPUTS.json', v)
    write_new(bootstrap / 'INTERFACE_CLUSTERS.json', c)
    state = start_loop()
    state.update(round=3, status='ready_audit')
    write_new(bootstrap / 'state-03.json', state)
    write_new(bootstrap / 'CONSOLIDATION_FROZEN.json', dict(skills=[]))
    write_new(bootstrap / 'CONSOLIDATION_DEVELOPMENT.json', dict(results=[]))
    module.initialize(service, bootstrap)
    return module, service, add, persist_source, completed, checked_ids


def respond(module, service, lane):
    state = read(service / lane / 'state.json')
    folder = Path(state['pending']['folder'])
    if lane == 'dream':
        response = dict(skills=[], reflection='Synthetic evidence exhausted.', retire_ids=[], stop=True)
    else:
        request = read(folder / 'request.json')
        response = dict(text_clusters=[dict(id=f'text-{i}', interface_cluster_id=c['id'],
            trajectory_ids=c['trajectory_ids'], pattern='Synthetic shared observations.', skills=[])
            for i, c in enumerate(request['interface_clusters'])])
    write_new(folder / 'response.json', response)
    return module.submit(service, lane)


def add_discovery(controller, identity='future'):
    module, service, add, persist, _, _ = controller
    add(record(identity, 6))
    persist()
    return module.tick(service)


@pytest.mark.parametrize('responsive_lane', ['dream', 'consolidation'])
def test_missing_other_lane_response_does_not_block_submission(controller, responsive_lane):
    module, service, *_ = controller
    add_discovery(controller)
    other = 'consolidation' if responsive_lane == 'dream' else 'dream'
    before = read(service / other / 'state.json')
    result = respond(module, service, responsive_lane)
    assert result['lanes'][responsive_lane]['completed_generations'] == 1
    assert read(service / other / 'state.json') == before
    assert result['lanes'][other]['status'] == 'awaiting_agent'
    # Dream's first pending request predates the new evidence and must not
    # consume it silently; the next tick can independently create its followup.
    if responsive_lane == 'dream':
        assert module.tick(service)['lanes']['dream']['generation'] == 2
        assert read(service / other / 'state.json') == before


def park_both(controller):
    module, service, *_ = controller
    # Finish bootstrap continuation before admitting future discovery so the
    # subsequent two requests bind the same snapshot.
    respond(module, service, 'dream')
    add_discovery(controller)
    respond(module, service, 'dream')
    respond(module, service, 'consolidation')


def test_waiting_without_new_evidence_is_idempotent(controller):
    module, service, *_, checked_ids = controller
    park_both(controller)
    before = {str(p.relative_to(service)): p.read_bytes() for p in service.rglob('*.json')}
    checked_before = list(checked_ids)
    for _ in range(3):
        result = module.tick(service)
        assert all(l['status'] == 'waiting_for_evidence' for l in result['lanes'].values())
    assert before == {str(p.relative_to(service)): p.read_bytes() for p in service.rglob('*.json')}
    assert checked_ids == checked_before


def test_audit_and_heldout_excluded_then_new_training_wakes_both(controller):
    module, service, add, persist, _, checked_ids = controller
    park_both(controller)
    before = read(service / 'INDEX.json')
    add(record('audit', 5))
    add(dict(record('heldout', 9), split='heldout'))
    persist()
    result = module.tick(service)
    assert read(service / 'INDEX.json') == before
    assert all(l['status'] == 'waiting_for_evidence' for l in result['lanes'].values())
    result = add_discovery(controller, 'future-2')
    assert all(l['status'] == 'awaiting_agent' for l in result['lanes'].values())
    assert 'audit' not in checked_ids and 'heldout' not in checked_ids
    for lane in ('dream', 'consolidation'):
        request = read(Path(result['lanes'][lane]['request']))
        ids = {r['id'] for r in request['trajectories']}
        assert 'future-2' in ids
        assert not ids & {'audit', 'heldout'}
        assert request['continuous_mode']['no_total_round_cap']


def test_changed_sealed_receipt_rejected_without_advancing(controller):
    module, service, _, persist, completed, _ = controller
    before = read(service / 'INDEX.json')
    completed[0]['panel'] = dict(completed[0]['panel'], sha256='changed')
    persist()
    with pytest.raises(ValueError, match='Previously accepted sealed training source changed'):
        module.tick(service)
    assert read(service / 'INDEX.json') == before
    assert not (service / 'snapshots/000002').exists()


def test_busy_dream_lock_does_not_block_consolidation_scheduling(controller):
    module, service, add, persist, *_ = controller
    respond(module, service, 'dream')
    before = read(service / 'dream/state.json')
    add(record('future', 6))
    persist()
    with (service / 'dream/lane.lock').open('a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            result = module.tick(service)
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)
    assert result['lanes']['consolidation']['status'] == 'awaiting_agent'
    assert read(service / 'dream/state.json') == before
    assert module.tick(service)['lanes']['dream']['status'] == 'awaiting_agent'


def test_snapshot_commit_retry_survives_additional_input_arrival(controller, monkeypatch):
    module, service, add, persist, *_ = controller
    original = module.replace_json

    def interrupted(path, value):
        if path == service / 'INDEX.json':
            raise OSError('Synthetic interruption before index commit')
        return original(path, value)

    monkeypatch.setattr(module, 'replace_json', interrupted)
    add(record('future', 6))
    persist()
    with pytest.raises(OSError, match='Synthetic interruption'):
        module.tick(service)
    monkeypatch.setattr(module, 'replace_json', original)
    add(record('future-2', 7))
    persist()
    module.tick(service)
    assert {'future', 'future-2'} <= set(read(service / 'INDEX.json')['discovery_ids'])


def test_request_commit_retry_survives_snapshot_growth(controller, monkeypatch):
    module, service, add, persist, *_ = controller
    respond(module, service, 'dream')
    original = module.replace_json

    def interrupted(path, value):
        if path == service / 'dream/state.json':
            raise OSError('Synthetic interruption before request state commit')
        return original(path, value)

    monkeypatch.setattr(module, 'replace_json', interrupted)
    add(record('future', 6))
    persist()
    with pytest.raises(OSError, match='Synthetic interruption'):
        module.tick(service)
    monkeypatch.setattr(module, 'replace_json', original)
    add(record('future-2', 7))
    persist()
    result = module.tick(service)
    assert result['lanes']['dream']['status'] == 'awaiting_agent'
    assert Path(result['lanes']['dream']['request']).exists()
