import copy
import pytest
from protein_memory.memory.conditioning import validate_context, context_id, compare_contexts, summarize_batch


def context():
    return dict(schema_version=1, mode='constrained_generation', target='PDL1', evaluation_protocol='complex-v1', experimental_conditions={},
                fixed_regions=[dict(chain='H', positions=[1,2], sequence='AC', backbone_reference='a'*64)],
                redesign_regions=[dict(chain='H',positions=[3,4])], interface_constraints={'antigen':'A'},
                initial_state=None,parent=None,consumed_inputs=[dict(id='framework',role='fixed_constraint',sha256='b'*64)])


def test_same_conditions_no_genealogy():
    a=context();b=copy.deepcopy(a);b['consumed_inputs'][0]['id']='another_source'
    assert context_id(a)==context_id(b)
    assert compare_contexts(a,b)==dict(comparable=True,differences=[],efficacy_established=False)


def test_masks_and_fixed_geometry_distinguish_context():
    a=context();b=context();b['fixed_regions'][0]['backbone_reference']='c'*64
    assert not compare_contexts(a,b)['comparable']
    b=context();b['redesign_regions'][0]['positions']=[4]
    assert context_id(a)!=context_id(b)


def test_no_fabricated_parent():
    a=context();a['parent']={'input_id':'framework','sha256':'b'*64}
    with pytest.raises(ValueError):validate_context(a)


def test_partial_requires_true_initial_state_and_noise():
    a=context();a['mode']='partial_diffusion'
    with pytest.raises(ValueError):validate_context(a)
    a['consumed_inputs'].append(dict(id='previous',role='initial_structure',sha256='c'*64))
    a['initial_state']=dict(input_id='previous',kind='structure',sha256='c'*64,noise_level=10)
    a['parent']=dict(input_id='previous',sha256='c'*64)
    assert validate_context(a)['parent']
    b=copy.deepcopy(a);b['initial_state']['noise_level']=20
    assert context_id(a)!=context_id(b)


def test_sequence_edit_has_optional_lineage_and_required_sequence_input():
    a=context();a['mode']='sequence_edit';a['consumed_inputs'].append(dict(id='p',role='sequence',sha256='d'*64))
    a['initial_state']=dict(input_id='p',kind='sequence',sha256='d'*64,noise_level=None)
    assert validate_context(a)['parent'] is None


def test_overlap_rejected():
    a=context();a['redesign_regions'][0]['positions']=[2,3]
    with pytest.raises(ValueError):validate_context(a)


def test_failed_and_unattempted_denominators():
    rows=[dict(slot_id='1',status='completed',quality_pass=True,score=.8),dict(slot_id='2',status='failed',quality_pass=False),dict(slot_id='3',status='not_attempted')]
    s=summarize_batch(context(),'cdr_design',{'temperature':.1},rows,3)
    assert s['quality_yield_per_requested']==1/3 and s['quality_rate_per_completed']==1
    assert s['score_sample_variance_completed'] is None
    with pytest.raises(ValueError):summarize_batch(context(),'cdr_design',{},rows,4)


def test_variance_and_different_parameter_batches():
    rows=[dict(slot_id='1',status='completed',quality_pass=True,score=1),dict(slot_id='2',status='completed',quality_pass=False,score=3)]
    a=summarize_batch(context(),'cdr_design',{'temperature':.1},rows,2)
    b=summarize_batch(context(),'cdr_design',{'temperature':.2},rows,2)
    assert a['score_mean_completed']==2 and a['score_sample_variance_completed']==2
    assert a['batch_key']!=b['batch_key']


def test_experimental_conditions_not_interchangeable():
    a=context();b=context();b["experimental_conditions"]={"assay":"different"}
    assert not compare_contexts(a,b)["comparable"]
