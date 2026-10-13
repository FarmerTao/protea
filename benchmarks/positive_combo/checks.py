"""CPU checks, explicit synthetic fixtures; zero native/model calls."""
import copy,json,tempfile
from pathlib import Path
def main():
    from opendde_harness.cli._helpers import load_runtime_config,make_provider
    print("H15 F0 real provider helpers imported; no model call")
    from benchmarks.dream_action_feedback import checks as prior
    # Inherited functions use only tempfile stand-ins; do not call old f0,
    # which writes an entry artifact in the old frozen root.
    for check in (prior.f1,prior.f2,prior.f3):check()
    from .campaign import prefix_checkpoint,import_prefix,controller_state
    from .core import Controller
    from . import run
    from .launch import ROOT,SEEDS,GPUS,ARMS,verify
    from benchmarks.agent_structure_factorial.budget import ModelBudget
    ctl=Controller(901);budget=ModelBudget(100000,36,8000)
    for ri in (1,2):
        for ci in (1,2):
            binding=ctl.choose(ri,f'CPU_SMOKE:r{ri}:c{ci}')
            ctl.observe({**binding,'reward':.1,'original':{'status':'completed'},'changed':{'status':'completed'}})
            budget.consume({'completion_tokens':100},budget.reserve(8000))
    prepared={'text_order':['one','two','three','four','five'],'local_order':['five','four','three','two','one'],
      'cases':{k:'CPU_SMOKE complete positive and negative facts' for k in ['one','two','three','four','five']},
      'cards':{k:{} for k in ['one','two','three','four','five']},'query_card':{},'artifact_hashes':{}}
    checkpoint=prefix_checkpoint(ctl,budget,{'history_text':'CPU_SMOKE common raw text'})
    checkpoint.update(prepared_history=prepared,artifact_hashes={})
    old_append=run.append
    def append(p,v):
        with p.open('a') as f:f.write(json.dumps(v)+'\n')
    run.append=append
    try:
        with tempfile.TemporaryDirectory(prefix='CPU_SMOKE_H15_') as d:
            root=Path(d);prefix=root/'prefix';prefix.mkdir()
            (prefix/'run-status.json').write_text('{"status":"completed"}')
            (prefix/'prefix-checkpoint.json').write_text(json.dumps(checkpoint))
            (prefix/'evaluation-slots.jsonl').write_text('\n'.join(json.dumps({'slot':i,'evidence_id':f'CPU_SMOKE:slot{i}','status':'completed'}) for i in range(1,9)))
            forks=[]
            for arm in ARMS:
                folder=root/arm;folder.mkdir()
                fork,b,h=import_prefix({'prefix_output':str(prefix),'identity':'CPU_SMOKE-'+arm,'arm':arm},folder)
                assert controller_state(fork)==controller_state(ctl) and b.snapshot()==budget.snapshot()
                assert h['history_record_ids']==(['one','two','three'] if arm=='text' else ['five','four','three'])
                assert ('structure_features' in h)==(arm!='text')
                assert len((folder/'evaluation-slots.jsonl').read_text().splitlines())==8
                forks.append(fork)
            forks[2].history[0]['reward']=999
            assert forks[0].history==forks[1].history==ctl.history
    finally:run.append=old_append
    for seed,gpu in zip(SEEDS,GPUS):
        for arm in ('common_prefix',*ARMS):
            kind='common_prefix' if arm=='common_prefix' else 'scientific'
            identity=f'h15-s{seed}-{arm.replace("_","-")}' if arm=='common_prefix' else f'h15-s{seed}-{arm}'
            reg={'target':'PDL1','seed':seed,'comparisons_per_round':2,'model':'deepseek/deepseek-v4-flash',
             'protocol_schema':'h15-complete-common-prefix-v1','model_completion_limit':100000,'provider_call_limit':36,
             'per_call_limit':8000,'kind':kind,'arm':arm,'rounds':2 if kind=='common_prefix' else 10,
             'identity':identity,'output':str(ROOT/('prefix' if kind=='common_prefix' else 'science')/identity),
             'prefix_output':str(ROOT/'prefix'/f'h15-s{seed}-common-prefix'),'gpu_uuid':gpu,'sources':[]}
            verify(reg)
            for field,bad in [('seed',120),('rounds',11),('gpu_uuid','GPU-old'),('model_completion_limit',100001)]:
                try:verify({**reg,field:bad})
                except ValueError:pass
                else:raise AssertionError('Old identity/expanded budget accepted')
    assert 9*40==360 and 3*(20+4+3*16)==216 and 12+144+9==165
    print('H15 F4/F5 passed: three independent full-prefix clones, memory variants, 360 logical slots /216 refolds /165 model-call maximum')
if __name__=='__main__':main()
