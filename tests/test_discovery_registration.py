"""Synthetic H34b registration checks; no remote access or scientific calls."""
import copy
import json
from pathlib import Path

import pytest

from protein_memory.workflows.discovery import experiment
from protein_memory.workflows.protein.infrastructure import native
from protein_memory.workflows.discovery import register_study as registration
from protein_memory.workflows.discovery.common import verify_sources


def save(path, value):
    path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(native.canonical(value)+'\n')
    return native.ref(path)


@pytest.fixture
def fixture(tmp_path,monkeypatch):
    old=tmp_path/'H34'; new=tmp_path/'H34b'; new.mkdir()
    monkeypatch.setattr(registration,'PREDECESSOR_ROOT',str(old))
    monkeypatch.setattr(registration,'SUCCESSOR_ROOT',str(new))
    code=old/'runtime-v3/source.py'; code.parent.mkdir(parents=True)
    code.write_text('# Frozen original source\n')
    specs=[dict(s,seed=s['seed']-200000) for s in native.study_inputs()]
    prior=dict(root=str(old),inputs=specs,limits=native.STUDY_LIMITS,
               source_manifest=dict(source_files=[native.ref(code)]))
    save(old/'native-registration.json',prior)
    save(old/'EXPERIMENT.json',dict(sources=[native.ref(code)]))
    rows=[dict(kind='backbone',input_id=s['id'],call_id='h34:'+s['id']+':backbone',
               charged_before_call=True) for s in specs[:2]]
    (old/'native-reservations.jsonl').write_text(''.join(native.canonical(r)+'\n' for r in rows))
    phase=dict(schema='h34-scheduler-status-v1',status='infrastructure_failure',phase='training',
               all_resources_released=True,leases_closed=True,manual_action_required=False,
               active_inputs=[],completed_inputs=[],cleanup_errors=[],gpu_quarantines=[],
               native_counts=dict(registration.PRIOR_COUNTS),phase_native_counts=dict(registration.PRIOR_COUNTS),
               counts_are_charged_reservations=True)
    campaign=dict(schema='h34-campaign-terminal-v1',status='incomplete',scientific_reruns=False)
    launches=[]
    for i in range(2):
        execution=dict(status='failed',exit_code=1,gpu_uuid=f'GPU-{i}')
        launches.append(dict(execution=execution,receipt=save(old/f'sealed-native/{i}/generate-execution.json',execution)))
    audit=dict(schema='h34-terminal-failure-audit-v1',study_status='incomplete',scientific_retry=False,
               controller_identity_live=False,efficacy_established=False,source_files_changed=[],
               seen_groups=[],completed_inputs=[],reservations=dict(registration.PRIOR_COUNTS),
               owned_cleanup=[dict(complete=True,errors=[],container_count=0) for _ in range(2)],
               leases=[dict(gpu_uuid=f'GPU-{i}',lock_available_at_audit=True) for i in range(2)],
               campaign=save(old/'campaign/terminal.json',campaign),
               phase=save(old/'scheduler/training/phase-result.json',phase),generator_launches=launches)
    def freeze():
        save(new/'PREDECESSOR.json',dict(study_id='H34',root=str(old),
             terminal_audit=save(old/'TERMINAL_FAILURE_AUDIT.json',audit)))
    freeze()
    return dict(old=old,new=new,audit=audit,freeze=freeze,code=code)


def test_predecessor_preserves_cost_and_complete_hash_closure(fixture):
    f=fixture
    ancestry,sources=registration.predecessor(f['new'])
    assert ancestry==dict(predecessor=native.ref(f['new']/'PREDECESSOR.json'),
                         prior_charged_counts={'backbone':2,'mpnn':0,'fold':0},
                         cumulative_caps={'backbone':42,'mpnn':400,'fold':400})
    paths={r['path'] for r in sources}
    expected=[f['new']/'PREDECESSOR.json',f['old']/'TERMINAL_FAILURE_AUDIT.json',
              f['old']/'campaign/terminal.json',f['old']/'scheduler/training/phase-result.json',
              f['old']/'native-registration.json',f['old']/'native-reservations.jsonl',f['code']]
    assert {str(p) for p in expected}<=paths
    verify_sources(sources)


@pytest.mark.parametrize('key,value',[
    ('schema','other'),('study_status','complete'),('scientific_retry',True),
    ('controller_identity_live',True),('efficacy_established',True),('source_files_changed',['source']),
    ('seen_groups',['group']),('completed_inputs',['input']),
    ('reservations',{'backbone':1,'mpnn':0,'fold':0}),
    ('owned_cleanup',[dict(complete=False,errors=[],container_count=0)]*2),
    ('leases',[dict(gpu_uuid='GPU-0',lock_available_at_audit=False)]*2),
    ('generator_launches',[]),
])
def test_nonclosed_or_different_predecessor_is_rejected(fixture,key,value):
    fixture['audit'][key]=value; fixture['freeze']()
    with pytest.raises(ValueError): registration.predecessor(fixture['new'])
    assert not (fixture['new']/'native-registration.json').exists()


@pytest.mark.parametrize('which',['audit','phase','generator','code'])
def test_changed_dependency_is_not_hidden_by_unchanged_parent_receipt(fixture,which):
    f=fixture
    paths=dict(audit=f['old']/'TERMINAL_FAILURE_AUDIT.json',phase=Path(f['audit']['phase']['path']),
               generator=Path(f['audit']['generator_launches'][0]['receipt']['path']),code=f['code'])
    paths[which].write_text('{}\n')
    with pytest.raises(ValueError,match='Hash-bound'): registration.predecessor(f['new'])


