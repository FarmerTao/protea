"""Regression checks for actual feedback cycles, never simulated Agent quality."""
import copy
import importlib
import importlib.util

import pytest
from test_two_path_distillation import record, skill
from protein_memory.memory.two_path_distillation import cluster_interfaces


def loop_module():
    name = 'protein_memory.memory.iterative_distillation'
    assert importlib.util.find_spec(name) is not None, 'Missing iterative Dream controller'
    return importlib.import_module(name)


def proposal(identity, actions, **changes):
    value = skill(identity)
    value.update(action_order=actions, **changes)
    return dict(skills=[value], reflection='New hypothesis after reading feedback.', retire_ids=[], stop=False)


def panels():
    discovery = [record(), record('t2')]
    validation = [record('v1', 4), record('v2', 4)]
    for row in validation:
        next(a for a in row['actions'] if a['action_id'] == 'a4')['utility'] = .4
    return discovery, validation, cluster_interfaces(discovery)


def test_three_rounds_feed_failures_back_and_freeze_only_supported_active_rules():
    m = loop_module()
    d, v, c = panels()
    state = m.start_loop(max_rounds=3)
    request = m.loop_request(state, d, [], c, {})
    assert {r['id'] for r in request['trajectories']} == {'t1', 't2'}
    state, feedback = m.advance_loop(state, proposal('s1', ['a2','a3']), d, v, c)
    assert feedback['results'][0]['mean_budget2_gain_vs_fixed'] == pytest.approx(-.1)
    assert state['status'] == 'awaiting_agent'
    request = m.loop_request(state, d, v, c, {})
    assert {r['id'] for r in request['trajectories']} == {'t1','t2','v1','v2'}
    assert request['history'][0]['results'][0]['status'] == 'backtest_nonpositive'
    state, _ = m.advance_loop(state, proposal('s2', ['a1','a9']), d, v, c)
    state, _ = m.advance_loop(state, proposal('s3', ['a4','a9']), d, v, c)
    assert state['status'] == 'ready_audit'
    assert len(state['history']) == 3
    assert [s['id'] for s in m.final_skills(state)] == ['s3']
    assert len(state['proposals']) == 3  # failed hypotheses are retained
    with pytest.raises(ValueError, match='finished'):
        m.advance_loop(state, proposal('s4', ['a5','a6']), d, v, c)


def test_renaming_or_reordering_the_same_budget_two_rule_is_not_a_new_hypothesis():
    m = loop_module()
    d, v, c = panels()
    state, _ = m.advance_loop(m.start_loop(), proposal('s1', ['a2','a3']), d, v, c)
    with pytest.raises(ValueError, match='Duplicate executable'):
        m.advance_loop(state, proposal('new-name', ['a3','a2'], title='Renamed'), d, v, c)


def test_validation_evidence_is_allowed_only_after_feedback_and_audit_never_enters_loop():
    m = loop_module()
    d, v, c = panels()
    response = proposal('s1', ['a4','a9'], evidence_ids=['v1:a4'])
    with pytest.raises(ValueError, match='Evidence outside'):
        m.advance_loop(m.start_loop(), response, d, v, c)
    state, _ = m.advance_loop(m.start_loop(), proposal('first', ['a2','a3']), d, v, c)
    state, _ = m.advance_loop(state, response, d, v, c)
    with pytest.raises(ValueError, match='round 4'):
        m.loop_request(state, d, [record('audit', 5)], c, {})
    with pytest.raises(ValueError, match='round 4'):
        m.advance_loop(state, proposal('bad', ['a5','a9']), d, [record('audit', 5)], c)


def test_retired_rule_is_not_promoted_and_one_round_cannot_claim_a_loop():
    m = loop_module()
    d, v, c = panels()
    with pytest.raises(ValueError, match='at least two'):
        m.advance_loop(m.start_loop(), dict(proposal('s1',['a4','a9']), stop=True), d, v, c)
    state, _ = m.advance_loop(m.start_loop(), proposal('s1',['a4','a9']), d, v, c)
    with pytest.raises(ValueError, match='not finished'):
        m.final_skills(state)
    response = dict(skills=[], reflection='Exhausted and retire preliminary rule.', retire_ids=['s1'], stop=True)
    state, _ = m.advance_loop(state, response, d, v, c)
    assert m.final_skills(state) == []
    assert state['history'][0]['results'][0]['status'] == 'backtest_positive_descriptive'


def test_numeric_equivalent_predicates_do_not_escape_duplicate_detection():
    m = loop_module()
    d,v,c = panels()
    cond = [dict(field='reference_utility', op='ge', value=0)]
    state,_ = m.advance_loop(m.start_loop(), proposal('s1',['a2','a3'],conditions=cond),d,v,c)
    with pytest.raises(ValueError, match='Duplicate executable'):
        m.advance_loop(state,proposal('s2',['a3','a2'],conditions=[dict(cond[0],value=0.0)]),d,v,c)


@pytest.fixture
def runner(tmp_path, monkeypatch):
    from pathlib import Path
    from protein_memory.memory.two_path_distillation import write_new
    module=importlib.import_module('protein_memory.workflows.distillation.iterative')
    d,v,c=panels()
    write_new(tmp_path/'DISCOVERY.json',d)
    write_new(tmp_path/'INTERFACE_CLUSTERS.json',c)
    write_new(tmp_path/'PREPARED.json',dict(discovery_sha256=module.sha(tmp_path/'DISCOVERY.json'),
        clusters_sha256=module.sha(tmp_path/'INTERFACE_CLUSTERS.json'),
        partitions=dict(validation=['v1','v2']),catalog={}))
    write_new(tmp_path/'state-00.json',loop_module().start_loop())
    write_new(tmp_path/'iteration-01/request.json',{})
    write_new(tmp_path/'consolidation-response.json',dict(text_clusters=[dict(id='text1',
        interface_cluster_id='interface-01',trajectory_ids=['t1','t2'],pattern='Synthetic',skills=[skill('cluster-s1')])]))
    # Only the external sealed-panel loader is substituted; real step, persistence,
    # validation and replay are exercised. All values are synthetic.
    monkeypatch.setattr(module,'load_rows',lambda *a:copy.deepcopy(v))
    return module,tmp_path


def test_invalid_response_can_be_corrected_before_freeze_without_losing_rejection(runner):
    import json
    module,path=runner
    response=proposal('dream-s1',['a2','a3'])
    (path/'iteration-01/response.json').write_text(json.dumps(dict(response,stop=True)))
    with pytest.raises(ValueError,match='at least two'):
        module.step(path)
    (path/'iteration-01/response.json').write_text(json.dumps(response))
    module.step(path)
    assert module.latest_state(path)['round']==1
    assert len(list((path/'iteration-01/rejections').glob('*.json')))==1
    assert json.loads((path/'iteration-01/SUBMITTED.json').read_text())['response']['stop'] is False


def test_cross_path_id_collision_is_rejected_before_any_round_is_accepted(runner):
    import json
    module,path=runner
    (path/'iteration-01/response.json').write_text(json.dumps(proposal('cluster-s1',['a2','a3'])))
    with pytest.raises(ValueError,match='between paths'):
        module.step(path)
    assert module.latest_state(path)['round']==0
    assert not (path/'iteration-01/SUBMITTED.json').exists()
    (path/'iteration-01/response.json').write_text(json.dumps(proposal('dream-s1',['a2','a3'])))
    module.step(path)
    assert module.latest_state(path)['round']==1
