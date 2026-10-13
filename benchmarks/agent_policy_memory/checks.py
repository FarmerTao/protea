"""Deterministic engineering checks. Fixtures are never scientific outputs."""
import argparse,json
from pathlib import Path
from protein_memory.memory.sampling_policy import SamplingPolicy,Proposal,check_proposal

def spine():
    value=SamplingPolicy(mode='plausible_alternative',temperature=.2,strength=.5).model_dump()
    root=Path('/data/tyy/dev/protein_memory/experiments/h11-policy-memory/engineering')
    root.mkdir(parents=True,exist_ok=True)
    (root/'schema_smoke.json').write_text(json.dumps({'engineering_excluded':True,'schema':value,'scientific_results':None}))
    assert (root/'schema_smoke.json').is_file()
    print('F0 schema entry-to-artifact passed; no simulated scientific scores')

def selector():
    import numpy as np
    from protein_memory.memory.sampling_policy import select_positions,ALPHABET
    prep={'sequences':{'A':'AY','B':'G'},'mapping':{'A':[{'index':1,'redesign':True},{'index':2,'redesign':False}],'B':[{'index':1,'redesign':False}]}}
    probs=np.zeros((1,3,21));probs[0,0,ALPHABET.index('G')]=1
    probs[0,1,ALPHABET.index('A')]=.6;probs[0,1,ALPHABET.index('S')]=.4;probs[0,1,ALPHABET.index('Y')]=1e-24
    probs[0,2,ALPHABET.index('Y')]=1
    native={'chain_order':np.array([['B','A']]),'probs':probs,'S':np.array([[ALPHABET.index('G'),ALPHABET.index('A'),ALPHABET.index('Y')]]),'mask':np.array([[0,1,0]])}
    policy={'mode':'plausible_alternative','temperature':.2,'strength':1}
    positions,receipt=select_positions(policy,prep,prep['sequences'],native)
    assert positions==[{'chain':'A','position':1,'weights':{'A':.5,'S':2.}}]
    assert receipt['selected'][0]['estimated_alternative_probability']>.7
    assert not select_positions({**policy,'mode':'none'},prep,prep['sequences'],native)[0]
    assert not select_positions({**policy,'strength':0},prep,prep['sequences'],native)[0]
    probs[0,1,:]=0;probs[0,1,ALPHABET.index('A')]=1
    assert not select_positions(policy,prep,prep['sequences'],native)[0]
    print('F1 actual chain-order, rare-AA avoidance, fixed-region and no-bias checks passed')