def test_wrong_root_and_outside_terminal_receipt_are_rejected(fixture,tmp_path):
    f=fixture; path=f['new']/'PREDECESSOR.json'; value=native.read(path)
    value['root']=str(tmp_path/'other'); save(path,value)
    with pytest.raises(ValueError,match='distinct'): registration.predecessor(f['new'])
    f['freeze'](); value=native.read(path)
    value['terminal_audit']=save(tmp_path/'external-audit.json',f['audit']); save(path,value)
    with pytest.raises(ValueError,match='original location'): registration.predecessor(f['new'])


@pytest.mark.parametrize('change',['seed','ledger','seen'])
def test_predecessor_cannot_gain_seeds_calls_or_groups(fixture,change):
    f=fixture
    if change=='seed':
        path=f['old']/'native-registration.json'; prior=native.read(path)
        prior['inputs'][0]['seed']=native.study_inputs()[0]['seed']; save(path,prior)
    elif change=='ledger':
        with (f['old']/'native-reservations.jsonl').open('a') as stream:
            stream.write(native.canonical(dict(kind='mpnn',input_id=native.study_inputs()[0]['id'],
                         call_id='extra',charged_before_call=True))+'\n')
    else:
        (f['old']/'seen').mkdir(); (f['old']/'seen'/'group').write_text('{}')
    with pytest.raises(ValueError): registration.predecessor(f['new'])


@pytest.mark.parametrize('name',['native-reservations.jsonl','sealed-native','learning','FROZEN_LEARNING.json','storage'])
def test_successor_rejects_inherited_scientific_state(fixture,name):
    f=fixture; (f['new']/name).write_text('{}')
    with pytest.raises(ValueError,match='empty scientific state'):
        registration.fresh_state(f['new'],dict(cache_root=str(f['new']/'cache')))


def test_successor_requires_new_empty_feature_cache(fixture):
    f=fixture
    with pytest.raises(ValueError,match='exclusively'):
        registration.fresh_state(f['new'],dict(cache_root=str(f['old']/'cache')))
    cache=f['new']/'cache'; cache.mkdir(); (cache/'old-feature.json').write_text('{}')
    with pytest.raises(ValueError,match='start empty'):
        registration.fresh_state(f['new'],dict(cache_root=str(cache)))
    (cache/'old-feature.json').unlink()
    registration.fresh_state(f['new'],dict(cache_root=str(cache)))


def test_registration_copies_ancestry_and_configuration_detects_later_mutation(fixture,monkeypatch):
    f=fixture; root=f['new']; runtime=root/'runtime-v1'; runtime.mkdir()
    stage=Path(native.__file__).parent
    files=[native.ref(stage/name) for name in ('native.py','../../discovery/scheduler.py','../../discovery/common.py','processes.py')]
    save(runtime/'CODE_MANIFEST.json',dict(files=files))
    manifest=dict(schema=native.SOURCE_SCHEMA,root=str(root),scientific_started=False,
                  targets=[dict(target=t) for t in native.TARGETS],source_files=[native.ref(f['code'])],
                  receipts=[],model_assets=[],runtime_paths=[str(runtime)])
    save(root/'source-manifest.json',manifest)
    save(root/'CDR_CALIBRATION_CONFIG_v3.json',dict(runtime=dict(cache_root=str(root/'representations'))))
    save(root/'engineering/cdr-calibration-v3/cdr-calibration.json',{})
    save(root/'STORAGE_WITNESS_CONFIG_v3.json',dict(foldcomp={},foldseek={}))
    h33=root.parent/'H33'; (h33/'seen').mkdir(parents=True)
    save(h33/'excluded-groups.json',[]); monkeypatch.setattr(registration,'PREVIOUS_ROOT',str(h33))
    # Production's final configuration check also enforces /data/. Synthetic
    # registration lives in pytest's temporary directory; all hashes are real.
    monkeypatch.setattr(registration,'configuration',lambda p:verify_sources(native.read(p)['sources']))
    result=registration.register(root,runtime,['GPU-0','GPU-1'],'zkln-08')
    assert result['scientific_calls']==0 and result['input_count']==40
    config=native.read(root/'EXPERIMENT.json'); reg=native.read(root/'native-registration.json')
    for key in ('predecessor','prior_charged_counts','cumulative_caps'):
        assert config[key]==reg[key]==native.read(root/'NATIVE_REGISTRATION_CONFIG.json')[key]
    assert reg['limits']=={'backbone':40,'mpnn':400,'fold':400}
    for path in (root/'PREDECESSOR.json',f['old']/'TERMINAL_FAILURE_AUDIT.json'):
        assert native.ref(path) in config['sources']
        assert native.ref(path) in native.read(root/'SCHEDULER.json')['sources']
    assert not (root/'native-reservations.jsonl').exists()
    # Exercise the real runtime configuration validator using a server-root
    # identity; the fixture receipts themselves remain local and hash-bound.
    config['root']=reg['root']='/data/synthetic-h34b'
    config['native_registration']=save(root/'validation-registration.json',reg)
    path=root/'validation-experiment.json'; save(path,config)
    experiment.configuration(path)
    predecessor_path=root/'PREDECESSOR.json'; value=native.read(predecessor_path)
    value['study_id']='changed'; save(predecessor_path,value)
    with pytest.raises(ValueError,match='changed'): experiment.configuration(path)
