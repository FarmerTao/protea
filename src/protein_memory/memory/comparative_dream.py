"""Comparative trial experience from genuinely paired action panels.

Development selects hypotheses. Independent prospective evidence validates policy.
No trial candidate is published here as a confirmed protein-design Skill.
"""
from __future__ import annotations
from collections import defaultdict
import copy
import json
import math

from .cooperative_dream import interface_similarity, mean, THRESHOLD
from .contrastive_dream import build_policies as cluster_policies, choose_action as cluster_choose
from .evidence_dream import prepare_rows, FEATURES as OLD_FEATURES

EXTRA_FEATURES=('pre_pair_iptm','pre_binder_plddt','pre_epitope_recall',
                'pre_target_rmsd','pre_min_ca_distance','pre_ca_clash')
FEATURES=(*OLD_FEATURES,*EXTRA_FEATURES)
RULE_FEATURES=(*FEATURES,'interface_similarity')
ACTIONS=('reference','a1','a3','a5')


def number(value):
    return type(value) in (int,float) and math.isfinite(value)


def normalized(value,scale=1.):
    return min(1.,max(0.,value/scale)) if number(value) else None


def original_features(metrics):
    """Pass ORIGINAL metrics only; changed-design metrics have no caller role."""
    proxy=metrics.get('original_antigen_proxy') or {}
    clash=proxy.get('ca_clash_against_original_antigen')
    return dict(pre_pair_iptm=normalized(metrics.get('antigen_binder_pair_iptm_mean')),
                pre_binder_plddt=normalized(metrics.get('binder_plddt_0_100'),100.),
                pre_epitope_recall=normalized(proxy.get('source_epitope_contact_recall')),
                pre_target_rmsd=normalized(proxy.get('antigen_ca_rmsd_angstrom'),10.),
                pre_min_ca_distance=normalized(proxy.get('minimum_original_antigen_binder_ca_distance_angstrom'),20.),
                pre_ca_clash=int(clash) if type(clash) is bool else None)


def panels(rows):
    states={};cells=defaultdict(list);groups={};names=set()
    for row in prepare_rows(rows):
        if row['id'] in names:raise ValueError('Duplicate evidence ID')
        names.add(row['id'])
        if row['action_id'] not in ACTIONS[1:]:raise ValueError('Outside registered panel')
        if groups.setdefault(row['group'],row['context_id'])!=row['context_id']:
            raise ValueError('One pre-action context per generated group required')
        for key in FEATURES:
            v=row['condition'].get(key)
            if v is not None and (not number(v) or not 0<=v<=1):raise ValueError('Invalid normalized pre-actionfeature')
        key=(row['group'],row['context_id'])
        view={k:copy.deepcopy(row[k]) for k in ('context_id','group','scope','protocol','condition','original_utility')}
        if key in states and states[key]!=view:raise ValueError('Inconsistent original state across actions')
        states[key]=view;cells[(key,row['action_id'])].append(row)
    result=[]
    for key,state in sorted(states.items()):
        p=dict(state,id=state['group'],outcomes={'reference':state['original_utility']},evidence={})
        for action in ACTIONS[1:]:
            members=cells.get((key,action),[])
            values=[r['changed_utility'] for r in members if number(r.get('changed_utility'))]
            if any(not 0<=v<=1 for v in values):raise ValueError('Utility outside registered range')
            p['outcomes'][action]=mean(values)
            p['evidence'][action]=dict(ids=[r['id'] for r in members],measured=len(values),missing=len(members)-len(values))
        result.append(p)
    if len({(p['scope'],p['protocol']) for p in result})>1:raise ValueError('One scope/protocol required')
    return result


def regions(states):
    anchors={}
    for p in sorted(states,key=lambda x:x['context_id']):
        if any((s:=interface_similarity(p['condition'],a['condition'])) is not None and s>=THRESHOLD
               for a in anchors.values()):continue
        if interface_similarity(p['condition'],p['condition']) is None:continue
        anchors[f'i{len(anchors)+1:03}']={k:copy.deepcopy(p[k]) for k in ('id','condition','scope','protocol','group','context_id')}
    return anchors


