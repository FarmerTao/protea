"""Opt-in dual-path memory: executable hypotheses are not validated skills.

Programs are JSON trees, never Python. Only the evaluator records measurements.
This module has no network, native-tool execution or model-written evidence path.
"""
from __future__ import annotations
import copy
import itertools
import json
import math

from .comparative_dream import FEATURES as OBSERVATION_FEATURES

# Derived only from a frozen pre-action retrieval receipt. Existing programs
# retain identical semantics; callers bind these fields before invoking them.
RETRIEVAL_FEATURES = ('retrieval_interface_similarity', 'retrieval_embedding_distance',
                      'retrieval_effective_support')
FEATURES = (*OBSERVATION_FEATURES, *RETRIEVAL_FEATURES)

ACTION_FEATURES=('temperature','strength','contact_scope','noncontact_scope','alternative_mode')
VARIABLES=(*FEATURES,*(f'missing:{f}' for f in FEATURES),*ACTION_FEATURES)
ARITY={'add':2,'sub':2,'mul':2,'div':2,'min':2,'max':2,'abs':1,'sqrt_abs':1,
       'log1p_abs':1,'neg':1,'if_lt':4}


def finite(x):
    return type(x) in (float,int) and math.isfinite(x)


def validate_program(tree):
    count=0
    def walk(node,depth):
        nonlocal count
        count+=1
        if count>127 or depth>10:raise ValueError('Program exceeds node/depth cap')
        if finite(node):
            if abs(node)>16:raise ValueError('Constant outside [-16,16]')
        elif isinstance(node,str):
            if node not in VARIABLES:raise ValueError('Unknown pre-action variable')
        elif isinstance(node,list) and node and isinstance(node[0],str) and node[0] in ARITY:
            if len(node)!=ARITY[node[0]]+1:raise ValueError('Wrong expression arity')
            for child in node[1:]:walk(child,depth+1)
        else:raise ValueError('Expected finite constant, variable or [operator, operands...]')
    walk(tree,0)
    return copy.deepcopy(tree)


def evaluate(tree,variables):
    validate_program(tree)
    def run(node):
        if finite(node):return float(node)
        if isinstance(node,str):
            v=variables[node]
            if not finite(v):raise ValueError('Non-finite variable')
            return float(v)
        op=node[0];a=[run(child) for child in node[1:]]
        if op=='add':v=a[0]+a[1]
        elif op=='sub':v=a[0]-a[1]
        elif op=='mul':v=a[0]*a[1]
        elif op=='div':v=a[0]/math.copysign(max(.001,abs(a[1])),a[1])
        elif op=='min':v=min(a)
        elif op=='max':v=max(a)
        elif op=='abs':v=abs(a[0])
        elif op=='sqrt_abs':v=math.sqrt(abs(a[0]))
        elif op=='log1p_abs':v=math.log1p(abs(a[0]))
        elif op=='neg':v=-a[0]
        else:v=a[2] if a[0]<a[1] else a[3]
        return max(-16.,min(16.,v))
    return max(-1.,min(1.,run(tree)))


def predict(tree,condition,action):
    values={f:float(condition[f]) if finite(condition.get(f)) else 0. for f in FEATURES}
    values.update({f'missing:{f}':float(not finite(condition.get(f))) for f in FEATURES})
    values.update(temperature=action['temperature'],strength=action['strength'],
        contact_scope=float(action['site_scope']=='contact_cdr'),noncontact_scope=float(action['site_scope']=='noncontact_cdr'),
        alternative_mode=float(action['mode']=='plausible_alternative'))
    return evaluate(tree,values)


def candidate(value,*,known_evidence,conditions,catalog,existing=()):
    fields={'id','phenomenon','new_relative_to','competing_explanation','falsification',
            'scope','program','competitor','evidence_ids'}
    if not isinstance(value,dict) or set(value)!=fields:raise ValueError('Candidate fields differ from exact contract')
    for key in fields-{'program','competitor','evidence_ids'}:
        if not isinstance(value[key],str) or not 1<=len(value[key])<=3000:raise ValueError('Required bounded candidate text')
    refs=value['evidence_ids']
    if not isinstance(refs,list) or not refs or any(not isinstance(i,str) or i not in known_evidence for i in refs):
        raise ValueError('Known source observations required')
    p,c=validate_program(value['program']),validate_program(value['competitor'])
    if p==c or any(p==x for x in existing):raise ValueError('No executable novelty')
    signature=[predict(p,q,a) for q in conditions for a in catalog.values()]
    for old in existing:
        prior=[predict(old,q,a) for q in conditions for a in catalog.values()]
        if all(abs(x-y)<=1e-6 for x,y in zip(signature,prior)):
            raise ValueError('Numerically equivalent to a supplied existing program')
    pairs=list(itertools.combinations(catalog.values(),2))
    if not any(abs((predict(p,q,a)-predict(p,q,b))-(predict(c,q,a)-predict(c,q,b)))>1e-6
               for q in conditions for a,b in pairs):
        raise ValueError('No distinct action-contrast predictions on supplied contexts')
    return dict(copy.deepcopy(value),origin='discovery',status='candidate',version=1,
                novelty_check_scope='supplied programs and contexts only; new_relative_to remains unverified')


