"""Synthetic source-bound storage integration; no native inference."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from protein_memory.workflows.protein.infrastructure import native
from protein_memory.workflows.protein.storage_pipeline import H34StoragePipeline, pack_confidence, write_once


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True))
    return native.ref(path)


class Compressor:
    metadata = {'name':'fixture','version':'1','synthetic':True}
    def __init__(self, fail=False): self.calls=[]; self.fail=fail
    def compress_structure(self, store, path, *, expected_sha256, interface_residues):
        self.calls.append(expected_sha256)
        if self.fail: raise RuntimeError('fixture compressor unavailable')
        return {'schema':'h34-chainwise-fcz-v1','source_sha256':expected_sha256,
                'frame':'source_global_absolute_angstrom','codec':self.metadata,
                'chains':[{'status':'compressed','auth_asym_id':'X','residue_count':2,
                           'bytes':{'fcz':10},'fidelity':{'backbone_rmsd':.1,'all_atom_rmsd':.2,'interface_rmsd':.1}}],
                'l1':[],'l2':[store.import_asset(path,level='L2',role='structure')]}


def mask(path, binders, chains):
    return {'status':'available','criterion':'CA<=8A',
            'residues':[{'auth_asym_id':c,'auth_seq_id':i,'insertion_code':''} for c in chains for i in (1,2)],
            'token_positions':[{'chain':c,'position':i} for c in chains for i in (1,2)]}


class StoragePipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.study=self.root/'study'
        self.spec={'id':'fixture','split':'training','lineage':0,'round':1,'target':'PDL1','seed':1}
        src=write(self.study/'source.cif',{'structure':'public source'})
        ann=write(self.study/'annotation.json',{'target':'PDL1','source_sha256':src['sha256'],
                  'chains':[{'auth_id':'T','label_ids':['A']},{'auth_id':'H','label_ids':['B']}],
                  'antibody_mapping':{'H':{'role':'H'}}})
        self.target={'target':'PDL1','source':src,'annotation':ann,'source_annotation_refs':[]}
        manifest={'schema':native.SOURCE_SCHEMA,'synthetic':True,'targets':[self.target]}
        self.reg={'schema':native.REG_SCHEMA,'root':str(self.study),'inputs':[self.spec],
                  'source_manifest':manifest,'scope':native.SCOPE,'protocol':native.PROTOCOL,'catalog':native.ACTIONS}
        self.registration=write(self.study/'registration.json',self.reg)
        backbone=write(self.study/'backbone.cif',{'structure':'fresh backbone'})
        self.prep={'sequences':{'X':'AC','Y':'DE'},'roles':{'Y':'H'},'source_chain_map':{'X':'A','Y':'B'},
                   'mapping':{c:[{'index':1,'source_label_position':10,'redesign':c=='Y'},
                                  {'index':2,'source_label_position':11,'redesign':c=='Y'}] for c in ('X','Y')}}
        self.mapping=write(self.study/'mpnn/input.json',self.prep)
        self.request={'sequences':[{'proteinChain':{'id':['X'],'sequence':'AC'}},
                                   {'proteinChain':{'id':['Y'],'sequence':'DE'}}]}
        self.full={'atom_plddt':[.001,.5,.7,.999],'atom_to_token_idx':[0,1,2,3],
                   'token_asym_id':[0,0,1,1], 'token_pair_pae':[[float(i*4+j) for j in range(4)] for i in range(4)]}
        self.actions={}
        for a in ('reference',*native.ACTIONS):
            if a=='a2': self.actions[a]=native.missing(a,'fixture missing'); continue
            structure=write(self.study/(a+'.cif'),{'structure':a})
            metrics={'antigen_binder_pair_iptm_mean':.7,'original_antigen_admission':{'admitted':a!='a1','reason':'fixture'}}
            m=write(self.study/(a+'-metrics.json'),metrics)
            confidence=write(self.study/(a+'-full.json'),self.full)
            request=write(self.study/(a+'-request.json'),self.request)
            fold={'structure_path':structure['path'],'structure_sha256':structure['sha256'],
                  'metrics_path':m['path'],'metrics_sha256':m['sha256'],
                  'atom_confidence_path':confidence['path'],'evaluation_request':request['path'],
                  'confidence_paths':[], 'sequences':self.prep['sequences']}
            self.actions[a]={'action_id':a,'status':'completed','raw_iptm':.7,'utility':.7 if a!='a1' else 0,
                             'raw_metrics':metrics,'admission':metrics['original_antigen_admission'],
                             'geometry':{},'design':{'sequences':self.prep['sequences'],'mpnn_input_path':str(self.study/'mpnn')},
                             'refold':fold,'receipts':[structure,m,confidence,request,self.mapping]}
        self.panel={'schema':native.PANEL_SCHEMA,'scope':native.SCOPE,'protocol':native.PROTOCOL,
                    'input':self.spec,'source_manifest':manifest,'group_id':backbone['sha256'],
                    'context_id':self.actions['reference']['refold']['structure_sha256'],
                    'backbone':{'structure_path':backbone['path'],'structure_sha256':backbone['sha256'],
                                'mpnn_input_path':str(self.study/'mpnn')},
                    'original':{'preaction_at':'2026-10-12T00:00:00+00:00'},
                    'actions':self.actions,'completed_at':'2026-10-12T01:00:00+00:00','status':'complete'}
        self.panel_path=self.study/'sealed-native/fixture/panel.json'
        self.support=write(self.panel_path,self.panel)
        self.features={'group':self.panel['group_id'],'context_id':self.panel['context_id'],
                       'condition':{'reference_utility':.7}}

    def pipeline(self, compressor=None):
        return H34StoragePipeline(self.root/'storage',native_registration_receipt=self.registration,
                  compressor=compressor or Compressor(),interface_reader=mask,allow_synthetic=True)

    def ingest(self,pipeline):
        return pipeline.ingest_panel(self.panel,self.panel_path,self.features,expected_panel_sha256=self.support['sha256'])

    def test_typed_metrics_and_missing_are_preserved(self):
        pipeline=self.pipeline(); result=self.ingest(pipeline)
        self.assertEqual(set(result['observations']),{'reference',*native.ACTIONS})
        rejection=result['observations']['a1']; missing=result['observations']['a2']
        self.assertEqual((rejection['utility'],rejection['raw_iptm']),(0,.7))
        self.assertEqual((missing['status'],missing['utility']),('missing',None))
        card=pipeline.store.get(rejection['evidence_id'])
        self.assertEqual({m['metric']:m['tier'] for m in card['measurements']}, {'utility':'scored','raw_iptm':'predicted'})
        self.assertEqual(pipeline.store.support_count([o['evidence_id'] for o in result['observations'].values()]),1)

    def test_exact_l2_and_single_compression_attempt_per_structure(self):
        compressor=Compressor(); pipeline=self.pipeline(compressor); first=self.ingest(pipeline)
        count=len(compressor.calls); self.assertEqual(count,11)
        self.assertEqual(self.ingest(pipeline),first); self.assertEqual(len(compressor.calls),count)
        ref=first['observations']['reference']; exact=pipeline.store.exact_structure(ref['evidence_id'])
        self.assertEqual(exact,Path(self.actions['reference']['refold']['structure_path']).read_bytes())
        self.assertEqual(len(set(compressor.calls)),len(compressor.calls))

    def test_codec_failure_does_not_remove_l2_or_retry(self):
        compressor=Compressor(fail=True); pipeline=self.pipeline(compressor)
        result=self.ingest(pipeline); self.assertTrue(all(x['status']=='unavailable' for x in result['compression'].values()))
        before=len(compressor.calls); self.ingest(pipeline); self.assertEqual(len(compressor.calls),before)
        self.assertTrue(pipeline.store.exact_structure(result['observations']['reference']['evidence_id']))
        source=result['compression'][self.target['source']['sha256']]
        self.assertEqual(source['required_chain_ids'],['H','T'])
        self.assertEqual({c['auth_asym_id'] for c in source['chains']},{'H','T'})
        self.assertTrue(all(c['status']=='unavailable' and c['chain_observed'] is False
                            and c['label_asym_id'] is None and c['entity_id'] is None for c in source['chains']))
        summary=pipeline.summary(result)
        self.assertEqual(summary['structures'],11)
        self.assertEqual(summary['observed_chains'],0)
        self.assertEqual(summary['compressed_chains'],0)
        self.assertEqual(summary['unavailable_chains'],22)
        self.assertEqual(summary['unobserved_required_chains'],22)
        self.assertEqual(summary['accounted_chain_slots'],22)
        self.assertEqual(summary['structures_with_unknown_chain_inventory'],11)
        self.assertIsNone(summary['whole_structure_chain_count'])
        self.assertTrue(summary['unavailable_chains_are_lower_bound'])

    def test_summary_distinguishes_parsed_chain_failure_from_unknown_inventory(self):
        pipeline=self.pipeline(); result=self.ingest(pipeline)
        first=next(iter(result['compression'].values()))
        first['chains'][0]['status']='unavailable'
        summary=pipeline.summary(result)
        self.assertEqual(summary['observed_chains'],11)
        self.assertEqual(summary['compressed_chains'],10)
        self.assertEqual(summary['unavailable_chains'],1)
        self.assertEqual(summary['unobserved_required_chains'],0)
        self.assertEqual(summary['whole_structure_chain_count'],11)
        self.assertEqual(summary['structures_with_unknown_chain_inventory'],0)
        self.assertFalse(summary['unavailable_chains_are_lower_bound'])
        # Legacy/interrupted receipts with no chain inventory remain unknown;
        # reading their summary does not rewrite them or invent observed chains.
        first['chains']=[]; original=copy.deepcopy(first)
        summary=pipeline.summary(result)
        self.assertEqual(first,original)
        self.assertEqual(summary['observed_chains'],10)
        self.assertEqual(summary['structures_with_unknown_chain_inventory'],1)
        self.assertIsNone(summary['whole_structure_chain_count'])
        self.assertTrue(summary['unavailable_chains_are_lower_bound'])

    def test_parent_and_action_receipt_hash_boundaries(self):
        pipeline=self.pipeline(); changed=copy.deepcopy(self.panel); changed['actions']['a1']['utility']=.9
        with self.assertRaises(ValueError):
            pipeline.ingest_panel(changed,self.panel_path,self.features,expected_panel_sha256=self.support['sha256'])
        self.features['condition']['reference_utility']=.1
        with self.assertRaises(ValueError): self.ingest(pipeline)

    def test_changed_raw_confidence_rejected_even_after_cache(self):
        pipeline=self.pipeline(); self.ingest(pipeline)
        Path(self.actions['reference']['refold']['atom_confidence_path']).write_text('{}')
        with self.assertRaises(ValueError): self.ingest(pipeline)

    def test_missing_confidence_hash_boundary_is_rejected(self):
        row=self.panel['actions']['reference']
        row['receipts']=[r for r in row['receipts'] if r['path']!=row['refold']['atom_confidence_path']]
        self.support=write(self.panel_path,self.panel)
        with self.assertRaises(ValueError): self.ingest(self.pipeline())

    def test_source_witness_has_no_action_measurements(self):
        pipeline=self.pipeline(); result=pipeline.ingest_sources()
        self.assertEqual(len(result['sources']),1)
        card_id=result['sources'][0]['card_id']
        self.assertEqual(pipeline.store.get(card_id)['measurements'],[])
        self.assertEqual(pipeline.store.support_count([card_id]),0)
        self.assertEqual(result['scientific_inference_calls'],0)

    def test_native_atom_confidence_units_and_directional_pae(self):
        value=pack_confidence(self.full,self.request,self.prep,mask(None,{'Y'},{'X','Y'}))
        self.assertLessEqual(value['plddt']['max_abs_error_0_100'],100/510+1e-12)
        self.assertEqual(value['plddt']['encoding']['values'][1],128)
        self.assertEqual(value['interface_pae']['forward']['row_indices'],[2,3])
        self.assertEqual(value['interface_pae']['forward']['values'],[[8,9],[12,13]])
        self.assertEqual(value['interface_pae']['reverse']['values'],[[2,3],[6,7]])
        self.assertEqual(value['residue_map'][2]['source_label_asym_id'],'B')

    def test_missing_pae_and_invalid_units_do_not_get_imputed(self):
        full=dict(self.full); full.pop('token_pair_pae')
        self.assertIsNone(pack_confidence(full,self.request,self.prep,mask(None,{'Y'},{'X','Y'}))['interface_pae'])
        full['atom_plddt']=[70,80,90,100]
        with self.assertRaises(ValueError): pack_confidence(full,self.request,self.prep,mask(None,{'Y'},{'X','Y'}))

    def test_order_comes_from_request_not_sorted_sequence_dictionary(self):
        request={'sequences':list(reversed(self.request['sequences']))}
        result=pack_confidence(self.full,request,self.prep,mask(None,{'Y'},{'X','Y'}))
        self.assertEqual(result['residue_map'][0]['current_auth_asym_id'],'Y')
        self.assertEqual(result['interface_pae']['forward']['row_indices'],[0,1])

    def test_identical_receipt_publication_can_race_without_overwrite(self):
        barrier=Barrier(2); original=native.exclusive
        def together(path,value): barrier.wait(); return original(path,value)
        with patch.object(native,'exclusive',side_effect=together):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures=[pool.submit(write_once,self.root/'race.json',{'same':1}) for _ in range(2)]
                values=[f.result() for f in futures]
        self.assertEqual(values[0],values[1])


if __name__=='__main__': unittest.main()