def compact_panel(states,anchors):
    def rounding(value):
        if isinstance(value,float):return round(value,6)
        if isinstance(value,list):return [rounding(x) for x in value]
        if isinstance(value,dict):return {k:rounding(v) for k,v in value.items()}
        return value
    columns=['group',*FEATURES,*[f'similarity:{i}' for i in anchors]]
    out=[];effects=[]
    for n,p in enumerate(states,1):
        key=f'g{n:03}'
        out.append([key,*[p['condition'].get(k) for k in FEATURES],
                    *[interface_similarity(p['condition'],a['condition']) for a in anchors.values()]])
        effects.append([key,*[p['outcomes'][a] for a in ACTIONS]])
    return rounding(dict(interface_sketches=[dict(interface_id=i,epitope=a['condition'].get('epitope'),
                         contact_positions=a['condition'].get('contact_positions')) for i,a in anchors.items()],
                         preaction_columns=columns,preaction_states=out,
                         outcome_columns=['group',*ACTIONS],measured_paired_outcomes=effects,
                         missing='null means unmeasured, never zero',chronology='gNNN is sorted generated-group ID, not temporal rank'))


def query(panel):
    return {k:copy.deepcopy(panel[k]) for k in ('id','context_id','group','scope','protocol','condition')}


def match(rule,view,anchors):
    a=anchors[rule['interface_id']]
    if (view['scope'],view['protocol'])!=(a['scope'],a['protocol']):return False
    similarity=interface_similarity(view['condition'],a['condition'])
    if similarity is None or similarity<THRESHOLD:return False
    for name,(lo,hi) in rule['conditions'].items():
        value=similarity if name=='interface_similarity' else view['condition'].get(name)
        if value is None or not lo<=value<=hi:return False
    return True


def comparison(rule,states,anchors):
    values={};support=[];counter=[];missing=[]
    for p in states:
        if not match(rule,p,anchors):continue
        a,b=p['outcomes'].get(rule['prefer_action']),p['outcomes'].get(rule['comparator_action'])
        if a is None or b is None:missing.append(p['group']);continue
        delta=a-b;values[p['group']]=delta
        (support if delta>0 else counter).append(p['group'])
    return dict(group_n=len(values),mean=mean(list(values.values())),positive_groups=len(support),
                support_groups=support,counterexample_groups=counter,missing_groups=missing,group_deltas=values)


def ground_rule(proposal,states,anchors,source):
    fields={'id','statement','interface_id','prefer_action','comparator_action','conditions'}
    if not isinstance(proposal,dict) or set(proposal)!=fields:raise ValueError('Invalid comparative rule fields')
    if any(not isinstance(proposal[k],str) or not proposal[k].strip() for k in fields-{'conditions'}):raise ValueError('Rule strings required')
    if proposal['interface_id'] not in anchors:raise ValueError('Unknown discovery interface')
    if (proposal['prefer_action'] not in ACTIONS or proposal['comparator_action'] not in ACTIONS or
        proposal['prefer_action']==proposal['comparator_action']):raise ValueError('Distinct registered comparator actions required')
    conditions=proposal['conditions']
    if not isinstance(conditions,dict) or len(conditions)>2 or set(conditions)-set(RULE_FEATURES):raise ValueError('At most two pre-actionintervals')
    for bounds in conditions.values():
        if not isinstance(bounds,list) or len(bounds)!=2 or any(not number(v) for v in bounds) or not 0<=bounds[0]<=bounds[1]<=1:raise ValueError('Invalid conditionbounds')
    h=dict(copy.deepcopy(proposal),id=source+':'+proposal['id'],source=source,status='unconfirmed_trial_hypothesis')
    receipt=comparison(h,states,anchors)
    if receipt['positive_groups']<3 or receipt['mean']<=.02:raise ValueError('Comparative discovery support insufficient')
    h['discovery']=receipt
    return h


