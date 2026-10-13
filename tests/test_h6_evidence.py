import json
from types import SimpleNamespace

import pytest

from protein_memory.memory.experience_packets_h6 import review_packets
from protein_memory.memory.conditioning import context_id, summarize_batch
from protein_memory.memory.context_dream_h6 import ContextAdapter, validate_episode
from benchmarks.antibody_panel_h6.panel_agent_h6 import PanelTools, observe_receipt
from benchmarks.antibody_panel_h6.protocol import evidence_protocol


def context(target='X'):
    return dict(schema_version=1, mode='de_novo', target=target,
        evaluation_protocol='test', experimental_conditions={}, fixed_regions=[],
        redesign_regions=[], interface_constraints={}, initial_state=None,
        parent=None, consumed_inputs=[])


def row(i, status='completed', score=.7, target='X', step=350):
    c=context(target);params=dict(operation='diffusion_cdr_generation',parameters_present=True,sampling_steps=step,mpnn_temperature=.1)
    slots=[dict(slot_id='1',status=status,score=score if status=='completed' else None,quality_pass=status=='completed')]
    return dict(attempt_id=str(i),context=c,context_id=context_id(c),parameters=params,
        operation='context_conditioned_design_batch',slots=slots,requested_count=1,
        summary=summarize_batch(c,'context_conditioned_design_batch',params,slots,1),classification='supported' if status=='completed' else 'adverse')


def test_null_lineage_and_cross_context_sites():
    assert [[x['case'] for x in p] for p in review_packets([{'case':1},{'case':2}])]==[[1],[2]]
    assert len(review_packets([dict(case=1,context_id='a',position=3),dict(case=2,context_id='b',position=3)]))==2


def test_distribution_failure_denominator_and_variance():
    f=ContextAdapter().facts([row(1,score=.4),row(2,score=.8),row(3,'failed')])
    s=f[0]['parameter_distribution']
    assert s['requested']==3 and s['quality_pass']==2 and s['failed']==1
    assert s['quality_yield_per_requested']==pytest.approx(2/3)
    assert s['score_sample_variance_completed']==pytest.approx(.08)
    assert s['member_cases']==[1,2,3]


def test_no_cross_context_or_parameter_pooling():
    f=ContextAdapter().facts([row(1),row(2,target='Y'),row(3,step=500)])
    assert all(x['parameter_distribution']['requested']==1 for x in f)
    assert f[0]['comparison_group']==f[2]['comparison_group']!=f[1]['comparison_group']
    assert 'parent' not in f[0]


def test_duplicate_not_replication():
    with pytest.raises(ValueError,match='Duplicate'):
        ContextAdapter().facts([row(1),row(1)])


@pytest.mark.parametrize('paradigm',['diffusion_cdr_generation','llm_cdr_edit'])
def test_unattempted_round_receipt_reaches_service(tmp_path,paradigm):
    source=tmp_path/'source.cif';source.write_text('engineering input only')
    backend=SimpleNamespace(cropped_path=source,history_prep={},original_sequences={'H':'AAAA','A':'CCCC'},
        cdr_positions={'H':{2}},target='X',pdb='fixture',binder_chains={'H'})
    protocol=evidence_protocol(backend,paradigm,[str(tmp_path)])
    memory=SimpleNamespace(identity='isolated-test',protocol=protocol)
    output=tmp_path/'agent';output.mkdir()
    tools=PanelTools(backend,memory,output,paradigm,'isolated-test',1)
    tools.round=1;tools.selected_input='source' if paradigm=='llm_cdr_edit' else None
    tools.close_round()
    assert len(tools.slots)==4
    for slot in tools.slots:
        episode=observe_receipt(output,backend,memory,slot,{})
        actual=validate_episode(episode,protocol)
        assert actual['summary']['not_attempted']==1
        assert actual['parameters']['parameters_present'] is False
        assert actual['classification']=='inconclusive'


def test_invalid_failed_edit_is_retained_without_asserting_registered_action():
    from benchmarks.antibody_panel_h6.typed_parameters import bind_slot_parameters
    params=bind_slot_parameters('llm_cdr_edit',dict(operation='llm_cdr_edit',status='failed',parameters=dict(chain='H',position=2,amino_acid='Z')),
                               dict(chain=['H'],position=[2],amino_acid=['A']))
    assert params['parameters_present'] is False
    assert params['amino_acid'] is None


@pytest.mark.parametrize('paradigm',['diffusion_cdr_generation','llm_cdr_edit'])
def test_completed_tool_artifact_binding_and_sequence_lineage(tmp_path,paradigm):
    source=tmp_path/'source.cif';source.write_text('hashed engineering fixture')
    parent=tmp_path/'parent.json';parent.write_text(json.dumps({'H':'AAAA','A':'CCCC'}))
    design=tmp_path/'design.json';design.write_text(json.dumps(dict(sequences={'H':'AYAA','A':'CCCC'},
        edit=dict(chain='H',position=2,**{'from':'A','to':'Y'}),backbone_id='bb',temperature=.1)))
    structure=tmp_path/'prediction.cif';structure.write_text('hashed output fixture')
    request=tmp_path/'request.json';request.write_text('{}')
    backend=SimpleNamespace(cropped_path=source,history_prep={},original_sequences={'H':'AAAA','A':'CCCC'},
        cdr_positions={'H':{2}},target='X',pdb='fixture',binder_chains={'H'},artifacts={'bb':{'parameters':{'sampling_steps':350}}})
    protocol=evidence_protocol(backend,paradigm,[str(tmp_path)])
    memory=SimpleNamespace(identity='isolated-test',protocol=protocol)
    output=tmp_path/'agent';output.mkdir()
    params=dict(chain='H',position=2,amino_acid='Y') if paradigm=='llm_cdr_edit' else dict(sampling_steps=350,temperature=.1)
    slot=dict(slot=1,status='completed',operation=paradigm,parameters=params,parent_path=str(parent) if paradigm=='llm_cdr_edit' else None)
    result=dict(quality_pass=True,score=.7,design_path=str(design),structure_path=str(structure),evaluation_request=str(request))
    actual=validate_episode(observe_receipt(output,backend,memory,slot,result),protocol)
    assert 'child' in actual['sequence_lineage']
    assert ('parent' in actual['sequence_lineage'])==(paradigm=='llm_cdr_edit')
    assert ContextAdapter().facts([actual])[0]['child']==actual['sequence_lineage']['child']
    slot['slot']=2
    slot['parameters']=dict(params,**({'amino_acid':'W'} if paradigm=='llm_cdr_edit' else {'sampling_steps':500}))
    with pytest.raises(ValueError,match='parameters differ'):
        observe_receipt(output,backend,memory,slot,result)
