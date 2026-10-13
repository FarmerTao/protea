"""Synthetic engineering tests; no claims of Fold or biological improvement."""
import importlib
from datetime import datetime, timedelta, timezone

import pytest

from protein_memory import MemoryStore
from protein_memory.adapters.design_bridge import DesignMemoryBridge
from protein_memory.judging.judgment import LayaJudgment

EVAL = dict(provenance='synthetic', metric='loss', direction='lower', min_delta=.01,
            pose_max=2., basis='predicted', settings={'seed': 1})


def now():
    return datetime.now(timezone.utc).isoformat()


@pytest.fixture
def setup(tmp_path, everos_server):
    calls = []

    def judge(payload):
        calls.append(payload)
        return {'answers': {key: {'type': 'choice', 'choice': 'offer' if key.startswith('p') else 'hold',
                                 'confidence': .9} for key in payload['questions']}}

    m = MemoryStore(tmp_path/'test.db', scope='one', base_url=everos_server['url'],
                    judgment=LayaJudgment(base_url='', transport=judge))

    def observe(name, seq, loss, parent=None, **kw):
        return m.evolve('observe', run_id='task:'+name, target='T', conditions={'assay': 'a'},
                        evaluation=EVAL, scores={'loss': loss}, experiment_group='task',
                        parent_id=parent, intervention='adjust_loop', single_change=parent is not None,
                        sequence=seq, **kw)['record']['id']

    root = observe('root', 'AYYA', 2.)
    good = observe('good', 'AWYA', 1.6, root)
    bad = observe('bad', 'AYFA', 2.2, root)
    return m, observe, root, good, bad, calls


def dream(m, good, bad):
    from protein_memory import AgentTools
    return AgentTools(m).call('memory_evolve', {'action': 'dream', 'data': {
        'task_id': 'task', 'child_ids': [good, bad], 'as_of': now()}})


def test_dream_only_candidate_generation_and_idempotence(setup):
    m, obs, root, good, bad, calls = setup
    assert not m.evolve('procedural_advice', parent_id=root, intervention='adjust_loop')['items']
    with m.evidence._db() as db:
        assert db.execute('SELECT count(*) FROM pm_skill_versions').fetchone()[0] == 0
    out = dream(m, good, bad)
    assert len(out['skills']) == 1
    skill = m.get(out['skills'][0]['id'])
    assert skill['governance']['state'] == 'candidate'
    assert out['new_fold_calls'] == 0
    assert dream(m, good, bad) == out
    assert [r['delta'] for r in out['skills'][0]['evidence']] == pytest.approx(
        [r['child_loss']-r['parent_loss'] for r in out['skills'][0]['evidence']])
    assert len([c for c in calls if any(k.startswith('p') for k in c['questions'])]) == 1
    with pytest.raises(ValueError):
        m.export_skill(skill['id'])


def test_changed_background_receives_hypothesis_and_agent_text(setup, tmp_path):
    m, obs, root, good, bad, calls = setup
    out = dream(m, good, bad)
    new = obs('new', 'AYYS', 1.9, root)
    bridge = DesignMemoryBridge(m, audit_path=tmp_path/'audit.jsonl')
    text = bridge.with_procedural_advice('Choose freely.', parent_id=new, intervention='adjust_loop')
    assert text.startswith('Choose freely.')
    assert out['skills'][0]['id'] in text
    assert 'new_background_hypothesis' in text and 'you may reject' in text
    assert 'packing improved' not in text
    advice = m.evolve('procedural_advice', parent_id=new, intervention='adjust_loop')
    assert advice['selected_action'] is None and not advice['effect_established']
    assert len(advice['items'][0]['facts']) == 2  # failure was not discarded


def test_inherited_is_actual_ancestry_not_sequence_similarity(setup):
    m, obs, root, good, bad, calls = setup
    dream(m, good, bad)
    child = obs('descendant', 'AWYS', 1.5, good)
    result = m.evolve('procedural_advice', parent_id=child, intervention='adjust_loop')
    assert any(r['relation'] == 'inherited_edit' for r in result['items'][0]['relations'])
    sibling = obs('sibling', 'AFYA', 1.8, root)
    result = m.evolve('procedural_advice', parent_id=sibling, intervention='adjust_loop')
    assert all(r['relation'] == 'new_background_hypothesis' for r in result['items'][0]['relations'])