def propose(states,catalog,agent):
    anchors=regions(states);table=compact_panel(states,anchors)
    payload=dict(panel=table,action_catalog=catalog,allowed_actions=list(ACTIONS),allowed_features=list(RULE_FEATURES),
      objective='Infer up to four conditional action PREFERENCES from paired outcomes on the SAME generated input. '
      'Prefer A versus comparator B, not merely A versus reference. Current-reference metrics were measured BEFORE all changed actions. '
      'At least3 discovery groups must favor A and overall matching meanA-minus-B must exceed.02. '
      'Use at most2 pre-action intervals and a known frozen interface ID. Program extracts all support and counterexamples. '
      'Null is missing. Empty rules valid. Trial hypotheses only; no biological mechanism or affinity claim. '
      'Look for choices that could improve global/cluster action selection rather than rephrasing existing negative actions.')
    contract={'rules':[dict(id='unique string',statement='conditional preference',interface_id='existing iNNN',
                           prefer_action='registered action',comparator_action='distinct registered action',conditions={})]}
    candidates=[];rejected=[];errors=[]
    for phase in ('comparative_independent_dream','comparative_discovery_refinement'):
        inp=copy.deepcopy(payload)
        if phase.endswith('refinement'):
            inp['grounded_candidates']=[dict(id=h['id'],prefer_action=h['prefer_action'],comparator_action=h['comparator_action'],
                 conditions=h['conditions'],discovery=h['discovery']) for h in candidates]
        try:
            value=agent.ask(phase,inp,contract)
            if not isinstance(value,dict) or set(value)!={'rules'} or not isinstance(value['rules'],list):raise ValueError('Invalid rulesenvelope')
            names=[x.get('id') for x in value['rules'] if isinstance(x,dict)]
            for i,p in enumerate(value['rules']):
                try:
                    if i>=4 or isinstance(p,dict) and names.count(p.get('id'))>1:raise ValueError('Candidate cap/duplicateID')
                    h=ground_rule(p,states,anchors,phase)
                except (ValueError,KeyError,TypeError) as exc:rejected.append(dict(phase=phase,index=i,proposal=p,error=str(exc)))
                else:candidates.append(h)
        except Exception as exc:errors.append(dict(phase=phase,type=type(exc).__name__,error=str(exc)))
    return dict(candidates=candidates,rejected=rejected,errors=errors,anchors=anchors,
                panel_bytes=len(json.dumps(payload).encode()),raw_panel=table)


def ridge_vector(condition,anchors,fill):
    values=[condition.get(f) for f in FEATURES]
    return [1.,*[fill[f] if v is None else v for f,v in zip(FEATURES,values)],
            *[float(v is None) for v in values],
            *[interface_similarity(condition,a['condition']) or 0. for a in anchors.values()]]


def fit_ridge(states,anchors,penalty):
    import numpy as np
    fill={f:mean([p['condition'][f] for p in states if p['condition'].get(f) is not None]) for f in FEATURES}
    fill={f:0. if v is None else v for f,v in fill.items()};coefficients={}
    for action in ACTIONS[1:]:
        usable=[p for p in states if p['outcomes'][action] is not None]
        if not usable:coefficients[action]=None;continue
        x=np.array([ridge_vector(p['condition'],anchors,fill) for p in usable]);y=np.array([p['outcomes'][action]-p['outcomes']['reference'] for p in usable])
        regularizer=np.eye(x.shape[1])*penalty;regularizer[0,0]=0.
        coefficients[action]=np.linalg.solve(x.T@x+regularizer,x.T@y).tolist()
    return dict(fill=fill,coefficients=coefficients,penalty=penalty)


def key(rule):
    return json.dumps({k:rule[k] for k in ('interface_id','prefer_action','comparator_action','conditions')},sort_keys=True)


def choose_action(bundle,policy,view):
    if set(view)-{'id','context_id','group','scope','protocol','condition'}:raise ValueError('Outcome/unknown field inquery')
    if (view['scope'],view['protocol'])!=(bundle['scope'],bundle['protocol']):raise ValueError('Cross-scope query')
    if policy=='ridge':
        model=bundle['ridge'];vector=ridge_vector(view['condition'],bundle['anchors'],model['fill'])
        scores={'reference':0.}
        for a,c in model['coefficients'].items():scores[a]=max(-1.,min(1.,sum(x*y for x,y in zip(vector,c)))) if c else -math.inf
        action=min(scores,key=lambda a:(-scores[a],a!='reference',a))
        return dict(action_id=action,matched_rule_ids=[],selection_used_changed_outcome=False)
    base='global_action' if policy in ('global_action','dream') else 'cluster'
    action=cluster_choose(bundle['cluster_bundle'],base,view)['action_id']
    if policy in ('global_action','cluster'):return dict(action_id=action,matched_rule_ids=[],selection_used_changed_outcome=False)
    matches=[h for h in bundle['policies'][policy] if h['comparator_action']==action and match(h,view,bundle['anchors'])]
    if matches:
        h=min(matches,key=lambda h:(-h['calibration']['mean'],h['id']));action=h['prefer_action']
    return dict(action_id=action,matched_rule_ids=[h['id'] for h in matches],selection_used_changed_outcome=False,
                advice_status='unconfirmed_trial_policy')


