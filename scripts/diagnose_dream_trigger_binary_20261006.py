"""Second fixed hypothesis: ask the local classifier a factual binary question."""
from pathlib import Path
import json,datetime
from protein_memory.judgment import LayaJudgment

ROOT=Path('/data/tyy/protea-agent-bias-episode-20261006')
OUT=ROOT/'trigger-contract-repair-v2'
QUESTION={'needs_dream':{'type':'noul',
 'instructions':'Is there any new evaluated experimental outcome or observed tool failure awaiting its first Dream reflection?',
 'criteria':{'true':'At least one new observed outcome awaits reflection.','false':'No new observed outcome awaits reflection.'}}}

def factual(view):
 n=view['new_since_reflection']
 return {'last_completed_dream':view['last_dream_action'] or 'none',
         'since_last_completed_dream':{'evaluated_outcomes':n['scored'],'observed_tool_failures':n['failed'],
                                      'unattempted_slots':n['unused'],'new_parameter_settings':n['new_parameter_settings']},
         'episode':{'round_columns':view['round_columns'],'all_rounds':view['all_rounds'],
                    'admission_reasons':view['admission_reasons'],'unresolved':view['unresolved']}}

def main():
 OUT.mkdir(exist_ok=False)
 cases=[]
 for target in ('EGFR','HER2','IL7RA','PDL1','TNF'):
  p=ROOT/'runs'/f'h9-agent-bias-{target}-s106-full_protein'/'laya.jsonl'
  req=next(json.loads(x) for x in p.read_text().splitlines() if json.loads(x)['event']=='request' and json.loads(x)['round']==2)
  cases.append({'id':target+'-r2','expected':True,'state':factual(req['state']),'source':req['source']})
 for name,n in [('already_reflected',{'evaluated_outcomes':0,'observed_tool_failures':0,'unattempted_slots':0,'new_parameter_settings':0}),
                ('only_unattempted',{'evaluated_outcomes':0,'observed_tool_failures':0,'unattempted_slots':2,'new_parameter_settings':0})]:
  v=json.loads(json.dumps(cases[0]['state']));v['since_last_completed_dream']=n;v['last_completed_dream']='hold'
  cases.append({'id':name,'expected':False,'state':v,'source':{'kind':'excluded_control'}})
 (OUT/'manifest.json').write_text(json.dumps({'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
    'question':QUESTION,'fixed_cases':cases,'hypothesis':'A concrete binary new-outcome question avoids the failed abstract multiclass review/hold/uncertain policy. The 0.5 boolean decision is fixed in advance; no threshold tuning.',
    'engineering_excluded':True},indent=2))
 laya=LayaJudgment(base_url='http://127.0.0.1:8093',timeout=60)
 for c in cases:
  result=laya.judge('bias_unreflected_outcome',c['state'],QUESTION)
  p=result.get('answers',{}).get('needs_dream',{}).get('noul')
  row={'id':c['id'],'expected':c['expected'],'p_new_outcome':p,'would_invoke':p>=.5 if p is not None else None,'result':result}
  with (OUT/'results.jsonl').open('a') as f:f.write(json.dumps(row)+'\n')
  print(json.dumps(row),flush=True)

if __name__=='__main__':main()
