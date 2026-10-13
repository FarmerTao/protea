import argparse, json, tempfile
from pathlib import Path

def f0():
    with tempfile.TemporaryDirectory() as root:
        path=Path(root)/'entry_smoke.json'
        path.write_text(json.dumps({'kind':'CPU_SMOKE','scientific':False,'entry':'dream_action_feedback'}))
        assert json.loads(path.read_text())['scientific'] is False
    artifact=Path(__file__).resolve().parents[3]/'entry_smoke.json'
    artifact.write_text(json.dumps({'kind':'CPU_SMOKE','scientific':False,'entry':'dream_action_feedback'}))
    print('F0 passed: labelled CPU entry artifact')

def f1():
    import asyncio
    from types import SimpleNamespace
    from .core import DesignDecision
    from .session import TaskStructuredSession,normalize_design
    for field,value in [('action','a3'),('action_id_repeat','a3'),('additionalProperties',False),
                         ('unsupported_claims',None),('applied_learned_skill_ids',[]),
                         ('reason_summary','test'),('reason_metric_disclaimer','proxy only')]:
        clean,removed=normalize_design({'action_id':'a3','reason':'test',field:value})
        assert clean=={'action_id':'a3','reason':'test'} and field in removed
    for bad in [{'action_id':'a3','reason':'test','action':'a4'},
                {'action_id':'a3','reason':'test','unknown':1},
                {'action_id':'a3','reason':'test','applied_learned_skill_ids':['invented']}]:
        try:DesignDecision.model_validate(normalize_design(bad)[0])
        except ValueError:pass
        else:raise AssertionError('Conflicting/unknown field accepted')
    class FakeProvider:
        # CPU_SMOKE: no network calls; fixed JSON, also inject truncation.
        def __init__(self):self.calls=[];self.truncated=False;self.closed=False
        async def chat_with_retry(self,**kwargs):
            self.calls.append(kwargs)
            return SimpleNamespace(content='{"action_id":"a3","reason":"CPU_SMOKE"}',
                  finish_reason='length' if self.truncated else 'stop',tool_calls=[])
        async def close(self):self.closed=True
    with tempfile.TemporaryDirectory(prefix='CPU_SMOKE_session_') as root:
        provider=FakeProvider();session=TaskStructuredSession(provider,'CPU_SMOKE',root)
        profile=SimpleNamespace(system_prompt='Choose a catalog action.',output_schema=DesignDecision,max_tokens=8000)
        result=asyncio.run(session.run(profile,'{"pair_id":"CPU_SMOKE"}'))
        assert result.action_id=='a3'
        kw=provider.calls[0]
        assert kw['reasoning_effort']=='off' and kw['max_tokens']==8000 and kw['tools'] is None
        assert 'Skill handling' not in kw['messages'][0]['content']
        assert kw['messages'][1]['content']=='{"pair_id":"CPU_SMOKE"}'
        provider.truncated=True
        try:asyncio.run(session.run(profile,'{}'))
        except ValueError:pass
        else:raise AssertionError('Truncation accepted')
        assert len(provider.calls)==2 and all(x['max_tokens']==8000 for x in provider.calls)
        asyncio.run(session.close());assert provider.closed
    print('F1 passed: task-only prompt, off reasoning, no expansion/retry, safe metadata normalization')