def policy_value(bundle,policy,states):
    values=[];missing=[];decisions=[]
    for p in states:
        d=choose_action(bundle,policy,query(p));v=p['outcomes'][d['action_id']]
        decisions.append(d['action_id'])
        if v is None:missing.append(p['group'])
        else:values.append(v)
    return dict(mean=mean(values),observed=len(values),missing_groups=missing,choices=decisions)


def freeze_policies(discovery_rows,calibration_rows,catalog,reports):
    d,c=panels(discovery_rows),panels(calibration_rows)
    if {p['group'] for p in d}&{p['group'] for p in c}:raise ValueError('Development splits overlap')
    if not d or not c:raise ValueError('Nonempty discovery andcalibration required')
    anchors=regions(d)
    bundle=dict(schema='comparative-trial-policy-v1',scope=d[0]['scope'],protocol=d[0]['protocol'],catalog=catalog,
                anchors=anchors,cluster_bundle=cluster_policies(discovery_rows,calibration_rows,catalog,[]),
                policies=dict(dream=[],cooperative=[]),skill_publication_allowed=False,confirmation_passed=False)
    fitted=[]
    for penalty in (.1,1.,10.):
        bundle['ridge']=fit_ridge(d,anchors,penalty);value=policy_value(bundle,'ridge',c)
        fitted.append(dict(penalty=penalty,model=copy.deepcopy(bundle['ridge']),value=value))
    missing={g for f in fitted for g in f['value']['missing_groups']}
    common=[p for p in c if p['group'] not in missing]
    for f in fitted:
        bundle['ridge']=f['model'];f['common_value']=policy_value(bundle,'ridge',common)['mean']
    selected=min(fitted,key=lambda f:(-(f['common_value'] if f['common_value'] is not None else -math.inf),f['penalty']))
    bundle['ridge']=selected['model']
    bundle['ridge_calibration']=dict(common_groups=[p['group'] for p in common],excluded_groups=sorted(missing),
        common_group_n=len(common),penalty_values={str(f['penalty']):f['common_value'] for f in fitted},
        default_if_no_common_groups=.1)
    unique={};candidates=[]
    for h in sorted((h for r in reports for h in r['candidates']),
                    key=lambda h:(h['source']!='comparative_independent_dream',h['id'])):
        unique.setdefault(key(h),copy.deepcopy(h))
    for h in unique.values():
        h['calibration']=comparison(h,c,anchors)
        if h['calibration']['group_n']>=3 and h['calibration']['mean']>0:candidates.append(h)
    for policy in ('dream','cooperative'):
        pool=[h for h in candidates if policy=='cooperative' or h['source']=='comparative_independent_dream']
        for _ in range(4):
            old=policy_value(bundle,policy,c);best=None
            for h in pool:
                bundle['policies'][policy].append(h);new=policy_value(bundle,policy,c);bundle['policies'][policy].pop()
                # Equal missing identities keep the development comparison population fixed.
                if old['missing_groups']!=new['missing_groups'] or new['mean'] is None or old['mean'] is None:continue
                gain=new['mean']-old['mean']
                if gain>0 and (best is None or (-gain,h['id'])<(-best[0],best[1]['id'])):best=(gain,h)
            if best is None:break
            bundle['policies'][policy].append(best[1]);pool=[h for h in pool if key(h)!=key(best[1])]
    bundle['candidate_checks']=list(unique.values())
    bundle['development_policy_values']={p:policy_value(bundle,p,c) for p in ('global_action','cluster','ridge','dream','cooperative')}
    bundle['development_selection_not_confirmation']=True
    return bundle
