"""Excluded real model interface check on saved data; zero new protein-model calls."""
import argparse,asyncio,json
from pathlib import Path
from .core import Controller
from .campaign import model_session,restore_budget
from .run import dream,design
from .launch import ROOT
from benchmarks.agent_structure_factorial.budget import ModelBudget
from benchmarks.agent_bias_trigger.backend import BiasBackend

async def main():
    source=Path('/data/tyy/protea-dream-action-feedback-h13-20261007/science/h13-s117-dream_off')
    folder=ROOT/'engineering/schema-e1';folder.mkdir(parents=True,exist_ok=False)
    ctl=Controller(1)
    for row in [json.loads(x) for x in (source/'feedback.jsonl').read_text().splitlines()][:4]:ctl.observe(row)
    assert len(ctl.history)==4 and all(x['action_id']=='a4' for x in ctl.history)
    history=json.loads((source/'common-history.json').read_text())['history']
    reg={'identity':'h14-engineering-schema-e1','seed':120,'model':'deepseek/deepseek-v4-flash'}
    budget=ModelBudget(100000,36,8000);session,design_profile,dream_profile=model_session(reg,folder,budget)
    from dataclasses import replace
    extra=' ENGINEERING EXCLUDED: demonstrate the new interface with at least one recommendation and one grounded lesson for the observed a4 action, citing all four legal evidence IDs for that lesson. Compute its finding with the specified priority. These saved H13 outcomes are engineering data only and will never enter the new science. No tools or folds.'
    dream_profile=replace(dream_profile,system_prompt=dream_profile.system_prompt+extra)
    result={'scientific':False,'new_folds':0,'source_episode':str(source),'started_at':__import__('time').time()}
    try:
        await dream(reg,folder,ctl,2,session,dream_profile,budget,history)
        if not ctl.proposals or not ctl.lessons or ctl.failures:raise ValueError('Witness needs a valid recommendation and grounded lesson, no invalid items')
        backend=BiasBackend(target='PDL1',output=folder/'tools',gpu_uuid='GPU-1ff44b4a-0ada-17dc-f50a-c30a2300d596')
        binding=ctl.choose(3,'h14-engineering-schema-e1:r3:c1')
        actual=await design(reg,folder,ctl,binding,backend,history,session,design_profile,budget)
        if actual.get('agent_action_id')!=binding['action_id'] or ctl.failures:raise ValueError('Design did not consume locked grounded-memory input')
        result.update(status='passed',valid_recommendations=len(ctl.proposals),grounded_lessons=len(ctl.lessons),
                      locked_action=actual['action_id'],validation_failures=0)
    except Exception as exc:result.update(status='failed',error_type=type(exc).__name__,error=str(exc));raise
    finally:
        await session.close();result.update(model_budget=budget.snapshot(),finished_at=__import__('time').time())
        (folder/'witness-result.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result))
async def finish_existing_e1():
    prior=ROOT/'engineering/schema-e1'
    previous=json.loads((prior/'witness-result.json').read_text())
    assert previous['status']=='failed' and previous['model_budget']['recorded_calls']==1
    source=Path(previous['source_episode'])
    folder=ROOT/'engineering/schema-e1-design';folder.mkdir(parents=True,exist_ok=False)
    ctl=Controller(1)
    for row in [json.loads(x) for x in (source/'feedback.jsonl').read_text().splitlines()][:4]:ctl.observe(row)
    saved=[json.loads(x) for x in (prior/'dream-proposals.jsonl').read_text().splitlines()]
    assert len(saved)==1 and len(saved[0]['bound']['recommendations'])==2
    assert len(saved[0]['bound']['validation_failures'])==1 and not saved[0]['bound']['lessons']
    ctl.offer(saved[0]['bound']);failure_count=len(ctl.failures)
    history=json.loads((source/'common-history.json').read_text())['history']
    budget=restore_budget(previous['model_budget'])
    reg={'identity':'h14-engineering-schema-e1-design','seed':120,'model':'deepseek/deepseek-v4-flash'}
    session,profile,_=model_session(reg,folder,budget)
    result={'scientific':False,'new_folds':0,'prior_failed_witness':str(prior),
            'native_grounded_lesson_success':False,'started_at':__import__('time').time()}
    try:
        backend=BiasBackend(target='PDL1',output=folder/'tools',gpu_uuid='GPU-1ff44b4a-0ada-17dc-f50a-c30a2300d596')
        binding=ctl.choose(3,'h14-engineering-schema-e1-design:r3:c1')
        actual=await design(reg,folder,ctl,binding,backend,history,session,profile,budget)
        inputs=[json.loads(x) for x in (folder/'agent-inputs.jsonl').read_text().splitlines()]
        memory=inputs[-1]['input']['dream_memory']
        if actual.get('agent_action_id')!=binding['action_id'] or len(ctl.failures)!=failure_count:
            raise ValueError('Design did not preserve the accepted locked proposal')
        if not memory['validation_failures'] or not memory['unverified_hypotheses']:
            raise ValueError('Native Design input omitted rejection or accepted proposals')
        if budget.snapshot()['recorded_calls']!=2:raise ValueError('Engineering call allowance changed')
        result.update(status='passed',locked_action=actual['action_id'],accepted_recommendations=2,
                      correctly_rejected_lesson_items=1,new_design_validation_failures=0,
                      validation_failure_memory_received=True)
    except Exception as exc:result.update(status='failed',error_type=type(exc).__name__,error=str(exc));raise
    finally:
        await session.close();result.update(model_budget=budget.snapshot(),finished_at=__import__('time').time())
        (folder/'witness-result.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--finish-existing-e1',action='store_true');args=parser.parse_args()
    asyncio.run(finish_existing_e1() if args.finish_existing_e1 else main())
