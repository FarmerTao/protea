"""Inference parameter changes and a small empirical controller (CPU only)."""
import copy, math, random
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

MODEL='ProteinMPNN/solublempnn_v_48_020'
REFERENCE={'temperature':.2,'mode':'none','strength':0,'site_scope':'all_cdr'}
POLICIES=[
    {**REFERENCE,'temperature':.1}, {**REFERENCE,'temperature':.3},
    *[{'temperature':.2,'mode':'plausible_alternative','strength':s,'site_scope':scope}
      for scope in ('contact_cdr','all_cdr','noncontact_cdr') for s in (.5,1)],
    {'temperature':.3,'mode':'plausible_alternative','strength':.5,'site_scope':'contact_cdr'}]
CATALOG={f'a{i+1}':p for i,p in enumerate(POLICIES)}

def delta(before,after):
    if set(before)!=set(REFERENCE) or set(after)!=set(REFERENCE):raise ValueError('Configuration fields differ')
    changes={k:{'before':before[k],'after':after[k]} for k in before if before[k]!=after[k]}
    if not changes:raise ValueError('Action must change inference parameters')
    return {'model':MODEL,'parameter_changes':changes}

def resolve(action,before):
    if action['model']!=MODEL:raise ValueError('Unsupported model')
    output=copy.deepcopy(before)
    if not action['parameter_changes']:raise ValueError('Empty action')
    for key,change in action['parameter_changes'].items():
        if key not in before or set(change)!={'before','after'}:raise ValueError('Unknown delta field')
        if before[key]!=change['before']:raise ValueError('Stale before value')
        output[key]=change['after']
    if output not in POLICIES:raise ValueError('Action outside frozen catalog')
    return output

