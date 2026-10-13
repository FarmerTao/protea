import asyncio,copy,json,tempfile
from pathlib import Path
import numpy as np
def check_bank():
    from .bank import SharedBank,digest
    with tempfile.TemporaryDirectory(prefix='h12-CPU-fixture-') as tmp:
        root=Path(tmp);p=root/'artifact.txt';p.write_text('CPU fixture, not result')
        bank=SharedBank(root/'bank',None);calls=[]
        async def good():calls.append(1);return {'structure_path':str(p),'structure_sha256':digest(p)}
        first,reused=asyncio.run(bank.obtain('good',good));assert not reused
        second,reused=asyncio.run(bank.obtain('good',good));assert reused and first==second and len(calls)==1
        p.write_text('changed')
        try:asyncio.run(bank.obtain('good',good))
        except ValueError:pass
        else:raise AssertionError('Changed cached artifact accepted')
        async def bad():calls.append(2);raise RuntimeError('CPU fixture failure')
        assert asyncio.run(bank.obtain('bad',bad))[0]['status']=='failed'
        assert asyncio.run(bank.obtain('bad',bad))[1] and calls.count(2)==1
        (bank.root/'interrupted.claim').write_text('claimed')
        try:asyncio.run(bank.obtain('interrupted',good))
        except RuntimeError:pass
        else:raise AssertionError('Interrupted bank entry restarted')
def check_features():
    from .features import rank_cases,history_for,geometry,similarity
    f={'cdr_identity':.1,'epitope_jaccard':.2,'contact_fraction_similarity':.3,'operation_match':0.,'coverage':1.,'usable':True,'local_score':.1}
    features={'a':f,'b':{**f,'local_score':1.},'c':f,'d':f,'e':f}
    order,e=rank_cases(['a','b','c','d','e'],features);assert order[0]=='b'
    features['e']={**f,'coverage':.5,'usable':False}
    assert rank_cases(['a','b','c','d','e'],features)[0]==['a','b','c','d','e']
    p={'text_order':['a','b','c','d','e'],'local_order':['b','a','c','d','e'],'cases':{x:x+' facts' for x in features},'cards':{x:{'coverage':1} for x in features},'query_card':{'coverage':1}}
    assert history_for(p,'text')['history_text']==history_for(p,'text_cards')['history_text']
    assert history_for(p,'local_text')['history_text']==history_for(p,'local_cards')['history_text']
    assert 'structure_features' not in history_for(p,'local_text')
    assert history_for(p,'local_cards')['structure_features']==history_for(p,'local_cards_dream')['structure_features']
    # Source author chains may be reversed; only explicit labels bind roles.
    import gemmi
    structure=gemmi.Structure();model=gemmi.Model('1')
    for auth,label,name,x in [('B','A','ALA',0.),('A','B','TYR',6.)]:
        ch=gemmi.Chain(auth);res=gemmi.Residue();res.name=name;res.seqid=gemmi.SeqId(1,' ');res.subchain=label;res.label_seq=3
        atom=gemmi.Atom();atom.name='CA';atom.element=gemmi.Element('C');atom.pos=gemmi.Position(x,0,0)
        res.add_atom(atom);ch.add_residue(res);model.add_chain(ch)
    structure.add_model(model)
    prep={'sequences':{'A':'A','B':'Y'},'roles':{'A':'H'},'source_chain_map':{'A':'A','B':'B'},'mapping':{'A':[{'index':1,'source_label_position':3,'redesign':True}],'B':[{'index':1,'source_label_position':3,'redesign':False}]}}
    with tempfile.TemporaryDirectory(prefix='h12-geometry-CPU-') as tmp:
        path=Path(tmp)/'swapped.cif';path.write_text(structure.make_mmcif_document().as_string())
        g=geometry(path,prep,source_labels=True)
        assert g['sites']==[{'chain':'A','position':1,'contact':True,'min_antigen_ca_distance':6.}]
        assert g['epitope']==[('B',1)]
    zero={**g,'epitope':[],'cdr_bands':[{**g['cdr_bands'][0],'contact_n':0}]}
    assert similarity(g,zero,prep['sequences'],prep['sequences'],prep,'constrained_de_novo_diffusion')['usable']
