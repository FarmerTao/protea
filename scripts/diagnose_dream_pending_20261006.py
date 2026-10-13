"""Test the input-boundary hypothesis: previously reflected rows are not pending."""
from pathlib import Path
import json,datetime
from protein_memory.judgment import LayaJudgment

ROOT=Path('/data/tyy/protea-agent-bias-episode-20261006')
OUT=ROOT/'trigger-contract-repair-v3'
QUESTION={'needs_dream':{'type':'noul',
 'instructions':'Does the pending episode contain observed experimental outcomes to inspect and reflect on?',
 'criteria':{'true':'There are observed experimental outcomes in the pending episode.','false':'The pending episode contains no observed experimental outcomes.'}}}

def pending(view):
 n=view['new_since_reflection']
 return {'pending_episode':{'evaluated_experimental_outcomes':n['scored'],
         'observed_tool_failures':n['failed'],
         'outcomes':view['all_rounds'] if n['scored'] or n['failed'] else [],
         'description':f"The pending episode contains {n['scored']} evaluated experimental outcomes and {n['failed']} observed tool failures.",
         'unattempted_slots':n['unused']},
         'purpose':'Inspect these observed outcomes and explain what happened. Useful knowledge is not guaranteed.'}

def main():
 OUT.mkdir(exist_ok=False);cases=[]
 for target in ('EGFR','HER2','IL7RA','PDL1','TNF'):
  p=ROOT/'runs'/f'h9-agent-bias-{target}-s106-full_protein'/'laya.jsonl'
  req=next(json.loads(x) for x in p.read_text().splitlines() if json.loads(x)['event']=='request' and json.loads(x)['round']==2)
  cases.append({'id':target+'-real-r2','expected':True,'state':pending(req['state']),'source':req['source']})
 for name,scored,failed,unused in [('empty',0,0,0),('only_unattempted',0,0,2),('observed_tool_failure',0,2,0)]:
  view={'new_since_reflection':{'scored':scored,'failed':failed,'unused':unused},'all_rounds':[[1,scored,failed,unused]]}
  cases.append({'id':name,'expected':bool(scored or failed),'state':pending(view),'source':{'kind':'excluded_control'}})
 (OUT/'manifest.json').write_text(json.dumps({'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
  'question':QUESTION,'fixed_cases':cases,'hypothesis':'Only the pending unreflected episode enters the trigger. Historical evaluated outcomes in the prior binary input caused false triggering for empty pending episodes. Full raw history remains available to Dream; this probe tests the boundary separately.',
  'engineering_excluded':True,'threshold':.5},indent=2))
 laya=LayaJudgment(base_url='http://127.0.0.1:8093',timeout=60)
 for c in cases:
  result=laya.judge('bias_pending_episode',c['state'],QUESTION)
  p=result.get('answers',{}).get('needs_dream',{}).get('noul')
  row={'id':c['id'],'expected':c['expected'],'p':p,'would_invoke':p>=.5 if p is not None else None,'result':result}
  with (OUT/'results.jsonl').open('a') as f:f.write(json.dumps(row)+'\n')
  print(json.dumps(row),flush=True)

if __name__=='__main__':main()
