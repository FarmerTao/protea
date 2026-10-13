"""Grounded cooperative Dream, using only recorded paired therapeutic-design data.

Hypotheses, pending measurements, and verified advisory Skills are distinct objects.
Native generation/evaluation belongs to an explicitly budgeted host executor.
"""
from __future__ import annotations

import copy
from collections import defaultdict
import json
import time

from .cooperative_dream import (
    FEATURES as BASE_FEATURES, MARGIN, THRESHOLD, CooperativeWorker,
    atomic_json, clusters, compile_skills, finite, group_rewards,
    hypothesis_key, interface_similarity, matches, mean, retrieve,
    validate_corpus, verify,
)

FEATURES = (*BASE_FEATURES, 'reference_utility', 'reference_nonzero')


def prepare_rows(rows):
    """Reference utility is observed before the changed action, never its outcome."""
    result = copy.deepcopy(rows)
    for row in result:
        utility = row.get('original_utility')
        if not finite(utility) or not 0 <= utility <= 1:
            raise ValueError('Measured pre-action original_utility in [0,1] required')
        for key, value in (('reference_utility', utility), ('reference_nonzero', int(utility > 0))):
            old = row['condition'].get(key)
            if old is not None and old != value:
                raise ValueError('Conflicting pre-action reference feature')
            row['condition'][key] = value
    return result


def evidence_cards(rows):
    """Compact one card per observed context/action; keep every replicate reference."""
    cells = defaultdict(list)
    for row in rows:
        cells[(row['context_id'], row['action_id'])].append(row)
    groups = {key: 'g'+str(i+1).zfill(3) for i, key in enumerate(sorted({r['group'] for r in rows}))}
    contexts = {key: 'c'+str(i+1).zfill(3) for i, key in enumerate(sorted({r['context_id'] for r in rows}))}
    cards, references = [], {}
    for index, ((context, action), members) in enumerate(sorted(cells.items())):
        first = members[0]
        if any(r['condition'] != first['condition'] or r['group'] != first['group'] for r in members):
            raise ValueError('A context/action must have one pre-action condition and group')
        ref = 'e'+str(index+1).zfill(4)
        measured = [r['reward'] for r in members if r['reward'] is not None]
        cards.append(dict(ref=ref, context=contexts[context], group=groups[first['group']],
                          action_id=action, condition=copy.deepcopy(first['condition']),
                          reward=mean(measured), measured_replicates=len(measured),
                          missing_replicates=len(members)-len(measured),
                          chronology=sorted({(r.get('cohort', 0), r.get('round', 0)) for r in members})))
        references[ref] = sorted(members, key=lambda r: r['id'])
    return cards, references


def _conditions(value):
    if not isinstance(value, dict) or len(value) > 2 or set(value) - set(FEATURES):
        raise ValueError('At most two declared pre-action intervals required')
    for bounds in value.values():
        if (not isinstance(bounds, list) or len(bounds) != 2
                or not all(finite(x) for x in bounds) or not 0 <= bounds[0] <= bounds[1] <= 1):
            raise ValueError('Invalid pre-action interval')


def _inside(conditions, row):
    return all(row['condition'].get(k) is not None and lo <= row['condition'][k] <= hi
               for k, (lo, hi) in conditions.items())


