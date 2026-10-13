"""Cooperative hypothesis discovery over recorded, paired trajectory feedback.

No evaluator or sequence generator is called. Unknown outcomes stay unknown.
"""
from __future__ import annotations

import argparse
import copy
from collections import defaultdict
import fcntl
import json
import math
import os
from pathlib import Path
import time
import uuid

FEATURES = ('contact_fraction', 'coverage', 'mean_alternative_probability')
THRESHOLD = .65
MARGIN = .02


def mean(values):
    return sum(values) / len(values) if values else None


def finite(value):
    return type(value) in (float, int) and math.isfinite(value)


def validate_corpus(splits):
    ids, groups, bindings, contexts = set(), {}, set(), {}
    for split, rows in splits.items():
        for row in rows:
            for field in ('id', 'context_id', 'group', 'scope', 'protocol', 'action_id'):
                if not isinstance(row[field], str) or not row[field]:
                    raise ValueError('Missing identity: ' + field)
            if row['id'] in ids:
                raise ValueError('Duplicate evidence identity')
            ids.add(row['id'])
            if groups.setdefault(row['group'], split) != split:
                raise ValueError('Backbone group crosses splits')
            if contexts.setdefault(row['context_id'], row['group']) != row['group']:
                raise ValueError('A context cannot belong to multiple backbone groups')
            bindings.add((row['scope'], row['protocol']))
            if row['reward'] is not None and not finite(row['reward']):
                raise ValueError('Nonfinite reward')
            if not isinstance(row['condition'], dict):
                raise ValueError('Pre-action condition required')
            for name in FEATURES:
                value = row['condition'].get(name)
                if value is not None and (not finite(value) or not 0 <= value <= 1):
                    raise ValueError('Invalid normalized pre-action feature')
    if len(bindings) != 1:
        raise ValueError('One scope and protocol required')


def interface_similarity(a, b):
    """Outcome-blind contact-set descriptor; not Foldseek structural alignment."""
    scores = []
    for key in ('epitope', 'contact_positions'):
        left, right = a.get(key), b.get(key)
        if not left or not right:
            return None
        left, right = set(map(tuple, left)), set(map(tuple, right))
        scores.append(len(left & right) / len(left | right))
    return mean(scores)


def matches(hypothesis, row, anchors, *, gated=True):
    anchor = anchors[hypothesis['anchor_id']]
    if (row['scope'], row['protocol']) != (anchor['scope'], anchor['protocol']):
        return False
    if row['action_id'] != hypothesis['action_id']:
        return False
    for key, (lo, hi) in hypothesis['conditions'].items():
        value = row['condition'].get(key)
        if value is None or not lo <= value <= hi:
            return False
    similarity = interface_similarity(anchor['condition'], row['condition'])
    return not gated or (similarity is not None and similarity >= THRESHOLD)


def group_rewards(rows):
    contexts, groups = defaultdict(list), defaultdict(list)
    for row in rows:
        if row['reward'] is not None:
            contexts[(row['group'], row['context_id'])].append(row['reward'])
    for (group, _), values in contexts.items():
        groups[group].append(mean(values))
    return {key: mean(values) for key, values in sorted(groups.items())}


def verify(hypothesis, rows, anchors, *, gated=True):
    selected = [r for r in rows if matches(hypothesis, r, anchors, gated=gated)]
    measured = [r for r in selected if r['reward'] is not None]
    grouped = group_rewards(measured)
    sign = 1 if hypothesis['direction'] == 'positive' else -1
    signed = [sign * value for value in grouped.values()]
    effect = mean(signed)
    fraction = mean([int(value > 0) for value in signed])
    enough = len(grouped) >= 3
    passed = enough and effect > MARGIN and fraction >= .6
    return dict(status='verified' if passed else ('inconclusive' if not enough else 'not_supported'),
                matched_n=len(selected), measured_n=len(measured), missing_n=len(selected)-len(measured),
                group_n=len(grouped), signed_mean=effect, correct_sign_fraction=fraction,
                group_rewards=grouped, evidence_ids=[r['id'] for r in measured],
                counterexample_ids=[r['id'] for r in measured if sign*r['reward'] <= 0],
                missing_ids=[r['id'] for r in selected if r['reward'] is None],
                interface_gate=gated, causal_transfer_established=False)


