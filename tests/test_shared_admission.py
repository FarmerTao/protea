from pathlib import Path
import pytest
from protein_memory.workflows.protein.infrastructure import shared_admission as shared


@pytest.mark.parametrize('used,free,expected', [(42553,38600,True),(42843,38310,True),
    (50000,32191,False),(0,32192,True),(50000,32192,True),(0,0,False)])
def test_memory_admission_retains_real_idle(used, free, expected):
    sample = dict(used_mib=used,free_mib=free,idle=used<500,gpu_uuid='GPU-test')
    result = shared.admit(sample)
    assert result['admitted'] is expected
    assert result['idle'] == sample['idle']
    assert result['used_mib'] == used and result['free_mib'] == free
    assert result['additional_margin_mib'] == 8192


@pytest.mark.parametrize('bad', [-1, None, '38000', True])
def test_bad_telemetry_fails_closed(bad):
    with pytest.raises(ValueError): shared.admit(dict(used_mib=100,free_mib=bad))


def fixture_function():
    return 'scheduler', 'keep'


def test_transform_only_requested_constant():
    changed, receipt = shared.transform(fixture_function, [("'scheduler'", "'scheduler-shared-v1'")])
    assert changed() == ('scheduler-shared-v1','keep')
    assert fixture_function() == ('scheduler','keep')
    assert receipt['original_sha256'] != receipt['effective_sha256']


def test_transform_rejects_unrecognized_source():
    with pytest.raises(ValueError): shared.transform(fixture_function, [('missing', 'anything')])


def test_zero_call_guard_rejects_reservation(tmp_path, monkeypatch):
    monkeypatch.setattr(shared,'ROOT',tmp_path)
    (tmp_path/'native-reservations.jsonl').write_text('{}\n')
    with pytest.raises(ValueError): shared.require_zero_calls()


def test_zero_call_guard_rejects_worker_claim(tmp_path, monkeypatch):
    monkeypatch.setattr(shared,'ROOT',tmp_path)
    p=tmp_path/'scheduler/training/input.launch-claim.json'
    p.parent.mkdir(parents=True);p.write_text('{}')
    with pytest.raises(ValueError): shared.require_zero_calls()


def test_zero_call_guard_allows_only_waiter(tmp_path, monkeypatch):
    monkeypatch.setattr(shared,'ROOT',tmp_path)
    p=tmp_path/'scheduler/training/phase-launch-claim.json'
    p.parent.mkdir(parents=True);p.write_text('{}')
    shared.require_zero_calls()


@pytest.mark.parametrize('gpu', shared.GPUS)
def test_explicit_resource_placement_preserves_registration(gpu, monkeypatch):
    monkeypatch.setattr(shared,'placement',lambda: {})
    reg={'gpu_uuids':list(shared.ORIGINAL_GPUS),'inputs':['unchanged']}
    assert shared.select_placement_gpu(reg,gpu)==gpu
    assert reg=={'gpu_uuids':shared.ORIGINAL_GPUS,'inputs':['unchanged']}


@pytest.mark.parametrize('gpu', [None,shared.ORIGINAL_GPUS[0],'GPU-unapproved'])
def test_resource_placement_rejects_unapproved_gpu(gpu, monkeypatch):
    monkeypatch.setattr(shared,'placement',lambda: {})
    with pytest.raises(ValueError):shared.select_placement_gpu({'gpu_uuids':shared.ORIGINAL_GPUS},gpu)


def test_resource_placement_rejects_changed_registration(monkeypatch):
    monkeypatch.setattr(shared,'placement',lambda: {})
    with pytest.raises(ValueError):shared.select_placement_gpu({'gpu_uuids':shared.GPUS},shared.GPUS[0])