def plan_probe(h,query,catalog):
    if set(query)-{'id','context_id','group','scope','protocol','condition'}:raise ValueError('Outcome field in pre-action query')
    if query['scope']!=h['scope']:raise ValueError('Candidate scope mismatch')
    predictions={a:dict(hypothesis=predict(h['program'],query['condition'],config),
                        alternative=predict(h['competitor'],query['condition'],config)) for a,config in catalog.items()}
    pairs=[]
    for a,b in itertools.combinations(sorted(catalog),2):
        ph=predictions[a]['hypothesis']-predictions[b]['hypothesis']
        pc=predictions[a]['alternative']-predictions[b]['alternative']
        pairs.append(dict(actions=[a,b],hypothesis_contrast=ph,alternative_contrast=pc,
                          disagreement=abs(ph-pc),opposite_rank=ph*pc<0))
    if not pairs:raise ValueError('At least two allowed actions required')
    chosen=min(pairs,key=lambda p:(not p['opposite_rank'],-p['disagreement'],p['actions']))
    return dict(chosen,query=copy.deepcopy(query),candidate_id=h['id'],version=h['version'],
                program=copy.deepcopy(h['program']),competitor=copy.deepcopy(h['competitor']),
                predictions=predictions,changed_outcomes_available=False)


def evaluate_probe(plan,measure):
    """measure(action) is the trusted evaluator callback, never the model reply."""
    outcomes={};errors={}
    for action in plan['actions']:
        try:
            value=measure(action)
            if value is not None and (not finite(value) or not 0<=value<=1):raise ValueError('Utility outside [0,1]')
            outcomes[action]=value
        except Exception as exc:
            outcomes[action]=None;errors[action]=type(exc).__name__+': '+str(exc)
    a,b=plan['actions'];missing=any(v is None for v in outcomes.values())
    delta=None if missing else outcomes[a]-outcomes[b]
    ph,pc=plan['hypothesis_contrast'],plan['alternative_contrast']
    eh=None if missing else (delta-ph)**2
    ec=None if missing else (delta-pc)**2
    status=('missing' if missing else 'uninformative' if abs(ph-pc)<1e-6 else
            'supports_hypothesis' if eh<ec else 'supports_alternative' if ec<eh else 'inconclusive')
    return dict(candidate_id=plan['candidate_id'],version=plan['version'],group=plan['query']['group'],
                origin='evaluator',status=status,outcomes=outcomes,errors=errors,observed_contrast=delta,
                hypothesis_error=eh,alternative_error=ec,error_advantage=None if missing else ec-eh)


def remember_event(store,event,*,sources=()):
    """Append a distinct event; never mutate prior hypotheses or observations."""
    return store.remember(json.dumps(event,sort_keys=True,allow_nan=False),kind='observation',
                          sources=list(sources),metadata={'path':'dual_path','event':copy.deepcopy(event)})


def consolidate(states,scope):
    """Offline grouping only. No measurement callback and no active discovery."""
    from .cooperative_dream import interface_similarity, THRESHOLD
    groups=[]
    for p in sorted(states,key=lambda p:p['group']):
        if p['scope']!=scope:raise ValueError('Mixed consolidation scope')
        group=next((g for g in groups if (interface_similarity(p['condition'],g[0]['condition']) or 0)>=THRESHOLD),None)
        if group is None:groups.append([p])
        else:group.append(p)
    practices=[]
    for i,group in enumerate(groups):
        records={}
        for a in sorted({a for p in group for a in p['outcomes']}):
            measured=[p['outcomes'][a]-p['outcomes']['reference'] for p in group
                      if finite(p['outcomes'].get(a)) and finite(p['outcomes'].get('reference'))]
            records[a]=dict(mean_delta=sum(measured)/len(measured) if measured else None,
                            measured=len(measured),missing=len(group)-len(measured),deltas=measured)
        action=min(records,key=lambda a:(-(records[a]['mean_delta'] if records[a]['mean_delta'] is not None else -math.inf),a))
        practices.append(dict(id=f'empirical-{i}',origin='consolidation',status='candidate',scope=scope,version=1,
            action=action,anchor=copy.deepcopy(group[0]['condition']),action_evidence=records,
            evidence_groups=[p['group'] for p in group],active_experiments=0))
    return practices