def clusters(rows):
    """First-anchor partition before reading any reward; no similarity chaining."""
    result = []
    for row in sorted(rows, key=lambda r: r['id']):
        for cluster in result:
            anchor = cluster[0]
            similarity = interface_similarity(anchor['condition'], row['condition'])
            if row['action_id'] == anchor['action_id'] and similarity is not None and similarity >= THRESHOLD:
                cluster.append(row)
                break
        else:
            result.append([row])
    return result


def cluster_hypotheses(rows, limit=4):
    candidates = []
    for index, members in enumerate(clusters(rows)):
        effect = mean(list(group_rewards(members).values()))
        if effect is None or abs(effect) <= MARGIN:
            continue
        hypothesis = dict(id='cluster-'+str(index), statement='Recorded action has a conditional signed effect versus reference.',
                          action_id=members[0]['action_id'], direction='positive' if effect > 0 else 'negative',
                          anchor_id=members[0]['id'], conditions={}, evidence_ids=[r['id'] for r in members],
                          source='cluster')
        candidates.append((abs(effect), hypothesis))
    return [h for _, h in sorted(candidates, key=lambda v: (-v[0], v[1]['id']))[:limit]]


def validate_hypotheses(value, discovery, limit):
    fields = {'id', 'statement', 'action_id', 'direction', 'anchor_id', 'conditions', 'evidence_ids'}
    if set(value) != {'hypotheses'} or not isinstance(value['hypotheses'], list) or len(value['hypotheses']) > limit:
        raise ValueError('Invalid hypothesis envelope')
    refs = {r['id']: r for r in discovery}
    names = set()
    for hypothesis in value['hypotheses']:
        if set(hypothesis) != fields or not hypothesis['id'] or hypothesis['id'] in names:
            raise ValueError('Invalid hypothesis fields/identity')
        names.add(hypothesis['id'])
        if not isinstance(hypothesis['statement'], str) or not hypothesis['statement'].strip():
            raise ValueError('Missing falsifiable statement')
        if hypothesis['anchor_id'] not in refs or hypothesis['direction'] not in ('positive', 'negative'):
            raise ValueError('Invalid anchor/direction')
        if refs[hypothesis['anchor_id']]['action_id'] != hypothesis['action_id']:
            raise ValueError('Anchor action mismatch')
        if not isinstance(hypothesis['conditions'], dict) or len(hypothesis['conditions']) > 2 or set(hypothesis['conditions']) - set(FEATURES):
            raise ValueError('Unknown/post-action condition')
        for bounds in hypothesis['conditions'].values():
            if not isinstance(bounds, list) or len(bounds) != 2 or not all(finite(v) for v in bounds) or not 0 <= bounds[0] <= bounds[1] <= 1:
                raise ValueError('Invalid pre-action interval')
        evidence = hypothesis['evidence_ids']
        if not isinstance(evidence, list) or not evidence or not set(evidence) <= set(refs) or hypothesis['anchor_id'] not in evidence:
            raise ValueError('Unknown/missing discovery evidence')
    return value['hypotheses']


