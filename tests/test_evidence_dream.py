"""Synthetic engineering fixtures; these never count as protein experiment evidence."""
import copy
import json
from pathlib import Path
import tempfile
import threading
import unittest

from protein_memory.memory.evidence_dream import (
    prepare_rows, evidence_cards, ground_proposal, supported_cluster_hypotheses,
    discover_evidence, verify_explained, evidence_requests, evaluate_logged_advice,
    EvidenceWorker,
    compact_advice,
)
from protein_memory.adapters.design_bridge import CooperativeDesignLoop


def rows(prefix='d', n=4, reward=.1, original=.6, action='a1'):
    return [dict(id=f'{prefix}{i}', context_id=f'{prefix}c{i}', group=f'{prefix}g{i}',
                 scope='synthetic', protocol='executor-v1', action_id=action,
                 reward=reward, original_utility=original, round=i, cohort=1,
                 condition=dict(contact_fraction=.4, coverage=1., mean_alternative_probability=.2,
                                epitope=[['B', 1]], contact_positions=[['A', 2]])) for i in range(n)]


def proposal():
    return dict(id='dream-1', statement='Conditional positive contrast.', action_id='a1',
                direction='positive', conditions={'reference_nonzero': [1, 1]},
                support_refs=['e0001', 'e0002', 'e0003'], counterexample_refs=[])


class GroundingTests(unittest.TestCase):
    def test_reference_features_are_observed_and_not_changed_reward(self):
        data = rows()
        a = prepare_rows(data)
        for r in data:
            r['reward'] = -.9
        b = prepare_rows(data)
        self.assertEqual([r['condition'] for r in a], [r['condition'] for r in b])
        a[0]['condition']['reference_utility'] = .9
        with self.assertRaises(ValueError):
            prepare_rows(a)

    def test_cards_average_replicates_and_keep_source_members(self):
        data = rows()
        data.append(dict(copy.deepcopy(data[0]), id='duplicate-native-replicate', reward=.3))
        cards, refs = evidence_cards(prepare_rows(data))
        self.assertEqual(len(cards), 4)
        self.assertAlmostEqual(cards[0]['reward'], .2)
        self.assertEqual(len(refs['e0001']), 2)

    def test_evidence_roles_and_conditions_are_enforced(self):
        data = prepare_rows(rows())
        cards, refs = evidence_cards(data)
        h = ground_proposal(proposal(), data, cards, refs, source='dream')
        self.assertEqual(h['grounding']['discovery_verification']['status'], 'verified')
        for change in ({'action_id': 'a2'}, {'conditions': {'reference_nonzero': [0, 0]}},
                       {'direction': 'negative'}, {'counterexample_refs': ['e0001']},
                       {'support_refs': ['e9999']}, {'conditions': {'changed_utility': [0, 1]}}):
            with self.assertRaises(ValueError):
                ground_proposal(dict(proposal(), **change), data, cards, refs, source='dream')

    def test_cluster_filters_single_group_and_stratifies_prestate(self):
        data = prepare_rows(rows()+rows('zero', reward=0, original=0))
        hs = supported_cluster_hypotheses(data)
        self.assertEqual(len(hs), 1)
        self.assertEqual(hs[0]['conditions'], {'reference_nonzero': [1, 1]})
        self.assertEqual(supported_cluster_hypotheses(prepare_rows(rows(n=1, reward=.9))), [])

    def test_all_discovery_counterexamples_are_computed_not_only_cited(self):
        data = rows(n=5)
        data[4]['reward'] = -.02
        data = prepare_rows(data)
        cards, refs = evidence_cards(data)
        h = ground_proposal(proposal(), data, cards, refs, source='dream')
        self.assertEqual(h['grounding']['discovery_verification']['counterexample_ids'], ['d4'])


class Agent:
    def __init__(self):
        self.requests = []

    def ask(self, phase, payload, contract):
        self.requests.append((phase, copy.deepcopy(payload)))
        if phase == 'evidence_independent_hypotheses':
            return dict(hypotheses=[proposal()])
        return dict(selected_ids=['dream:dream-1'], refinements=[])