def ground_proposal(proposal, discovery, cards, references, *, source):
    fields = {'id', 'statement', 'action_id', 'direction', 'conditions', 'support_refs', 'counterexample_refs'}
    if not isinstance(proposal, dict) or set(proposal) != fields:
        raise ValueError('Invalid grounded proposal fields')
    if any(not isinstance(proposal[k], str) or not proposal[k].strip() for k in ('id', 'statement', 'action_id')):
        raise ValueError('Proposal identity/statement/action required')
    if proposal['direction'] not in ('positive', 'negative'):
        raise ValueError('Invalid direction')
    _conditions(proposal['conditions'])
    card_map = {c['ref']: c for c in cards}
    sign = 1 if proposal['direction'] == 'positive' else -1
    for role in ('support_refs', 'counterexample_refs'):
        refs = proposal[role]
        if (not isinstance(refs, list) or any(not isinstance(r, str) for r in refs)
                or len(refs) != len(set(refs)) or (role == 'support_refs' and not refs)):
            raise ValueError('Invalid evidence reference list')
        for ref in refs:
            card = card_map.get(ref)
            if card is None or card['action_id'] != proposal['action_id']:
                raise ValueError('Unknown or wrong-action evidence reference')
            if not _inside(proposal['conditions'], card) or card['reward'] is None:
                raise ValueError('Unmeasured or outside-predicate evidence reference')
            supporting = sign * card['reward'] > 0
            if supporting != (role == 'support_refs'):
                raise ValueError('Evidence role contradicts measured reward')
    # Pick the medoid from declared support without ranking by reward magnitude.
    cited = [card_map[ref] for ref in proposal['support_refs']]
    def centrality(card):
        similarities = [interface_similarity(card['condition'], other['condition']) for other in cited]
        return (-sum(s if s is not None else 0. for s in similarities), card['ref'])
    anchor_card = min(cited, key=centrality)
    if interface_similarity(anchor_card['condition'], anchor_card['condition']) is None:
        raise ValueError('Interface evidence is missing')
    anchor = references[anchor_card['ref']][0]
    h = dict(id=proposal['id'], statement=proposal['statement'], action_id=proposal['action_id'],
             direction=proposal['direction'], anchor_id=anchor['id'], conditions=copy.deepcopy(proposal['conditions']),
             evidence_ids=sorted({r['id'] for ref in proposal['support_refs']+proposal['counterexample_refs'] for r in references[ref]}),
             source=source)
    anchors = {r['id']: r for r in discovery}
    for ref in proposal['support_refs']+proposal['counterexample_refs']:
        if not matches(h, references[ref][0], anchors):
            raise ValueError('Cited evidence is outside the derived interface applicability')
    receipt = verify(h, discovery, anchors)
    h['grounding'] = dict(status='grounded', anchor_card=anchor_card['ref'],
                          support_refs=proposal['support_refs'], claimed_counterexample_refs=proposal['counterexample_refs'],
                          discovery_verification=receipt,
                          interpretation='conditional signed proxy contrast; free-text mechanisms unverified')
    return h


def supported_cluster_hypotheses(discovery, limit=4):
    """Partition by pre-action viability, then require independent discovery support."""
    result = []
    anchors = {r['id']: r for r in discovery}
    for reference_nonzero in (0, 1):
        rows = [r for r in discovery if r['condition']['reference_nonzero'] == reference_nonzero]
        for members in clusters(rows):
            effect = mean(list(group_rewards(members).values()))
            if effect is None or abs(effect) <= MARGIN:
                continue
            anchor = members[0]
            h = dict(id='cluster-'+str(len(result)+1), statement='Conditional recorded signed action contrast.',
                     source='cluster', action_id=anchor['action_id'], direction='positive' if effect > 0 else 'negative',
                     anchor_id=anchor['id'], conditions={'reference_nonzero': [reference_nonzero, reference_nonzero]},
                     evidence_ids=[r['id'] for r in members])
            check = verify(h, discovery, anchors)
            if check['status'] != 'verified':
                continue
            h['evidence_ids'] = check['evidence_ids']
            h['grounding'] = dict(status='grounded', discovery_verification=check,
                                  interpretation='discovery filter only; needs separate verification')
            result.append(h)
    result.sort(key=lambda h: (-h['grounding']['discovery_verification']['group_n'],
                               -h['grounding']['discovery_verification']['signed_mean'], h['anchor_id']))
    for i, h in enumerate(result):
        h['id'] = 'cluster-'+str(i+1)
    return result[:limit]


def _proposal_contract():
    return dict(id='unique concise ID', statement='conditional signed action/reference proxy contrast',
                action_id='one catalog action', direction='positive or negative',
                conditions={'reference_nonzero': [1, 1]},
                support_refs=['exact eNNNN card reference with correct observed sign'],
                counterexample_refs=['exact matching card reference with zero/opposite sign'])


def _ground_batch(proposals, discovery, cards, references, source, limit=4):
    if not isinstance(proposals, list) or len(proposals) > limit:
        raise ValueError('Invalid proposal list/budget')
    names = [h.get('id') for h in proposals if isinstance(h, dict)]
    good, rejected = [], []
    for i, h in enumerate(proposals):
        try:
            if isinstance(h, dict) and names.count(h.get('id')) > 1:
                raise ValueError('Duplicate hypothesis identity')
            grounded = ground_proposal(h, discovery, cards, references, source=source)
        except (ValueError, TypeError, KeyError) as exc:
            rejected.append(dict(index=i, proposal=copy.deepcopy(h), error=str(exc), error_type=type(exc).__name__))
        else:
            good.append(grounded)
    return good, rejected


