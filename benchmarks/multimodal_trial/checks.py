"""CPU_SMOKE fixtures, never scientific feedback; outputs stay on server /data."""
import asyncio
import copy
import json
import tempfile
from pathlib import Path
from . import run
from .core import Controller, CATALOG, REFERENCE, delta, DreamResponse, DesignDecision
from .campaign import prefix_checkpoint, import_prefix, controller_state
from .launch import ROOT, SEEDS, ARMS, GPUS, verify
from .spine import shape
from benchmarks.agent_structure_factorial.budget import ModelBudget

def main():
    from opendde_harness.cli._helpers import load_runtime_config, make_provider
    from benchmarks.dream_action_feedback import checks as old
    for f in (old.f1, old.f2, old.f3): f()
    checks=[]
    def check(value,label):
        if not value: raise AssertionError(label)
        checks.append(label)
    c=Controller(901); budget=ModelBudget(100000,36,8000)
    for ri in (1,2):
        for ci in (1,2):
            b=c.choose(ri,f'CPU_SMOKE:r{ri}:c{ci}')
            c.observe({**b,'reward':-.1,'reward_status':'observed','original_utility':.5,'changed_utility':.4,
                       'original':{'status':'completed','metrics':{}},'changed':{'status':'completed','metrics':{}}})
            budget.consume({'completion_tokens':100},budget.reserve(8000))
    c.record_failure(1,'CPU_SMOKE original design failure',{'kind':'design'})
    prepared=json.loads((ROOT/'assets/h4-prepared.json').read_text())
    from benchmarks.agent_structure_factorial.features import history_for
    common=history_for(prepared,'text')
    cp=prefix_checkpoint(c,budget,common);cp.update(prepared_history=prepared,artifact_hashes={})
    with tempfile.TemporaryDirectory(prefix='CPU_SMOKE_H17_',dir=ROOT/'scratch') as temp:
        t=Path(temp);prefix=t/'prefix';prefix.mkdir()
        (prefix/'run-status.json').write_text('{"status":"completed"}')
        (prefix/'prefix-checkpoint.json').write_text(json.dumps(cp))
        (prefix/'evaluation-slots.jsonl').write_text('\n'.join(json.dumps({'slot':i,'evidence_id':f'CPU_SMOKE:slot{i}','status':'completed'}) for i in range(1,9)))
        forks=[]; histories=[]
        for arm in ARMS:
            folder=t/arm;folder.mkdir();reg={'prefix_output':str(prefix),'identity':'CPU_SMOKE-'+arm,'arm':arm}
            f,b,h=import_prefix(reg,folder);forks.append(f);histories.append(h)
            check(controller_state(f)==controller_state(c),'complete controller/RNG/error clone '+arm)
            check(b.snapshot()==budget.snapshot(),'full prefix budget inherited '+arm)
            check(len((folder/'evaluation-slots.jsonl').read_text().splitlines())==8,'eight prefix logical slots '+arm)
            check(json.loads((folder/'common-history.json').read_text())['history']==common,'identical common text '+arm)
        check(histories[1]==histories[2],'native review and Dream retrieval inputs identical')
        check(histories[0]['history_record_ids']==prepared['local_order'][:3],'local control uses original local ordering')
        check('native_retrieval_evidence' not in histories[0] and 'native_retrieval_evidence' in histories[1],'native modality treatment is explicit')
        check(histories[0]['evidence_applicability']==histories[1]['evidence_applicability'],'same applicability limits')
        for h in histories:
            for rid in h['history_record_ids']:check(prepared['cases'][rid] in h['history_text'],'whole selected case retained '+rid)
        forks[2].history[0]['reward']=999
        check(forks[0].history==forks[1].history==c.history,'private fork mutation isolated')
        class Session:
            def __init__(self,value):self.value=value;self.inputs=[]
            async def run(self,profile,prompt,output_validator=None):
                self.inputs.append(json.loads(prompt))
                if output_validator:output_validator(self.value)
                return self.value
        s=Session(DreamResponse(recommendations=[],lessons=[]))
        folder=t/'review';folder.mkdir()
        asyncio.run(run.dream({'identity':'CPU_SMOKE'},folder,c,2,s,None,budget,histories[1],evidence_only=True))
        check(len(s.inputs)==1 and s.inputs[0]['review_mode']=='evidence_only','one evidence review opportunity')
        check(len(c.proposals)==0 and not c.pending,'review cannot schedule forced tests')
        invalid=Session(DreamResponse(recommendations=[{'action_id':'a1'}],lessons=[]))
        try:asyncio.run(run.dream({'identity':'CPU_SMOKE'},folder,c,5,invalid,None,budget,histories[1],evidence_only=True))
        except ValueError:pass
        else:raise AssertionError('review recommendations accepted')
        check(len(invalid.inputs)==1 and not c.proposals,'invalid review rejected without retry')
        check(any('Evidence-only' in f['error'] for f in c.failures),'invalid review enters future error memory')
        # Capture the actual new Design input path, with a labeled session stand-in.
        s=Session(DesignDecision(action_id='a1',reason='CPU_SMOKE_SESSION_STAND_IN'))
        class Backend:original_sequences={}
        previous=run.design_context;run.design_context=lambda _: {'CPU_SMOKE':True}
        try:
            binding=c.choose(3,'CPU_SMOKE:r3:c1')
            asyncio.run(run.design({'identity':'CPU_SMOKE'},folder,c,binding,Backend(),histories[1],s,None,budget))
        finally:run.design_context=previous
        check(s.inputs[0]['history']==histories[1],'native retrieval reaches actual new Design input')
        check(len(s.inputs[0]['completed_current_experience'])==4,'all own completed feedback visible')
        check(len(s.inputs[0]['dream_memory']['validation_failures'])==len(c.failures),'all failure memory reaches Design')
    ctl=Controller(13)
    def rec(a,p):return {'action_id':a,'proposal_id':p,'created_after_round':2,'action':delta(REFERENCE,CATALOG[a]),'expected_configuration':CATALOG[a],'hypothesis':'CPU_SMOKE','hypothesis_status':'unverified','evidence_ids':[]}
    ctl.offer({'recommendations':[rec('a3','p1'),rec('a9','p2')],'lessons':[]})
    chosen=[]
    for i,reward in enumerate([-.2,None,.1,-.1]):
        b=ctl.choose(3+i//2,'CPU_SMOKE:test'+str(i));chosen.append(b['action_id'])
        ctl.observe({**b,'reward':reward,'changed':{'metrics':{'original_antigen_admission':{'admitted':False}}}})
    check(chosen==['a3','a9','a3','a9'],'negative and missing first outcomes preserve interleaved two-test allowance')
    ctl.offer({'recommendations':[rec('a3','p3')],'lessons':[]})
    check(len(ctl.proposals)==2 and ctl.test_counts=={'p1':2,'p2':2},'duplicate action context cannot reset allowance')
    check(all(x['skill_status']=='unverified' for x in ctl.validation()),'two trials never certify Skill')
    restored=Controller.restore(json.loads(json.dumps(ctl.checkpoint())))
    check(restored.choose(5,'CPU_SMOKE:next')==ctl.choose(5,'CPU_SMOKE:next'),'full terminal JSON restores RNG/scheduler')
    for seed,gpu in zip(SEEDS,GPUS):
        for arm in ('common_prefix',*ARMS):
            prefix=arm=='common_prefix';identity=f'h17-s{seed}-common-prefix' if prefix else f'h17-s{seed}-{arm}'
            reg={'target':'PDL1','seed':seed,'comparisons_per_round':2,'model':'deepseek/deepseek-v4-flash',
                 'protocol_schema':'h17-complete-common-prefix-v1','model_completion_limit':100000,'provider_call_limit':36,'per_call_limit':8000,
                 'kind':'common_prefix' if prefix else 'scientific','arm':arm,'rounds':2 if prefix else 10,'identity':identity,
                 'output':str(ROOT/('prefix' if prefix else 'science')/identity),'prefix_output':str(ROOT/'prefix'/f'h17-s{seed}-common-prefix'),
                 'gpu_uuid':gpu,'sources':[]}
            verify(reg)
            for field,bad in [('seed',123),('rounds',11),('model_completion_limit',100001)]:
                try:verify({**reg,field:bad})
                except ValueError:pass
                else:raise AssertionError('old identity or expanded budget accepted')
    check(shape()['max_native_calls']==12+144+27,'183 physical native opportunities; prefix counted once')
    check(shape()['max_physical_refolds']==3*(20+4+3*16),'216 physical refolds; original shared')
    check(not any((ROOT/p).exists() for p in ['science','prefix','launch.claim']),'CPU checks cannot start science')
    result={'status':'passed','count':len(checks),'checks':checks,'synthetic':True,'new_model_calls':0,'new_folds':0}
    (ROOT/'engineering/CPU_CHECKS.json').write_text(json.dumps(result,indent=2))
    print(json.dumps({k:v for k,v in result.items() if k!='checks'}))

if __name__=='__main__':main()
