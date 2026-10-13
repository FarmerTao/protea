"""Read H15 on server: gate diagnostics and sparse replay support, never new science."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
from .dream import FeedbackScreenController, POLICIES, exact_replay
from .retrieval import server_output, write


def load(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def run(source, work):
    source, work = Path(source), server_output(work)
    contexts = defaultdict(lambda: defaultdict(list)); seen = set(); forced = []; initial = defaultdict(list)
    proposal_counts = []
    folders = sorted((source / 'prefix').iterdir()) + sorted((source / 'science').iterdir())
    for folder in folders:
        if not (folder / 'feedback.jsonl').exists():
            continue
        reg = json.loads((folder / 'registration.json').read_text())
        for row in load(folder / 'feedback.jsonl'):
            if folder.parent.name == 'science' and row['round'] <= 2:
                continue  # Physically paid common prefix enters once.
            pair = row['pair_id']; action = row['action_id']
            if pair in seen:
                raise ValueError('Unexpected duplicate physical feedback')
            seen.add(pair)
            if folder.parent.name == 'prefix':
                initial[str(reg['seed'])].append({'action_id': action, 'reward': row['reward'], 'source_pair': pair})
            context = f"s{reg['seed']}:r{row['round']}:c{pair.rsplit(':c', 1)[1]}"
            contexts[context][action].append({'reward': row['reward'], 'source_pair': pair,
                                               'changed_utility': row['changed_utility'],
                                               'original_utility': row['original_utility']})
        if reg.get('arm') == 'combo_on':
            controller = FeedbackScreenController(0, 'fixed-H15-PDL1-source')
            controller.history = load(folder / 'feedback.jsonl')
            saved_proposals = load(folder / 'dream-proposals.jsonl')
            proposed_actions = [a['action_id'] for p in saved_proposals for a in p['bound']['recommendations']]
            proposal_counts.append({'identity': folder.name, 'proposals': len(proposed_actions),
                                    'distinct_actions': len(set(proposed_actions))})
            for proposal in saved_proposals:
                for item in proposal['bound']['recommendations']:
                    trials = [r for r in controller.history if r.get('proposal_id') == item['proposal_id']
                              and r['origin'] == 'dream_planned_test']
                    if not trials:
                        continue
                    allowed, reason = controller.single_observation_stop_candidate(item['proposal_id'])
                    forced.append({'proposal_id': item['proposal_id'], 'action_id': item['action_id'],
                                   'first_reward': trials[0]['reward'], 'second_allowed': allowed,
                                   'reason': reason, 'actual_second_reward': trials[1]['reward'] if len(trials) > 1 else None})
    worlds = {}
    for seed in (123, 124, 125):
        if len(initial[str(seed)]) != 4:
            raise ValueError('H15 fixed common prefix must contain four physical pairs')
        ids = sorted((k for k in contexts if k.startswith(f's{seed}:') and int(k.split(':')[1][1:]) > 2),
                     key=lambda k: tuple(int(x[1:]) for x in k.split(':')[1:]))
        worlds[str(seed)] = [{'id': k, 'outcomes': dict(contexts[k])} for k in ids]
    evidence = {'scope': 'H15 development only; no independent validation', 'physical_feedback': len(seen),
                'single_observation_stop_candidate_status': 'REJECTED_BEFORE_SCIENTIFIC_DEPLOYMENT',
                'contexts': len(contexts), 'catalog_actions_per_context': 9,
                'observed_context_action_cells': sum(len(v) for v in contexts.values()),
                'possible_context_action_cells': len(contexts) * 9,
                'ambiguous_multiple_outcome_cells': sum(len(v) > 1 for actions in contexts.values() for v in actions.values()),
                'second_test_screen': forced,
                'would_decline_second_tests': sum(not r['second_allowed'] for r in forced),
                'prefix_policy': 'four fixed revealed observations; only private rounds are policy-controlled',
                'private_contexts': sum(len(w) for w in worlds.values()),
                'private_observed_context_action_cells': sum(len(c['outcomes']) for w in worlds.values() for c in w),
                'replay_support': {s: {p: exact_replay(w, p, initial[s]) for p in POLICIES} for s, w in worlds.items()},
                'new_folds': 0, 'new_model_calls': 0, 'policy_deployed': False,
                'warning': 'The one-observation stop candidate loses observed positive replications and is rejected. Declined tests do not supply outcomes for freed slots. No counterfactual A32 gain is computed. H15 serial traces are not a Dream-RSI branch world.'}
    evidence['duplicate_action_context_diagnostic'] = proposal_counts
    evidence['rejected_stop_rule_second_outcomes'] = {}
    for allowed in (True, False):
        rows = [x for x in forced if x['second_allowed'] == allowed]
        values = [x['actual_second_reward'] for x in rows if x['actual_second_reward'] is not None]
        evidence['rejected_stop_rule_second_outcomes'][str(allowed)] = {
            'count': len(rows), 'positive': sum(v > 0 for v in values), 'zero': sum(v == 0 for v in values),
            'negative': sum(v < 0 for v in values), 'mean': sum(values) / len(values) if values else None}
    write(work / 'DEVELOPMENT_FEEDBACK.json', evidence)
    return {k: evidence[k] for k in ('physical_feedback', 'contexts', 'observed_context_action_cells',
                                   'possible_context_action_cells', 'would_decline_second_tests', 'new_folds', 'new_model_calls')}


if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('--source', required=True); p.add_argument('--work', required=True)
    a = p.parse_args(); print(json.dumps(run(a.source, a.work)))