def controller():
    from .budget import ModelBudget,BudgetExceeded,ProviderUsageError
    from protein_memory.memory.sampling_policy import pair_facts,retrieval_reference
    from .run import Trial
    policy={'mode':'plausible_alternative','temperature':.2,'strength':1}
    t=Trial.__new__(Trial);t.offered={'version':1,'proposal':{'policy':policy}}
    assert t.resolve_policy({**policy,'skill_version':1})==(policy,1)
    for bad in ({**policy,'temperature':.3,'skill_version':1},{**policy,'skill_version':2},{**policy,'strength':True,'skill_version':None}):
        try:t.resolve_policy(bad)
        except ValueError:pass
        else:raise AssertionError('Incorrect policy accepted')
    p={'action':'propose','policy':policy,'hypothesis':'speculative','expected_result':'immutable draw test',
       'contradiction':'no change','supporting_ids':['known'],'counterexample_ids':[]}
    assert check_proposal(p,['known'])['expected_result']=='immutable draw test'
    from protein_memory.memory.sampling_policy import make_proposal_validator
    v=make_proposal_validator(['known'],False)
    invalid={**p,'supporting_ids':['unknown']}
    try:v(Proposal.model_validate(invalid))
    except ValueError:pass
    else:raise AssertionError('Invalid ID accepted')
    v(Proposal.model_validate(p))
    for change in ({'expected_result':'new prediction'},{'hypothesis':'new scientific hypothesis'},{'contradiction':'relaxed test'}):
        try:v(Proposal.model_validate({**p,**change}))
        except ValueError:pass
        else:raise AssertionError('Scientific decision changed during correction')
    locked=make_proposal_validator(['known'],False,{**p,'action':'hold','policy':None})
    try:locked(Proposal.model_validate(p))
    except ValueError:pass
    else:raise AssertionError('Engineering hold converted to propose')
    try:check_proposal(p,[])
    except ValueError:pass
    else:raise AssertionError('Invented evidence accepted')
    rows=[{'pair_id':'engineering_fixture','evidence_id':'b','round':1,'label':'baseline','status':'completed','design':{'sequences':{'A':'AS'}}},
          {'pair_id':'engineering_fixture','evidence_id':'c','round':1,'label':'candidate','status':'completed','design':{'sequences':{'A':'AH'}}}]
    assert pair_facts(rows)[0]['actual_sequence_changes']==[{'chain':'A','position':2,'from':'S','to':'H'}]
    b=ModelBudget(9,2,8);assert b.reserve(100)==8;b.consume({'completion_tokens':7},8)
    assert b.reserve(100)==2;b.consume({'completion_tokens':2},2)
    try:b.reserve(1)
    except BudgetExceeded:pass
    else:raise AssertionError('Over-budget provider call accepted')
    b=ModelBudget();cap=b.reserve(8000)
    try:b.consume({},cap)
    except ProviderUsageError:pass
    else:raise AssertionError('Missing usage assumed zero')
    assert b.blocked and not b.available()
    b=ModelBudget(8,1,8);cap=b.reserve(8);b.consume({'completion_tokens':8},cap)
    assert not b.available()
    b=ModelBudget(9,2,8);cap=b.reserve(8);b.consume_error({},cap)
    assert b.completion_tokens==0 and b.conservative_error_tokens==8 and b.reserve(8)==1
    print('F2 exact optional policy, unknown evidence, factual substitutions, and shared budget checks passed')

def registration():
    from .guard import validate_registration
    r={'arm':'typed_dream','target':'PDL1','kind':'h11-policy-memory-pilot','status':'frozen',
       'rounds':10,'comparisons_per_round':2,'seed':108,'model':'deepseek/deepseek-v4-flash',
       'completion_token_limit':100000,'provider_call_limit':36,'sources':[{'engineering_fixture':True}]}
    for seed in (108,109,110):
        for arm in ('strong_text','typed_memory','typed_dream'):validate_registration({**r,'seed':seed,'arm':arm},False)
    for bad in ({**r,'seed':107},{**r,'arm':'full_protein'},{**r,'completion_token_limit':999999},{**r,'rounds':11}):
        try:validate_registration(bad,False)
        except ValueError:pass
        else:raise AssertionError('Nonregistered science accepted')
    import tempfile
    from .schedule import seal_unstarted
    root=Path('/data/tyy/dev/protein_memory/experiments/h11-policy-memory/engineering')
    with tempfile.TemporaryDirectory(prefix='guard-fixture-',dir=root) as tmp:
        out=Path(tmp)/'engineering_guard_smoke'
        r={**r,'identity':'engineering_guard_fixture','output':str(out)}
        seal_unstarted(r,9)
        rows=[json.loads(x) for x in (out/'evaluation-slots.jsonl').read_text().splitlines()]
        assert len(rows)==40 and len({x['slot'] for x in rows})==40
        assert all(x['status']=='not_attempted' for x in rows)
        assert json.loads((out/'run-status.json').read_text())['failure_stage']=='guard_before_worker'
        seal_unstarted(r,0)
        assert len((out/'evaluation-slots.jsonl').read_text().splitlines())==40
    print('F3 three arms / three seeds / fixed ceilings and pre-worker failure sealing passed')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('stage');a=p.parse_args()
    spine()
    if a.stage!='spine':selector()
    if a.stage not in ('spine','selector'):controller()
    if a.stage=='registration':registration()
    if a.stage not in ('spine','selector','controller','registration'):raise ValueError('Unknown check stage')
