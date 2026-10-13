"""Synthetic checks for CDR scope, source-only calibration and joint novelty."""
import copy
import pytest
from protein_memory.workflows.h34 import h34_cdr as cdr


def mapping(sequence='ACDEFG', positions=((0,1),(3,),(5,))):
    return dict(status='available',scope='annotated_heavy_CDR1_CDR2_CDR3',positions=list(sum((list(p) for p in positions),[])),
                regions={name:list(p) for name,p in zip(cdr.REGIONS,positions)},sequence=sequence,
                region_sequences={name:''.join(sequence[i] for i in p) for name,p in zip(cdr.REGIONS,positions)})


def test_positional_pooling_excludes_framework_and_preserves_full_context():
    hidden=[[1.,10.],[3.,20.],[500.,500.],[5.,30.],[900.,900.],[7.,40.]]
    assert cdr.mean_positions(hidden,[0,1,3,5])==[4.,25.]
    for positions in ([],[0,0],[-1],[6],[1,0]):
        with pytest.raises(ValueError): cdr.mean_positions(hidden,positions)


def test_region_edit_identity_respects_boundaries():
    first=mapping(); second=mapping('ACDWFG')
    assert cdr.cdr_identity(first,first)==1.
    assert cdr.cdr_identity(first,second)==.75
    missing=dict(status='unavailable')
    assert cdr.cdr_identity(first,missing) is None


def test_source_only_quantile_cannot_accept_action_support_or_mixed_models():
    rows=[dict(evidence_id=str(i),split='background',source_receipts=[{'sha256':str(i)*64}],
               embedding=[1.,float(i)],embedding_model='scoped:frozen',cdr_mapping=mapping()) for i in range(5)]
    result=cdr.calibrate(rows)
    assert result['pair_count']==10 and result['quantile']==.75
    assert result['explore_min_embedding_distance']==cdr.quantile([p['distance'] for p in result['pairs']],.75)
    assert result['unseen_design_claim'] is False
    rows[0]['action_support']={'observed':True}
    with pytest.raises(ValueError): cdr.calibrate(rows)
    rows[0].pop('action_support');rows[1]['embedding_model']='fullchain:other'
    with pytest.raises(ValueError): cdr.calibrate(rows)


def test_context_clusters_merge_joint_duplicates_transitively_and_missing_conservatively():
    def row(name, seq):
        return dict(evidence_id=name,group_id=name,context_id=name,structure={'sha256':name},
                    hierarchy={'parent_id':'p'},cdr_mapping=mapping(seq,((0,1),(2,3),(4,5))))
    rows=[row('a','AAAAAA'),row('b','AAAAAA'),row('c','CCCCCC'),row('d','DDDDDD')]
    calls=[]
    def compare(a,b):
        calls.append((a['evidence_id'],b['evidence_id']))
        return dict(score=.95,coverage=.9)
    out=cdr.cluster_contexts(rows,compare)
    assert out['cluster_by_evidence']['a']==out['cluster_by_evidence']['b']
    assert len(set(out['cluster_by_evidence'].values()))==3
    assert ('a','b') not in calls
    out=cdr.cluster_contexts(rows,lambda a,b:None)
    assert len(set(out['cluster_by_evidence'].values()))==1
    changed=copy.deepcopy(rows);changed[2]['actions']={'a1':{'utility':999}}
    assert cdr.cluster_contexts(changed,compare)==cdr.cluster_contexts(rows,compare)
