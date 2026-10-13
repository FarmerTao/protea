"""Retrospective finite-proposal replay. Never writes runtime memory or calls Fold."""
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

POLICIES = ('recorded_order', 'avoid_failed_position', 'repeat_successful_substitution')


def replay(history, policy, budget=10):
    if policy not in POLICIES:
        raise ValueError('unknown policy')
    by = {x['candidate_id']:x for x in history}
    roots = [x for x in history if x['parent_id'] is None]
    if len(by)!=len(history) or len(roots)!=1:
        raise ValueError('invalid tree')
    import math
    if any(not math.isfinite(x['objective']) for x in history): raise ValueError('nonfinite')
    root=roots[0];features={}
    for x in history:
        if x['parent_id'] is None: continue
        p=by[x['parent_id']]
        if p['cycle']>=x['cycle']: raise ValueError('noncausal edge')
        edits=[(i,a,b) for i,(a,b) in enumerate(zip(p['sequence'],x['sequence'])) if a!=b]
        if len(p['sequence'])!=len(x['sequence']) or len(edits)!=1: raise ValueError('not single edit')
        features[x['candidate_id']]=edits[0]
    observed={root['candidate_id']:root['objective']};failed={};success={};curve=[]
    for step in range(1,budget+1):
        # Build policy view without child objective, metadata, or descendants.
        offers=[{'id':x['candidate_id'],'parent':x['parent_id'],'order':x['cycle'],'edit':features[x['candidate_id']]}
                for x in history if x['candidate_id'] not in observed and x['parent_id'] in observed]
        if not offers: break
        def key(x):
            position,old,new=x['edit']
            if policy=='avoid_failed_position': score=failed.get(position,0)
            elif policy=='repeat_successful_substitution': score=-success.get((old,new),0)
            else: score=0
            return (score,x['order'],x['id'])
        x=min(offers,key=key)
        loss=by[x['id']]['objective'];delta=loss-observed[x['parent']]
        position,old,new=x['edit']
        if delta>=0:failed[position]=failed.get(position,0)+1
        else:success[(old,new)]=success.get((old,new),0)+1
        observed[x['id']]=loss
        curve.append({'step':step,'id':x['id'],'loss':loss,'best':min(observed.values()),'delta':delta,
                      'available_parents':len({o['parent'] for o in offers}),'available_children':len(offers)})
    return {'policy':policy,'curve':curve,'complete':len(curve)==budget,
            'A10':sum(x['best'] for x in curve)/budget if len(curve)==budget else None,'new_fold_calls':0}


def run_manifest(manifest, output):
    tasks=manifest['tasks']
    def one(row):
        p=Path(row['path']);assert hashlib.sha256(p.read_bytes()).hexdigest()==row['sha256']
        h=json.loads(p.read_text());return row['task'],{k:replay(h,k) for k in POLICIES}
    with ThreadPoolExecutor(max_workers=4) as pool: results=dict(pool.map(one,tasks))
    train=[x['task'] for x in tasks[:10]];test=[x['task'] for x in tasks[10:]]
    assert len(train)==len(test)==10 and not set(train)&set(test)
    if any(not r['complete'] for task in results.values() for r in task.values()):raise ValueError('Incomplete support; retain failed manifest')
    means=lambda split:{k:sum(results[t][k]['A10'] for t in split)/len(split) for k in POLICIES}
    training=means(train);heldout=means(test)
    selected=min(POLICIES,key=lambda k:(training[k],POLICIES.index(k)))
    gate=selected!='recorded_order' and training[selected]<training['recorded_order'] and heldout[selected]<heldout['recorded_order']
    report={'training':training,'retrospective_holdout':heldout,'selected':selected,'online_pilot_gate':gate,'results':results,
            'limitation':'Retrospective same-target partition, finite archived proposals, not independent confirmation or live benefit.'}
    Path(output).write_text(json.dumps(report,indent=2)+'\n')
    return {k:v for k,v in report.items() if k!='results'}

if __name__=='__main__':
    import sys
    print(json.dumps(run_manifest(json.loads(Path(sys.argv[1]).read_text()),sys.argv[2])))
