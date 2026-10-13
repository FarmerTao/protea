"""Synthetic receipt-contract tests; no scientific models or data are used."""
import copy
import hashlib
import json
from pathlib import Path

import pytest

from protein_memory.workflows.h34 import h34_features as features


def saved(folder, name, value):
    path = folder / name
    path.write_text(json.dumps(value))
    return {'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}


def fixture(tmp_path, target='PDL1', group='g1', stamp='2026-10-12T01:00:00+00:00'):
    source_rows = [dict(auth='T', label='A', entity='1', sequence='ACD'),
                   dict(auth='H', label='B', entity='2', sequence='EFG',label_seq_positions=[11,12,13])]
    source = saved(tmp_path, group+'-source.cif', source_rows)
    annotation = saved(tmp_path, group+'-annotation.json', dict(
        target=target, source_sha256=source['sha256'], pdb='TEST',
        chains=[dict(auth_id='T', label_ids=['A']), dict(auth_id='H', label_ids=['B'])],
        antibody_mapping={'H': {'role': 'H','regions':{'CDR1':[11],'CDR2':[12],'CDR3':[13]}}}))
    entities = [saved(tmp_path, group+f'-entity-{i}.json', dict(
        rcsb_polymer_entity_container_identifiers=dict(entity_id=str(i), asym_ids=[label], auth_asym_ids=[auth]),
        rcsb_entity_source_organism=[{'ncbi_taxonomy_id': 9606}]))
        for i, label, auth in ((1,'A','T'), (2,'B','H'))]
    current_rows = [dict(auth='X', label='C', entity='1', sequence='ACD'),
                    dict(auth='Y', label='D', entity='2', sequence='EFG')]
    current = saved(tmp_path, group+'-current.cif', current_rows)
    mapping = saved(tmp_path, group+'-prep.json', dict(source_chain_map={'X':'A','Y':'B'}, roles={'Y':'H'},
                    source_sha256=source['sha256'],mapping={'Y':[dict(index=i+1,source_label_position=p,redesign=True) for i,p in enumerate([11,12,13])]}))
    metrics = saved(tmp_path, group+'-metrics.json', dict(
        antigen_binder_pair_iptm_mean=.7, binder_plddt_0_100=80,
        original_antigen_admission={'admitted':True,'reason':'fixture'},
        original_antigen_proxy={'source_epitope_contact_recall':.5, 'antigen_ca_rmsd_angstrom':2,
          'minimum_original_antigen_binder_ca_distance_angstrom':4, 'ca_clash_against_original_antigen':False}))
    inp = dict(structure=current, prepared_chain_mapping=mapping, source_structure=source,
               source_annotation_refs=[annotation,*entities], current_metrics_receipt=metrics,
               preaction_at=stamp, available_at=stamp, target=target,
               sequence_binding_verified=True, binder_chain_id='Y', binder_sequence='EFG',
               binder_sequence_sha256=hashlib.sha256(b'EFG').hexdigest(), binder_sequences={'Y':'EFG'},
               chains=[dict(current_auth_asym_id=x['auth'], current_label_asym_id=x['label'],
                            source_auth_asym_id=s['auth'], source_label_asym_id=s['label'],
                            source_entity_id=s['entity'], role='antigen' if x['auth']=='X' else 'binder')
                       for x,s in zip(current_rows,source_rows)])
    panel = dict(schema='h34-native-panel-v1', scope='human-antibody-panel-v1', protocol='H34-v1',
                 group_id=group, context_id=current['sha256'], input={'target':target,'split':'training'},
                 original={'condition': {'contact_fraction':.4,'coverage':.9,'mean_alternative_probability':.3},
                           'retrieval_input':inp,'preaction_at':stamp},
                 completed_at='2026-10-12T02:00:00+00:00', status='complete',
                 actions={'a1':{'status':'completed','utility':.9}})
    source_target = dict(target=target,source=source,annotation=annotation,source_annotation_refs=entities)
    return panel, source_target


def reader(path): return json.loads(Path(path).read_text())


def index(tmp_path, **kwargs):
    return features.H34FeatureIndex(tmp_path/'cache',chain_reader=reader,**kwargs)


def test_original_only_conditions_and_actual_namespaces(tmp_path):
    raw,_ = fixture(tmp_path)
    prepared = index(tmp_path).prepare_panel(raw)
    assert prepared['condition']['pre_pair_iptm'] == .7
    assert prepared['condition']['reference_utility'] == .7
    assert prepared['condition']['pre_binder_plddt'] == .8
    assert len(prepared['condition']) == 11
    manifest=prepared['retrieval_record']['role_manifest']
    assert manifest['chains']['Y']['label_asym_id']=='D'
    assert manifest['sequence_chain']=='Y'
    assert 'action_support' not in prepared['retrieval_record']
    changed=copy.deepcopy(raw); changed['actions']['a1']['utility']=.01
    assert index(tmp_path).prepare_panel(changed)['retrieval_record']==prepared['retrieval_record']


def test_source_sequence_is_explicit_modeled_heavy_chain_no_action_support(tmp_path):
    _,target=fixture(tmp_path)
    record=features.source_record(target,available_at='2026-10-12T00:00:00+00:00',chain_reader=reader)
    assert record['sequence']=='EFG'
    assert record['role_manifest']['sequence_chain']=='H'
    assert all(x is None for x in record['condition'].values())
    assert 'action_support' not in record


@pytest.mark.parametrize('mutation',['structure','sequence','source_role','mapping'])
def test_role_binding_refuses_changed_artifacts_or_chain_claims(tmp_path,mutation):
    raw,_=fixture(tmp_path); inp=raw['original']['retrieval_input']
    if mutation=='structure': Path(inp['structure']['path']).write_text('changed')
    if mutation=='sequence': inp['binder_sequence']='AAA'
    if mutation=='source_role': inp['chains'][0]['role']='binder'
    if mutation=='mapping': inp['chains'][0]['source_label_asym_id']='B'
    with pytest.raises(ValueError): index(tmp_path).prepare_panel(raw)


def test_completed_action_support_is_available_after_completion(tmp_path):
    raw,_=fixture(tmp_path)
    support=saved(tmp_path,'panel.json',raw)
    prepared=index(tmp_path).prepare_panel(raw,support_receipt=support)
    assert prepared['retrieval_record']['available_at']==raw['completed_at']
    assert prepared['retrieval_record']['action_support']['receipt_sha256']==support['sha256']
    assert prepared['retrieval_query']['as_of']==raw['original']['preaction_at']
    support['sha256']='a'*64
    with pytest.raises(ValueError): index(tmp_path).prepare_panel(raw,support_receipt=support)


def test_empty_training_and_strict_family_are_honest_abstention(tmp_path):
    raw,_=fixture(tmp_path,target='HER2'); idx=index(tmp_path)
    panel=idx.prepare_panel(raw)
    query=dict(id=panel['group'],group=panel['group'])
    empty=idx.retrieve([],query)
    assert empty['decision']=='abstain'
    assert empty['independent_support_count']==0
    other,_=fixture(tmp_path,target='EGFR',group='g2',stamp='2026-10-12T00:00:00+00:00')
    other['original']['retrieval_input']['structure']=saved(tmp_path,'g2-different.cif',reader(other['original']['retrieval_input']['structure']['path'])+[])
    # Same coordinate context would also be excluded; make a distinct fixture byte hash.
    path=Path(other['original']['retrieval_input']['structure']['path']); path.write_text(path.read_text()+'\n')
    other['original']['retrieval_input']['structure']['sha256']=features.sha(path)
    other['context_id']=features.sha(path)
    p2=idx.prepare_panel(other)
    strict=idx.retrieve([p2],query)
    assert strict['neighbors']==[]
    assert 'same_homology_group' in strict['excluded_records'][0]['reasons']
    primary=idx.retrieve([p2],query,strict_family=False)
    assert not primary['neighbors']
    assert 'different_parent' in primary['excluded_records'][0]['reasons']
    assert primary['analysis_scope']=='within_parent_primary'


def test_cdr_positions_bind_source_label_positions_through_preparation_map(tmp_path):
    raw,target=fixture(tmp_path);idx=index(tmp_path)
    prepared=idx.prepare_panel(raw)
    record=prepared['retrieval_record']
    assert record['cdr_mapping']['positions']==[0,1,2]
    assert record['cdr_mapping']['region_sequences']=={'CDR1':'E','CDR2':'F','CDR3':'G'}
    source=features.source_record(target,available_at='2026-10-12T00:00:00+00:00',chain_reader=reader)
    assert source['hierarchy']['parent_id']==prepared['hierarchy']['parent_id']
    assert source['cdr_mapping']['source_label_positions']==record['cdr_mapping']['source_label_positions']
    inp=raw['original']['retrieval_input'];mapping=features.read_ref(inp['prepared_chain_mapping'])
    mapping['mapping']['Y'][1]['redesign']=False
    inp['prepared_chain_mapping']=saved(tmp_path,'changed-prep.json',mapping)
    with pytest.raises(ValueError,match='redesign mask'): idx.prepare_panel(raw)


def test_primary_same_mapped_cdr_is_excluded_without_provider_calls(tmp_path):
    raw,_=fixture(tmp_path,group='query',stamp='2026-10-12T03:00:00+00:00');idx=index(tmp_path)
    idx.prepare_panel(raw)
    old,_=fixture(tmp_path,group='old',stamp='2026-10-12T00:00:00+00:00')
    inp=old['original']['retrieval_input'];path=Path(inp['structure']['path']);path.write_text(path.read_text()+'\n')
    inp['structure']['sha256']=features.sha(path);old['context_id']=features.sha(path)
    panel=idx.prepare_panel(old,support_receipt=saved(tmp_path,'old-panel.json',old))
    receipt=idx.retrieve([panel],dict(id='query'),strict_family=False)
    assert receipt['independent_support_count']==0 and receipt['scaler']['training_ids']==[]
    assert 'same_context_cluster' in receipt['excluded_records'][0]['reasons']
    assert receipt['context_clusters']['pairs'][0]['reason']=='exact_mapped_CDR_sequence'


def test_failed_embedding_is_saved_and_never_retried(tmp_path):
    class Broken:
        model_id='esm:fixture'
        calls=0
        def encode(self,sequence):
            self.calls+=1
            raise RuntimeError('deliberate failure')
    provider=Broken(); cache=features.CachedEmbedder(provider,features.ReceiptCache(tmp_path/'cache'))
    for _ in range(2):
        with pytest.raises(RuntimeError): cache.encode('ACD')
    assert provider.calls==1


def test_role_annotation_requires_entity_chain_membership(tmp_path):
    _,target=fixture(tmp_path)
    entity=target['source_annotation_refs'][0]
    data=json.loads(Path(entity['path']).read_text())
    data['rcsb_polymer_entity_container_identifiers']['auth_asym_ids']=['wrong']
    target['source_annotation_refs'][0]=saved(tmp_path,'bad-entity.json',data)
    with pytest.raises(ValueError):
        features.source_record(target,available_at='2026-10-12T00:00:00+00:00',chain_reader=reader)


def test_interface_cache_reuses_coordinate_pairs_across_corpora_and_record_ids(tmp_path):
    class Provider:
        calls=[]
        def search_details(self,query,structures):
            self.calls.append(tuple(structures))
            return [{'id':key,'matches':[{'interfacelddt':.8}]} for key in structures]
    provider=Provider()
    query=saved(tmp_path,'query.cif',{'query':1})
    first=saved(tmp_path,'first.cif',{'target':1})
    second=saved(tmp_path,'second.cif',{'target':2})
    cached=features.CachedFoldseek(provider,features.ReceiptCache(tmp_path/'cache'),'fixture:sha256:v1')
    cached.search_details(query['path'],{'a'*64:first})
    scores=cached.search_details(query['path'],{'b'*64:first,'c'*64:second})
    assert {r['id'] for r in scores}=={'b'*64,'c'*64}
    assert len(provider.calls)==2
    assert all(len(keys)==1 for keys in provider.calls)


def test_failed_cdr_representation_never_falls_back_to_full_chain(tmp_path):
    class Full:
        model_id='full-chain'
        def encode(self,sequence): raise AssertionError('Full chain cannot replace the CDR scientific representation')
    class Scoped:
        model_id='CDR'
        def encode(self,sequence,mapping): raise RuntimeError('Scoped inference failed')
    raw,_=fixture(tmp_path);idx=index(tmp_path,embedder=Full(),scoped_embedder=Scoped())
    idx.prepare_panel(raw)
    receipt=idx.retrieve([],dict(id=raw['group_id']),strict_family=False)
    assert receipt['channel_status']['sequence']['status']=='missing'
    assert receipt['representation_status'][0]['status']=='failed'
    assert receipt['decision']=='abstain'
    with pytest.raises(ValueError,match='frozen five-source'): idx.retrieve([],dict(id=raw['group_id']),mode='explore',strict_family=False)


def test_primary_jointly_distinct_originals_supply_two_components_end_to_end(tmp_path):
    class Scoped:
        model_id='synthetic-heavy-CDR-v1'
        def encode(self,sequence,mapping): return {'embedding':[1.,0.],'embedding_model':self.model_id}
    class Interfaces:
        def search_details(self,query,structures):
            return [{'id':identity,'matches':[dict(interfacelddt=.8,query_chains=['X','Y'],target_chains=['X','Y'],
                        assignment_id='0',query_coverage=.95,target_coverage=.95)]} for identity in structures]
    idx=index(tmp_path,scoped_embedder=Scoped(),foldseek=Interfaces(),foldseek_version='synthetic-interface-v1')
    panels=[]
    for name,sequence,stamp in [('one','EFG','00'),('two','KKK','00'),('query','WWW','03')]:
        raw,_=fixture(tmp_path,group=name,stamp='2026-10-12T'+stamp+':00:00+00:00')
        inp=raw['original']['retrieval_input'];rows=reader(inp['structure']['path']);rows[1]['sequence']=sequence
        inp['structure']=saved(tmp_path,name+'-changed-current.cif',rows);raw['context_id']=inp['structure']['sha256']
        inp['binder_sequence']=sequence;inp['binder_sequences']['Y']=sequence
        inp['binder_sequence_sha256']=hashlib.sha256(sequence.encode()).hexdigest()
        panels.append(idx.prepare_panel(raw,support_receipt=saved(tmp_path,name+'-complete.json',raw) if name!='query' else None))
    receipt=idx.retrieve(panels[:2],dict(id='query'),strict_family=False)
    assert receipt['decision']=='use' and receipt['independent_support_count']==2
    assert len(set(receipt['context_clusters']['cluster_by_evidence'].values()))==3
    assert set(receipt['context_clusters']['group_by_evidence'].values())=={'one','two','query'}
    assert receipt['channel_status']['sequence']['embedding_model']=='synthetic-heavy-CDR-v1'
    strict=idx.retrieve(panels[:2],dict(id='query'),strict_family=True)
    assert strict['independent_support_count']==0 and strict['scaler']['training_ids']==[]