class InferenceConfiguration(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    temperature:float
    mode:Literal['none','plausible_alternative']
    strength:float
    site_scope:Literal['all_cdr','contact_cdr','noncontact_cdr']

class Recommendation(BaseModel):
    model_config=ConfigDict(extra='forbid', strict=True)
    action_id:Literal['a1','a2','a3','a4','a5','a6','a7','a8','a9']
    evidence_ids:list[str]=Field(min_length=1,max_length=40)
    expected_configuration:InferenceConfiguration
    comparison_action_id:Literal['a1','a2','a3','a4','a5','a6','a7','a8','a9']|None=None
    hypothesis:str

class GroundedLesson(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    action_id:Literal['a1','a2','a3','a4','a5','a6','a7','a8','a9']
    evidence_ids:list[str]=Field(min_length=1,max_length=40)
    finding:Literal['positive_mean','nonpositive_mean','mixed_signs','insufficient_evidence','service_incomplete']

class DreamResponse(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    # Validate items independently so an invalid sibling cannot erase a valid one.
    recommendations:list[object]=Field(max_length=2)
    lessons:list[object]=Field(max_length=4)

class DesignDecision(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    action_id:Literal['a1','a2','a3','a4','a5','a6','a7','a8','a9']
    reason:str

def evidence_rows(ids,episode):
    lookup={r['pair_id']:r for r in episode}
    if len(lookup)!=len(episode):raise ValueError('Duplicate episode pair ID')
    if len(set(ids))!=len(ids):raise ValueError('Duplicate evidence IDs')
    unknown=[x for x in ids if x not in lookup]
    if unknown:raise ValueError('Unknown evidence IDs: '+repr(unknown))
    return [lookup[x] for x in ids]

def ground_lesson(item,episode):
    parsed=GroundedLesson.model_validate(item).model_dump()
    rows=evidence_rows(parsed['evidence_ids'],episode)
    if any(r['action_id']!=parsed['action_id'] for r in rows):
        raise ValueError('Lesson action differs from cited experiment')
    rewards=[r['reward'] for r in rows if r.get('reward') is not None]
    if any(type(v) not in (int,float) or not math.isfinite(v) for v in rewards):
        raise ValueError('Invalid evidence reward')
    mean=sum(rewards)/len(rewards) if rewards else None
    if len(rewards)!=len(rows):actual='service_incomplete'
    elif len(rewards)<2:actual='insufficient_evidence'
    elif min(rewards)<0<max(rewards):actual='mixed_signs'
    else:actual='positive_mean' if mean>0 else 'nonpositive_mean'
    if parsed['finding']!=actual:raise ValueError('Finding disagrees with measured evidence; actual='+actual)
    all_rows=[r for r in episode if r['action_id']==parsed['action_id']]
    all_rewards=[r['reward'] for r in all_rows if r.get('reward') is not None]
    return {**parsed,'configuration':copy.deepcopy(CATALOG[parsed['action_id']]),
            'finding_scope':'cited_experiment_subset',
            'all_action_statistics':{'observed_n':len(all_rewards),'missing_n':len(all_rows)-len(all_rewards),
                                     'mean_reward':sum(all_rewards)/len(all_rewards) if all_rewards else None},
            'all_observed_nonpositive_ids':[r['pair_id'] for r in all_rows if r.get('reward') is not None and r['reward']<=0],
            'observed_n':len(rewards),'missing_n':len(rows)-len(rewards),'mean_reward':mean,
            'test_rewards':[r.get('reward') for r in rows],
            'facts':[{k:r.get(k) for k in ('pair_id','action_id','reward','original_utility','changed_utility','reward_status')}
                     for r in rows],
            'summary':f"{parsed['action_id']}: {actual}, n={len(rewards)}, missing={len(rows)-len(rewards)}, mean={mean}",
            'interpretation':'observed admission-gated structural proxy; no generalized benefit or affinity claim'}

def proposal(value,episode,identity,round_index):
    parsed=DreamResponse.model_validate(value).model_dump()
    seen=set();output=[];failures=[];lessons=[]
    for index,raw in enumerate(parsed['recommendations']):
        try:
            item=Recommendation.model_validate(raw).model_dump();aid=item['action_id']
            if aid in seen:raise ValueError('Duplicate action ID')
            rows=evidence_rows(item['evidence_ids'],episode)
            if item['expected_configuration']!=CATALOG[aid]:raise ValueError('Expected configuration differs from executable action')
            comparison=item['comparison_action_id']
            if comparison==aid:raise ValueError('Comparison action must differ')
            changes=None if comparison is None else {k:{'before':CATALOG[comparison][k],'after':CATALOG[aid][k]}
                        for k in REFERENCE if CATALOG[comparison][k]!=CATALOG[aid][k]}
            bound={'proposal_id':f'{identity}:dream-r{round_index}:p{index+1}',
                   'action_id':aid,'action':delta(REFERENCE,CATALOG[aid]),
                   'created_after_round':round_index,'evidence_ids':item['evidence_ids'],
                   'expected_configuration':copy.deepcopy(CATALOG[aid]),
                   'comparison_action_id':comparison,'comparison_changes':changes,
                   'hypothesis':item['hypothesis'],'hypothesis_status':'unverified',
                   'prior_action_observations':sum(r.get('action_id')==aid for r in episode),
                   'validation':'untested'}
            output.append(bound);seen.add(aid)
        except (ValueError,TypeError) as exc:
            failures.append({'kind':'recommendation','item_index':index,'raw_item':raw,'error':str(exc)})
    for index,raw in enumerate(parsed['lessons']):
        try:lessons.append(ground_lesson(raw,episode))
        except (ValueError,TypeError) as exc:
            failures.append({'kind':'lesson','item_index':index,'raw_item':raw,'error':str(exc)})
    return {'recommendations':output,'lessons':lessons,'validation_failures':failures}

def utility(row):
    if row.get('status')!='completed':return None
    metrics=row['metrics'];value=metrics.get('antigen_binder_pair_iptm_mean')
    admission=metrics.get('original_antigen_admission')
    if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=1:
        raise ValueError('Invalid native iPTM')
    if not isinstance(admission,dict) or type(admission.get('admitted')) is not bool:
        raise ValueError('Missing native admission')
    return float(value) if admission['admitted'] else 0.

def feedback(binding,original,changed):
    left,right=utility(original),utility(changed)
    return {**copy.deepcopy(binding),'original':original,'changed':changed,
            'original_utility':left,'changed_utility':right,
            'reward':None if left is None or right is None else right-left,
            'reward_status':'missing_service_failure' if left is None or right is None else 'observed',
            'interpretation':'admission-gated structural proxy; no affinity claim'}

class Controller:
    def __init__(self,seed):
        self.rng=random.Random(seed);self.history=[];self.proposals=[];self.test_counts={};self.pending=[];self.lessons=[];self.failures=[]

    def statistics(self):
        output={}
        for aid in CATALOG:
            rewards=[r['reward'] for r in self.history if r['action_id']==aid and r['reward'] is not None]
            output[aid]={'valid_n':len(rewards),'mean_reward':sum(rewards)/len(rewards) if rewards else 0.,
                         'missing_n':sum(r['action_id']==aid and r['reward'] is None for r in self.history)}
        logits={a:v['mean_reward']/.05 for a,v in output.items()};peak=max(logits.values())
        weights={a:math.exp(v-peak) for a,v in logits.items()};total=sum(weights.values())
        for aid in output:output[aid]['probability']=.8*weights[aid]/total+.2/len(output)
        return output

    def record_failure(self,round_index,error,details=None):
        self.failures.append({'round':round_index,'error':str(error),'details':copy.deepcopy(details)})

    def memory(self):
        return {'grounded_lessons':copy.deepcopy(self.lessons),
                'unverified_hypotheses':[{k:p[k] for k in ('proposal_id','action_id','expected_configuration','hypothesis','hypothesis_status','evidence_ids')}
                                          for p in self.proposals],
                'proposal_test_outcomes':self.validation(),
                'validation_failures':copy.deepcopy(self.failures)}

    def fork_common_prefix(self):
        if len(self.history)!=4 or len({r['pair_id'] for r in self.history})!=4 or any(sum(r['round']==ri for r in self.history)!=2 for ri in (1,2)):
            raise ValueError('Common prefix must contain both complete two-pair rounds')
        if self.proposals or self.lessons or any((f.get('details') or {}).get('kind')!='design' for f in self.failures):raise ValueError('Prefix cannot contain Dream interventions')
        # Deepcopy includes independent RNG state, complete feedback and counters.
        return copy.deepcopy(self),copy.deepcopy(self)

    def offer(self,bound):
        self.lessons.extend(copy.deepcopy(bound.get('lessons',[])))
        for failure in bound.get('validation_failures',[]):
            self.record_failure(failure.get('round'),failure['error'],failure)
        for item in bound['recommendations']:
            resolve(item['action'],REFERENCE)
            self.proposals.append(copy.deepcopy(item));self.test_counts[item['proposal_id']]=0
            self.pending.append(copy.deepcopy(item))

    def choose(self,round_index,pair_id):
        stats=self.statistics();eligible=[p for p in self.pending if p['created_after_round']<round_index
                                         and self.test_counts[p['proposal_id']]<2]
        if eligible:
            # Interleave ranked proposals: each first test precedes any second test.
            item=min(eligible,key=lambda p:(self.test_counts[p['proposal_id']],self.pending.index(p)))
            self.test_counts[item['proposal_id']]+=1
            aid=item['action_id'];pid=item['proposal_id'];origin='dream_planned_test'
        else:
            draw=self.rng.random();cumulative=0.;aid=list(CATALOG)[-1]
            for key,st in stats.items():
                cumulative+=st['probability']
                if draw<cumulative:aid=key;break
            pid=None;origin='empirical_softmax'
            # Subsequent executions of the exact proposed action retain attribution.
            prior=[p for p in self.proposals if p['action_id']==aid and p['created_after_round']<round_index]
            if prior:pid=prior[-1]['proposal_id']
        action=delta(REFERENCE,CATALOG[aid])
        return {'pair_id':pair_id,'round':round_index,'action_id':aid,'proposal_id':pid,'origin':origin,
                'action':action,'before_configuration':copy.deepcopy(REFERENCE),
                'after_configuration':resolve(action,REFERENCE),'selection_statistics':stats}

    def observe(self,value):
        if any(x['pair_id']==value['pair_id'] for x in self.history):raise ValueError('Duplicate feedback')
        self.history.append(copy.deepcopy(value))

    def bind_agent(self,binding,action_id):
        if action_id not in CATALOG:raise ValueError('Agent action outside catalog')
        result=copy.deepcopy(binding)
        result['adviser_action_id']=binding['action_id'];result['agent_action_id']=action_id
        if binding['origin'] in ('dream_planned_test','engineering_forced'):
            result['agent_override_applied']=False
            return result
        result.update(action_id=action_id,action=delta(REFERENCE,CATALOG[action_id]),
                      after_configuration=copy.deepcopy(CATALOG[action_id]),origin='agent_selected',
                      agent_override_applied=action_id!=binding['action_id'])
        prior=[p for p in self.proposals if p['action_id']==action_id and p['created_after_round']<binding['round']]
        result['proposal_id']=prior[-1]['proposal_id'] if prior else None
        return result

    def validation(self):
        output=[]
        for p in self.proposals:
            matched=[x for x in self.history if x['proposal_id']==p['proposal_id']]
            first=[x for x in matched if x['origin']=='dream_planned_test'][:2]
            values=[x['reward'] for x in first if x['reward'] is not None]
            output.append({'proposal_id':p['proposal_id'],'action_id':p['action_id'],
                           'test_pair_ids':[x['pair_id'] for x in first],'test_rewards':[x['reward'] for x in first],
                           'mean_reward':sum(values)/len(values) if values else None,
                           'status':'pending' if len(first)<2 else ('service_incomplete' if len(values)<2 else
                                    ('positive_proxy' if sum(values)>0 else 'nonpositive_proxy')),
                           'subsequent_matches':len(matched)-len(first)})
        return output