def dream_hypotheses(discovery, catalog, agent, *, hints=None, limit=4):
    """Only discovery is passed to the separate native model invocation."""
    payload = dict(trajectories=copy.deepcopy(discovery), action_catalog=catalog,
                   candidate_limit=limit, numeric_features=list(FEATURES),
                   interface_rule='mean Jaccard(epitope,contact_positions) >= 0.65 against anchor',
                   objective='Propose falsifiable positive OR negative action effects versus the recorded reference. '
                   'Inspect chronology, successes, failures and counterexamples. No causal/affinity claims. '
                   'Use at most two numeric interval conditions per hypothesis; avoid overfitting. '
                   'An empty hypotheses list is correct when contrasts are absent. '
                   'Cite exact discovery IDs including an anchor with the same action. '
                   'Held-out validation requires >=3 backbone groups, signed mean>0.02 and >=60% correct signs. '
                   'Do not generate Skills yet. No extra fields. Conditions is an object, possibly empty.')
    if hints is not None:
        payload['cluster_candidates'] = copy.deepcopy(hints)
        payload['cooperation'] = 'These are unverified leads. Refine, contradict or supplement them with a distinct hypothesis; do not simply paraphrase.'
    result = agent.ask('cooperative_hypothesis' if hints is not None else 'independent_hypothesis', payload,
                       dict(hypotheses=[dict(id='unique string', statement='testable action/condition/effect claim',
                           action_id='one catalog action', direction='positive or negative', anchor_id='exact discovery ID',
                           conditions={'contact_fraction': [0.0, 1.0]}, evidence_ids=['exact discovery ID'])]))
    if set(result) != {'hypotheses'} or not isinstance(result['hypotheses'], list) or len(result['hypotheses']) > limit:
        raise ValueError('Invalid hypothesis envelope')
    valid, rejected = [], []
    names = [h.get('id') for h in result['hypotheses'] if isinstance(h, dict)]
    for index, hypothesis in enumerate(result['hypotheses']):
        try:
            if isinstance(hypothesis, dict) and names.count(hypothesis.get('id')) > 1:
                raise ValueError('Duplicate proposal identity')
            validate_hypotheses(dict(hypotheses=[hypothesis]), discovery, limit)
        except (ValueError, TypeError, KeyError) as exc:
            rejected.append(dict(index=index, hypothesis=copy.deepcopy(hypothesis), error_type=type(exc).__name__, error=str(exc)))
        else:
            valid.append(dict(hypothesis, source='dream_with_clusters' if hints is not None else 'dream'))
    return valid, rejected


def hypothesis_key(hypothesis):
    return json.dumps({k: hypothesis[k] for k in ('action_id', 'direction', 'anchor_id', 'conditions')}, sort_keys=True)


def discover(discovery, validation, catalog, agent):
    validate_corpus(dict(discovery=discovery, validation=validation))
    cluster = cluster_hypotheses(discovery)
    errors, rejections = {}, {}
    def propose(name, **kwargs):
        try:
            valid, rejected = dream_hypotheses(discovery, catalog, agent, **kwargs)
            rejections[name] = rejected
            if rejected and not valid:
                errors[name] = dict(error_type='AllHypothesesRejected', error='No proposal passed source/schema validation')
            return valid
        except Exception as exc:
            errors[name] = dict(error_type=type(exc).__name__, error=str(exc))
            return []
    dream = propose('dream')
    cooperative = propose('cooperative', hints=cluster, limit=2)
    candidates = dict(cluster=cluster, dream=dream, cooperative=[] if 'cooperative' in errors else cluster[:2]+cooperative)
    anchors = {r['id']: r for r in discovery}
    arms = {}
    for name, hypotheses in candidates.items():
        unique = {hypothesis_key(h): h for h in hypotheses}
        hypotheses = list(unique.values())
        checks = [dict(hypothesis=h, verification=verify(h, validation, anchors)) for h in hypotheses]
        status = 'proposal_failed' if name in errors else ('partial_proposal' if rejections.get(name) else 'completed')
        arms[name] = dict(status=status, rejected_proposals=rejections.get(name, []),
                          proposal_error=errors.get(name), hypotheses=hypotheses, checks=checks,
                          skills=compile_skills(checks, anchors, catalog))
    return dict(arms=arms, anchors=anchors, new_fold_calls=0, new_mpnn_calls=0,
                evidence_type='heldout_verification_of_recorded_paired_trajectories',
                online_benefit_established=False, proposal_failures=errors)


def compile_skills(checks, anchors, catalog):
    skills = []
    for index, check in enumerate(checks):
        h, receipt = check['hypothesis'], check['verification']
        if receipt['status'] != 'verified':
            continue
        anchor = anchors[h['anchor_id']]
        operation = 'consider' if h['direction'] == 'positive' else 'avoid'
        title = f"Action {h['action_id']}: expected {h['direction']} recorded proxy difference versus reference under declared conditions."
        skills.append(dict(id=h['source']+'-'+h['id']+'-'+str(index), title=title,
                           hypothesis={k: copy.deepcopy(v) for k, v in h.items() if k != 'statement'}, verification=copy.deepcopy(receipt),
                           scope=anchor['scope'], protocol=anchor['protocol'],
                           applicability=dict(interface_anchor=copy.deepcopy(anchor['condition']),
                                              interface_threshold=THRESHOLD, conditions=h['conditions']),
                           steps=[f'Check scope, protocol and pre-action applicability; {operation} action {h["action_id"]}.',
                                  'Use only the registered action semantics: '+str(catalog[h['action_id']]),
                                  'Treat a new execution as a hypothesis; retain the original reference and record failures.'],
                           evidence_ids=h['evidence_ids']+receipt['evidence_ids'],
                           counterexamples=receipt['counterexample_ids'], trial_only=True,
                           limitations='Recorded proxy contrast verified on separate backbones; no prospective or biological validation.'))
    return skills


