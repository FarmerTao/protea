"""Feedback-aware screening and exact-support policy replay.

This adapts the replay-before-deployment idea, not Dream-RSI's official code.
Unsupported counterfactual actions never acquire an invented reward.
"""
import copy
import math
from benchmarks.positive_combo.core import Controller, CATALOG

POLICIES = ('cycle', 'positive_mean', 'risk_averse')
REPLAY_PROMPT = '''Propose at most two registered exploration policy IDs from the
supplied registry for offline replay. Use only revealed observations and full
negative/failure statistics. A policy is selected by the executable replay
evaluator, never by your predicted score. Unsupported context/action outcomes
remain UNKNOWN. Return policy_ids and evidence_ids only, no markdown. No change
to budgets, scientific evaluator, model, action catalog or inference parameters.
Replay is a closed historical support check, not proof of live improvement.
Do not claim verified Skills from two tests or repeated exact-action matches.'''


class FeedbackScreenController(Controller):
    """Same fixed query/context per controller; attempts never reset per Dream."""
    def __init__(self, seed, context_key):
        super().__init__(seed)
        if not context_key:
            raise ValueError('Explicit fixed-query applicability key required')
        self.context_key = context_key
        self.screen_events = []

    def offer(self, bound):
        accepted = copy.deepcopy(bound)
        known = {p['action_id'] for p in self.proposals}
        kept = []
        for p in accepted['recommendations']:
            if p['action_id'] in known:
                failure = {'kind': 'duplicate_action_context', 'round': p['created_after_round'],
                           'action_id': p['action_id'], 'context_key': self.context_key,
                           'error': 'Existing action/context attempt budget cannot reset'}
                accepted.setdefault('validation_failures', []).append(failure)
            else:
                p['context_key'] = self.context_key
                kept.append(p); known.add(p['action_id'])
        accepted['recommendations'] = kept
        super().offer(accepted)

    def single_observation_stop_candidate(self, proposal_id):
        """Rejected development candidate; never controls live test scheduling."""
        trials = [r for r in self.history if r.get('proposal_id') == proposal_id
                  and r.get('origin') == 'dream_planned_test']
        if not trials:
            return False, 'first_outcome_not_observed'
        first = trials[0]
        if first.get('reward') is None:
            return False, 'service_failure_missing_reward'
        admission = first.get('changed', {}).get('metrics', {}).get('original_antigen_admission', {})
        if admission.get('admitted') is not True:
            return False, 'changed_not_admitted'
        if first['reward'] < 0:
            return False, 'negative_first_paired_reward'
        return True, 'nonnegative_admitted_first_trial'

    def second_test_gate(self, proposal_id):
        trials = [r for r in self.history if r.get('proposal_id') == proposal_id
                  and r.get('origin') == 'dream_planned_test']
        if not trials:
            return False, 'first_outcome_not_observed'
        return True, 'replication_preserved_after_single_observation'

    def choose(self, round_index, pair_id):
        pending = self.pending
        eligible = []
        for p in pending:
            count = self.test_counts[p['proposal_id']]
            if count == 0:
                eligible.append(p)
            elif count == 1:
                allowed, reason = self.second_test_gate(p['proposal_id'])
                if allowed:
                    eligible.append(p)
                elif not any(e['proposal_id'] == p['proposal_id'] for e in self.screen_events):
                    self.screen_events.append({'proposal_id': p['proposal_id'], 'round': round_index,
                                               'reason': reason, 'second_forced_test': 'not_scheduled'})
        # The inherited selector still interleaves first tests before second tests.
        # Released slots are ordinary agent choices, not replacement evidence for
        # the rejected hypothesis. They may independently choose the same action.
        self.pending = eligible
        try:
            return super().choose(round_index, pair_id)
        finally:
            self.pending = pending

    def validation(self):
        output = super().validation()
        for row in output:
            if len(row['test_pair_ids']) == 1:
                allowed, reason = self.second_test_gate(row['proposal_id'])
                if not allowed:
                    row.update(status='screen_stopped', stop_reason=reason)
            row['independent_validation'] = False
            row['skill_status'] = 'unverified'
        return output

    def memory(self):
        return {**super().memory(), 'screen_events': copy.deepcopy(self.screen_events),
                'context_key': self.context_key,
                'instruction': 'All negative/missing evidence remains visible; screen pass is not a verified Skill.'}

    def checkpoint(self):
        return {'rng_state': self.rng.getstate(), **copy.deepcopy({k: v for k, v in self.__dict__.items() if k != 'rng'})}

    @classmethod
    def restore(cls, state):
        def tuples(v):
            return tuple(tuples(x) for x in v) if isinstance(v, list) else v
        value = cls(0, state['context_key'])
        value.__dict__.update(copy.deepcopy({k: v for k, v in state.items() if k != 'rng_state'}))
        value.rng.setstate(tuples(state['rng_state']))
        return value