def propose_sources(discovery, catalog, agent):
    """Two real model phases; synthesis sees both independently produced sources."""
    cards, references = evidence_cards(discovery)
    cluster = supported_cluster_hypotheses(discovery)
    payload = dict(evidence_cards=cards, action_catalog=catalog, allowed_features=list(FEATURES), candidate_limit=4,
                   objective='Propose useful conditional positive OR negative effects of a recorded action versus its paired original. '
                   'Use both successes and failures; zero is not supporting evidence. At most two pre-action intervals. '
                   'Every cited card must have the chosen action and satisfy the intervals. Separate support/counterexamples. '
                   'Cited interfaces must match the derived support medoid at mean contact-set Jaccard>=0.65. '
                   'Reference utility is known before the changed action. Prefer rules supported across >=3 backbone groups. '
                   'Cards average repeated evaluations of the same context/action; groups, not rows, are independent units. '
                   'Program derives the interface anchor and checks all matching counterexamples, including ones you omit. '
                   'Later independent verification requires >=3 groups, signed mean>0.02 and >=60% correct signs. '
                   'No free-text mechanism or causal assertion becomes a verified Skill. Empty hypotheses is allowed. '
                   'No invented outcomes, actions, references or extra fields. Do not propose Skills yet.')
    errors, rejected = {}, dict(dream=[], cooperative=[])
    dream = []
    try:
        response = agent.ask('evidence_independent_hypotheses', payload, dict(hypotheses=[_proposal_contract()]))
        if not isinstance(response, dict) or set(response) != {'hypotheses'}:
            raise ValueError('Invalid independent proposal envelope')
        dream, rejected['dream'] = _ground_batch(response['hypotheses'], discovery, cards, references, 'dream')
        if rejected['dream'] and not dream:
            errors['dream'] = dict(error_type='AllHypothesesRejected', error='No grounded independent proposals')
    except Exception as exc:
        errors['dream'] = dict(error_type=type(exc).__name__, error=str(exc))
    leads = {h['source']+':'+h['id']: h for h in cluster+dream}
    cooperative = []
    try:
        ref_by_id = {row['id']: ref for ref, members in references.items() for row in members}
        summaries = []
        for key, h in leads.items():
            receipt = h['grounding']['discovery_verification']
            summaries.append(dict(lead_id=key, hypothesis={k: h[k] for k in ('id', 'source', 'action_id', 'direction', 'conditions')},
                                  anchor_ref=ref_by_id[h['anchor_id']],
                                  matched_refs=sorted({ref_by_id[r] for r in receipt['evidence_ids']}),
                                  counterexample_refs=sorted({ref_by_id[r] for r in receipt['counterexample_ids']}),
                                  discovery_summary={k: receipt[k] for k in ('status', 'group_n', 'signed_mean', 'correct_sign_fraction')}))
        synthesis = dict(payload, frozen_leads=summaries,
                         cooperation='Inspect BOTH independent Dream and cluster leads. Select useful leads or refine their predicates. '
                         'At most 4 total slots, at most 2 refinements. Each refinement must cite one or more existing parent lead IDs. '
                         'Do not use this second look to invent evidence. Selected leads stay unchanged. Empty output is allowed.')
        response = agent.ask('evidence_cooperative_synthesis', synthesis,
                             dict(selected_ids=['existing lead ID'], refinements=[dict(parent_ids=['existing lead ID'], proposal=_proposal_contract())]))
        if (not isinstance(response, dict) or set(response) != {'selected_ids', 'refinements'}
                or not isinstance(response['selected_ids'], list) or not isinstance(response['refinements'], list)
                or len(response['selected_ids'])+len(response['refinements']) > 4 or len(response['refinements']) > 2):
            raise ValueError('Invalid synthesis envelope/budget')
        for i, key in enumerate(response['selected_ids']):
            if not isinstance(key, str) or key not in leads or response['selected_ids'].count(key) != 1:
                rejected['cooperative'].append(dict(index=i, selected_id=key, error='Unknown/duplicate lead'))
                continue
            h = copy.deepcopy(leads[key])
            h['parent_ids'] = [key]
            h['source'] = 'cooperative'
            h['id'] = 'selected-'+key
            cooperative.append(h)
        refinement_ids = [r.get('proposal', {}).get('id') for r in response['refinements']
                          if isinstance(r, dict) and isinstance(r.get('proposal'), dict)]
        for i, refinement in enumerate(response['refinements']):
            try:
                if (not isinstance(refinement, dict) or set(refinement) != {'parent_ids', 'proposal'}
                        or not isinstance(refinement['parent_ids'], list) or not refinement['parent_ids']
                        or any(not isinstance(p, str) or p not in leads for p in refinement['parent_ids'])):
                    raise ValueError('Invalid refinement parent provenance')
                p = refinement['proposal']
                if isinstance(p, dict) and refinement_ids.count(p.get('id')) > 1:
                    raise ValueError('Duplicate refinement identity')
                h = ground_proposal(p, discovery, cards, references, source='cooperative')
                h['id'] = 'refined-'+h['id']
                h['parent_ids'] = refinement['parent_ids']
            except (ValueError, TypeError, KeyError) as exc:
                rejected['cooperative'].append(dict(index=i, refinement=refinement, error=str(exc), error_type=type(exc).__name__))
            else:
                cooperative.append(h)
        if rejected['cooperative'] and not cooperative:
            errors['cooperative'] = dict(error_type='AllHypothesesRejected', error='No grounded synthesis outputs')
    except Exception as exc:
        errors['cooperative'] = dict(error_type=type(exc).__name__, error=str(exc))
    return dict(cluster=cluster, dream=dream, cooperative=cooperative), errors, rejected, cards


