"""Evidence-bound observations and explicitly unverified next experiments."""
import copy
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from .evidence import statistics, bounded_json

class Observation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action_id: str
    evidence_ids: list[str] = Field(min_length=1)

class TestPlan(Observation):
    interface_evidence_id: str
    comparison_action_id: Literal['reference']
    condition: str = Field(min_length=1, max_length=500)
    hypothesis: str = Field(min_length=1, max_length=800)
    measurement: Literal['paired_admission_utility']

class Analysis(BaseModel):
    model_config = ConfigDict(extra='forbid')
    observations: list[dict] = Field(max_length=4)
    plans: list[dict] = Field(max_length=2)

class PlanDecision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    plan_id: str
    decision: Literal['adopt', 'not_applicable', 'insufficient_evidence', 'prefer_other_action']
    reason: str = Field(min_length=1, max_length=800)

class DesignDecision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action_id: str
    reason: str = Field(min_length=1, max_length=1600)
    plan_decisions: list[PlanDecision] = Field(max_length=3)

def validate_adoption(output, plans, catalog):
    if output.action_id not in catalog: raise ValueError('Unknown action')
    by = {p['id']: p for p in plans}
    ids = [d.plan_id for d in output.plan_decisions]
    if len(ids) != len(set(ids)) or set(ids) != set(by):
        raise ValueError('Every active plan needs exactly one adoption/nonadoption reason')
    for d in output.plan_decisions:
        if d.decision == 'adopt' and output.action_id != by[d.plan_id]['action_id']:
            raise ValueError('Claimed adoption does not match actual action')

def curate(raw, records, incumbent, catalog, allow_plans):
    output = Analysis.model_validate(raw)
    stats = statistics(records);by = {r['pair_id']: r for r in records}
    memory = copy.deepcopy(incumbent)
    memory.setdefault('observations', []);memory.setdefault('plans', []);memory.setdefault('plan_library', []);memory.setdefault('errors', [])
    accepted = []; errors = []
    for kind, items, cls in [('observation', output.observations, Observation), ('plan', output.plans, TestPlan)]:
        for raw_item in items:
            try:
                item = cls.model_validate(raw_item)
                if item.action_id not in catalog: raise ValueError('Unknown catalog action')
                if len(set(item.evidence_ids)) != len(item.evidence_ids) or not set(item.evidence_ids) <= set(by):
                    raise ValueError('Unknown/duplicate evidence ID')
                if kind == 'observation':
                    expected = stats.get(item.action_id, {}).get('all_evidence_ids', [])
                    if set(item.evidence_ids) != set(expected):
                        raise ValueError('Observation must include ALL same-action evidence, including failures')
                    entry = {'id': 'observation-' + item.action_id, 'action_id': item.action_id,
                             'facts': stats[item.action_id], 'interpretation': 'Retrospective structural-proxy measurements, not a causal rule'}
                    memory['observations'] = [x for x in memory['observations'] if x['id'] != entry['id']] + [entry]
                else:
                    if not allow_plans: raise ValueError('Review arm cannot publish experiment plans')
                    if item.comparison_action_id not in catalog and item.comparison_action_id != 'reference':
                        raise ValueError('Unknown comparison action')
                    if item.comparison_action_id != 'reference':
                        raise ValueError('Current native pair only measures catalog action vs reference; other comparisons require separate real pairs')
                    from .interface_skills import bind_anchor
                    interface=bind_anchor(item.model_dump(),records)
                    prior=next((x for x in memory['plan_library'] if x['action_id']==item.action_id and x['interface_evidence_id']==item.interface_evidence_id),None)
                    if prior:plan_id=prior['id']
                    else:
                        memory['next_plan_id']=memory.get('next_plan_id',0)+1;plan_id='plan-'+str(memory['next_plan_id'])
                    entry = {**item.model_dump(), 'id': plan_id,'interface_ref':interface,
                             'status': 'UNVERIFIED', 'configuration': catalog[item.action_id],
                             'counterexamples': stats.get(item.action_id, {}).get('nonpositive_evidence', []),
                             'all_action_statistics': stats.get(item.action_id),
                             'hypothesis_is_untrusted_model_text': True}
                    memory['plan_library'] = [x for x in memory['plan_library'] if x['id'] != entry['id']] + [entry]
                    memory['plans']=[]  # Active subset is retrieved for the next observed candidate, not selected here.
                accepted.append({'kind': kind, 'entry': entry})
            except Exception as exc:
                errors.append({'kind': kind, 'item': raw_item, 'error': str(exc)})
    memory['errors'] += errors
    memory['revision'] = incumbent.get('revision', 0) + bool(accepted)
    bounded_json(memory)
    return memory, {'accepted': accepted, 'errors': errors, 'new_fold_calls': 0,
                    'publication_is_efficacy_validation': False}