def policy_action(policy, observed, step):
    """Policy sees revealed feedback only, never future support/menu/outcomes."""
    if policy not in POLICIES:
        raise ValueError('Unknown executable policy')
    actions = list(CATALOG)
    if policy == 'cycle':
        return actions[step % len(actions)]
    stats = {}
    for action in actions:
        rewards = [r['reward'] for r in observed if r['action_id'] == action and r['reward'] is not None]
        if policy == 'risk_averse' and len(rewards) < 2:
            continue
        if rewards:
            mean = sum(rewards) / len(rewards)
            sd = math.sqrt(sum((r - mean) ** 2 for r in rewards) / len(rewards))
            stats[action] = mean - (sd / math.sqrt(len(rewards)) if policy == 'risk_averse' else 0)
    # Fixed one-in-five exploration; no policy silently loses all unseen actions.
    if step % 5 == 0 or not stats or max(stats.values()) <= 0:
        return actions[step % len(actions)]
    return max(actions, key=lambda a: (stats.get(a, -math.inf), -actions.index(a)))


def exact_replay(contexts, policy, initial=()):
    observed = copy.deepcopy(list(initial)); trajectory = []
    for step, context in enumerate(contexts):
        action = policy_action(policy, observed, len(initial) + step)
        matches = context['outcomes'].get(action, [])
        if len(matches) != 1:
            return {'status': 'UNSUPPORTED', 'reason': 'missing_or_multiple_recorded_outcomes',
                    'context': context['id'], 'action': action, 'covered': len(trajectory),
                    'requested': len(contexts), 'trajectory': trajectory,
                    'mean_reward': None, 'live_benefit_established': False}
        row = copy.deepcopy(matches[0])
        observed.append({'action_id': action, **row})
        trajectory.append({'context': context['id'], 'action_id': action, **row})
    values = [r['reward'] for r in trajectory if r['reward'] is not None]
    return {'status': 'supported_recorded_outcomes_only', 'covered': len(trajectory),
            'requested': len(contexts), 'trajectory': trajectory,
            'mean_reward': sum(values) / len(values) if len(values) == len(contexts) and values else None,
            'live_benefit_established': False}


def select_policy(training_worlds, held_out_worlds, incumbent='cycle'):
    if not training_worlds or not held_out_worlds or set(training_worlds) & set(held_out_worlds):
        raise ValueError('Predeclared disjoint nonempty world splits required')
    evaluations = {p: [exact_replay(w, p) for w in training_worlds.values()] for p in POLICIES}
    if any(r['mean_reward'] is None for runs in evaluations.values() for r in runs):
        return {'status': 'insufficient_common_support', 'selected': incumbent,
                'evaluations': evaluations, 'deployed': False}
    scores = {p: sum(r['mean_reward'] for r in runs) / len(runs) for p, runs in evaluations.items()}
    selected = max(POLICIES, key=lambda p: (scores[p], p == incumbent, -POLICIES.index(p)))
    held_out = {k: exact_replay(w, selected) for k, w in held_out_worlds.items()}
    if any(r['mean_reward'] is None for r in held_out.values()):
        return {'status': 'held_out_unsupported', 'selected': incumbent, 'candidate': selected,
                'training_scores': scores, 'held_out': held_out, 'deployed': False}
    return {'status': 'development_candidate_only', 'selected': selected, 'training_scores': scores,
            'held_out': held_out,
            'deployed': False, 'interpretation': 'Caller must verify lineage independence; IDs alone do not establish it.'}