def verify_explained(hypothesis, validation, anchors, *, gated=True):
    receipt = verify(hypothesis, validation, anchors, gated=gated)
    action_rows = [r for r in validation if r['action_id'] == hypothesis['action_id']]
    predicate_rows = [r for r in action_rows if matches(hypothesis, r, anchors, gated=False)]
    reasons = []
    if not action_rows:
        reasons.append('action_not_observed')
    elif not predicate_rows:
        reasons.append('no_matching_preaction_state')
    elif not receipt['matched_n']:
        reasons.append('no_matching_interface')
    elif not receipt['measured_n']:
        reasons.append('matching_outcomes_missing')
    if receipt['group_n'] < 3:
        reasons.append('insufficient_independent_groups')
    elif receipt['status'] != 'verified':
        if receipt['signed_mean'] <= MARGIN:
            reasons.append('signed_effect_below_margin')
        if receipt['correct_sign_fraction'] < .6:
            reasons.append('inconsistent_effect_direction')
    return dict(receipt, reason_codes=reasons, action_rows=len(action_rows), predicate_rows=len(predicate_rows),
                verification_level='exploratory_recorded_proxy', new_independent_replication=False)


def evidence_requests(checks):
    requests = []
    for check in checks:
        h, v = check['hypothesis'], check['verification']
        if v['status'] != 'inconclusive':
            continue
        d = h['grounding']['discovery_verification']
        requests.append(dict(hypothesis_id=h['id'], action_id=h['action_id'], anchor_id=h['anchor_id'],
                             conditions=copy.deepcopy(h['conditions']), reason_codes=v['reason_codes'],
                             minimum_additional_groups=max(0, 3-v['group_n']),
                             discovery_status=d['status'], discovery_groups=d['group_n'],
                             eligible_for_bounded_collection=d['status'] == 'verified',
                             requested_observation='Execute registered action and matched original on a new compatible backbone; keep failures.',
                             trial_only=True, is_skill=False))
    return sorted(requests, key=lambda r: (not r['eligible_for_bounded_collection'], r['minimum_additional_groups'],
                                           -r['discovery_groups'], r['hypothesis_id']))


def discover_evidence(discovery, validation, catalog, agent):
    discovery, validation = prepare_rows(discovery), prepare_rows(validation)
    validate_corpus(dict(discovery=discovery, validation=validation))
    if set(r['action_id'] for r in discovery+validation) - set(catalog):
        raise ValueError('Recorded action absent from catalog')
    candidates, errors, rejected, cards = propose_sources(discovery, catalog, agent)
    anchors, arms = {r['id']: r for r in discovery}, {}
    for source, hs in candidates.items():
        unique = {}
        for h in hs:
            unique.setdefault(hypothesis_key(h), h)
        hs = list(unique.values())
        checks = [dict(hypothesis=h, verification=verify_explained(h, validation, anchors)) for h in hs]
        skills = compile_skills(checks, anchors, catalog)
        for skill in skills:
            skill['discovery_groups'] = sorted({r['group'] for r in discovery})
            skill['validation_groups'] = sorted({r['group'] for r in validation})
            skill['registered_action'] = copy.deepcopy(catalog[skill['hypothesis']['action_id']])
            skill['delivery_state'] = 'active'
        status = 'proposal_failed' if source in errors else ('partial_proposal' if rejected.get(source) else 'completed')
        arms[source] = dict(status=status, hypotheses=hs, checks=checks, skills=skills,
                            evidence_requests=evidence_requests(checks), rejected_proposals=rejected.get(source, []),
                            proposal_error=errors.get(source))
    return dict(arms=arms, anchors=anchors, proposal_failures=errors, evidence_card_count=len(cards),
                discovery_groups=sorted({r['group'] for r in discovery}),
                validation_groups=sorted({r['group'] for r in validation}),
                evidence_type='model_heldout_retrospective_logging_policy_transfer',
                new_fold_calls=0, new_mpnn_calls=0, online_benefit_established=False)