def retrieve(skills, query, anchors, *, gated=True):
    """query needs only pre-action identity, action and condition; no outcome."""
    return [copy.deepcopy(s) for s in skills if matches(s['hypothesis'], query, anchors, gated=gated)]


def select_recorded_actions(skills, masked_rows, anchors, *, gated=True):
    """Select before outcome lookup, restricted to logged action support."""
    groups = defaultdict(dict)
    for row in masked_rows:
        if 'reward' in row or 'changed_utility' in row:
            raise ValueError('Selection view must not contain outcomes')
        old = groups[row['context_id']].get(row['action_id'])
        if old and old['condition'] != row['condition']:
            raise ValueError('One context/action has inconsistent pre-action conditions')
        groups[row['context_id']][row['action_id']] = row
    decisions = []
    for context, actions in sorted(groups.items()):
        group = next(iter(actions.values()))['group']
        options, vetoes = [], []
        for action, query in sorted(actions.items()):
            hits = retrieve(skills, query, anchors, gated=gated)
            if any(s['hypothesis']['direction'] == 'negative' for s in hits):
                vetoes.append(action)
                continue
            positive = [s for s in hits if s['hypothesis']['direction'] == 'positive']
            if positive:
                best = sorted(positive, key=lambda s: (-s['verification']['signed_mean'], s['id']))[0]
                options.append((best['verification']['signed_mean'], action, best['id']))
        options.sort(key=lambda v: (-v[0], v[1], v[2]))
        decisions.append(dict(group=group, context_id=context, action_id=options[0][1] if options else None,
                              skill_id=options[0][2] if options else None, vetoed_actions=vetoes,
                              reason='positive_verified_skill' if options else 'retain_reference'))
    return decisions


def evaluate(skills, test, anchors, *, gated=True):
    masked = [{k: r[k] for k in ('id', 'context_id', 'group', 'scope', 'protocol', 'action_id', 'condition')} for r in test]
    decisions = select_recorded_actions(skills, masked, anchors, gated=gated)
    cells, originals = defaultdict(list), defaultdict(list)
    for row in test:
        cells[(row['context_id'], row['action_id'])].append(row['reward'])
        if finite(row.get('original_utility')):
            originals[row['context_id']].append(row['original_utility'])
    traces = []
    for decision in decisions:
        context, action = decision['context_id'], decision['action_id']
        measured = [v for v in cells.get((context, action), []) if v is not None]
        reward = 0. if action is None else mean(measured)
        traces.append(dict(**decision, reward=reward, original_utility=mean(originals[context]),
                           recorded_replicates=len(measured), missing_selected_outcome=action is not None and reward is None))
    grouped = defaultdict(list)
    for trace in traces:
        if trace['reward'] is not None:
            grouped[trace['group']].append(trace['reward'])
    gains = [mean(values) for values in grouped.values()]
    return dict(groups=len({t['group'] for t in traces}), contexts=len(traces),
                selected_groups=len({t['group'] for t in traces if t['action_id'] is not None}),
                selected_contexts=sum(t['action_id'] is not None for t in traces),
                missing_selected=sum(t['missing_selected_outcome'] for t in traces),
                coverage=sum(t['action_id'] is not None for t in traces)/len(traces) if traces else None,
                mean_gain_over_reference=mean(gains), positive_groups=sum(v > 0 for v in gains),
                negative_groups=sum(v < 0 for v in gains), traces=traces,
                evidence_type='conditional_policy_on_recorded_action_support', online_benefit_established=False)