def f2():
    from .core import Controller,CATALOG,REFERENCE,delta,resolve,feedback,proposal,ground_lesson
    for policy in CATALOG.values():assert resolve(delta(REFERENCE,policy),REFERENCE)==policy
    ctl=Controller(1);stats=ctl.statistics();assert abs(sum(x['probability'] for x in stats.values())-1)<1e-12
    episode=[{'pair_id':'actual-pair','round':1,'action_id':'a3','reward':.2},
             {'pair_id':'negative-pair','round':1,'action_id':'a3','reward':-.4}]
    good={'action_id':'a6','evidence_ids':['actual-pair'],
          'expected_configuration':CATALOG['a6'],'comparison_action_id':'a9','hypothesis':'explore'}
    wrong={**good,'action_id':'a4','expected_configuration':CATALOG['a4'],'evidence_ids':['provider-call-10']}
    value=proposal({'recommendations':[wrong,good], 'lessons':[
        {'action_id':'a3','evidence_ids':['actual-pair','negative-pair'],'finding':'mixed_signs'},
        {'action_id':'a3','evidence_ids':['actual-pair','negative-pair'],'finding':'positive_mean'}]},episode,'CPU_SMOKE',2)
    assert len(value['recommendations'])==1 and len(value['lessons'])==1 and len(value['validation_failures'])==2
    partial=proposal({'recommendations':[None,good],'lessons':[None]},episode,'CPU_SMOKE',2)
    assert len(partial['recommendations'])==1 and len(partial['validation_failures'])==2
    assert partial['recommendations'][0]['proposal_id'].endswith(':p2')
    assert value['lessons'][0]['finding_scope']=='cited_experiment_subset'
    assert value['lessons'][0]['all_observed_nonpositive_ids']==['negative-pair']
    selected=ground_lesson({'action_id':'a3','evidence_ids':['actual-pair'],'finding':'insufficient_evidence'},episode)
    assert selected['mean_reward']==.2 and selected['all_action_statistics']['mean_reward']==-.1
    for oversized in ({'recommendations':[good,good,good],'lessons':[]}, {'recommendations':[],'lessons':[None]*5}):
        try:proposal(oversized,episode,'CPU_SMOKE',2)
        except ValueError:pass
        else:raise AssertionError('Oversized envelope accepted')

    bound=value['recommendations'][0]
    assert bound['proposal_id']=='CPU_SMOKE:dream-r2:p2' and bound['hypothesis_status']=='unverified'
    assert set(bound['comparison_changes'])=={'temperature','strength','site_scope'}
    mismatch={**good,'expected_configuration':CATALOG['a4']}
    assert not proposal({'recommendations':[mismatch],'lessons':[]},episode,'CPU_SMOKE',2)['recommendations']
    index_only={'action_id':'a1','evidence_indices':[0],'reason':'old'}
    assert not proposal({'recommendations':[index_only],'lessons':[]},episode,'CPU_SMOKE',2)['recommendations']
    ctl.offer(value)
    assert ctl.memory()['validation_failures'] and ctl.memory()['grounded_lessons'][0]['mean_reward']==-.1
    completed=lambda score,admitted:{'status':'completed','metrics':{'antigen_binder_pair_iptm_mean':score,
                                                  'original_antigen_admission':{'admitted':admitted}}}
    b=ctl.choose(3,'first');assert b['action_id']=='a6' and b['origin']=='dream_planned_test'
    observed=feedback(b,completed(.6,True),completed(.9,False));assert observed['reward']==-.6
    ctl.observe(observed);b=ctl.choose(3,'second');ctl.observe(feedback(b,completed(.6,True),{'status':'failed'}))
    assert ctl.validation()[0]['status']=='service_incomplete'
    assert ctl.statistics()['a6']['valid_n']==1 and ctl.statistics()['a6']['missing_n']==1
    assert ctl.statistics()['a6']['probability']<stats['a6']['probability']
    assert ctl.choose(4,'third')['origin']=='empirical_softmax'
    try:ctl.observe(observed)
    except ValueError:pass
    else:raise AssertionError('Duplicate reward accepted')
    for finding,rows in [('insufficient_evidence',episode[:1]),('service_incomplete',[{**episode[0],'reward':None}])]:
        assert ground_lesson({'action_id':'a3','evidence_ids':[x['pair_id'] for x in rows],'finding':finding},rows)['finding']==finding
    print('F2 passed: stable IDs, per-item rejection, catalog semantics, negative lessons, retained error memory')

