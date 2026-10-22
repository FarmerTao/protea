"""Synthetic contract tests. No model import, inference, or installation."""
import asyncio
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from protein_memory.workflows.protein.infrastructure import native


class FakeBackend:
    def __init__(self, root, fail=None, admitted=True):
        self.root, self.fail, self.admitted = Path(root), fail, admitted
        self.calls = []
        self.artifacts = {}

    def emit(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))
        return str(path)

    async def generate_backbone(self, call_id, **kwargs):
        self.calls.append(('backbone', call_id, kwargs))
        path = self.emit('fresh.cif', {'seed': kwargs['seed']})
        prep = Path(self.emit('prep/input.json', {'sequences': {'X': 'AA'}, 'roles': {'X': 'H'}}))
        out = dict(call_id=call_id, status='completed', structure_path=path,
                   structure_sha256=native.sha(path), mpnn_input_path=str(prep.parent))
        self.artifacts[call_id] = out
        return out

    async def design_sequence(self, call_id, **kwargs):
        self.calls.append(('mpnn', call_id, kwargs))
        if self.fail == call_id.rsplit(':', 1)[-1]:
            raise RuntimeError('mpnn exited 1')
        if self.fail == 'unknown':
            raise ValueError('source identity drift')
        path = self.emit(call_id.replace(':', '_') + '.json', {'sequences': {'X': 'AC'}})
        out = dict(status='completed', call_id=call_id, backbone_id=kwargs['backbone_id'],
                   design_path=path, design_sha256=native.sha(path), sequences={'X': 'AC'},
                   mpnn_input_path=str(self.root / 'prep'))
        self.artifacts[call_id] = out
        return out

    async def refold_sequence(self, call_id, **kwargs):
        self.calls.append(('fold', call_id, kwargs))
        path = self.emit(call_id.replace(':', '_') + '.cif', {'structure': call_id})
        metrics_path = self.emit(call_id.replace(':', '_') + '-metrics.json', {
            'antigen_binder_pair_iptm_mean': 0.72,
            'original_antigen_admission': {'admitted': self.admitted, 'reason': 'fixture'},
            'original_antigen_proxy': {'proxy_only': True, 'source_epitope_contact_recall': .81}})
        out = dict(status='completed', call_id=call_id, structure_path=path,
                   structure_sha256=native.sha(path), metrics_path=metrics_path,
                   metrics_sha256=native.sha(metrics_path))
        self.artifacts[call_id] = out
        return out


class FakeHooks:
    def __init__(self): self.inputs = []
    def original(self, backbone, design, fold):
        return {'condition': {'contact_fraction': .4, 'coverage': 1.0},
                'geometry': {'structure_sha256': backbone['structure_sha256']},
                'retrieval_input': {'structure': native.ref(fold['structure_path']), 'synthetic': True}}
    def positions(self, action, original):
        self.inputs.append((action, original['design']['call_id']))
        return [], {'selection_status': 'no_bias'}


class NativeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.spec = dict(id='train-l0-r1-s0', split='training', lineage=0, round=1,
                         target='PDL1', seed=3601000)
        self.reg = {'schema': native.REG_SCHEMA, 'root': str(self.root),
                    'inputs': [self.spec], 'limits': {'backbone': 1, 'mpnn': 10, 'fold': 10},
                    'excluded_groups': [], 'catalog': native.ACTIONS,
                    'source_manifest': {'schema': native.SOURCE_SCHEMA, 'synthetic': True}}

    def run_panel(self, backend, hooks=None):
        return asyncio.run(native.run_panel(self.reg, self.spec, backend, hooks or FakeHooks()))

    def test_complete_cost_shared_start_and_cached_reopen(self):
        backend, hooks = FakeBackend(self.root / 'native'), FakeHooks()
        panel = self.run_panel(backend, hooks)
        self.assertEqual(len(backend.calls), 21)
        self.assertEqual(panel['counts'], {'backbone': 1, 'mpnn': 10, 'fold': 10})
        self.assertEqual(set(panel['actions']), {'reference', *native.ACTIONS})
        designs = [r for r in backend.calls if r[0] == 'mpnn']
        self.assertEqual(len({r[2]['backbone_id'] for r in designs}), 1)
        self.assertEqual(len({r[2]['seed'] for r in designs}), 1)
        self.assertEqual(len({r[1] for r in hooks.inputs}), 1)
        self.assertEqual(self.run_panel(backend), panel)
        self.assertEqual(len(backend.calls), 21)

    def test_rejected_keeps_raw_metric_and_zero_utility(self):
        panel = self.run_panel(FakeBackend(self.root / 'native', admitted=False))
        r = panel['actions']['a3']
        self.assertEqual(r['raw_iptm'], .72)
        self.assertEqual(r['utility'], 0)
        self.assertEqual(r['admission']['reason'], 'fixture')
        self.assertEqual(r['geometry']['source_epitope_contact_recall'], .81)

    def test_first_action_failure_is_missing_and_never_retried(self):
        backend = FakeBackend(self.root / 'native', fail='a2')
        panel = self.run_panel(backend)
        self.assertEqual(panel['actions']['a2']['status'], 'failed')
        self.assertIsNone(panel['actions']['a2']['utility'])
        self.assertEqual(panel['counts'], {'backbone': 1, 'mpnn': 10, 'fold': 9})
        backend.fail = None
        self.assertEqual(self.run_panel(backend), panel)
        self.assertEqual(len(backend.calls), 20)

    def test_original_failure_records_every_dependent_slot(self):
        backend = FakeBackend(self.root / 'native', fail='reference')
        panel = self.run_panel(backend)
        self.assertIsNone(panel['context_id'])
        self.assertEqual(panel['actions']['reference']['status'], 'failed')
        self.assertTrue(all(panel['actions'][a]['status'] == 'missing' for a in native.ACTIONS))
        self.assertEqual(panel['counts'], {'backbone': 1, 'mpnn': 1, 'fold': 0})

    def test_unknown_failure_halts_after_immutable_receipt(self):
        backend = FakeBackend(self.root / 'native', fail='unknown')
        with self.assertRaises(native.FatalNativeFailure): self.run_panel(backend)
        backend.fail = None
        with self.assertRaises(native.FatalNativeFailure): self.run_panel(backend)
        self.assertEqual(len(backend.calls), 2)

    def test_prior_group_excluded_before_design(self):
        value = json.dumps({'seed': self.spec['seed']}).encode()
        self.reg['excluded_groups'] = [hashlib.sha256(value).hexdigest()]
        backend = FakeBackend(self.root / 'native')
        with self.assertRaises(native.FatalNativeFailure): self.run_panel(backend)
        self.assertEqual(len(backend.calls), 1)

    def test_budget_reservations_persist_across_instances(self):
        budget = native.Budget(self.reg, self.spec['id'])
        budget.reserve('backbone', 'once')
        with self.assertRaises(native.BudgetViolation):
            native.Budget(self.reg, self.spec['id']).reserve('backbone', 'twice')
        with self.assertRaises(native.BudgetViolation):
            native.Budget(self.reg, self.spec['id']).reserve('mpnn', 'once')

    def test_query_has_no_action_outcomes_and_uses_group_identity(self):
        panel = self.run_panel(FakeBackend(self.root / 'native'))
        query = native.preaction_query(panel)
        self.assertEqual(query['id'], panel['group_id'])
        self.assertEqual(query['context_id'], panel['context_id'])
        self.assertNotIn('actions', query)
        self.assertNotIn('utility', json.dumps(query))

    def test_changed_saved_native_artifact_rejected(self):
        backend = FakeBackend(self.root / 'native')
        panel = self.run_panel(backend)
        Path(panel['actions']['a1']['refold']['metrics_path']).write_text('{}')
        with self.assertRaises(ValueError): self.run_panel(backend)
        self.assertEqual(len(backend.calls), 21)

    def test_registration_schedule_is_fixed_and_counterbalanced(self):
        inputs = native.study_inputs()
        self.assertEqual(len(inputs), 40)
        self.assertEqual(len({x['seed'] for x in inputs}), 40)
        for lineage in (0, 1):
            for round_id in range(1, 6):
                targets = [x['target'] for x in inputs if x['split'] == 'training'
                           and x['lineage'] == lineage and x['round'] == round_id]
                self.assertEqual(targets, list(native.TRAINING_TARGETS))
        self.assertEqual([x['seed'] for x in inputs if x['split']=='heldout'], list(range(3680001,3680011)))
        old_seeds = {3400000 + lineage*100000 + round_id*1000 + slot
                     for lineage in (0, 1) for round_id in range(1, 6) for slot in range(3)}
        old_seeds.update(range(3480001,3480011))
        self.assertFalse(old_seeds.intersection(x['seed'] for x in inputs))

    def test_chain_binding_preserves_swapped_source_namespaces(self):
        prep = {'source_chain_map': {'Q':'A', 'R':'B'}, 'roles': {'Q':'H'}}
        current = [{'auth':'Q','label':'X','entity':'1','sequence':'AC'},
                   {'auth':'R','label':'Y','entity':'2','sequence':'DE'}]
        source = [{'auth':'B','label':'A','entity':'1','sequence':'AC'},
                  {'auth':'A','label':'B','entity':'2','sequence':'DE'}]
        value = native.bind_chains(prep, {'Q':'AC','R':'DE'}, current, source)
        self.assertEqual(value['binder_chain_id'], 'Q')
        binder = value['chains'][0]
        self.assertEqual((binder['current_auth_asym_id'], binder['current_label_asym_id']), ('Q','X'))
        self.assertEqual((binder['source_auth_asym_id'], binder['source_label_asym_id']), ('B','A'))
        current[0]['sequence'] = 'AA'
        with self.assertRaises(ValueError): native.bind_chains(prep, {'Q':'AC','R':'DE'}, current, source)

    def test_interrupted_claim_never_launches_native(self):
        budget = native.Budget(self.reg, self.spec['id'])
        backend = FakeBackend(self.root / 'native')
        cache = native.OperationCache(self.root / 'ops', budget, backend)
        call_id = 'interrupted'
        native.exclusive(cache.folder / (hashlib.sha256(call_id.encode()).hexdigest()+'.claim'), {})
        async def invoke(): raise AssertionError('Must not invoke')
        with self.assertRaises(native.FatalNativeFailure):
            asyncio.run(cache.call('mpnn', call_id, invoke))
        self.assertEqual(budget.counts(), {'backbone':0,'mpnn':0,'fold':0})

    def test_runtime_modules_keep_distinct_panel_and_bias_backends(self):
        with patch.object(native.importlib, 'import_module', side_effect=lambda name:name):
            modules = native.import_runtime([str(self.root)])
        self.assertEqual(modules['panel_backend'], 'benchmarks.antibody_panel.panel_backend')
        self.assertEqual(modules['bias_backend'], 'benchmarks.agent_bias_trigger.backend')

    def test_hash_claim_in_native_receipt_is_checked(self):
        path = self.root / 'native-design.json'; path.write_text('{}')
        with self.assertRaises(ValueError):
            native.artifact_refs({'design_path':str(path), 'design_sha256':'0'*64})

    def test_gpu_selection_is_limited_to_registered_inventory(self):
        reg = {'gpu_uuids':['GPU-a','GPU-b']}
        self.assertEqual(native.select_gpu(reg, 'GPU-b'), 'GPU-b')
        with self.assertRaises(ValueError): native.select_gpu(reg, 'GPU-c')
        with self.assertRaises(ValueError): native.select_gpu(reg, None)
        self.assertEqual(native.select_gpu({'gpu_uuids':['GPU-a']}, None), 'GPU-a')

    def test_raw_confidence_arrays_are_in_receipt_closure(self):
        path = self.root / 'confidence.json'; path.write_text('{"plddt":[50,60]}')
        self.assertEqual(native.artifact_refs({'confidence_paths':[str(path)]}), [native.ref(path)])

    def test_failed_panel_keeps_backend_error_with_embedded_runtime_directory_manifest(self):
        runtime=self.root/'runtime-science'; runtime.mkdir()
        source=runtime/'backend.py'; source.write_text('# synthetic registered implementation\n')
        (runtime/'unregistered.txt').write_text('An import directory is not a recursive artifact request')
        backend_config=self.root/'backend-config.json'; backend_config.write_text('{}')
        self.reg['source_manifest']={
            'schema':native.SOURCE_SCHEMA,'synthetic':True,'runtime_paths':[str(runtime)],
            'source_files':[native.ref(source)],'backend_config':native.ref(backend_config),
            'receipts':[native.ref(backend_config)],'model_assets':[]}
        backend=FakeBackend(self.root/'native')
        with patch.object(backend,'generate_backbone',side_effect=RuntimeError('boltzgen exited 1')) as generate:
            panel=self.run_panel(backend)
            self.assertEqual(panel['status'],'original_unavailable')
            self.assertEqual(panel['backbone_failure']['error'],'boltzgen exited 1')
            self.assertEqual(panel['counts'],{'backbone':1,'mpnn':0,'fold':0})
            self.assertEqual(panel['receipts'],sorted([native.ref(source),native.ref(backend_config)],key=lambda r:r['path']))
            self.assertEqual(self.run_panel(backend),panel)
            self.assertEqual(generate.call_count,1)
        source.write_text('# changed registered implementation\n')
        with self.assertRaises(ValueError): native.verify_saved(panel)

    def test_directory_and_file_artifact_slots_keep_distinct_failure_semantics(self):
        directory=self.root/'runtime'; directory.mkdir()
        file=self.root/'file.json'; file.write_text('{}')
        missing=self.root/'missing.json'
        self.assertEqual(native.artifact_refs({'runtime_paths':[str(directory)]}),[])
        with self.assertRaises(NotADirectoryError): native.artifact_refs({'runtime_paths':[str(file)]})
        with self.assertRaises(FileNotFoundError): native.artifact_refs({'runtime_paths':[str(missing)]})
        for value in ({'confidence_paths':[str(missing)]}, {'metrics_path':str(missing)},
                      {'path':str(missing),'sha256':'0'*64}):
            with self.subTest(value=value),self.assertRaises(FileNotFoundError): native.artifact_refs(value)
        for value in ({'confidence_paths':[str(directory)]}, {'structure_path':str(directory)},
                      {'path':str(directory),'sha256':'0'*64}):
            with self.subTest(value=value),self.assertRaises(IsADirectoryError): native.artifact_refs(value)
        with self.assertRaises(ValueError):
            native.artifact_refs({'source_manifest':{'schema':native.SOURCE_SCHEMA,
                'runtime_paths':[str(directory)],'source_files':[{'path':str(file),'sha256':'0'*64}]}})

    def test_configuration_hardware_query_requires_parent_lease(self):
        cfg={'configuration_gpu_uuid':'GPU-test','configuration_lease_identity':'h34-configure-2'}
        with patch.dict(native.os.environ, {}, clear=True):
            with self.assertRaises(ValueError): native.configuration_environment(cfg)
        with patch.dict(native.os.environ, {'PROTEA_LEASE_IDENTITY':'h34-configure-2'}):
            env=native.configuration_environment(cfg)
            self.assertEqual(env['CUDA_VISIBLE_DEVICES'],'GPU-test')
            self.assertEqual(env['HF_HUB_OFFLINE'],'1')
        with patch.dict(native.os.environ, {'PROTEA_LEASE_IDENTITY':'other'}):
            with self.assertRaises(ValueError): native.configuration_environment(cfg)

    def test_new_preparation_attempt_never_reuses_previous_assets(self):
        first=self.root/'assets'; first.mkdir()
        cfg={'root':str(self.root),'assets_dir':str(self.root/'assets-v2')}
        self.assertEqual(native.fresh_assets_dir(cfg),(self.root/'assets-v2').resolve())
        cfg['assets_dir']=str(first)
        with self.assertRaises(FileExistsError): native.fresh_assets_dir(cfg)
        cfg['assets_dir']=str(self.root.parent/'outside')
        with self.assertRaises(ValueError): native.fresh_assets_dir(cfg)

    def test_cpu_configuration_masks_cuda_and_preserves_hash_bound_receipts(self):
        import types
        receipts = {}
        for key in ('receipt', 'bridge', 'launcher'):
            path = self.root / key
            path.write_text('{}')
            receipts[key] = native.ref(path)
        validator = unittest.mock.Mock(return_value={'architecture': [8, 0]})
        module = types.SimpleNamespace(validate_receipt=validator)
        with patch.dict(native.sys.modules, {'protein_memory.workflows.protein.infrastructure.cpu_config': module}):
            env = native.configuration_environment({'cpu_configuration': receipts})
        self.assertEqual(env['CUDA_VISIBLE_DEVICES'], '')
        self.assertEqual(env['H34_CPU_CONFIG_SHA256'], receipts['receipt']['sha256'])
        self.assertNotIn('PROTEA_LEASE_IDENTITY', env)
        validator.assert_called_once_with(receipts['receipt']['path'], receipts['receipt']['sha256'])
        Path(receipts['bridge']['path']).write_text('changed')
        with self.assertRaises(ValueError):
            native.configuration_environment({'cpu_configuration': receipts})

    def test_native_architecture_checks_actual_leased_gpu_before_inference(self):
        import types
        manifest = {'model_python': '/synthetic/python', 'configuration_hardware_query': {
            'mode': 'cpu_declared_architecture', 'receipts': {
                'receipt': {'path': '/synthetic/receipt', 'sha256': '0'*64}}}}
        module = types.SimpleNamespace(validate_receipt=lambda *_: {'architecture': [8, 0]})
        with patch.dict(native.sys.modules, {'protein_memory.workflows.protein.infrastructure.cpu_config': module}), patch.object(native.subprocess, 'run') as run:
            run.return_value = types.SimpleNamespace(stdout='[8,0]\n')
            native.verify_runtime_architecture(manifest, 'GPU-leased')
            self.assertEqual(run.call_args.kwargs['env']['CUDA_VISIBLE_DEVICES'], 'GPU-leased')
            run.return_value.stdout = '[9,0]\n'
            with self.assertRaises(ValueError): native.verify_runtime_architecture(manifest, 'GPU-leased')


if __name__ == '__main__': unittest.main()
