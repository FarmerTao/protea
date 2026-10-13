"""Context API contracts using synthetic artifacts; not scientific validation."""
from pathlib import Path
import copy
import json
from datetime import datetime, timezone
import pytest
from test_procedural_dream import setup as setup
from protein_memory.memory.conditioning import context_id
from protein_memory.memory.context_dream import OPERATION, ContextAdapter, sha, validate_episode

def fixture(tmp_path):
    def artifact(name, data):
        p=tmp_path/name;p.write_text(json.dumps(data))
        return dict(path=str(p),sha256=sha(p.read_bytes()))
    source=artifact('source.json', {'fixed':'AA'})
    c=dict(schema_version=1,mode='constrained_generation',target='T',evaluation_protocol='test-eval',experimental_conditions={},fixed_regions=[dict(chain='H',positions=[1,2],sequence='AA',backbone_reference=source['sha256'])],redesign_regions=[dict(chain='H',positions=[3,4])],interface_constraints={},initial_state=None,parent=None,consumed_inputs=[dict(id='framework',role='fixed_constraint',sha256=source['sha256'])])
    p=dict(schema_version=2,operation=OPERATION,evaluation_protocol='test-eval',allowed_parameters={'temperature':[.1,.2]},samples_per_batch=2,artifact_roots=[str(tmp_path)])
    e=dict(attempt_id='a',context=c,operation=OPERATION,parameters={'temperature':.1},requested_count=2,slots=[dict(slot_id='1',status='completed',quality_pass=True,score=.8),dict(slot_id='2',status='failed',quality_pass=False,score=None)])
    outputs={k:artifact(k+'.json',{'synthetic':k}) for k in ['design','evaluation','evaluation_request']}
    r=dict(batch=copy.deepcopy(e),consumed_inputs=[dict(source,id='framework',role='fixed_constraint')],sample_artifacts={'1':outputs})
    e['receipt']=artifact('receipt.json',r)
    return p,e

def test_batch_receipt_and_mixed_evidence(tmp_path):
    p,e=fixture(tmp_path);r=validate_episode(e,p)
    assert r['classification']=='mixed'
    assert r['summary']['quality_yield_per_requested']==.5
    assert r['summary']['quality_rate_per_completed']==1
    assert 'parent_sha256' not in r
    assert ContextAdapter().reuse_metadata([r])=={'applicable_context_ids':[context_id(e['context'])]}
    for change in [dict(requested_count=1),dict(parameters={'temperature':.3}),dict(operation='shell')]:
        with pytest.raises(ValueError):validate_episode({**e,**change},p)
    bad=copy.deepcopy(e);bad['slots'][1]['status']='completed'
    with pytest.raises(ValueError):validate_episode(bad,p)
    (tmp_path/'design.json').write_text('modified')
    with pytest.raises(ValueError):validate_episode(e,p)

def test_context_official_lifecycle(setup,tmp_path,monkeypatch):
    m,*_=setup;p,e=fixture(tmp_path)
    a=m.evolve('observe_context',task_id='context',target='T',conditions={},protocol=p,episode=e)
    assert m.evolve('observe_context',task_id='context',target='T',conditions={},protocol=p,episode=e)['id']==a['id']
    with pytest.raises(ValueError):m.evolve('observe_context',task_id='context',target='wrong',conditions={},protocol=p,episode=e)
    e2=copy.deepcopy(e);e2['attempt_id']='b';e2['parameters']['temperature']=.2
    rp=tmp_path/'receipt2.json';receipt=json.loads(Path(e['receipt']['path']).read_text())
    receipt['batch']={k:e2[k] for k in ('attempt_id','context','operation','parameters','requested_count','slots')}
    rp.write_text(json.dumps(receipt));e2['receipt']={'path':str(rp),'sha256':sha(rp.read_bytes())}
    b=m.evolve('observe_context',task_id='context',target='T',conditions={},protocol=p,episode=e2)
    def generator(payload):
        return dict(action='revise',title='Inspect failed batches',when_to_use=['Matching conditions.'],steps=['Inspect failure stages before choosing permitted settings.'],preserve=['Keep evaluation fixed.'],stop_or_revise=['Stop if the cause is unknown.'],limitations=['Unvalidated; synthetic test.'],scope='exact_contexts',supporting_ids=[],counterexample_ids=[a['id'],b['id']],inconclusive_ids=[],considered_evidence_ids=[a['id'],b['id']],operation_ids=[OPERATION],reason='Engineering fixture.'),dict(model='mock')
    m.evolution.procedure_generator=generator
    import protein_memory.memory.semantic_decisions as sd
    def audit(engine,point,state,questions):
        choices={'dream_review_worthiness':'review','dream_method_relation':'new_method','dream_skill_publication':'publish','dream_method_applicability':'applicable'}
        return dict(provider='laya',context_complete=True,answers={k:dict(type='choice',choice=choices.get(point,next(iter(q['criteria']))),confidence=.9) for k,q in questions.items()})
    monkeypatch.setattr(sd,'_audit',audit)
    out=m.evolve('dream',task_id='context',child_ids=[a['id'],b['id']],as_of=datetime.now(timezone.utc).isoformat(),algorithm='procedure-v7')
    assert out['status']=='completed',out
    assert len(out['skills'])==1,out
    kw=dict(task_id='context',protocol_hash=a['metadata']['context_evolution']['protocol_hash'],context=e['context'],conditions={},parameters={'temperature':.1})
    advice=m.evolve('context_procedural_advice',**kw)
    assert len(advice['items'])==1,advice
    assert advice['items'][0]['reuse_status']=='observed_context_and_parameters'
    c=copy.deepcopy(e['context']);c['redesign_regions'][0]['positions']=[3]
    assert not m.evolve('context_procedural_advice',**{**kw,'context':c})['items']
    assert not m.evolve('context_procedural_advice',**{**kw,'task_id':'other'})['items']
    for field,value in [('target','other'),('evaluation_protocol','other')]:
        wrong=copy.deepcopy(e['context']);wrong[field]=value
        assert not m.evolve('context_procedural_advice',**{**kw,'context':wrong})['items']
    assert not m.evolve('context_procedural_advice',**{**kw,'conditions':{'temperature':99}})['items']
    assert not m.evolve('context_procedural_advice',**{**kw,'parameters':{'temperature':.9}})['items']