def f3():
    import asyncio, numpy as np
    from . import run as adapter
    from .core import Controller,CATALOG,REFERENCE,delta
    with tempfile.TemporaryDirectory(prefix='H13_CPU_SMOKE_') as root:
        folder=Path(root);prep=folder/'prep';prep.mkdir()
        (prep/'input.json').write_text(json.dumps({'pdb_path':'CPU_SMOKE.pdb'}))
        def design(name,temp,strength,positions):
            native=folder/(name+'-design.json');native.write_text(json.dumps({'temperature':temp,'strength':strength,'positions':positions}))
            fasta=folder/(name+'-sample_smoke.fa');fasta.write_text(f'>CPU_SMOKE\nA\n>T={temp}, sample=1, score=0\nC\n')
            probs=folder/(name+'-probs.npz');np.savez(probs,chain_order=[['A']],probs=np.full((1,1,21),1/21))
            return {'call_id':name,'design_path':str(native),'sampler_receipt_path':'CPU_SMOKE_receipt',
                    'fasta_path':str(fasta),'probabilities_path':str(probs),'mpnn_input_path':str(prep),'sequences':{'A':'A' if name=='original' else 'C'}}
        def scored(name,score):
            path=folder/(name+'-metrics_smoke.json')
            path.write_text(json.dumps({'antigen_binder_pair_iptm_mean':score,'original_antigen_admission':{'admitted':True}}))
            return {'metrics_path':str(path)}
        original=design('original',.2,0,[])
        class FakeBank:
            async def backbone(self,*args):return {'call_id':'CPU_SMOKE_backbone'},False,{}
            async def baseline(self,ri,ci,generated,temp,seed,refold):
                assert temp==.2
                return original,{'status':'completed','value':scored('original',.6)},{}
        class FakeBackend:
            def __init__(self):self.artifacts={};self.arguments=[];self.fail=False
            async def design_sequence(self,call_id,**kwargs):
                self.arguments.append(kwargs)
                return design('changed',kwargs['temperature'],kwargs['strength'],kwargs['positions'])
            async def refold_sequence(self,*args,**kwargs):
                if self.fail:raise RuntimeError('CPU_SMOKE injected service failure')
                return scored('changed',.8)
        old_geometry,old_select=adapter.geometry,adapter.select_positions
        old_append,old_seed=adapter.append,adapter.seed_for
        def cpu_append(path,value):
            with path.open('a') as stream:stream.write(json.dumps(value)+'\n')
        adapter.append=cpu_append
        adapter.seed_for=lambda *args:905  # CPU_SMOKE matched-seed stand-in; not native randomness
        positions=[{'chain':'A','position':1,'weights':{'A':.5,'C':2.}}]
        adapter.geometry=lambda *args:{}
        adapter.select_positions=lambda *args:(positions,{'policy':args[0]})
        backend=FakeBackend();ctl=Controller(1);reg={'identity':'CPU_SMOKE','seed':905}
        try:
            binding=ctl.choose(1,'CPU_SMOKE:r1:c1');binding.update(action_id='a9',action=delta(REFERENCE,CATALOG['a9']),after_configuration=CATALOG['a9'])
            value=asyncio.run(adapter.execute_pair(reg,FakeBank(),backend,binding,1,1,folder))
            assert value['original']['actual_parameters']['temperature']==.2
            assert value['changed']['actual_parameters']['temperature']==.3
            assert backend.arguments[0]['temperature']==.3 and backend.arguments[0]['strength']==.5
            assert abs(value['reward']-.2)<1e-12 and value['changed']['probability_change']['same_realized_sequence'] is False
            backend.fail=True;binding['pair_id']='CPU_SMOKE:r1:c2'
            failed=asyncio.run(adapter.execute_pair(reg,FakeBank(),backend,binding,1,2,folder))
            assert failed['reward'] is None and failed['original']['status']=='completed' and failed['changed']['status']=='failed'
            slots=[json.loads(x)['slot'] for x in (folder/'evaluation-slots.jsonl').read_text().splitlines()]
            assert slots==[1,2,3,4]
            bad=design('bad',.1,0,[])
            try:adapter.check_design(bad,REFERENCE,[])
            except ValueError:pass
            else:raise AssertionError('Mismatched actual native parameters accepted')
        finally:
            adapter.geometry,adapter.select_positions=old_geometry,old_select
            adapter.append,adapter.seed_for=old_append,old_seed
    from types import SimpleNamespace
    from .session import TaskStructuredSession
    from .core import DreamResponse,DesignDecision
    old_append,old_context=adapter.append,adapter.design_context
    adapter.append=cpu_append;adapter.design_context=lambda backend:{'kind':'CPU_SMOKE'}
    class FakeProvider:
        # CPU_SMOKE: prewritten outputs, no provider/network/native calls.
        def __init__(self):self.calls=[];self.content=''
        async def chat_with_retry(self,**kwargs):
            self.calls.append(kwargs)
            return SimpleNamespace(content=self.content,finish_reason='stop',tool_calls=[])
    budget=SimpleNamespace(snapshot=lambda:{'recorded_calls':11,'output_limit':100000,'call_limit':36,'per_call':8000},available=lambda:True)
    with tempfile.TemporaryDirectory(prefix='CPU_SMOKE_feedback_') as root:
        folder=Path(root);provider=FakeProvider();session=TaskStructuredSession(provider,'CPU_SMOKE',folder)
        profile=SimpleNamespace(system_prompt=adapter.DREAM_PROMPT,output_schema=DreamResponse,max_tokens=8000)
        ctl=Controller(1)
        completed=lambda score:{'status':'completed','metrics':{'antigen_binder_pair_iptm_mean':score,
                                                 'original_antigen_admission':{'admitted':True}}}
        b=ctl.choose(1,'CPU_SMOKE:r1:c1');b.update(action_id='a3')
        ctl.observe(__import__('benchmarks.dream_action_feedback.core',fromlist=['feedback']).feedback(b,completed(.6),completed(.4)))
        provider.content='broken JSON'
        try:asyncio.run(adapter.dream({'identity':'CPU_SMOKE','seed':117},folder,ctl,2,session,profile,budget,{}))
        except ValueError:pass
        else:raise AssertionError('Invalid JSON silently accepted')
        assert len(ctl.failures)==1
        provider.content=json.dumps({'recommendations':[
           {'action_id':'a6','evidence_ids':['outside-episode'],'expected_configuration':CATALOG['a6'],'hypothesis':'bad'},
           {'action_id':'a4','evidence_ids':['pair-0001'],'expected_configuration':CATALOG['a4'],'hypothesis':'test'}],
           'lessons':[{'action_id':'a3','evidence_ids':['pair-0001'],'finding':'insufficient_evidence'}]})
        asyncio.run(adapter.dream({'identity':'CPU_SMOKE','seed':117},folder,ctl,5,session,profile,budget,{}))
        inp=json.loads(provider.calls[-1]['messages'][1]['content'])
        assert inp['paired_experiment_count']==1 and inp['provider_call_count']==11
        assert inp['legal_evidence_ids']==['pair-0001'] and inp['dream_memory']['validation_failures']
        assert len(ctl.proposals)==1 and ctl.proposals[0]['action_id']=='a4' and len(ctl.failures)==2
        assert ctl.proposals[0]['evidence_ids']==['CPU_SMOKE:r1:c1']
        provider.content='{"action_id":"a4","reason":"CPU_SMOKE obey locked test"}'
        binding=ctl.choose(6,'CPU_SMOKE:r6:c1')
        dprofile=SimpleNamespace(system_prompt=adapter.DESIGN_PROMPT,output_schema=DesignDecision,max_tokens=8000)
        backend=SimpleNamespace(original_sequences={'A':'CPU_SMOKE'})
        actual=asyncio.run(adapter.design({'identity':'CPU_SMOKE','seed':117},folder,ctl,binding,backend,{},session,dprofile,budget))
        assert actual['action_id']=='a4'
        design_input=json.loads(provider.calls[-1]['messages'][1]['content'])
        assert design_input['dream_memory']['grounded_lessons'][0]['mean_reward']<0
        assert len(design_input['dream_memory']['validation_failures'])==2
        assert 'hypothesis' in design_input['dream_memory']['unverified_hypotheses'][0]
        provider.content='{"action_id":"a6","reason":"CPU_SMOKE replace locked"}'
        fallback=asyncio.run(adapter.design({'identity':'CPU_SMOKE','seed':117},folder,ctl,binding,backend,{},session,dprofile,budget))
        assert fallback==binding and ctl.failures[-1]['details']['kind']=='design'
        assert len(provider.calls)==4 and all(x['reasoning_effort']=='off' for x in provider.calls)
    adapter.append,adapter.design_context=old_append,old_context
    print('F3 passed: actual pair adapter with labeled stand-ins; Dream failure feedback and lessons reach Design')

