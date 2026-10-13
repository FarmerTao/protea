import pytest
from replay import Node, choose, replay, select_and_validate


def tree():
    return [Node('r', None, 5., 0), Node('a', 'r', 4., 1),
            Node('b', 'r', 3., 2), Node('c', 'a', 2., 3)]


def test_recorded_curve_and_budget():
    r = replay(tree(), 'recorded_order', 3)
    assert [x['candidate_id'] for x in r['curve']] == ['a', 'b', 'c']
    assert r['mean_best_so_far'] == 3.
    assert r['new_fold_calls'] == 0


def test_ancestry_and_hidden_reward():
    nodes = tree()
    alternative = [Node(n.id, n.parent, -100 if n.id == 'c' else n.loss, n.order) for n in nodes]
    for policy in ('recorded_order', 'best_parent', 'least_tried_parent'):
        assert replay(nodes, policy, 1)['curve'][0]['candidate_id'] == replay(alternative, policy, 1)['curve'][0]['candidate_id']
        seen = {'r'}
        for row in replay(nodes, policy, 3)['curve']:
            assert row['parent_id'] in seen
            seen.add(row['candidate_id'])


def test_unknown_results_not_filled():
    r = replay(tree(), 'best_parent', 10)
    assert not r['complete_budget'] and r['mean_best_so_far'] is None
    assert r['evaluations_revealed'] == 3


@pytest.mark.parametrize('nodes', [[], [Node('r', None, float('nan'), 0)],
    [Node('r', None, 1., 0), Node('a', 'missing', 2., 1)],
    [Node('r', None, 1., 0), Node('a', 'a', 2., 1)]])
def test_invalid_tree(nodes):
    with pytest.raises(ValueError): replay(nodes, 'recorded_order', 2)


def test_split_no_overlap():
    with pytest.raises(ValueError): select_and_validate({'same': tree()}, {'same': tree()}, 2)


def test_heldout_does_not_select():
    changed = [Node(n.id, n.parent, 100 - n.loss, n.order) for n in tree()]
    a = select_and_validate({'train': tree()}, {'test': tree()}, 2)
    b = select_and_validate({'train': tree()}, {'test': changed}, 2)
    assert a['selected_policy'] == b['selected_policy']


def test_policy_receives_revealed_only():
    offers = [{'id': 'a', 'parent': 'r', 'order': 1}]
    assert choose('best_parent', offers, {'r': 5.}, {}) == 'a'