def evaluate_logged_advice(skills, rows, anchors, *, gated=True):
    """Accept/veto logged actions; decisions are made before outcome lookup."""
    rows = prepare_rows(rows)
    cells = defaultdict(list)
    for row in rows:
        cells[(row['context_id'], row['action_id'])].append(row)
    decisions = []
    for (context, action), members in sorted(cells.items()):
        query = {k: members[0][k] for k in ('scope', 'protocol', 'action_id', 'condition')}
        if any(r['condition'] != query['condition'] or r['group'] != members[0]['group'] for r in members):
            raise ValueError('Inconsistent logged action cell')
        hits = retrieve(skills, query, anchors, gated=gated)
        vetoes = [s['id'] for s in hits if s['hypothesis']['direction'] == 'negative']
        positives = [s['id'] for s in hits if s['hypothesis']['direction'] == 'positive']
        decisions.append(dict(context_id=context, action_id=action, group=members[0]['group'],
                              decision='retain_reference' if vetoes else 'accept_logged_action',
                              negative_skill_ids=vetoes, positive_skill_ids=positives))
    # Outcomes are looked up only after the full decision list is fixed.
    traces, context_metrics = [], defaultdict(lambda: defaultdict(list))
    for decision in decisions:
        members = cells[(decision['context_id'], decision['action_id'])]
        logged = mean([r['reward'] for r in members if r['reward'] is not None])
        veto = decision['decision'] == 'retain_reference'
        policy = 0. if veto else logged
        gain = policy-logged if logged is not None else None
        trace = dict(decision, logged_delta=logged, policy_delta=policy, gain_over_logged=gain,
                     missing_outcome=logged is None)
        traces.append(trace)
        for metric, value in (('logged_delta', logged), ('policy_delta', policy), ('gain_over_logged', gain)):
            if value is not None:
                context_metrics[(decision['group'], decision['context_id'])][metric].append(value)
    by_group = defaultdict(lambda: defaultdict(list))
    for (group, _), metrics in context_metrics.items():
        for metric, values in metrics.items():
            by_group[group][metric].append(mean(values))
    macro = {metric: mean([mean(values[metric]) for values in by_group.values() if values[metric]])
             for metric in ('logged_delta', 'policy_delta', 'gain_over_logged')}
    return dict(groups=len({r['group'] for r in rows}), contexts=len({r['context_id'] for r in rows}),
                action_cells=len(traces), missing_cells=sum(t['missing_outcome'] for t in traces),
                advice_cells=sum(bool(t['negative_skill_ids'] or t['positive_skill_ids']) for t in traces),
                veto_cells=sum(t['decision'] == 'retain_reference' for t in traces),
                mean_gain_over_logged=macro['gain_over_logged'], mean_gain_over_reference=macro['policy_delta'],
                logged_mean_over_reference=macro['logged_delta'], traces=traces,
                estimand='uniform observed action cells within context, then contexts within generated backbone',
                online_benefit_established=False)


