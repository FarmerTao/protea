"""Synthetic engineering fixtures, never scientific experiment results."""
import copy
import tempfile
import threading
import unittest

from protein_memory.memory.dream_utils import (
    CooperativeWorker,
    cluster_hypotheses,
    clusters,
    discover,
    evaluate,
    interface_similarity,
    retrieve,
    select_recorded_actions,
    validate_corpus,
    validate_hypotheses,
    verify,
)


def rows(prefix='dev', reward=.1, action='a1', n=4):
    return [dict(id=prefix+str(i), context_id=prefix+'-context'+str(i), group=prefix+'-g'+str(i), scope='synthetic', protocol='p',
                 action_id=action, reward=reward,
                 condition=dict(epitope=[['B', 1]], contact_positions=[['A', 2]],
                                contact_fraction=.5, coverage=1., mean_alternative_probability=.2)) for i in range(n)]


def hypothesis():
    return dict(id='h', statement='Positive recorded contrast', action_id='a1', direction='positive',
                anchor_id='dev0', conditions={}, evidence_ids=['dev0'])


class TestEvidence(unittest.TestCase):
    def test_leakage_and_missing_are_rejected(self):
        train, val = rows(), rows('val')
        validate_corpus(dict(discovery=train, validation=val))
        val[0]['group'] = train[0]['group']
        with self.assertRaises(ValueError):
            validate_corpus(dict(discovery=train, validation=val))
        self.assertIsNone(interface_similarity({}, {}))
        self.assertEqual(interface_similarity(train[0]['condition'], train[1]['condition']), 1.)

    def test_clustering_is_outcome_blind(self):
        data = rows()
        changed = copy.deepcopy(data)
        for row in changed:
            row['reward'] = -100
        def ids(xs):
            return [[r['id'] for r in c] for c in clusters(xs)]
        self.assertEqual(ids(data), ids(changed))
        self.assertEqual(cluster_hypotheses(rows(reward=0)), [])

    def test_missing_and_pseudoreplicates_do_not_validate(self):
        anchors = {r['id']: r for r in rows()}
        data = rows('val', reward=None)
        result = verify(hypothesis(), data, anchors)
        self.assertEqual(result['status'], 'inconclusive')
        self.assertEqual(result['missing_n'], 4)
        for row in data:
            row.update(reward=.9, group='one-lineage')
        self.assertEqual(verify(hypothesis(), data, anchors)['status'], 'inconclusive')

    def test_counterexamples_and_gate_preserved(self):
        anchors = {r['id']: r for r in rows()}
        val = rows('val')
        val[0]['reward'] = -.01
        result = verify(hypothesis(), val, anchors)
        self.assertEqual(result['status'], 'verified')
        self.assertEqual(result['counterexample_ids'], ['val0'])
        for row in val:
            row['condition']['epitope'] = [['B', 999]]
        self.assertEqual(verify(hypothesis(), val, anchors)['status'], 'inconclusive')
        self.assertEqual(verify(hypothesis(), val, anchors, gated=False)['status'], 'verified')

    def test_hypotheses_cannot_cite_holdout_or_outcome_features(self):
        h = hypothesis()
        validate_hypotheses(dict(hypotheses=[h]), rows(), 4)
        h['evidence_ids'].append('test0')
        with self.assertRaises(ValueError):
            validate_hypotheses(dict(hypotheses=[h]), rows(), 4)
        h = hypothesis()
        h['conditions'] = {k: [0, 1] for k in ('contact_fraction', 'coverage', 'mean_alternative_probability')}
        with self.assertRaises(ValueError):
            validate_hypotheses(dict(hypotheses=[h]), rows(), 4)
        h = hypothesis()
        h['conditions'] = {'changed_utility': [0, 1]}
        with self.assertRaises(ValueError):
            validate_hypotheses(dict(hypotheses=[h]), rows(), 4)


class Agent:
    def __init__(self):
        self.requests = []

    def ask(self, phase, payload, contract):
        self.requests.append(copy.deepcopy(payload))
        return dict(hypotheses=[hypothesis()])


