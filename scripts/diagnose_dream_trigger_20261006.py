"""Excluded, fixed trigger-contract evaluation; original episodes are read-only."""
from pathlib import Path
import json,hashlib,datetime
from protein_memory.judgment import LayaJudgment

ROOT=Path('/data/tyy/protea-agent-bias-episode-20261006')
OUT=ROOT/'trigger-contract-repair-v1'
POLICY={
 'review':'New evaluated experiments or observed tool failures remain unreflected. Run Dream to inspect and explain these outcomes, including repeated failures or unchanged samples.',
 'hold':'There are no new evaluated outcomes or observed tool failures since the last completed Dream. Wait for new evidence.',
 'uncertain':'The available record does not establish whether new evaluated outcomes or observed tool failures exist.',
}
INSTRUCTIONS='Should Dream run now to inspect unreflected experimental outcomes? Select review when new evaluated outcomes or observed tool failures exist. Success, failure, unchanged samples and an unresolved result all count. A proven useful Skill is not required. Select hold only if there are no new outcomes to reflect on; uncertain only if the record cannot establish this.'

def natural(view):
    n=view['new_since_reflection'];u=view['unresolved']
    text=(f"This is an experimental protein-design trajectory. Since the last completed Dream, "
          f"there are {n['scored']} newly evaluated outcomes and {n['failed']} observed tool failures "
          f"over {n['slots']} slots. {n['unused']} slots were not attempted; they are not experimental outcomes. "
          f"The new experiments used {n['new_parameter_settings']} previously unseen parameter settings. "
          f"There have been {view['parameter_changes']} parameter changes across the trajectory. "
          f"Among nonzero bias requests, {u['nonzero_same_sequence_pairs']} comparisons produced identical sequences "
          f"and {u['nonzero_different_sequence_pairs']} produced different sequences. "
          f"There are {n['admitted']} newly admitted proxy outcomes. "
          f"The last completed Dream action is {view['last_dream_action'] or 'none'}. "
          "These outcomes have not been summarized by a completed Dream when the new count is positive. "
          "Dream is an investigation, and it may conclude that no reusable Skill is justified.")
    return {**view,'experience_summary':text}

def main():
    OUT.mkdir(exist_ok=False)
    originals=[]
    for target in ('EGFR','HER2','IL7RA','PDL1','TNF'):
        path=ROOT/'runs'/f'h9-agent-bias-{target}-s106-full_protein'/'laya.jsonl'
        events=[json.loads(x) for x in path.read_text().splitlines()]
        req=next(x for x in events if x['event']=='request' and x['round']==2)
        response=next(x for x in events if x['event']=='response' and x['round']==2)
        originals.append((target,req,response))
    cases=[]
    target,req,res=originals[0]
    old_ins='Judge reflection value from the whole experience, including repeated adverse observations. Do not require proven benefit.'
    for text in (False,True):
        for policy in (False,True):
            cases.append({'id':f'EGFR-text{int(text)}-policy{int(policy)}','expected':'review',
                          'state':natural(req['state']) if text else req['state'],
                          'choices':POLICY if policy else req['choices'],
                          'instructions':INSTRUCTIONS if policy else old_ins,
                          'source':req['source'],'group':'factorial_diagnosis'})
    for target,req,res in originals[1:]:
        cases.append({'id':target+'-actual-r2','expected':'review','state':natural(req['state']),
                      'choices':POLICY,'instructions':INSTRUCTIONS,'source':req['source'],
                      'group':'held_out_actual_episodes'})
    for label,counts in [('no_new_since_completed_Dream',{'slots':0,'scored':0,'failed':0,'unused':0,'admitted':0,'new_parameter_settings':0}),
                         ('only_unattempted_slots',{'slots':2,'scored':0,'failed':0,'unused':2,'admitted':0,'new_parameter_settings':0})]:
        view=json.loads(json.dumps(originals[0][1]['state']))
        view['new_since_reflection'].update(counts);view['last_dream_action']='hold'
        cases.append({'id':label,'expected':'hold','state':natural(view),'choices':POLICY,
                      'instructions':INSTRUCTIONS,'source':{'kind':'excluded_contract_control','original_source':originals[0][1]['source']},
                      'group':'negative_controls'})
    manifest={'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
              'hypothesis':'The abstract reflection-value decision on numeric arrays suppresses invocation despite explicitly new outcomes; a grounded unreflected-outcome policy and verbalized facts should distinguish new from already reflected/no-outcome records.',
              'fixed_cases':cases,'original_responses':[{'target':t,'response':r} for t,q,r in originals],
              'scientific_status':'excluded engineering diagnosis','no_threshold_search':True}
    (OUT/'manifest.json').write_text(json.dumps(manifest,indent=2))
    judge=LayaJudgment(base_url='http://127.0.0.1:8093',timeout=60)
    results=[]
    for case in cases:
        spec={'decision':{'type':'choice','criteria':case['choices'],'instructions':case['instructions']}}
        result=judge.judge('bias_episode_trigger_contract',case['state'],spec)
        choice=result.get('answers',{}).get('decision',{}).get('choice')
        row={'id':case['id'],'expected':case['expected'],'choice':choice,'matches_expected':choice==case['expected'],'result':result}
        results.append(row)
        with (OUT/'results.jsonl').open('a') as stream:stream.write(json.dumps(row)+'\n')
        print(json.dumps({'id':case['id'],'choice':choice,'expected':case['expected'],'probabilities':result.get('answers',{}).get('decision',{}).get('probabilities'),'status':result.get('status'),'complete':result.get('context_complete')}),flush=True)
    (OUT/'summary.json').write_text(json.dumps({'results':results,'request_count':len(results)},indent=2))

if __name__=='__main__':main()
