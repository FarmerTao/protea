"""Engineering-only separate-process replay of native-e4; zero new protein calls."""
import json,time,types
from .launch import ROOT
from .background import queue,tree_for,Agent,review_improve,improve
from benchmarks.agent_structure_factorial.budget import ModelBudget

def main():
 folder=ROOT/'engineering/native-e6';folder.mkdir(exist_ok=False)
 source=ROOT/'engineering/native-e4';reg=json.loads((source/'registration.json').read_text())
 history=[json.loads(x) for x in (source/'feedback.jsonl').read_text().splitlines()]
 assert len(history)==1 and all(history[0][x]['status']=='completed' for x in ('original','changed'))
 state={'scientific':False,'status':'running','source':str(source),'new_fold_calls':0,'new_mpnn_calls':0,'started_at':time.time()}
 agent=None
 try:
  ctl=types.SimpleNamespace(history=history,proposals=[])
  tree=tree_for(reg,ctl,2,{})
  q=queue(folder);q.submit([tree],budget=2,candidates=1,max_calls=40)
  agent=Agent(folder/'background',ModelBudget(120000,120,4000))
  result=q.work_once(agent=agent)
  if result['status']=='wait':
   report=improve([tree],[],[],agent,budget=2,candidates=1)
   (folder/'direct-engineering-replay.json').write_text(json.dumps(report));state['direct_replay_after_laya_wait']=True
  elif result['status']!='completed':raise RuntimeError(json.dumps(result))
  review=review_improve([tree],[],[],agent)
  (folder/'review-witness.json').write_text(json.dumps(review))
  state.update(status='completed',dream=result,background_budget=agent.budget.snapshot())
 except Exception as exc:
  state.update(status='failed',error_type=type(exc).__name__,error=str(exc));raise
 finally:
  if agent:
   state['background_budget']=agent.budget.snapshot();agent.close()
  state['finished_at']=time.time();(folder/'status.json').write_text(json.dumps(state,indent=2));print(json.dumps(state),flush=True)
if __name__=='__main__':main()
