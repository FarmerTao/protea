"""Independent Dream on compact recorded contrasts and shared interface sketches.

Rule discovery, development screening and prospective efficacy are distinct.
"""
from __future__ import annotations

from collections import defaultdict
import copy
import json
import math

from .cooperative_dream import (THRESHOLD, group_rewards, interface_similarity, matches, mean,
                                validate_corpus)
from .evidence_dream import FEATURES, _conditions, prepare_rows, supported_cluster_hypotheses
from .decision_statistics import paired_summary


RULE_FEATURES=(*FEATURES,'interface_similarity')


def rule_matches(h,row,anchors,*,gated=True):
    special=h['conditions'].get('interface_similarity')
    if special is not None:
        similarity=interface_similarity(row['condition'],anchors[h['anchor_id']]['condition'])
        if similarity is None or not special[0]<=similarity<=special[1]:return False
    normal=dict(h,conditions={k:v for k,v in h['conditions'].items() if k!='interface_similarity'})
    return matches(normal,row,anchors,gated=gated)


def compact_panel(discovery):
    """Partition interfaces without reward; avoid repeating large contact lists."""
    rows = prepare_rows(discovery)
    contexts = {}
    for r in rows:
        old = contexts.setdefault(r['context_id'],r)
        if old['condition'] != r['condition'] or old['group'] != r['group']:
            raise ValueError('One pre-action state per context required')
    regions, assignments = [], {}
    for context,row in sorted(contexts.items()):
        for region in regions:
            similarity = interface_similarity(row['condition'],region['anchor']['condition'])
            if similarity is not None and similarity >= THRESHOLD:
                break
        else:
            region = dict(id=f'i{len(regions)+1:03}',anchor=row,members=[])
            regions.append(region)
            similarity = interface_similarity(row['condition'],row['condition'])
        if similarity is None:
            # Missing sketches never become transferable regions.
            continue
        region['members'].append(row)
        assignments[context]=(region['id'],similarity)
    group_ids = {g:f'g{i:03}' for i,g in enumerate(sorted({r['group'] for r in rows}),1)}
    context_ids = {c:f'c{i:03}' for i,c in enumerate(sorted(contexts),1)}
    sketches, anchors = [], {}
    for region in regions:
        if not region['members']:
            continue
        r=region['anchor'];anchors[region['id']]=r
        sketches.append(dict(interface_id=region['id'],epitope=r['condition']['epitope'],
                             contact_positions=r['condition']['contact_positions'],
                             contexts=len(region['members']),interpretation='contact-set sketch, not 3D alignment'))
    prestate=[]
    for c,r in sorted(contexts.items()):
        if c not in assignments:continue
        region,similarity=assignments[c]
        prestate.append(dict(context=context_ids[c],group=group_ids[r['group']],interface_id=region,
                             similarity_to_sketch=similarity,
                             features={k:r['condition'].get(k) for k in FEATURES}))
    cells=defaultdict(list)
    for r in rows:cells[(r['context_id'],r['action_id'])].append(r)
    contrasts=[];summaries=defaultdict(list)
    for (c,a),members in sorted(cells.items()):
        if c not in assignments:continue
        reward=mean([r['reward'] for r in members if r['reward'] is not None])
        region=assignments[c][0]
        contrasts.append(dict(context=context_ids[c],action_id=a,reward=reward,
                              measured_replicates=sum(r['reward'] is not None for r in members),
                              missing_replicates=sum(r['reward'] is None for r in members),
                              chronology=sorted({(r.get('cohort',0),r.get('round',0)) for r in members})))
        summaries[(region,a,members[0]['condition']['reference_nonzero'])].extend(members)
    statistics=[]
    for (region,a,viable),members in sorted(summaries.items()):
        values=list(group_rewards(members).values())
        statistics.append(dict(interface_id=region,action_id=a,reference_nonzero=viable,
                               independent_generated_groups=len(values),mean_reward=mean(values),
                               positive_groups=sum(v>0 for v in values),negative_groups=sum(v<0 for v in values),
                               zero_groups=sum(v==0 for v in values)))
    def rounded(value):
        if isinstance(value,float):return round(value,6)
        if isinstance(value,list):return [rounded(x) for x in value]
        if isinstance(value,dict):return {k:rounded(v) for k,v in value.items()}
        return value
    state_columns=['context','group','interface_id','interface_similarity',*FEATURES]
    contrast_columns=['context','action_id','reward','measured_replicates','missing_replicates','chronology']
    summary_columns=['interface_id','action_id','reference_nonzero','independent_generated_groups',
                     'mean_reward','positive_groups','negative_groups','zero_groups']
    return dict(interface_sketches=sketches,preaction_columns=state_columns,
                preaction_states=rounded([[s['context'],s['group'],s['interface_id'],s['similarity_to_sketch'],
                                         *[s['features'][k] for k in FEATURES]] for s in prestate]),
                contrast_columns=contrast_columns,action_contrasts=rounded([[s[k] for k in contrast_columns] for s in contrasts]),
                summary_columns=summary_columns,grouped_summaries=rounded([[s[k] for k in summary_columns] for s in statistics])),anchors,rows