class TestDiscovery(unittest.TestCase):
    def test_mixed_batch_rejects_bad_hypothesis_without_rewriting_good_one(self):
        class Mixed(Agent):
            def ask(self, phase, payload, contract):
                good = hypothesis()
                bad = dict(hypothesis(), id='bad', anchor_id='invented')
                return dict(hypotheses=[good, bad])
        result = discover(rows(), rows('val'), {'a1': 'synthetic'}, Mixed())
        for arm in ('dream', 'cooperative'):
            self.assertEqual(result['arms'][arm]['status'], 'partial_proposal')
            self.assertEqual(len(result['arms'][arm]['rejected_proposals']), 1)
            self.assertTrue(result['arms'][arm]['skills'])
        self.assertEqual(result['arms']['dream']['hypotheses'][0]['statement'], hypothesis()['statement'])

    def test_invalid_source_is_recorded_and_other_method_still_runs(self):
        class InvalidFirst(Agent):
            def ask(self, phase, payload, contract):
                response = super().ask(phase, payload, contract)
                if phase == 'independent_hypothesis':
                    response['hypotheses'][0]['anchor_id'] = 'invented'
                return response
        result = discover(rows(), rows('val'), {'a1': 'synthetic'}, InvalidFirst())
        self.assertEqual(result['arms']['dream']['status'], 'proposal_failed')
        self.assertEqual(result['arms']['dream']['skills'], [])
        self.assertEqual(result['arms']['cooperative']['status'], 'completed')
        self.assertTrue(result['arms']['cooperative']['skills'])

    def test_model_never_sees_validation_and_only_verified_becomes_skill(self):
        agent = Agent()
        result = discover(rows(), rows('secret_validation'), {'a1': 'synthetic action'}, agent)
        self.assertEqual(len(agent.requests), 2)
        self.assertNotIn('secret_validation', str(agent.requests))
        self.assertNotIn('cluster_candidates', agent.requests[0])
        self.assertIn('cluster_candidates', agent.requests[1])
        self.assertTrue(result['arms']['dream']['skills'])
        skill = result['arms']['dream']['skills'][0]
        self.assertTrue(skill['trial_only'])
        self.assertNotIn('statement', skill['hypothesis'])
        self.assertIn('recorded proxy difference', skill['title'])
        self.assertTrue(retrieve([skill], rows('query')[0], result['anchors']))
        result = discover(rows(), rows('val', reward=0), {'a1': 'synthetic action'}, Agent())
        self.assertEqual(result['arms']['dream']['skills'], [])


class TestWorkerReplay(unittest.TestCase):
    def test_distinct_parent_contexts_share_one_statistical_backbone(self):
        test = rows('test')
        for i, row in enumerate(test):
            row['group'] = 'one-family'
            row['condition']['contact_fraction'] = i / 10
        result = evaluate([], test, {})
        self.assertEqual(result['contexts'], 4)
        self.assertEqual(result['groups'], 1)
        self.assertEqual(result['mean_gain_over_reference'], 0)

    def test_supported_selection_never_peeks_at_rewards(self):
        result = discover(rows(), rows('val'), {'a1': 'synthetic'}, Agent())
        skills = result['arms']['cooperative']['skills']
        test = rows('test', reward=-.3)
        a = evaluate(skills, test, result['anchors'])
        for r in test:
            r['reward'] = .9
        b = evaluate(skills, test, result['anchors'])
        self.assertEqual([t['action_id'] for t in a['traces']], [t['action_id'] for t in b['traces']])
        self.assertAlmostEqual(a['mean_gain_over_reference'], -.3)
        with self.assertRaises(ValueError):
            select_recorded_actions(skills, test, result['anchors'])
        test[0]['reward'] = None
        c = evaluate(skills, test, result['anchors'])
        self.assertEqual(c['missing_selected'], 1)
        self.assertEqual(evaluate([], test, result['anchors'])['mean_gain_over_reference'], 0)

    def test_online_snapshot_read_while_background_agent_is_blocked(self):
        started, release = threading.Event(), threading.Event()
        class BlockingAgent(Agent):
            def ask(self, *args):
                started.set()
                if not release.wait(5):
                    raise RuntimeError('test release timeout')
                return super().ask(*args)
        with tempfile.TemporaryDirectory() as root:
            worker = CooperativeWorker(root, 'synthetic', 'p')
            worker.submit(rows(), rows('val'), {'a1': 'synthetic'})
            results = []
            thread = threading.Thread(target=lambda: results.append(worker.work_once(BlockingAgent())))
            thread.start()
            try:
                self.assertTrue(started.wait(5))
                self.assertEqual(worker.current()['revision'], 0)
                self.assertEqual(worker.advice(rows('query')[0])['skills'], [])
            finally:
                release.set()
                thread.join(5)
            self.assertEqual(results[0]['status'], 'completed')
            self.assertEqual(worker.current()['revision'], 1)
            self.assertTrue(worker.advice(rows('query')[0])['skills'])
            self.assertEqual(worker.work_once(Agent())['status'], 'idle')


if __name__ == '__main__':
    unittest.main()
