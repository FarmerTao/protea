"""Synthetic checks for uncapped, training-only adaptive replay."""
import copy

import pytest

from protein_memory.memory import iterative_distillation as loop
from protein_memory.memory.two_path_distillation import cluster_interfaces, make_requests, replay_skill
from test_iterative_distillation import panels, proposal
from test_two_path_distillation import record, skill


def test_uncapped_rounds_continue_and_exhaustion_preserves_history_on_resume():
    d, v, c = panels()
    state = loop.start_loop(max_rounds=None)
    for i, actions in enumerate((['a2', 'a3'], ['a3', 'a4'], ['a4', 'a5'], ['a5', 'a6'])):
        state, _ = loop.advance_loop(state, proposal(f's{i}', actions), d, v, c)
        assert state['status'] == 'awaiting_agent'
    request = loop.loop_request(state, d, v, c, {})
    assert request['iteration'] == 5 and request['max_rounds'] is None
    assert 'no total round limit' in request['task']
    state, _ = loop.advance_loop(state, dict(skills=[], reflection='Evidence exhausted.', retire_ids=[], stop=True), d, v, c)
    assert state['status'] == 'waiting_for_evidence'
    snapshot = copy.deepcopy(state)
    resumed = loop.resume_loop(state)
    assert state == snapshot
    assert resumed == dict(snapshot, status='awaiting_agent')
    with pytest.raises(ValueError):
        loop.final_skills(state)
    with pytest.raises(ValueError):
        loop.resume_loop(resumed)


def test_uncapped_first_round_exhaustion_and_bounded_compatibility():
    d, v, c = panels()
    response = dict(skills=[], reflection='No new evidence.', retire_ids=[], stop=True)
    state, _ = loop.advance_loop(loop.start_loop(max_rounds=None), response, d, v, c)
    assert state['status'] == 'waiting_for_evidence'
    with pytest.raises(ValueError, match='at least two'):
        loop.advance_loop(loop.start_loop(), response, d, v, c)
    state = loop.start_loop()
    for i in range(3):
        state, _ = loop.advance_loop(state, dict(response, stop=False), d, v, c)
    assert state['status'] == 'ready_audit'
    with pytest.raises(ValueError):
        loop.resume_loop(state)


def test_explicit_round_roles_allow_future_training_without_weakening_defaults():
    d, v = [record('t1', 6)], [record('v1', 7)]
    c = cluster_interfaces(d)
    state = loop.start_loop(max_rounds=None)
    roles = dict(discovery_rounds=None, validation_rounds=None)
    with pytest.raises(ValueError):
        loop.loop_request(state, d, v, c, {})
    assert loop.loop_request(state, d, v, c, {}, **roles)['trajectories'][0]['round'] == 6
    state, feedback = loop.advance_loop(state, proposal('s1', ['a2', 'a3']), d, v, c, **roles)
    assert feedback['evaluation_scope'] == 'adaptive_development_registered_training'
    assert len(loop.loop_request(state, d, v, c, {}, **roles)['trajectories']) == 2
    assert make_requests(d, c, {}, discovery_rounds=None)['dream']['trajectories'][0]['round'] == 6
    s = dict(skill(), path='agent_trajectory_dream')
    assert replay_skill(s, v, d, c, replay_rounds=None)['new_native_calls'] == 0
    with pytest.raises(ValueError):
        replay_skill(s, v, d, c)


@pytest.mark.parametrize('violation', ['discovery_heldout', 'validation_heldout', 'overlap'])
def test_unrestricted_rounds_still_reject_heldout_and_role_overlap(violation):
    d, v, c = panels()
    if violation == 'discovery_heldout':
        d[0]['split'] = 'heldout'
    elif violation == 'validation_heldout':
        v[0]['split'] = 'heldout'
    else:
        v[0]['id'] = d[0]['id']
    state = loop.start_loop(max_rounds=None)
    roles = dict(discovery_rounds=None, validation_rounds=None)
    with pytest.raises(ValueError):
        loop.loop_request(state, d, v, c, {}, **roles)
    with pytest.raises(ValueError):
        loop.advance_loop(state, proposal('s1', ['a2', 'a3']), d, v, c, **roles)
    with pytest.raises(ValueError):
        replay_skill(dict(skill(), path='agent_trajectory_dream'), v, d, c, replay_rounds=None)
    if violation == 'discovery_heldout':
        with pytest.raises(ValueError):
            make_requests(d, c, {}, discovery_rounds=None)