def ground_rule(proposal, rows, region_anchors, catalog, source):
    fields={'id','statement','interface_id','action_id','direction','conditions'}
    if not isinstance(proposal,dict) or set(proposal)!=fields:
        raise ValueError('Invalid contrast rule fields')
    if any(not isinstance(proposal[k],str) or not proposal[k].strip() for k in fields-{'conditions'}):
        raise ValueError('Rule string fields required')
    if proposal['interface_id'] not in region_anchors or proposal['action_id'] not in catalog:
        raise ValueError('Unknown interface/action')
    if proposal['direction'] not in ('positive','negative'):
        raise ValueError('Invalid effect direction')
    condition=proposal['conditions']
    if not isinstance(condition,dict) or len(condition)>2 or set(condition)-set(RULE_FEATURES):
        raise ValueError('At most two pre-action conditions required')
    _conditions({k:v for k,v in condition.items() if k!='interface_similarity'})
    if 'interface_similarity' in condition:
        bounds=condition['interface_similarity']
        if (not isinstance(bounds,list) or len(bounds)!=2 or
            any(type(x) not in (int,float) or not math.isfinite(x) for x in bounds) or not 0<=bounds[0]<=bounds[1]<=1):
            raise ValueError('Invalid pre-action interface similarity bounds')
    region=region_anchors[proposal['interface_id']]
    # Anchor geometry is the fixed outcome-blind region, not selected by reward sign.
    anchor=copy.deepcopy(region)
    anchor['id']='interface-anchor:'+proposal['interface_id']
    anchor['action_id']=proposal['action_id']
    h=dict(id=source+':'+proposal['id'],source=source,statement=proposal['statement'],
           action_id=proposal['action_id'],direction=proposal['direction'],
           anchor_id=anchor['id'],conditions=copy.deepcopy(proposal['conditions']),
           interface_id=proposal['interface_id'])
    selected=[r for r in rows if rule_matches(h,r,{anchor['id']:anchor})]
    sign=1 if h['direction']=='positive' else -1
    grouped=group_rewards(selected)
    h['evidence_ids']=[r['id'] for r in selected if r['reward'] is not None]
    h['support_ids']=[r['id'] for r in selected if r['reward'] is not None and sign*r['reward']>0]
    h['counterexample_ids']=[r['id'] for r in selected if r['reward'] is not None and sign*r['reward']<=0]
    if sum(sign*x>0 for x in grouped.values())<3:
        raise ValueError('No measured support across at least three discovery groups')
    h['discovery_summary']=dict(group_n=len(grouped),signed_mean=mean([sign*x for x in grouped.values()]),
                                correct_sign_fraction=mean([int(sign*x>0) for x in grouped.values()]),
                                interpretation='discovery association, not heldout confirmation')
    return h,anchor


def rule_key(h):
    return json.dumps({k:h[k] for k in ('action_id','direction','anchor_id','conditions')},sort_keys=True)


def propose(discovery,catalog,agent):
    panel,region_anchors,rows=compact_panel(discovery)
    payload=dict(panel=panel,action_catalog=catalog,allowed_features=list(RULE_FEATURES),candidate_limit=4,
                 objective='Read shared pre-action interface sketches and chronological paired action contrasts. '
                 'Propose conditional action effects that could improve selection of a registered action or keeping the reference. '
                 'Tables have named columns; each array is one row. interface_similarity compares a pre-state with its frozen region sketch. '
                 'Look for context differences, not just global averages. State at most two feature intervals and one interface ID. '
                 'Program obtains ALL matching supports/counterexamples automatically; never invent or transcribe evidence roles. '
                 'At least three measured discovery groups must support the chosen direction. Empty rules is valid. '
                 'No causal, affinity or cross-target mechanism claim. Each independent generated group counts once.')
    contract=dict(rules=[dict(id='unique ID',statement='conditional action effect',interface_id='existing iNNN',
                              action_id='catalog action',direction='positive or negative',conditions={})])
    anchors={r['id']:r for r in rows};rules=[];rejected=[];errors=[]
    cluster=supported_cluster_hypotheses(rows)
    for phase in ('contrastive_independent_dream','contrastive_cooperative_refinement'):
        inp=copy.deepcopy(payload)
        if phase.endswith('refinement'):
            inp['discovery_diagnostics']=[dict(id=h['id'],action_id=h['action_id'],direction=h['direction'],
                                              conditions=h['conditions'],**h['discovery_summary']) for h in rules]
            inp['cluster_leads']=[{k:h[k] for k in ('id','action_id','direction','conditions')} for h in cluster]
            inp['objective'] += ' Refine or add up to four rules using only this discovery evidence. Cluster incumbents are retained by the host; no selection of them is needed.'
        try:
            response=agent.ask(phase,inp,contract)
            if not isinstance(response,dict) or set(response)!={'rules'} or not isinstance(response['rules'],list):
                raise ValueError('Invalid rule envelope')
            names=[p.get('id') for p in response['rules'] if isinstance(p,dict)]
            for i,p in enumerate(response['rules']):
                try:
                    if i>=4:raise ValueError('Candidate exceeds four-slot phase budget')
                    if isinstance(p,dict) and names.count(p.get('id'))>1:raise ValueError('Duplicate rule ID')
                    h,anchor=ground_rule(p,rows,region_anchors,catalog,phase)
                except (ValueError,KeyError,TypeError) as exc:
                    rejected.append(dict(phase=phase,index=i,proposal=p,error=str(exc)))
                else:
                    anchors[anchor['id']]=anchor;rules.append(h)
        except Exception as exc:
            errors.append(dict(phase=phase,error_type=type(exc).__name__,error=str(exc)))
    return dict(cluster=cluster,dream=[h for h in rules if h['source'].endswith('independent_dream')],
                all_model_rules=rules,anchors=anchors,rejected=rejected,errors=errors,
                panel_bytes=len(json.dumps(payload).encode()),panel=panel)