class CooperativeTests(unittest.TestCase):
    def test_synthesis_sees_independent_sources_but_never_validation(self):
        agent = Agent()
        result = discover_evidence(rows(), rows('secret'), {'a1': 'synthetic'}, agent)
        self.assertEqual(len(agent.requests), 2)
        self.assertNotIn('secret', str(agent.requests))
        leads = agent.requests[1][1]['frozen_leads']
        self.assertEqual({x['hypothesis']['source'] for x in leads}, {'dream', 'cluster'})
        self.assertEqual(result['arms']['cooperative']['hypotheses'][0]['parent_ids'], ['dream:dream-1'])
        self.assertEqual(len(result['arms']['cooperative']['skills']), 1)

    def test_wrong_action_citation_does_not_discard_valid_proposal(self):
        class Mixed(Agent):
            def ask(self, phase, payload, contract):
                if phase == 'evidence_independent_hypotheses':
                    return dict(hypotheses=[proposal(), dict(proposal(), id='bad', action_id='a9')])
                return super().ask(phase, payload, contract)
        result = discover_evidence(rows(), rows('v'), {'a1': 'synthetic'}, Mixed())
        self.assertEqual(result['arms']['dream']['status'], 'partial_proposal')
        self.assertEqual(len(result['arms']['dream']['skills']), 1)
        self.assertEqual(len(result['arms']['dream']['rejected_proposals']), 1)

    def test_absence_interface_mismatch_and_contradiction_are_distinct(self):
        data = prepare_rows(rows())
        cards, refs = evidence_cards(data)
        h = ground_proposal(proposal(), data, cards, refs, source='dream')
        anchors = {r['id']: r for r in data}
        absent = verify_explained(h, prepare_rows(rows('v', action='a2')), anchors)
        self.assertIn('action_not_observed', absent['reason_codes'])
        validation = prepare_rows(rows('v'))
        for r in validation:
            r['condition']['epitope'] = [['B', 99]]
        mismatch = verify_explained(h, validation, anchors)
        self.assertIn('no_matching_interface', mismatch['reason_codes'])
        negative = verify_explained(h, prepare_rows(rows('v', reward=-.1)), anchors)
        self.assertEqual(negative['status'], 'not_supported')
        self.assertEqual(evidence_requests([dict(hypothesis=h, verification=negative)]), [])
        request = evidence_requests([dict(hypothesis=h, verification=absent)])[0]
        self.assertTrue(request['eligible_for_bounded_collection'])
        self.assertFalse(request['is_skill'])

    def test_negative_skills_can_veto_logged_actions_without_outcome_peeking(self):
        class Negative(Agent):
            def ask(self, phase, payload, contract):
                if phase == 'evidence_independent_hypotheses':
                    return dict(hypotheses=[dict(proposal(), direction='negative')])
                return super().ask(phase, payload, contract)
        result = discover_evidence(rows(reward=-.2), rows('v', reward=-.2), {'a1': 'synthetic'}, Negative())
        skills = result['arms']['cooperative']['skills']
        a = evaluate_logged_advice(skills, rows('t', reward=-.3), result['anchors'])
        b = evaluate_logged_advice(skills, rows('t', reward=.8), result['anchors'])
        self.assertEqual([t['decision'] for t in a['traces']], [t['decision'] for t in b['traces']])
        self.assertEqual(a['veto_cells'], 4)
        self.assertAlmostEqual(a['mean_gain_over_logged'], .3)
        self.assertEqual(a['mean_gain_over_reference'], 0)
        self.assertAlmostEqual(b['mean_gain_over_logged'], -.8)
        empty = evaluate_logged_advice([], rows('t', reward=-.3), result['anchors'])
        self.assertEqual(empty['mean_gain_over_logged'], 0)
        self.assertAlmostEqual(empty['mean_gain_over_reference'], -.3)

    def test_repeated_logs_cannot_multiply_policy_weight(self):
        data = rows('t', n=1, reward=.4)
        data += [dict(copy.deepcopy(data[0]), id='repeat'+str(i)) for i in range(10)]
        data += rows('t', n=1, reward=-.2, action='a2')
        result = evaluate_logged_advice([], data, {})
        self.assertEqual(result['action_cells'], 2)
        self.assertAlmostEqual(result['mean_gain_over_reference'], .1)


class EmptyAgent(Agent):
    def ask(self, phase, payload, contract):
        if phase == 'evidence_independent_hypotheses':
            return dict(hypotheses=[])
        return dict(selected_ids=[], refinements=[])