def check_policy():
    from .policy import select_positions,ALPHABET,Proposal,make_proposal_validator,check_proposal
    prep={'sequences':{'A':'AA','B':'Y'},'mapping':{'A':[{'index':1,'redesign':True},{'index':2,'redesign':True}],'B':[{'index':1,'redesign':False}]}}
    probs=np.zeros((1,3,21));probs[0,:2,ALPHABET.index('A')]=.4;probs[0,:2,ALPHABET.index('S')]=.6;probs[0,2,ALPHABET.index('Y')]=1.
    native={'probs':probs,'S':np.array([[0,0,ALPHABET.index('Y')]]),'mask':np.ones((1,3)),'chain_order':np.array([['A','B']])}
    g={'coverage':1.,'structure_sha256':'CPU_fixture','sites':[{'chain':'A','position':1,'contact':True},{'chain':'A','position':2,'contact':False}]}
    pol={'mode':'plausible_alternative','temperature':.2,'strength':1,'site_scope':'contact_cdr'}
    assert [p['position'] for p in select_positions(pol,prep,prep['sequences'],native,g)[0]]==[1]
    assert [p['position'] for p in select_positions({**pol,'site_scope':'noncontact_cdr'},prep,prep['sequences'],native,g)[0]]==[2]
    assert not select_positions({**pol,'mode':'none'},prep,prep['sequences'],native,g)[0]
    p={'action':'propose','policy':pol,'quality_expectation':{'test_pairs':2,'min_mean_delta':.01,'min_admitted_candidates':1},'hypothesis':'CPU fixture speculative','expected_result':'immutable','contradiction':'lower score','supporting_ids':['known'],'counterexample_ids':[]}
    v=make_proposal_validator(['known'],False);v(Proposal.model_validate(p))
    try:v(Proposal.model_validate({**p,'quality_expectation':{'test_pairs':2,'min_mean_delta':.001,'min_admitted_candidates':1}}))
    except ValueError:pass
    else:raise AssertionError('Quality prediction changed in format repair')
    try:check_proposal({**p,'supporting_ids':['invented']},['known'])
    except ValueError:pass
    else:raise AssertionError('Invented evidence accepted')
    from .run import Trial
    t=Trial.__new__(Trial);t.offered={'version':1,'proposal':p}
    assert t.resolve_policy({**pol,'skill_version':1,'comparison':1})==(pol,1)
    try:t.resolve_policy({**pol,'site_scope':'all_cdr','skill_version':1,'comparison':1})
    except ValueError:pass
    else:raise AssertionError('Different scope consumed as stored policy')
    class FixtureLedger:
        def __init__(self):self.saved=[]
        def put(self,*args):self.saved.append(args)
    with tempfile.TemporaryDirectory(prefix='h12-quality-CPU-') as tmp:
        t.folder=Path(tmp);t.round=2;t.skills=[{'version':1,'proposal':p}];t.active=t.skills[0];t.tested_versions=set();t.ledger=FixtureLedger();t.rows=[]
        for pair in ('fixture1','fixture2'):
            for label,score in [('baseline',.5),('candidate',.4)]:
                t.rows.append({'pair_id':pair,'round':1,'label':label,'evidence_id':pair+label,'status':'completed','skill_version':1 if label=='candidate' else None,'metrics':{'antigen_binder_pair_iptm_mean':score,'original_antigen_admission':{'admitted':True}}})
        t.test_candidates();assert t.active is None and 1 in t.tested_versions
        tests=[v for k,v in t.ledger.saved if k=='policy_test'];assert tests[0]['status']=='refuted'
        assert tests[0]['prediction']==p['quality_expectation']
    from .budget import ModelBudget
    b=ModelBudget(9,2,8);cap=b.reserve(8000);b.consume_error({},cap)
    assert b.completion_tokens==0 and b.conservative_error_tokens==8 and b.reserve(8000)==1
    from .config import validate,ARMS,SEEDS
    r={'arm':'text','target':'PDL1','kind':'h12b-structure-factorial','status':'frozen','rounds':10,'comparisons_per_round':2,'seed':114,'model':'deepseek/deepseek-v4-flash','completion_token_limit':100000,'provider_call_limit':36,'sources':[{'CPU_fixture':True}]}
    for seed in SEEDS:
        for arm in ARMS:validate({**r,'seed':seed,'arm':arm})
    try:validate({**r,'seed':108})
    except AssertionError:pass
    else:raise AssertionError('Old identity allowed')
    # Real controller failure path: preserve completed baseline and adopted ID.
    from unittest.mock import patch
    from types import SimpleNamespace
    with tempfile.TemporaryDirectory(prefix='h12-controller-CPU-') as tmp:
        root=Path(tmp);prep=root/'prep';prep.mkdir();(prep/'input.json').write_text(json.dumps({'pdb_path':'CPU_fixture'}))
        metrics=root/'metrics.json';metrics.write_text(json.dumps({'antigen_binder_pair_iptm_mean':.7,'original_antigen_admission':{'admitted':True}}))
        class FixtureBank:
            async def backbone(self,*args):return {'call_id':'fixture_backbone','structure_sha256':'fixture'},True,{}
            async def baseline(self,*args):return {'call_id':'fixture_baseline','mpnn_input_path':str(prep),'sequences':{'A':'A'}},{'status':'completed','value':{'metrics_path':str(metrics)}},{}
        t=Trial.__new__(Trial);t.run={'comparisons_per_round':2,'seed':111};t.round=1;t.comparisons=0;t.identity='CPU_fixture';t.context_hash='fixture';t.folder=root;t.rows=[];t.ledger=FixtureLedger();t.bank=FixtureBank();t.backend=SimpleNamespace(target='PDL1',artifacts={});t.offered={'version':1,'proposal':p}
        with patch('benchmarks.agent_structure_factorial.features.geometry',side_effect=ValueError('CPU fixture geometry failure')):
            result=asyncio.run(t.compare({**pol,'skill_version':1,'comparison':1}))
        assert result['status']=='failed' and len(t.rows)==2
        assert t.rows[0]['label']=='baseline' and t.rows[0]['status']=='completed'
        assert t.rows[0]['metrics']['antigen_binder_pair_iptm_mean']==.7
        assert t.rows[1]['label']=='candidate' and t.rows[1]['status']=='failed' and t.rows[1]['skill_version']==1
        assert result['exact_pair_facts']['skill_version']==1