def statistical_screen(hypotheses,validation,anchors,*,family_size,min_groups=12,family_alpha=.05):
    alpha=family_alpha/max(1,family_size)
    receipts=[]
    for h in hypotheses:
        selected=[r for r in validation if rule_matches(h,r,anchors)]
        groups=group_rewards(selected);sign=1 if h['direction']=='positive' else -1
        values=[sign*v for v in groups.values()]
        receipt=paired_summary(values,alpha=alpha)
        fraction=mean([int(v>0) for v in values])
        passed=(len(values)>=min_groups and receipt['mean']>.02 and fraction>=.6
                and receipt['lower_one_sided']>0)
        receipts.append(dict(hypothesis=h,status='accepted_trial_rule' if passed else 'not_deployable',
                             group_n=len(values),stats=receipt,correct_sign_fraction=fraction,
                             group_rewards=groups,selection_data_only=True))
    return receipts


def global_scores(discovery):
    actions=defaultdict(list)
    for r in discovery:actions[r['action_id']].append(r)
    return {a:mean(list(group_rewards(rows).values())) for a,rows in sorted(actions.items())}


def build_policies(discovery,validation,catalog,source_reports):
    discovery,validation=prepare_rows(discovery),prepare_rows(validation)
    validate_corpus(dict(discovery=discovery,calibration=validation))
    # Cluster source is deterministic; repeated model samples do not replicate it.
    cluster=supported_cluster_hypotheses(discovery)
    anchors={r['id']:r for r in discovery}
    models=[];independent=[]
    for report in source_reports:
        anchors.update(report['anchors']);models.extend(report['all_model_rules']);independent.extend(report['dream'])
    unique_models={rule_key(h):h for h in models}
    checks=statistical_screen(cluster,validation,anchors,family_size=len(cluster),family_alpha=.025)
    checks+=statistical_screen(list(unique_models.values()),validation,anchors,family_size=len(unique_models),family_alpha=.025)
    family_size=len(cluster)+len(unique_models)
    accepted={rule_key(c['hypothesis']):c for c in checks if c['status']=='accepted_trial_rule'}
    def chosen(hs):
        keys=sorted({rule_key(h) for h in hs if rule_key(h) in accepted})
        return [accepted[k] for k in keys]
    base=global_scores(discovery)
    return dict(schema='contrastive-policy-v1',scope=discovery[0]['scope'],protocol=discovery[0]['protocol'],
                catalog=catalog,anchors=anchors,global_scores=base,checks=checks,
                policies=dict(global_action=[],cluster=chosen(cluster),dream=chosen(independent),
                              cooperative=chosen(cluster+models)),family_size=family_size,
                evidence_type='development_selected_frozen_policy',prospective_efficacy_established=False)


def choose_action(bundle,policy,query,*,gated=True):
    """No reward or changed-design field can enter the decision boundary."""
    if set(query)-{'id','context_id','group','scope','protocol','condition'}:
        raise ValueError('Policy query contains outcome/unknown fields')
    if (query['scope'],query['protocol'])!=(bundle['scope'],bundle['protocol']):
        raise ValueError('Cross-scope policy query')
    scores={a:(v if v is not None else -math.inf) for a,v in bundle['global_scores'].items()}
    hits=defaultdict(list)
    for check in bundle['policies'][policy]:
        h=check['hypothesis'];a=h['action_id']
        if rule_matches(h,dict(query,action_id=a),bundle['anchors'],gated=gated):hits[a].append(check)
    for a,checks in hits.items():
        if any(c['hypothesis']['direction']=='negative' for c in checks):
            scores[a]=-math.inf
        else:
            # Positive rules have to change action ranking to be operationally useful.
            scores[a]=min(c['stats']['lower_one_sided'] for c in checks)
    candidates=[(0.,'reference')]+[(v,a) for a,v in scores.items() if math.isfinite(v)]
    score,action=min(candidates,key=lambda p:(-p[0],p[1]!='reference',p[1]))
    return dict(action_id=action,predicted_lower_score=score,
                matched_rule_ids=[c['hypothesis']['id'] for checks in hits.values() for c in checks],
                selection_used_changed_outcome=False)