def reconcile_registry(current, report, validation, catalog):
    """A complete evidence snapshot rechecks old Skills; lack of support is dormant."""
    anchors = dict(current.get('anchors', {}), **report['anchors'])
    registry = {}
    revision = current.get('revision', 0)+1
    old_entries = current.get('registry', [dict(skill=s, history=[]) for s in current.get('skills', [])])
    for entry in old_entries:
        entry = copy.deepcopy(entry)
        skill = entry['skill']
        entry.setdefault('origin', copy.deepcopy(skill))
        h = skill['hypothesis']
        action = h['action_id']
        reasons = []
        if action not in catalog or skill.get('registered_action') != catalog[action]:
            reasons.append('action_semantics_changed')
        if h['anchor_id'] not in anchors:
            reasons.append('anchor_evidence_unavailable')
        if set(skill.get('discovery_groups', [])) & {r['group'] for r in validation}:
            reasons.append('validation_overlaps_original_discovery')
        if reasons:
            receipt = dict(status='incompatible', reason_codes=reasons)
            state = 'suspended'
        else:
            receipt = verify_explained(h, validation, anchors)
            state = {'verified': 'active', 'inconclusive': 'dormant', 'not_supported': 'rejected'}[receipt['status']]
            skill['evidence_ids'] = sorted(set(skill['evidence_ids']) | set(receipt['evidence_ids']))
            skill['counterexamples'] = sorted(set(skill['counterexamples']) | set(receipt['counterexample_ids']))
            if state == 'active':
                skill['verification'] = receipt
                skill['validation_groups'] = sorted({r['group'] for r in validation})
        entry.update(state=state, last_verification=receipt)
        skill['delivery_state'] = state
        entry.setdefault('history', []).append(dict(revision=revision, state=state, status=receipt['status'],
                                                   independent_replication_claimed=False))
        registry[hypothesis_key(h)] = entry
    for skill in report['arms']['cooperative']['skills']:
        key = hypothesis_key(skill['hypothesis'])
        prior = registry.get(key)
        skill = copy.deepcopy(skill)
        state, receipt = 'active', skill['verification']
        if prior:
            # Replacing the proposal source does not erase its earlier lifecycle.
            skill['id'] = prior['skill']['id']
            history = prior['history']
            origin = prior['origin']
            for field in ('discovery_groups', 'evidence_ids', 'counterexamples'):
                skill[field] = sorted(set(skill.get(field, [])) | set(prior['skill'].get(field, [])))
            reasons = []
            if set(skill['discovery_groups']) & {r['group'] for r in validation}:
                reasons.append('validation_overlaps_original_discovery')
            if prior['skill'].get('registered_action') != skill['registered_action']:
                reasons.append('action_semantics_changed')
            if reasons:
                state, receipt = 'suspended', dict(status='incompatible', reason_codes=reasons)
        else:
            history = []
            origin = copy.deepcopy(skill)
        skill['delivery_state'] = state
        history.append(dict(revision=revision, state=state, status=receipt['status'], independent_replication_claimed=False))
        registry[key] = dict(skill=skill, state=state, last_verification=receipt, history=history, origin=origin)
    entries = list(registry.values())
    return dict(registry=entries, skills=[e['skill'] for e in entries if e['state'] == 'active'], anchors=anchors)


class EvidenceWorker(CooperativeWorker):
    """Background worker with grounded synthesis, evidence needs and Skill history."""

    def submit(self, discovery, validation, catalog):
        return super().submit(prepare_rows(discovery), prepare_rows(validation), catalog)

    def build_report(self, payload, model, current):
        report = discover_evidence(**payload, agent=model)
        report['lifecycle'] = reconcile_registry(current, report, prepare_rows(payload['validation']), payload['catalog'])
        return report

    def publication(self, report, current, job):
        # Model failure cannot validate new prose; incumbent verification is deterministic.
        lifecycle = report['lifecycle']
        return dict(revision=current['revision']+1, scope=self.scope, protocol=self.protocol,
                    **lifecycle, evidence_requests=report['arms']['cooperative']['evidence_requests'],
                    proposal_failures=report['proposal_failures'], published_at=time.time(), source_job=str(job))


def compact_advice(skill):
    """The host gets operational instructions; full evidence stays in the registry."""
    return dict(id=skill['id'], title=skill['title'], action_id=skill['hypothesis']['action_id'],
                direction=skill['hypothesis']['direction'], applicability=copy.deepcopy(skill['applicability']),
                steps=skill['steps'], validation_groups=skill['verification']['group_n'],
                signed_proxy_mean=skill['verification']['signed_mean'],
                counterexample_count=len(skill['verification']['counterexample_ids']), trial_only=True,
                limitations=skill['limitations'])


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work-once', required=True)
    parser.add_argument('--scope', required=True)
    parser.add_argument('--protocol', required=True)
    args = parser.parse_args()
    print(json.dumps(EvidenceWorker(args.work_once, args.scope, args.protocol).work_once()))


if __name__ == '__main__':
    main()