def confirmation_receipt(method,registration,rows):
    """Conservative bounded-outcome confirmation, separate from development.

    rows come from the evaluator, one fixed paired result per fresh input.
    Registration is written by experiment orchestration before these inputs.
    """
    if registration['stage']!='independent_confirmation':raise ValueError('Development cannot admit a skill')
    if registration['method']!=method:raise ValueError('Method differs from frozen registration')
    catalog=registration['catalog']
    if not catalog:raise ValueError('Explicit validated action catalog required')
    if method['origin']=='discovery':validate_program(method['program'])
    elif method['origin']=='consolidation':
        if method['action'] not in {*catalog,'reference'} or not isinstance(method.get('anchor'),dict):raise ValueError('Invalid empirical executable')
    else:raise ValueError('Unknown skill provenance')
    alpha,margin=registration['alpha'],registration['margin']
    if not finite(alpha) or not 0<alpha<1 or not finite(margin) or not 0<=margin<1:raise ValueError('Invalid registered inference')
    n=registration['fixed_n']
    if type(n) is not int or n<2 or len(rows)!=n:raise ValueError('Fixed sample size required')
    names=[r['group'] for r in rows]
    if len(set(names))!=n or set(names)&set(registration['excluded_groups']):raise ValueError('Non-independent groups')
    for r in rows:
        if r.get('origin')!='evaluator' or r.get('scope')!=method['scope']:raise ValueError('Wrong evaluator evidence')
        if (r.get('method_id')!=method['id'] or r.get('method_version')!=method['version'] or
            r.get('comparator_id')!=registration['comparator_id'] or r.get('protocol')!=registration['protocol']):
            raise ValueError('Evaluator row belongs to another frozen comparison')
        if method['origin']=='discovery':
            if r.get('program')!=method['program']:raise ValueError('Evaluator program mismatch')
        else:
            from .cooperative_dream import interface_similarity,THRESHOLD
            if (r.get('action')!=method['action'] or
                (interface_similarity(method['anchor'],r.get('condition',{})) or 0)<THRESHOLD):
                raise ValueError('Evaluator action/applicability mismatch')
        for k in ('method_utility','comparator_utility'):
            if r[k] is not None and (not finite(r[k]) or not 0<=r[k]<=1):raise ValueError('Invalid utility')
    missing=[r['group'] for r in rows if r['method_utility'] is None or r['comparator_utility'] is None]
    if missing:return dict(status='inconclusive',missing_groups=missing,skill=None)
    values=[r['method_utility']-r['comparator_utility'] for r in rows]
    mean=sum(values)/n;lower=mean-math.sqrt(2*math.log(1/alpha)/n)
    admitted=lower>margin
    receipt=dict(status='validated' if admitted else 'not_validated',n=n,mean=mean,lower=lower,
                 margin=margin,alpha=alpha,inference='one-sided Hoeffding, paired range[-1,1]',groups=names)
    receipt['skill']=dict(schema='dual-path-skill-v1',method=copy.deepcopy(method),catalog=copy.deepcopy(catalog),origin=method['origin'],
                          scope=method['scope'],protocol=registration['protocol'],validation={k:v for k,v in receipt.items() if k!='skill'}) if admitted else None
    return receipt


def invoke_skill(skill,query):
    """Pure selector; native execution stays with the caller's existing tools."""
    if skill['schema']!='dual-path-skill-v1' or skill['validation']['status']!='validated':raise ValueError('Validated skill required')
    if set(query)-{'id','context_id','group','scope','protocol','condition'}:raise ValueError('Outcome in skill query')
    if (query['scope'],query['protocol'])!=(skill['scope'],skill['protocol']):raise ValueError('Outside skill scope/protocol')
    method=skill['method']
    if method['origin']=='consolidation':
        from .cooperative_dream import interface_similarity,THRESHOLD
        if (interface_similarity(method['anchor'],query['condition']) or 0)<THRESHOLD:return None
        return method['action']
    scores={a:predict(method['program'],query['condition'],config) for a,config in skill['catalog'].items()}
    if max(scores.values())<=0:return 'reference'
    return min(scores,key=lambda a:(-scores[a],a))