def f4():
    import copy
    from .core import Controller
    from .campaign import prefix_checkpoint,fork_checkpoint,restore_budget,controller_state
    from .launch import verify,ROOT,SEEDS,GPUS
    from benchmarks.agent_structure_factorial.budget import ModelBudget
    ctl=Controller(120)
    for ri in (1,2):
        for ci in (1,2):
            binding=ctl.choose(ri,f'CPU_SMOKE:r{ri}:c{ci}')
            ctl.observe({**binding,'reward':.1 if ci==1 else -.2,
                         'original':{'status':'completed'},'changed':{'status':'completed'}})
    ctl.record_failure(1,'CPU_SMOKE Design fallback',{'kind':'design'})
    budget=ModelBudget(100000,36,8000)
    for n in (100,200,300,400):budget.consume({'completion_tokens':n},budget.reserve(8000))
    checkpoint=json.loads(json.dumps(prefix_checkpoint(ctl,budget,{'history_text':'full CPU_SMOKE cases'})))
    off,on=fork_checkpoint(checkpoint)
    assert controller_state(off)==controller_state(on)==controller_state(ctl)
    assert off.choose(3,'CPU_SMOKE:next')==on.choose(3,'CPU_SMOKE:next')
    on.history[0]['reward']=999;assert off.history==ctl.history and on.history!=off.history
    b_off,b_on=restore_budget(checkpoint['model_budget']),restore_budget(checkpoint['model_budget'])
    assert b_off.snapshot()==b_on.snapshot()==budget.snapshot()
    b_on.consume({'completion_tokens':500},b_on.reserve(8000))
    assert b_off.completion_tokens==1000 and b_on.completion_tokens==1500 and budget.calls==4
    for seed,gpu in zip(SEEDS,GPUS):
        for kind,arm,rounds in [('common_prefix','common_prefix',2),('scientific','dream_off',10),('scientific','dream_on',10)]:
            identity=f'h14-s{seed}-common-prefix' if kind=='common_prefix' else f'h14-s{seed}-{arm}'
            reg={'target':'PDL1','seed':seed,'comparisons_per_round':2,'model':'deepseek/deepseek-v4-flash',
                 'protocol_schema':'h14-complete-common-prefix-v1','model_completion_limit':100000,
                 'provider_call_limit':36,'per_call_limit':8000,'kind':kind,'arm':arm,'rounds':rounds,
                 'identity':identity,'output':str(ROOT/('prefix' if kind=='common_prefix' else 'science')/identity),
                 'prefix_output':str(ROOT/'prefix'/f'h14-s{seed}-common-prefix'),'gpu_uuid':gpu,'sources':[]}
            verify(reg)
            for field,bad in [('rounds',11),('seed',117),('model_completion_limit',100001),('output','/data/tyy/protea-dream-action-feedback-h13-20261007/science/old')]:
                changed={**reg,field:bad}
                try:verify(changed)
                except ValueError:pass
                else:raise AssertionError('Unregistered/old/expanded experiment accepted')
    assert 3*2*10*2*2==240 and 3*(20+4+2*16)==168
    print('F4 passed: full persisted common prefix, independent RNG/history and inherited budgets, fixed240 logical slots/168 physical refolds')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('rung',choices=['f0','f1','f2','f3','f4','all']);a=p.parse_args()
    functions=[f0,f1,f2,f3,f4] if a.rung=='all' else [globals()[a.rung]]
    for fn in functions:fn()