def atomic_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name+'.tmp-'+uuid.uuid4().hex)
    temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2))
    os.replace(temporary, path)


class CooperativeWorker:
    """Explicit opt-in independent worker; online reads never wait on the model."""
    def __init__(self, root, scope, protocol):
        self.root, self.scope, self.protocol = Path(root), scope, protocol
        self.root.mkdir(parents=True, exist_ok=True)

    def submit(self, discovery, validation, catalog):
        validate_corpus(dict(discovery=discovery, validation=validation))
        if not discovery or any((r['scope'], r['protocol']) != (self.scope, self.protocol) for r in discovery+validation):
            raise ValueError('Worker scope/protocol mismatch')
        job = self.root / ('job-'+uuid.uuid4().hex)
        job.mkdir()
        atomic_json(job/'input.json', dict(discovery=discovery, validation=validation, catalog=catalog))
        atomic_json(job/'status.json', dict(status='queued', created_at=time.time()))
        return str(job)

    def current(self):
        path = self.root/'current.json'
        value = json.loads(path.read_text()) if path.exists() else dict(revision=0, skills=[], anchors={}, scope=self.scope, protocol=self.protocol)
        if (value['scope'], value['protocol']) != (self.scope, self.protocol):
            raise ValueError('Snapshot scope/protocol mismatch')
        return value

    def advice(self, query):
        state = self.current()
        return dict(revision=state['revision'], skills=retrieve(state['skills'], query, state['anchors']))

    def build_report(self, payload, model, current):
        return discover(**payload, agent=model)

    def publication(self, report, current, job):
        if report['arms']['cooperative']['status'] == 'proposal_failed':
            return None
        return dict(revision=current['revision']+1, scope=self.scope, protocol=self.protocol,
                    skills=report['arms']['cooperative']['skills'], anchors=report['anchors'],
                    published_at=time.time(), source_job=str(job))

    def work_once(self, agent=None):
        from .trajectory_dream import NativeAgent
        with (self.root/'worker.lock').open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return dict(status='busy')
            queued = []
            for job in sorted(self.root.glob('job-*')):
                status_path = job/'status.json'
                if not status_path.exists():
                    continue
                status = json.loads(status_path.read_text())
                if status['status'] == 'running':
                    atomic_json(status_path, dict(status='interrupted', reason='No automatic retry'))
                elif status['status'] == 'queued':
                    queued.append((status['created_at'], job))
            if not queued:
                return dict(status='idle')
            job = min(queued)[1]
            atomic_json(job/'status.json', dict(status='running', started_at=time.time()))
            try:
                payload = json.loads((job/'input.json').read_text())
                if any((r['scope'], r['protocol']) != (self.scope, self.protocol) for r in payload['discovery']+payload['validation']):
                    raise ValueError('Job scope/protocol mismatch')
                model = agent or NativeAgent(job/'provider.jsonl', max_calls=8, max_tokens=6000)
                current = self.current()
                report = self.build_report(payload, model, current)
                atomic_json(job/'report.json', report)
                proposed = self.publication(report, current, job)
                published = proposed is not None
                state = proposed if published else current
                if proposed is not None:
                    atomic_json(self.root/'current.json', state)
                result = dict(status='completed', job=str(job), revision=state['revision'], published=published,
                              proposal_failures=report['proposal_failures'], model_calls=model.calls if hasattr(model, 'calls') else None)
            except Exception as exc:
                result = dict(status='failed', job=str(job), error_type=type(exc).__name__, error=str(exc))
            atomic_json(job/'status.json', result)
            return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--smoke', type=Path)
    parser.add_argument('--work-once', type=Path)
    parser.add_argument('--scope')
    parser.add_argument('--protocol')
    args = parser.parse_args()
    if args.smoke:
        args.smoke.write_text(json.dumps({'kind': 'engineering_smoke', 'empty_clusters': clusters([]), 'new_fold_calls': 0}))
    elif args.work_once and args.scope and args.protocol:
        print(json.dumps(CooperativeWorker(args.work_once, args.scope, args.protocol).work_once()))
    else:
        parser.error('Supply --smoke or --work-once with scope/protocol')


if __name__ == '__main__':
    main()