def test_future_foreign_and_duplicate_evidence_rejected(setup):
    m, obs, root, good, bad, calls = setup
    for changes in ({'task_id': 'other'}, {'child_ids': [good, good]},
                    {'as_of': (datetime.now(timezone.utc)+timedelta(days=1)).isoformat()},
                    {'as_of': '2000-01-01T00:00:00+00:00'}):
        req = dict(task_id='task', child_ids=[good], as_of=now())
        req.update(changes)
        with pytest.raises(ValueError):
            m.evolve('dream', **req)


def test_protocol_and_intervention_do_not_leak(setup):
    m, obs, root, good, bad, calls = setup
    dream(m, good, bad)
    new = m.evolve('observe', run_id='task:protocol', target='T', conditions={'assay':'a'},
                   evaluation={**EVAL, 'settings': {'seed':2}}, scores={'loss':1.8},
                   sequence='AYYS', experiment_group='other')['record']['id']
    assert not m.evolve('procedural_advice', parent_id=new, intervention='adjust_loop')['items']
    assert not m.evolve('procedural_advice', parent_id=root, intervention='change_hotspot')['items']


def test_budget_and_withdrawal_are_checked_at_read_time(setup):
    m, obs, root, good, bad, calls = setup
    out = dream(m, good, bad)
    tiny = m.evolve('procedural_advice', parent_id=root, intervention='adjust_loop', max_bytes=0)
    assert tiny['text'] == '' and tiny['bytes'] == 0 and tiny['skipped_budget']
    m.manage("archive", memory_id=good, reason="withdraw source in engineering test")
    assert not m.evolve('procedural_advice', parent_id=root, intervention='adjust_loop')['items']
    assert out['skills'][0]['state'] == 'candidate'


def test_hold_creates_no_fake_skill(setup):
    m, obs, root, good, bad, calls = setup
    m.evolution.judgment = LayaJudgment(base_url='')
    assert dream(m, good, bad)['skills'] == []


def test_all_failure_window_creates_optional_avoid_skill(setup):
    m, obs, root, good, bad, calls = setup
    out = m.evolve('dream', task_id='task', child_ids=[bad], as_of=now())
    assert len(out['skills']) == 1
    assert 'avoiding' in out['skills'][0]['steps'][1]


def test_legacy_imports_are_identical_modules():
    from protein_memory import _LEGACY_MODULES
    for old, new in _LEGACY_MODULES.items():
        assert importlib.import_module('protein_memory.'+old) is importlib.import_module('protein_memory.'+new)


def test_dispatcher_exposes_actual_dream_schema():
    from protein_memory.agent_tools import operation_schema
    schema = operation_schema('evolve')
    assert 'dream' in schema['properties']['action']['enum']
    assert 'procedural_advice' in schema['properties']['action']['enum']


def test_candidate_cannot_publish_without_dedicated_validation(setup):
    m, obs, root, good, bad, calls = setup
    skill = dream(m, good, bad)['skills'][0]['id']
    with pytest.raises(ValueError, match='dedicated independent'):
        m.manage('publish_skill', memory_id=skill, reason='not independently tested')


def test_unknown_scope_and_multi_mutation_are_rejected(setup, tmp_path, everos_server):
    m, obs, root, good, bad, calls = setup
    other = MemoryStore(tmp_path/'test.db', scope='other', base_url=everos_server['url'])
    with pytest.raises(KeyError):
        other.evolve('dream', task_id='task', child_ids=[good], as_of=now())
    double = obs('double', 'AWYS', 1.5, root)
    with pytest.raises(ValueError, match='One actual substitution'):
        m.evolve('dream', task_id='task', child_ids=[double], as_of=now())


def test_interrupted_dream_is_not_automatically_republished(setup, monkeypatch):
    m, obs, root, good, bad, calls = setup
    original = m.governance.derived

    def broken(*args, **kwargs):
        raise RuntimeError('synthetic interruption')

    monkeypatch.setattr(m.governance, 'derived', broken)
    with pytest.raises(RuntimeError, match='synthetic interruption'):
        dream(m, good, bad)
    monkeypatch.setattr(m.governance, 'derived', original)
    result = dream(m, good, bad)
    assert result['status'] == 'reserved_incomplete' and result['skills'] == []