def cpu_checks():
    import os,tempfile,hashlib
    from pathlib import Path
    folder=Path(tempfile.mkdtemp(prefix='PLACEHOLDER-interface-binding-',dir=os.environ['H20_ROOT']))
    fixture=folder/'PLACEHOLDER-structure.txt';fixture.write_text('CPU FIXTURE ONLY; NOT A PROTEIN RESULT')
    sha=hashlib.sha256(fixture.read_bytes()).hexdigest()
    interface={'path':str(fixture),'sha256':sha,'source':str(fixture),'source_sha256':sha}
    cat = {'a1': {'temperature': .1}, 'a2': {'temperature': .3}}
    rs = [{'pair_id': 'p1', 'action_id': 'a1', 'reward': -1,'interface_ref':interface},
          {'pair_id': 'p2', 'action_id': 'a1', 'reward': None}]
    raw = {'observations': [{'action_id': 'a1', 'evidence_ids': ['p1', 'p2']},
                            {'action_id': 'a1', 'evidence_ids': ['p1']}],
           'plans': [{'action_id': 'a2', 'comparison_action_id': 'reference',
                      'evidence_ids': ['p1'],'interface_evidence_id':'p1', 'condition': 'fixture only',
                      'hypothesis': 'UNVERIFIED fixture', 'measurement': 'paired_admission_utility'}]}
    m, receipt = curate(raw, rs, {}, cat, True)
    assert len(receipt['accepted']) == 2 and len(receipt['errors']) == 1
    assert m['observations'][0]['facts']['missing_n'] == 1
    assert m['plan_library'][0]['status'] == 'UNVERIFIED' and m['plan_library'][0]['all_action_statistics'] is None
    d = DesignDecision(action_id='a2', reason='fixture', plan_decisions=[{'plan_id': 'plan-1', 'decision': 'adopt', 'reason': 'fixture'}])
    validate_adoption(d, m['plan_library'], cat)
    d.action_id = 'a1'
    try: validate_adoption(d, m['plan_library'], cat)
    except ValueError: pass
    else: raise AssertionError('False adoption accepted')
    review, _ = curate(raw, rs, {}, cat, False)
    assert not review['plans'] and not review['plan_library']
    second=copy.deepcopy(raw)
    second['observations']=[]
    second['plans'][0]['interface_evidence_id']='p3';second['plans'][0]['evidence_ids']=['p3']
    more=rs+[{'pair_id':'p3','action_id':'a1','reward':1,'interface_ref':interface}]
    expanded,_=curate(second,more,m,cat,True)
    assert len(expanded['plan_library'])==2 and len({x['id'] for x in expanded['plan_library']})==2
    assert all(x['action_id']=='a2' for x in expanded['plan_library'])
    invalid=copy.deepcopy(second);invalid['plans'][0]['interface_evidence_id']='missing'
    failed,detail=curate(invalid,more,m,cat,True)
    assert len(failed['plan_library'])==1 and detail['errors']
    return ['valid_siblings_preserved', 'missing_and_counterexamples_bound', 'unseen_action_unverified',
            'adoption_matches_action', 'review_cannot_plan','same_action_distinct_interface_skills_retained','missing_interface_anchor_rejected']