class IntegrationTests(unittest.TestCase):
    def test_active_recheck_reports_current_counterexamples_and_keeps_history(self):
        with tempfile.TemporaryDirectory() as root:
            worker = EvidenceWorker(root, 'synthetic', 'executor-v1')
            worker.submit(rows(), rows('v'), {'a1': 'synthetic'})
            worker.work_once(Agent())
            new_validation = rows('next')
            new_validation[0]['reward'] = -.01
            worker.submit(rows(), new_validation, {'a1': 'synthetic'})
            worker.work_once(EmptyAgent())
            skill = worker.current()['skills'][0]
            self.assertEqual(compact_advice(skill)['counterexample_count'], 1)
            self.assertIn('next0', skill['counterexamples'])
            self.assertIn('next0', skill['evidence_ids'])
            worker.submit(rows(), rows('last'), {'a1': 'synthetic'})
            worker.work_once(EmptyAgent())
            skill = worker.current()['skills'][0]
            self.assertEqual(compact_advice(skill)['counterexample_count'], 0)
            self.assertIn('next0', skill['counterexamples'])

    def test_reproposal_keeps_original_groups_and_cannot_launder_them_into_validation(self):
        with tempfile.TemporaryDirectory() as root:
            worker = EvidenceWorker(root, 'synthetic', 'executor-v1')
            worker.submit(rows(), rows('v'), {'a1': 'synthetic'})
            worker.work_once(Agent())
            original_groups = set(worker.current()['skills'][0]['discovery_groups'])
            replacement = [rows()[0]]+rows('new', n=3)
            worker.submit(replacement, rows('v'), {'a1': 'synthetic'})
            worker.work_once(Agent())
            current = worker.current()
            self.assertTrue(original_groups <= set(current['skills'][0]['discovery_groups']))
            self.assertTrue(original_groups <= set(current['registry'][0]['origin']['discovery_groups']))
            later_validation = rows()[1:]
            worker.submit(replacement, later_validation, {'a1': 'synthetic'})
            worker.work_once(EmptyAgent())
            self.assertEqual(worker.current()['skills'], [])
            self.assertEqual(worker.current()['registry'][0]['state'], 'suspended')

    def test_old_skills_become_dormant_then_reactivate_with_history(self):
        with tempfile.TemporaryDirectory() as root:
            worker = EvidenceWorker(root, 'synthetic', 'executor-v1')
            worker.submit(rows(), rows('v'), {'a1': 'synthetic'})
            self.assertEqual(worker.work_once(Agent())['status'], 'completed')
            self.assertEqual(len(worker.current()['skills']), 1)
            worker.submit(rows(), rows('v', n=2), {'a1': 'synthetic'})
            worker.work_once(EmptyAgent())
            state = worker.current()
            self.assertEqual(state['skills'], [])
            self.assertEqual(state['registry'][0]['state'], 'dormant')
            worker.submit(rows(), rows('v'), {'a1': 'synthetic'})
            worker.work_once(EmptyAgent())
            self.assertEqual(len(worker.current()['skills']), 1)
            self.assertEqual([x['state'] for x in worker.current()['registry'][0]['history']], ['active', 'dormant', 'active'])
            self.assertFalse(any(x['independent_replication_claimed'] for x in worker.current()['registry'][0]['history']))

    def test_incumbent_verification_rejects_discovery_leakage_and_changed_action(self):
        with tempfile.TemporaryDirectory() as root:
            worker = EvidenceWorker(root, 'synthetic', 'executor-v1')
            worker.submit(rows(), rows('v'), {'a1': 'synthetic'})
            worker.work_once(Agent())
            worker.submit(rows('new_discovery'), rows(), {'a1': 'synthetic-changed'})
            worker.work_once(EmptyAgent())
            entry = worker.current()['registry'][0]
            self.assertEqual(entry['state'], 'suspended')
            self.assertEqual(set(entry['last_verification']['reason_codes']),
                             {'action_semantics_changed', 'validation_overlaps_original_discovery'})

    def test_host_reads_once_and_stays_responsive_while_worker_runs(self):
        started, release = threading.Event(), threading.Event()
        class Blocking(Agent):
            def ask(self, *args):
                started.set()
                if not release.wait(5):
                    raise RuntimeError('Synthetic test timeout')
                return super().ask(*args)
        with tempfile.TemporaryDirectory() as root:
            worker = EvidenceWorker(root, 'synthetic', 'executor-v1')
            worker.submit(rows(), rows('v'), {'a1': 'synthetic'})
            worker.work_once(Agent())
            worker.submit(rows(), rows('v'), {'a1': 'synthetic'})
            thread = threading.Thread(target=lambda: worker.work_once(Blocking()))
            thread.start()
            try:
                self.assertTrue(started.wait(5))
                query = {k: v for k, v in prepare_rows(rows('q'))[0].items()
                         if k in {'id', 'context_id', 'group', 'scope', 'protocol', 'action_id', 'condition'}}
                received = []
                def online(prompt, queries):
                    received.append(prompt)
                    return dict(action_id='a1', outcome=dict(status='synthetic_completed'))
                loop = CooperativeDesignLoop(worker, online, audit_path=Path(root)/'online.jsonl')
                event = loop.run_round('synthetic host', [query])
                self.assertEqual(event['revision'], 1)
                self.assertTrue(event['supplied_skill_ids'])
                self.assertIn('Action a1', received[0])
                self.assertEqual(json.loads((Path(root)/'online.jsonl').read_text())['host_output']['action_id'], 'a1')
                with self.assertRaises(ValueError):
                    loop.run_round('bad query', [dict(query, reward=1.)])
            finally:
                release.set()
                thread.join(5)
            self.assertEqual(worker.current()['revision'], 2)


if __name__ == '__main__':
    unittest.main()
