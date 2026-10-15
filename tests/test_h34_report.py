"""Synthetic metric contracts; no scientific reports or plots written."""
import copy
import pytest

from protein_memory.workflows.discovery.report import aggregate, diagnostics, charged_costs


def row(lineage, identity, regret):
    return dict(lineage=lineage,input_id=identity,scope='within_parent',cohort='seen_target',round=1,arm='base',
                scores={'curve':[dict(step=2,regret=regret,retained_incumbent_regret=.1,
                                     retained_utility=.8,squared_prediction_error=.04)]})


def test_shared_inputs_average_within_lineage_pair_and_keep_missing_denominator():
    rows=[row('l0','one',.1),row('l1','one',.9),row('l0','two',.2),row('l1','two',None)]
    out=aggregate(rows)[0]
    stat=out['metrics']['regret']
    assert out['input_count']==2 and out['lineage_count']==2
    assert stat['mean']==.5 and stat['available_inputs']==1 and stat['total_inputs']==2
    assert stat['available_lineage_input_pairs']==3
    assert out['metrics']['retained_utility']['available_inputs']==2


def test_duplicate_or_missing_lineage_rejected():
    one=row('l0','one',.1)
    with pytest.raises(ValueError): aggregate([one])
    with pytest.raises(ValueError): aggregate([one,copy.deepcopy(one),row('l1','one',.2)])


def test_calibration_includes_exact_zero_and_one_without_filling_missing():
    records=[]
    for lineage in ('l0','l1'):
        value=row(lineage,'one',.1)
        value['episode']=dict(exposure_count=0,logical_calls=3,agreement_n=0,agreement_count=0,
            reference_utility=.5,advice={'d':{'predictions':{}}},
            decisions=[dict(action_id='a1',predicted_utility=0),dict(action_id='a2',predicted_utility=1),
                       dict(action_id='a3',predicted_utility=.5)],
            feedback=[dict(status='measured',utility=.2),dict(status='measured',utility=.8),
                      dict(status='missing',utility=None)])
        value['scores']['prior_prediction_errors']={k:dict(n=0,error_advantage=None) for k in ('p','d')}
        records.append(value)
    result=diagnostics(records,[])['policy'][0]
    bins=result['prediction_calibration']
    assert bins[0]['pairs']==bins[4]['pairs']==2
    assert bins[2]['pairs']==0 and bins[2]['measured_mean'] is None
    assert result['unique_inputs']==1 and result['episodes']==2


def test_successor_costs_include_permanently_failed_predecessor_reservations():
    registration=dict(limits=dict(backbone=40,mpnn=400,fold=400),
        prior_charged_counts=dict(backbone=2,mpnn=0,fold=0),
        cumulative_caps=dict(backbone=42,mpnn=400,fold=400),
        predecessor={'path':'closed-study.json','sha256':'bound'})
    value=charged_costs(registration,dict(backbone=40,mpnn=389,fold=387))
    assert value['native_counts']['backbone']==40
    assert value['cumulative_charged_counts']==dict(backbone=42,mpnn=389,fold=387)
    assert value['predecessor']==registration['predecessor']
    with pytest.raises(ValueError,match='registered caps'):
        charged_costs(registration,dict(backbone=41,mpnn=389,fold=387))
