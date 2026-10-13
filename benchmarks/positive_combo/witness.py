"""Exactly one excluded native pair and one excluded Design call on new host."""
import asyncio,fcntl,json,os,time
from pathlib import Path
from . import run
from .core import Controller,CATALOG,REFERENCE,delta
from .campaign import native_components,model_session
from .launch import ROOT,environment
from benchmarks.agent_structure_factorial.budget import ModelBudget

GPU='GPU-59c58104-8fb3-5e10-5a70-5969cdd4f125'
async def main(engineering_id, seed):
    folder=ROOT/'engineering'/engineering_id;folder.mkdir(parents=True,exist_ok=False)
    reg={'identity':'h15-engineering-'+engineering_id,'seed':seed,'gpu_uuid':GPU,'model':'deepseek/deepseek-v4-flash'}
    backend,bank=native_components(reg,folder,ROOT/'engineering')
    ctl=Controller(seed);binding=ctl.choose(1,reg['identity']+':r1:c1')
    binding.update(action_id='a9',action=delta(REFERENCE,CATALOG['a9']),after_configuration=CATALOG['a9'],origin='engineering_forced')
    result={'scientific':False,'identity':reg['identity'],'seed':seed,'started_at':time.time(),'max_new_refolds':2,'max_new_model_calls':1}
    design_only=engineering_id=='native-e2-design'
    if design_only:result.update(max_new_refolds=0,inherited_refolds=2,native_pair_source=str(ROOT/'engineering/native-e2/feedback.jsonl'))
    session=None
    try:
        if design_only:
            source=ROOT/'engineering/native-e2'
            assert not (source/'provider-inputs.jsonl').exists()
            values=[json.loads(x) for x in (source/'feedback.jsonl').read_text().splitlines()]
            assert len(values)==1
            value=values[0]
        else:
            value=await run.execute_pair(reg,bank,backend,binding,1,1,folder)
        if any(value[k]['status']!='completed' for k in ['original','changed']):raise RuntimeError('New host native pair incomplete')
        if not value['selection']['selected'] or value['changed']['probability_change']['max_abs_delta']<=0:raise RuntimeError('No actual nonzero bias/probability witness')
        assert value['original']['actual_parameters']['temperature']==.2
        assert value['changed']['actual_parameters']['temperature']==.3
        history=json.loads((ROOT/'assets/h4-prepared.json').read_text())
        from benchmarks.agent_structure_factorial.features import history_for
        budget=ModelBudget(100000,36,8000)
        session,profile,_=model_session(reg,folder,budget)
        # Native result never enters science. No requested Dream or retries.
        actual=await run.design(reg,folder,ctl,binding,backend,history_for(history,'local_cards'),session,profile,budget)
        if ctl.failures or actual.get('agent_action_id')!='a9':raise RuntimeError('New host native model interface failed')
        result.update(status='passed',new_refolds=0 if design_only else 2,new_model_calls=budget.calls,model_budget=budget.snapshot(),
          original_temperature=.2,changed_temperature=.3,selected_positions=len(value['selection']['selected']),
          max_probability_delta=value['changed']['probability_change']['max_abs_delta'],sequence_changed=not value['changed']['probability_change']['same_realized_sequence'])
    except Exception as exc:
        result.update(status='failed',error_type=type(exc).__name__,error=str(exc));raise
    finally:
        if session:await session.close()
        result['finished_at']=time.time();(folder/'witness-result.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result))

if __name__=='__main__':
    import argparse,subprocess
    parser=argparse.ArgumentParser();parser.add_argument('--engineering-id',choices=['native-e1','native-e2','native-e2-design'],default='native-e1');parser.add_argument('--seed',type=int,default=901)
    args=parser.parse_args()
    assert (args.engineering_id,args.seed) in [('native-e1',901),('native-e2',902),('native-e2-design',902)]
    if args.engineering_id=='native-e2-design':
        asyncio.run(main(args.engineering_id,args.seed));raise SystemExit(0)
    lease=Path('/data/tyy/protea-diffusion-loop-20261003/leases')/(GPU+'.lock')
    with lease.open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        used=int(subprocess.check_output(['nvidia-smi','--id='+GPU,'--query-gpu=memory.used','--format=csv,noheader,nounits'],text=True).strip())
        if used>=500:raise RuntimeError('Engineering GPU busy; do not evict')
        asyncio.run(main(args.engineering_id,args.seed))
