"""Fresh H34 source preparation and sealed original-plus-nine native panels.

The standard-library control layer is independently testable. Native imports
occur only inside prepare/native_backend, in a dedicated worker process.
"""
from __future__ import annotations

# Native workers keep their registered legacy imports in a separate process.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    import types as _types
    __package__ = "_protea_native_workflow"
    _namespace = _types.ModuleType(__package__)
    _namespace.__path__ = [str(_Path(__file__).resolve().parent)]
    _sys.modules.setdefault(__package__, _namespace)
    # Load discovery.common into the legacy namespace for subprocess isolation
    import importlib.util as _util
    _common_path = _Path(__file__).resolve().parents[2] / "discovery" / "common.py"
    _common_spec = _util.spec_from_file_location(f"{__package__}.common", _common_path)
    _common = _util.module_from_spec(_common_spec)
    _sys.modules[f"{__package__}.common"] = _common
    _common_spec.loader.exec_module(_common)


import argparse
import ast
import asyncio
import copy
from datetime import datetime, timezone
import fcntl
import hashlib
import importlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

SOURCE_SCHEMA = 'h34-native-source-manifest-v1'
REG_SCHEMA = 'h34-native-registration-v1'
PANEL_SCHEMA = 'h34-native-panel-v1'
SCOPE, PROTOCOL = 'human-antibody-panel-v1', 'H34-v1'
TARGETS = ('PDL1', 'HER2', 'EGFR', 'IL7RA', 'TNF')
TRAINING_TARGETS = ('PDL1', 'HER2', 'IL7RA')
STUDY_LIMITS = {'backbone': 40, 'mpnn': 400, 'fold': 400}
REFERENCE = dict(temperature=.2, mode='none', strength=0, site_scope='all_cdr')
ACTIONS = {
    'a1': dict(REFERENCE, temperature=.1), 'a2': dict(REFERENCE, temperature=.3),
    **{f'a{i}': dict(temperature=.2, mode='plausible_alternative', strength=strength, site_scope=scope)
       for i, (scope, strength) in enumerate(((s, v) for s in ('contact_cdr', 'all_cdr', 'noncontact_cdr')
                                             for v in (.5, 1)), 3)},
    'a9': dict(temperature=.3, mode='plausible_alternative', strength=.5, site_scope='contact_cdr'),
}
PER_INPUT = {'backbone': 1, 'mpnn': 10, 'fold': 10}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def read(path): return json.loads(Path(path).read_text())


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''): h.update(block)
    return h.hexdigest()


def ref(path): return {'path': str(Path(path).resolve()), 'sha256': sha(path)}


def verify(receipt):
    if sha(receipt['path']) != receipt['sha256']:
        raise ValueError('Hash-bound artifact changed: ' + receipt['path'])
    return Path(receipt['path'])


def now(): return datetime.now(timezone.utc).isoformat()


def exclusive(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Atomic publication without overwrite. A crash leaves only a disposable
    # temporary file; the permanent operation claim still forbids a retry.
    temporary = path.with_name('.' + path.name + '.pending-' + str(os.getpid()))
    with temporary.open('x') as stream:
        stream.write(canonical(value) + '\n'); stream.flush(); os.fsync(stream.fileno())
    try: os.link(temporary, path)
    finally: temporary.unlink()
    with _directory_fd(path.parent) as fd:
        os.fsync(fd)


class _directory_fd:
    def __init__(self, path): self.path = path
    def __enter__(self): self.fd = os.open(self.path, os.O_RDONLY); return self.fd
    def __exit__(self, *_): os.close(self.fd)


def append(path, value):
    with Path(path).open('a') as stream:
        stream.write(canonical(value) + '\n'); stream.flush(); os.fsync(stream.fileno())


def study_inputs():
    result = []
    for round_id in range(1, 6):
        for lineage in (0, 1):
            for slot, target in enumerate(TRAINING_TARGETS):
                result.append(dict(id=f'train-l{lineage}-r{round_id}-s{slot}', split='training',
                                   lineage=lineage, round=round_id, target=target,
                                   seed=3600000 + lineage*100000 + round_id*1000 + slot))
    for i in range(10):
        result.append(dict(id=f'heldout-{i+1:02}', split='heldout', lineage=None,
                           round=None, target=TARGETS[i//2], seed=3680001+i))
    return result


class BudgetViolation(RuntimeError): pass
class FatalNativeFailure(RuntimeError): pass


def check_stop(root):
    if any((Path(root) / x).exists() for x in ('STOP', 'STOP_REQUESTED', 'stop-requested.json')):
        raise FatalNativeFailure('H34 stop requested')


class Budget:
    def __init__(self, registration, input_id):
        self.reg, self.root, self.input_id = registration, Path(registration['root']), input_id
        self.root.mkdir(parents=True, exist_ok=True)

    def rows(self):
        path = self.root / 'native-reservations.jsonl'
        return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []

    def counts(self):
        rows = self.rows()
        return {kind: sum(r['input_id'] == self.input_id and r['kind'] == kind for r in rows)
                for kind in PER_INPUT}

    def reserve(self, kind, call_id):
        if kind not in PER_INPUT: raise BudgetViolation('Unknown native call kind')
        with (self.root / 'native-reservations.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX); check_stop(self.root)
            rows = self.rows()
            if any(r['call_id'] == call_id for r in rows): raise BudgetViolation('Duplicate native call')
            if sum(r['kind'] == kind for r in rows) >= self.reg['limits'][kind]:
                raise BudgetViolation('Global native cap reached: ' + kind)
            if sum(r['input_id'] == self.input_id and r['kind'] == kind for r in rows) >= PER_INPUT[kind]:
                raise BudgetViolation('Per-input native cap reached: ' + kind)
            append(self.root / 'native-reservations.jsonl', dict(kind=kind, call_id=call_id,
                   input_id=self.input_id, reserved_at=now(), charged_before_call=True))


def ordinary_failure(exc):
    return (isinstance(exc, (TimeoutError, asyncio.TimeoutError)) or
            type(exc).__name__ == 'CalledProcessError' or
            (isinstance(exc, RuntimeError) and (re.fullmatch(r'[A-Za-z0-9_-]+ exited -?[0-9]+', str(exc)) or
                                              str(exc) == 'Independent complex refold failed')) or
            (isinstance(exc, ValueError) and str(exc) == 'No CDR sequence redesign'))


def artifact_refs(value):
    """Capture files; runtime import roots and prepared inputs are directories."""
    found = {}
    if isinstance(value, dict):
        for key, item in value.items():
            if key == 'runtime_paths':
                if not isinstance(item, list) or any(not isinstance(p, str) or not p for p in item):
                    raise ValueError('Runtime import roots must be a list of directory paths')
                for dirname in item:
                    path = Path(dirname)
                    path.stat()  # Missing declared import roots remain errors.
                    if not path.is_dir(): raise NotADirectoryError(str(path))
            elif isinstance(item, str) and (key.endswith('_path') or key in ('evaluation_request', 'path')):
                path = Path(item)
                if key == 'mpnn_input_path' and path.is_dir():
                    for name in ('input.json', 'complex.pdb', 'fixed.json'):
                        if (path / name).is_file(): found[str((path / name).resolve())] = ref(path / name)
                else:
                    # These fields declare files. Do not hide a missing file
                    # or an accidental directory by filtering on is_file().
                    receipt = ref(path)
                    hash_key = ('sha256' if key == 'path' else
                                key[:-5]+'_sha256' if key.endswith('_path') else key+'_sha256')
                    if hash_key in value and value[hash_key] != receipt['sha256']:
                        raise ValueError('Native receipt hash differs from artifact: '+str(path))
                    found[str(path.resolve())] = receipt
            elif key.endswith('_paths') and isinstance(item, list):
                for filename in item:
                    receipt = ref(filename)
                    found[receipt['path']] = receipt
            elif isinstance(item, (dict, list)):
                for receipt in artifact_refs(item): found[receipt['path']] = receipt
        for key in ('metrics_path', 'evaluation_request'):
            if value.get(key):
                folder = Path(value[key]).parent
                for name in ('result.json', 'fold-config.json', 'sequence-only.json'):
                    if (folder / name).is_file(): found[str((folder / name).resolve())] = ref(folder / name)
    elif isinstance(value, list):
        for item in value:
            for receipt in artifact_refs(item): found[receipt['path']] = receipt
    return sorted(found.values(), key=lambda r: r['path'])


def verify_saved(record):
    for receipt in record.get('receipts', []): verify(receipt)


class OperationCache:
    def __init__(self, folder, budget, backend):
        self.folder, self.budget, self.backend = Path(folder), budget, backend
        self.folder.mkdir(parents=True, exist_ok=True)

    async def call(self, kind, call_id, invoke):
        stem = hashlib.sha256(call_id.encode()).hexdigest()
        result_path, claim_path = self.folder / (stem+'.json'), self.folder / (stem+'.claim')
        if result_path.exists():
            record = read(result_path); verify_saved(record)
            if record['status'] == 'completed': self.backend.artifacts[call_id] = record['result']
            if record.get('fatal'): raise FatalNativeFailure(record['error'])
            return record
        if claim_path.exists():
            record = dict(status='failed', fatal=True, kind=kind, call_id=call_id,
                          error_type='InterruptedOperation', error='Interrupted native claim; retry prohibited',
                          receipts=[], recorded_at=now())
            exclusive(result_path, record)
            raise FatalNativeFailure(record['error'])
        exclusive(claim_path, dict(kind=kind, call_id=call_id, claimed_at=now()))
        try:
            self.budget.reserve(kind, call_id)
            result = await invoke()
            if result.get('status') != 'completed': raise ValueError('Native method returned no completed receipt')
            receipts = artifact_refs(result)
            record = dict(status='completed', kind=kind, call_id=call_id, result=result,
                          receipts=receipts, recorded_at=now())
        except Exception as exc:
            record = dict(status='failed', fatal=not ordinary_failure(exc), kind=kind, call_id=call_id,
                          error_type=type(exc).__name__, error=str(exc), receipts=[], recorded_at=now())
            if hasattr(self.backend, 'folder'):
                folder = self.backend.folder(call_id)
                if folder.exists():
                    record['receipts'] = [ref(p) for p in sorted(folder.rglob('*')) if p.is_file()]
            exclusive(result_path, record)
            if record['fatal']: raise FatalNativeFailure(str(exc)) from exc
            return record
        exclusive(result_path, record)
        return record


def missing(action, reason):
    return dict(action_id=action, status='missing', raw_iptm=None, raw_metrics=None,
                admission=None, utility=None, geometry=None, receipts=[], error=reason)


def failed_action(action, record, design=None):
    return dict(missing(action, record.get('error', 'native_failure')), status='failed',
                failure_stage=record['kind'], failure=record, design=design,
                receipts=record.get('receipts', []))


def measured(action, design, fold, receipts):
    verify({'path': fold['metrics_path'], 'sha256': fold['metrics_sha256']})
    raw = read(fold['metrics_path'])
    score, admission = raw.get('antigen_binder_pair_iptm_mean'), raw.get('original_antigen_admission')
    if type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 1:
        raise ValueError('Invalid or missing raw interface iPTM')
    if not isinstance(admission, dict) or type(admission.get('admitted')) is not bool or not admission.get('reason'):
        raise ValueError('Explicit original-antigen admission receipt required')
    return dict(action_id=action, status='completed', raw_metrics=raw, raw_iptm=score,
                admission=admission, utility=score if admission['admitted'] else 0.0,
                geometry=raw.get('original_antigen_proxy'), design=design, refold=fold,
                receipts=receipts, measurement_tier='predicted', available_at=now())


def claim_group(reg, input_id, group):
    root = Path(reg['root'])
    with (root / 'native-groups.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = root / 'native-groups.jsonl'
        rows = [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []
        if group in set(reg['excluded_groups']): raise FatalNativeFailure('Generated group is excluded prior evidence')
        prior = [x for x in rows if x['group_id'] == group]
        if prior and any(x['input_id'] != input_id for x in prior): raise FatalNativeFailure('Generated group reused by another input')
        if not prior: append(path, dict(group_id=group, input_id=input_id, claimed_at=now()))


def preaction_query(panel):
    original = panel.get('original')
    if not original or not panel.get('context_id'): raise ValueError('Original observation unavailable')
    return dict(id=panel['group_id'], query_id=panel['group_id'], group=panel['group_id'],
                group_id=panel['group_id'], context_id=panel['context_id'], scope=SCOPE, protocol=PROTOCOL,
                target=panel['input']['target'], condition=copy.deepcopy(original['condition']),
                retrieval_input=copy.deepcopy(original['retrieval_input']),
                preaction_at=original['preaction_at'])


async def run_panel(reg, spec, backend, hooks):
    if reg.get('schema') != REG_SCHEMA or reg.get('catalog') != ACTIONS:
        raise ValueError('Unregistered native configuration')
    if spec not in reg['inputs'] or not re.fullmatch(r'[a-zA-Z0-9_-]+', spec['id']):
        raise ValueError('Unknown or invalid input specification')
    folder = Path(reg['root']) / 'sealed-native' / spec['id']
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / 'worker.lock').open('a') as lock:
        try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc: raise RuntimeError('Panel worker already active') from exc
        table_path = folder / 'panel.json'
        if table_path.exists():
            panel = read(table_path)
            if panel['input'] != spec: raise ValueError('Cached input specification changed')
            verify_saved(panel)
            return panel
        budget = Budget(reg, spec['id'])
        cache = OperationCache(folder / 'operations', budget, backend)
        panel = dict(schema=PANEL_SCHEMA, scope=SCOPE, protocol=PROTOCOL, input=spec,
                     group_id=None, context_id=None, original=None, actions={}, created_at=now(),
                     source_manifest=reg['source_manifest'], measurement_tier='predicted')
        prefix = f"protein-memory:{spec['id']}"
        backbone_id = prefix+':backbone'
        b = await cache.call('backbone', backbone_id,
              lambda: backend.generate_backbone(backbone_id, steps=350, seed=spec['seed']))
        if b['status'] != 'completed':
            panel['actions'] = {a: missing(a, 'backbone_unavailable') for a in ['reference', *ACTIONS]}
            panel['backbone_failure'] = b
        else:
            backbone = b['result']; panel['backbone'] = backbone
            if hasattr(backend, 'bind_backbone'): backend.bind_backbone(backbone)
            group = sha(backbone['structure_path'])
            if group != backbone['structure_sha256']: raise FatalNativeFailure('Generated structure receipt mismatch')
            panel['group_id'] = group
            claim_group(reg, spec['id'], group)
            async def action(action_id, policy, positions, selection):
                design_id, fold_id = prefix+':mpnn:'+action_id, prefix+':fold:'+action_id
                d = await cache.call('mpnn', design_id, lambda: backend.design_sequence(
                    design_id, backbone_id=backbone_id, temperature=policy['temperature'],
                    seed=spec['seed']+1, positions=positions, strength=policy['strength']))
                if d['status'] != 'completed': return failed_action(action_id, d)
                f = await cache.call('fold', fold_id, lambda: backend.refold_sequence(
                    fold_id, design_id=design_id, seed=spec['seed']+2))
                if f['status'] != 'completed': return failed_action(action_id, f, d['result'])
                result = measured(action_id, d['result'], f['result'], d['receipts']+f['receipts'])
                result.update(policy=policy, selection=selection)
                return result
            reference = await action('reference', REFERENCE, [], {'selection_status': 'original'})
            panel['actions']['reference'] = reference
            if reference['status'] == 'completed':
                original_path = folder / 'original.json'
                if original_path.exists():
                    original = read(original_path); verify_saved(original)
                else:
                    original = hooks.original(backbone, reference['design'], reference['refold'])
                    original.update(design=reference['design'], refold=reference['refold'],
                                    preaction_at=now(), metrics=reference['raw_metrics'])
                    original['receipts'] = artifact_refs(original)
                    exclusive(original_path, original)
                panel['original'] = original
                panel['context_id'] = sha(reference['refold']['structure_path'])
                if panel['context_id'] != reference['refold']['structure_sha256']:
                    raise FatalNativeFailure('Original structure receipt mismatch')
                for action_id, policy in ACTIONS.items():
                    positions, selection = hooks.positions(policy, original)
                    panel['actions'][action_id] = await action(action_id, policy, positions, selection)
            else:
                panel['actions'].update({a: missing(a, 'original_unavailable') for a in ACTIONS})
        panel['counts'] = budget.counts()
        panel['completed_at'] = now()
        panel['status'] = 'complete' if panel['original'] else 'original_unavailable'
        panel['receipts'] = artifact_refs(panel)
        exclusive(table_path, panel)
        return panel


def bind_chains(prep, sequences, current, source):
    """Bind actual current auth/label IDs to actual public source identities."""
    by_current = {x['auth']: x for x in current}
    by_source = {x['label']: x for x in source}
    if len(by_current) != len(current) or len(by_source) != len(source):
        raise ValueError('Ambiguous polymer chain identities')
    if set(by_current) != set(sequences) or set(prep['source_chain_map']) != set(sequences):
        raise ValueError('Current/prepared chain set differs')
    chains = []
    for chain in sorted(sequences):
        actual = by_current[chain]
        if actual['sequence'] != sequences[chain]: raise ValueError('Original structure/sequence binding differs')
        src = by_source[prep['source_chain_map'][chain]]
        if not src['entity'] or not src['auth'] or not src['label']:
            raise ValueError('Source chain identity incomplete')
        chains.append(dict(current_auth_asym_id=actual['auth'], current_label_asym_id=actual['label'],
                           source_auth_asym_id=src['auth'], source_label_asym_id=src['label'],
                           source_entity_id=src['entity'], role='binder' if chain in prep['roles'] else 'antigen'))
    binders = {c: sequences[c] for c in sorted(prep['roles'])}
    heavy = [c for c in binders if str(prep['roles'][c]).upper() in {'H', 'HEAVY', 'VHH'}]
    primary = heavy[0] if len(heavy) == 1 else (next(iter(binders)) if len(binders) == 1 else None)
    if primary is None: raise ValueError('No unique explicit binder chain for retrieval')
    sequence = binders[primary]
    return dict(chains=chains, binder_sequences=binders, binder_chain_id=primary, binder_sequence=sequence,
                binder_sequence_sha256=hashlib.sha256(sequence.encode()).hexdigest(), sequence_binding_verified=True)


def structure_chains(path, allowed_labels=None):
    import gemmi
    model = gemmi.read_structure(str(path))[0]
    rows = []
    for chain in model:
        labels = {}
        for residue in chain:
            if allowed_labels is not None and residue.subchain not in allowed_labels: continue
            info = gemmi.find_tabulated_residue(residue.name)
            if residue.label_seq is None or not info.is_amino_acid(): continue
            if info.one_letter_code not in 'ACDEFGHIKLMNPQRSTVWY':
                raise ValueError('Noncanonical polymer residue in chain binding')
            labels.setdefault(residue.subchain, []).append(residue)
        for label, residues in labels.items():
            entities = {str(r.entity_id) for r in residues}
            if len(entities) != 1: raise ValueError('Mixed source polymer entities')
            rows.append(dict(auth=chain.name, label=label, entity=next(iter(entities)),
                             sequence=''.join(gemmi.find_tabulated_residue(r.name).one_letter_code for r in residues)))
    return rows


class NativeHooks:
    def __init__(self, target):
        self.target = target
        from benchmarks.agent_structure_factorial.features import geometry
        from benchmarks.agent_structure_factorial.policy import select_positions
        from benchmarks.sla_memory.evidence import condition_from_original
        self.geometry, self.select_positions, self.condition_from_original = geometry, select_positions, condition_from_original

    def positions(self, policy, original):
        import numpy as np
        design = original['design']
        prep = read(Path(design['mpnn_input_path']) / 'input.json')
        with np.load(design['probabilities_path']) as probabilities:
            return self.select_positions(policy, prep, design['sequences'], probabilities, original['geometry'])

    def original(self, backbone, design, fold):
        import numpy as np
        mapping_path = Path(design['mpnn_input_path']) / 'input.json'
        prep = read(mapping_path)
        geom = self.geometry(prep['pdb_path'], prep)
        # Explicitly validate the native probability sample/sequence binding
        # before admitting any pre-action scalar derived from these arrays.
        with np.load(design['probabilities_path']) as probabilities:
            self.select_positions(REFERENCE, prep, design['sequences'], probabilities, geom)
        condition = self.condition_from_original(design, self.geometry)
        annotation = read(verify(self.target['annotation']))
        selected = {(x['auth_id'], x['label_ids'][0]) for x in annotation['chains']}
        binding = bind_chains(prep, design['sequences'], structure_chains(fold['structure_path']),
                              structure_chains(verify(self.target['source']), {x[1] for x in selected}))
        if any((x['source_auth_asym_id'], x['source_label_asym_id']) not in selected for x in binding['chains']):
            raise ValueError('Native source chain absent from approved annotation')
        for item in binding['chains']:
            expected = 'binder' if item['source_auth_asym_id'] in annotation['antibody_mapping'] else 'antigen'
            if item['role'] != expected: raise ValueError('Native binder/antigen role differs from source annotation')
        stamp = now()
        retrieval = dict(binding, structure=ref(fold['structure_path']), prepared_chain_mapping=ref(mapping_path),
                         source_structure=self.target['source'], source_annotation_refs=[self.target['annotation'],
                         *self.target.get('source_annotation_refs', [])], metrics=ref(fold['metrics_path']),
                         current_metrics_receipt=ref(fold['metrics_path']), available_at=stamp, preaction_at=stamp,
                         target=self.target['target'], target_accession=self.target.get('target_accession'),
                         scope=SCOPE, protocol=PROTOCOL)
        return dict(condition=condition, geometry=geom, retrieval_input=retrieval)


def import_runtime(paths):
    for path in reversed(paths):
        p = Path(path).resolve()
        if not p.is_dir(): raise ValueError('Missing declared runtime import root: '+str(p))
        sys.path.insert(0, str(p))
    modules = {}
    for name in ('benchmarks.antibody_panel.panel_backend', 'benchmarks.antibody_panel.prepare_mpnn_cropped',
                 'benchmarks.agent_bias_trigger.backend', 'benchmarks.antibody_panel.crop_source',
                 'benchmarks.antibody_panel.configure_panel', 'benchmarks.agent_structure_factorial.features',
                 'benchmarks.agent_structure_factorial.policy', 'benchmarks.sla_memory.evidence',
                 'opendde_harness.plugin.protein_design.servers.backends.fold'):
        key = 'bias_backend' if name == 'benchmarks.agent_bias_trigger.backend' else name.rsplit('.', 1)[-1]
        modules[key] = importlib.import_module(name)
    return modules


def imported_receipts():
    paths = set()
    for name, module in list(sys.modules.items()):
        filename = getattr(module, '__file__', None)
        if name.startswith(('benchmarks.', 'protein_memory.', 'opendde_harness.')) and filename and filename.endswith('.py'):
            paths.add(str(Path(filename).resolve()))
    return [ref(path) for path in sorted(paths)]


def inside(path, parent):
    try: Path(path).resolve().relative_to(Path(parent).resolve()); return True
    except ValueError: return False


def copy_receipt(receipt, target):
    source = verify(receipt)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open('rb') as src, target.open('xb') as dst:
        shutil.copyfileobj(src, dst); dst.flush(); os.fsync(dst.fileno())
    result = ref(target)
    if result['sha256'] != receipt['sha256']: raise ValueError('Source copy hash mismatch')
    return result


def native_dependencies(config, modules):
    """Hash actual subprocess implementations and registered checkpoint files."""
    worker = Path(modules['bias_backend'].__file__).with_name('mpnn_worker.py')
    constants = {}
    for node in ast.parse(worker.read_text()).body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id in {'UTILS', 'CLI'} and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Name) and node.value.func.id == 'Path'
                and len(node.value.args) == 1 and isinstance(node.value.args[0], ast.Constant)):
            constants[node.targets[0].id] = Path(node.value.args[0].value)
    if set(constants) != {'UTILS', 'CLI'}: raise ValueError('Native MPNN implementation path contract changed')
    mpnn = dict(worker=ref(worker), cli=ref(constants['CLI']), utility=ref(constants['UTILS']/'protein_mpnn_utils.py'))
    backend = read(verify(config['backend_config']))
    assets = [ref(backend[k]) for k in ('generator_checkpoint','inverse_checkpoint','refold_checkpoint','affinity_checkpoint','mpnn_weights')]
    assets.extend([ref(backend['boltzgen_cli']), ref(backend['opendde_refold']['checkpoint_path'])])
    if assets[-1]['sha256'] != backend['opendde_refold']['checkpoint_sha256']:
        raise ValueError('Warm OpenDDE checkpoint differs from registered backend')
    for producer in backend.get('validated_refold_manifest', {}).get('confidence', {}).get('producer_sources', []):
        verify(producer); assets.append(producer)
    fold_file = modules['fold'].__file__
    if sha(fold_file) != backend['opendde_refold']['fold_source_sha256']:
        raise ValueError('Warm Fold backend differs from registered implementation')
    return mpnn, assets


def configuration_environment(config):
    if 'cpu_configuration' in config:
        cpu = config['cpu_configuration']
        for key in ('receipt', 'bridge', 'launcher'):
            verify(cpu[key])
        from .cpu_config import validate_receipt
        validate_receipt(cpu['receipt']['path'], cpu['receipt']['sha256'])
        return dict(CUDA_VISIBLE_DEVICES='', H34_CPU_CONFIG_RECEIPT=cpu['receipt']['path'],
                    H34_CPU_CONFIG_SHA256=cpu['receipt']['sha256'], WANDB_MODE='disabled',
                    HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    gpu = config.get('configuration_gpu_uuid')
    identity = os.environ.get('PROTEA_LEASE_IDENTITY')
    if not isinstance(gpu, str) or not re.fullmatch(r'GPU-[A-Za-z0-9-]+', gpu):
        raise ValueError('Configuration hardware query requires an explicit GPU UUID')
    if not identity or not identity.strip(): raise ValueError('Parent configuration GPU lease identity required')
    if config.get('configuration_lease_identity', identity) != identity:
        raise ValueError('Configuration GPU lease identity differs from parent environment')
    return dict(CUDA_VISIBLE_DEVICES=gpu, PROTEA_LEASE_IDENTITY=identity, WANDB_MODE='disabled',
                HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')


def fresh_assets_dir(config):
    root = Path(config['root']).resolve()
    assets = Path(config.get('assets_dir', root/'assets')).resolve()
    if assets == root or not inside(assets, root): raise ValueError('Fresh assets must be inside the H34 root')
    if assets.exists(): raise FileExistsError('Preserve existing preparation assets; select a new attempt directory')
    if (root/'source-manifest.json').exists(): raise FileExistsError('Completed source manifest must not be replaced')
    return assets


def prepare_history_source(crop_path, output):
    """Normalize only chain names on a fresh public crop for the legacy mapper."""
    import gemmi
    if output.exists(): raise FileExistsError('History source already exists')
    structure = gemmi.read_structure(str(crop_path))
    if len(structure) != 1: raise ValueError('One source model required for history mapping')
    mapping = []
    for chain in structure[0]:
        labels = {r.subchain for r in chain if r.label_seq is not None}
        if len(labels) != 1 or not next(iter(labels)): raise ValueError('Ambiguous source label for history mapping')
        label = next(iter(labels))
        mapping.append(dict(source_auth_asym_id=chain.name, source_label_asym_id=label,
                            prepared_auth_asym_id=label))
        chain.name = label
    if len({m['prepared_auth_asym_id'] for m in mapping}) != len(mapping):
        raise ValueError('Duplicate normalized history chain')
    output.parent.mkdir(parents=True, exist_ok=True)
    structure.make_mmcif_document().write_file(str(output))
    return dict(schema='h34-history-source-chain-normalization-v1', source=ref(crop_path),
                output=ref(output), chains=mapping, coordinate_transform='none', scientific_started=False)


def prepare_sources(config):
    """Create fresh source assets with a declared configuration route; no inference."""
    root, approved = Path(config['root']).resolve(), Path(config['approved_source_root']).resolve()
    offline = configuration_environment(config)
    assets = fresh_assets_dir(config)
    if [x['target'] for x in config['targets']] != list(TARGETS):
        raise ValueError('Exact ordered five-target source manifest required')
    for target in config['targets']:
        for receipt in [target['annotation'], target['source'], *target.get('source_annotation_refs', [])]:
            if not inside(receipt['path'], approved): raise ValueError('Source outside approved public panel')
            verify(receipt)
        annotation = read(target['annotation']['path'])
        if annotation['target'] != target['target'] or annotation['source_sha256'] != target['source']['sha256']:
            raise ValueError('Approved target/source annotation mismatch')
    verify(config['backend_config'])
    for receipt in config.get('source_files', []): verify(receipt)
    for name in ('model_python', 'model_worker', 'mpnn_weights'):
        if not Path(config[name]).exists(): raise ValueError('Missing warm runtime asset: '+name)
    modules = import_runtime(config['runtime_paths'])
    mpnn_implementation, model_assets = native_dependencies(config, modules)
    assets.mkdir(parents=True, exist_ok=False)
    source_root, layout = assets / 'source', assets / 'legacy-layout'
    source_by_pdb = assets / 'cropped-by-pdb'
    backend_receipt = copy_receipt(config['backend_config'], assets / 'backend-config.json')
    configuration_backend = backend_receipt
    cpu_configuration = config.get('cpu_configuration')
    if cpu_configuration:
        # Keep the inference backend untouched. Only the configure-only caller
        # receives this separately recorded bridge executable.
        configured_backend = read(backend_receipt['path'])
        configured_backend['boltzgen_cli'] = str(verify(cpu_configuration['launcher']))
        exclusive(assets / 'configuration-only-backend.json', configured_backend)
        configuration_backend = ref(assets / 'configuration-only-backend.json')
    targets = []
    for target in config['targets']:
        name = target['target']; annotation = read(target['annotation']['path']); pdb = annotation['pdb']
        copied = dict(target)
        copied['annotation'] = copy_receipt(target['annotation'], source_root / 'annotation-v3' / name / 'mapping.json')
        copied['source'] = copy_receipt(target['source'], source_root / 'sources' / pdb / (pdb+'.cif'))
        copied['source_annotation_refs'] = [copy_receipt(r, source_root / 'metadata' / name / (str(i)+'-'+Path(r['path']).name))
                                            for i, r in enumerate(target.get('source_annotation_refs', []))]
        crop_path = layout / 'cropped-source-v3' / name / (pdb+'.cif')
        crop_result = modules['crop_source'].crop(Path(copied['annotation']['path']), Path(copied['source']['path']), crop_path)
        crop_receipt_path = crop_path.with_suffix('.crop.json')
        exclusive(crop_receipt_path, crop_result)
        copy_receipt(ref(crop_path), source_by_pdb / pdb / (pdb+'.cif'))
        copied.update(cropped=ref(crop_path), crop_receipt=ref(crop_receipt_path), pdb=pdb)
        targets.append(copied)
    previous = {key: os.environ.get(key) for key in offline}
    os.environ.update(offline)
    try:
        modules['configure_panel'].configure(source_by_pdb, source_root / 'annotation-v3',
                                              Path(configuration_backend['path']), layout / 'configure-cropped-v1')
    finally:
        for key, value in previous.items():
            if value is None: os.environ.pop(key, None)
            else: os.environ[key] = value
    report = read(layout / 'configure-cropped-v1' / 'configure-report.json')
    if len(report) != 5 or {r['target'] for r in report} != set(TARGETS) or any(r['status'] != 'passed' for r in report):
        raise ValueError('Fresh source configuration failed; native launch prohibited')
    prep_module = modules['prepare_mpnn_cropped']
    prep_module.SOURCE, prep_module.ROOT = source_root, layout
    for target in targets:
        configured = layout / 'configure-cropped-v1' / target['target'] / 'configured'
        config_path, configured_source = configured / 'config/design.yaml', configured / 'cdr-complex.cif'
        if not config_path.is_file() or not configured_source.is_file(): raise ValueError('Fresh configured source incomplete')
        prep_path = layout / 'mpnn-cropped-v1' / target['target']
        history_source = layout / 'history-source' / target['target'] / 'source-labels.cif'
        normalization = prepare_history_source(Path(target['cropped']['path']), history_source)
        normalization_path = history_source.with_suffix('.normalization.json')
        exclusive(normalization_path, normalization)
        prep_module.prepare(target['target'], generated_path=history_source, output_dir=prep_path)
        target.update(generator_config=ref(config_path), prepared=ref(prep_path / 'input.json'),
                      configured_source=ref(configured_source), history_source=ref(history_source),
                      history_normalization=ref(normalization_path))
    receipts = [ref(p) for p in sorted(assets.rglob('*')) if p.is_file()]
    if cpu_configuration:
        declared = read(verify(cpu_configuration['receipt']))
        configuration_info = dict(mode='cpu_declared_architecture', gpu_uuid=declared['gpu_uuid'],
                                  receipts=copy.deepcopy(cpu_configuration), scientific_inference_calls=0)
        configuration_sources = [*cpu_configuration.values(), declared['cli_source'], declared['hardware_inventory']]
    else:
        configuration_info = dict(mode='leased_gpu_hardware_query', gpu_uuid=offline['CUDA_VISIBLE_DEVICES'],
                                 parent_lease_identity=offline['PROTEA_LEASE_IDENTITY'], scientific_inference_calls=0)
        configuration_sources = []
    manifest = dict(schema=SOURCE_SCHEMA, root=str(root), source_root=str(source_root), legacy_layout=str(layout),
                    targets=targets, backend_config=backend_receipt, runtime_paths=config['runtime_paths'],
                    model_python=config['model_python'], model_worker=config['model_worker'], mpnn_weights=config['mpnn_weights'],
                    mpnn_implementation=mpnn_implementation, model_assets=model_assets,
                    source_files=list({r['path']: r for r in [*imported_receipts(), *config.get('source_files', []), *configuration_sources,
                                 *mpnn_implementation.values(), ref(__file__), ref(config['model_worker']), ref(config['model_python'])]}.values()),
                    receipts=receipts, scientific_started=False, native_inference_readiness_established=False,
                    configuration_hardware_query=configuration_info,
                    native_calls=dict.fromkeys(PER_INPUT, 0), prepared_at=now())
    exclusive(root / 'source-manifest.json', manifest)
    return manifest


def validate_manifest(manifest):
    if manifest.get('schema') != SOURCE_SCHEMA or manifest.get('scientific_started') is not False:
        raise ValueError('Fresh source-only manifest required')
    if [x['target'] for x in manifest['targets']] != list(TARGETS): raise ValueError('Source panel target mismatch')
    for receipt in [*manifest['receipts'], *manifest['source_files'], *manifest['model_assets']]: verify(receipt)


def register(config):
    manifest = read(verify(config['source_manifest']))
    validate_manifest(manifest)
    excluded = read(verify(config['excluded_groups']))
    if (not isinstance(excluded, list) or len(excluded) != len(set(excluded)) or
            any(not isinstance(x, str) or not re.fullmatch('[0-9a-f]{64}', x) for x in excluded)):
        raise ValueError('Exclusion list must contain unique exact group hashes')
    specs = config.get('inputs', study_inputs())
    if specs != study_inputs(): raise ValueError('Registered H34 split/lineage/round/target/seed schedule differs')
    if config.get('limits', STUDY_LIMITS) != STUDY_LIMITS:
        raise ValueError('H34 study call caps differ')
    gpus = config.get('gpu_uuids', [config['gpu_uuid']] if config.get('gpu_uuid') else [])
    if (not isinstance(gpus, list) or not gpus or len(gpus) != len(set(gpus)) or
            any(not isinstance(x, str) or not re.fullmatch(r'GPU-[A-Za-z0-9-]+', x) for x in gpus)):
        raise ValueError('Explicit unique GPU UUID inventory required')
    root = Path(config['root']).resolve()
    if str(root) != manifest['root']: raise ValueError('Manifest/registration root mismatch')
    registration = dict(schema=REG_SCHEMA, root=str(root), scope=SCOPE, protocol=PROTOCOL,
                        source_manifest=manifest, source_manifest_receipt=config['source_manifest'],
                        excluded_groups=excluded, excluded_groups_receipt=config['excluded_groups'],
                        inputs=specs, catalog=ACTIONS, reference=REFERENCE, sampling_steps=350,
                        limits=dict(STUDY_LIMITS), per_input_limits=PER_INPUT,
                        gpu_uuids=gpus, registered_at=now(), native_launched=False)
    if 'predecessor' in config:
        verify(config['predecessor'])
        registration.update({key: copy.deepcopy(config[key]) for key in
                             ('predecessor', 'prior_charged_counts', 'cumulative_caps')})
    exclusive(root / 'native-registration.json', registration)
    return registration


def select_gpu(reg, requested):
    allowed = reg['gpu_uuids']
    gpu = requested if requested is not None else (allowed[0] if len(allowed) == 1 else None)
    if gpu not in allowed: raise ValueError('Explicit selected GPU must belong to registered inventory')
    return gpu


def verify_runtime_architecture(manifest, gpu_uuid):
    """Check the actual leased device before the unchanged native CLI runs."""
    info = manifest.get('configuration_hardware_query', {})
    if info.get('mode') != 'cpu_declared_architecture':
        return
    from .cpu_config import validate_receipt
    receipt = info['receipts']['receipt']
    declared = validate_receipt(receipt['path'], receipt['sha256'])
    expected = declared['architecture']
    code = 'import json,torch; print(json.dumps(list(torch.cuda.get_device_capability(0))))'
    result = subprocess.run([manifest['model_python'], '-c', code], check=True, capture_output=True,
                            text=True, timeout=90, env={**os.environ, 'CUDA_VISIBLE_DEVICES': gpu_uuid})
    if json.loads(result.stdout.strip()) != list(expected):
        raise ValueError('Leased GPU capability differs from the configuration architecture')


def verify_imported_sources(expected_receipts, observed_receipts=None):
    """Compare physical source identity across archive aliases, with exact hashes."""
    expected = {}
    for receipt in expected_receipts:
        identity = str(Path(receipt['path']).resolve(strict=True))
        if identity in expected and expected[identity] != receipt['sha256']:
            raise ValueError('Conflicting sealed source aliases')
        expected[identity] = receipt['sha256']
    for receipt in imported_receipts() if observed_receipts is None else observed_receipts:
        identity = str(Path(receipt['path']).resolve(strict=True))
        if expected.get(identity) != receipt['sha256']:
            raise ValueError('Native import differs from sealed sources')


def native_backend(reg, spec, gpu_uuid=None):
    if (reg.get('inputs') != study_inputs() or reg.get('limits') != STUDY_LIMITS
            or reg.get('per_input_limits') != PER_INPUT or reg.get('sampling_steps') != 350
            or reg.get('catalog') != ACTIONS or reg.get('reference') != REFERENCE
            or (reg.get('scope'),reg.get('protocol')) != (SCOPE,PROTOCOL)):
        raise ValueError('Native registration differs from frozen H34 study')
    # Install ownership before any runtime import can launch a native child.
    # The scheduler supplies the per-input directory and inherited GPU lease.
    from .infrastructure.processes import install
    install()
    manifest = reg['source_manifest']; validate_manifest(manifest)
    verify_runtime_architecture(manifest, select_gpu(reg, gpu_uuid))
    modules = import_runtime(manifest['runtime_paths'])
    # Fail closed if import resolution has selected a source outside the sealed
    # module set (including an unexpected local protein_memory package).
    verify_imported_sources(manifest['source_files'])
    panel, prep, bias = modules['panel_backend'], modules['prepare_mpnn_cropped'], modules['bias_backend']
    panel.SOURCE = prep.SOURCE = Path(manifest['source_root'])
    panel.ROOT = prep.ROOT = Path(manifest['legacy_layout'])
    panel.MODEL_PY = bias.MODEL_PY = Path(manifest['model_python'])
    panel.MODEL_WORKER = Path(manifest['model_worker'])
    panel.MPNN_WEIGHTS = bias.MPNN_WEIGHTS = Path(manifest['mpnn_weights'])
    target = next(x for x in manifest['targets'] if x['target'] == spec['target'])
    class Backend(bias.BiasBackend):
        def __init__(self):
            self.target, self.gpu_uuid = spec['target'], select_gpu(reg, gpu_uuid)
            self.output = Path(reg['root']) / 'sealed-native' / spec['id'] / 'native'
            self.output.mkdir(parents=True, exist_ok=True)
            self.annotation = read(verify(target['annotation'])); self.pdb = self.annotation['pdb']
            self.source_path, self.cropped_path = verify(target['source']), verify(target['cropped'])
            self.generator_config = verify(target['generator_config'])
            self.history_prep = read(verify(target['prepared']))
            self.refold_config = read(verify(manifest['backend_config']))['opendde_refold']
            self.artifacts = {}; self.original_sequences = self._original_sequences()
            self.binder_chains = set(self.history_prep['roles'])
            self.cdr_positions = {c:{r['index'] for r in self.history_prep['mapping'][c] if r['redesign']}
                                  for c in self.binder_chains}
        async def generate_backbone(self, *args, **kwargs):
            result = await super().generate_backbone(*args, **kwargs)
            self.bind_backbone(result)
            return result
        def bind_backbone(self, result):
            prepared = read(Path(result['mpnn_input_path']) / 'input.json')
            self.binder_chains = set(prepared['roles'])
            self.cdr_positions = {c:{r['index'] for r in prepared['mapping'][c] if r['redesign']}
                                  for c in self.binder_chains}
        async def design_sequence(self, *args, **kwargs):
            result = await super().design_sequence(*args, **kwargs)
            receipt = read(result['sampler_receipt_path'])
            expected = manifest['mpnn_implementation']
            if (receipt['utility_sha256'] != expected['utility']['sha256'] or
                    receipt['cli_sha256'] != expected['cli']['sha256']):
                raise ValueError('Executed MPNN implementation differs from source manifest')
            return result
        async def evaluate_sequence(self, call_id, *args, **kwargs):
            result = await super().evaluate_sequence(call_id, *args, **kwargs)
            native_result = self.folder(call_id) / 'evaluation/result.json'
            raw = read(native_result)
            result.update(native_refold_result_path=str(native_result), native_refold_result_sha256=sha(native_result),
                          confidence_paths=raw['confidence_paths'], atom_confidence_path=raw['atom_confidence_path'])
            self.artifacts[call_id] = result
            return result
    return Backend(), NativeHooks(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('prepare', 'register'):
        commands.add_parser(name).add_argument('--config', type=Path, required=True)
    run = commands.add_parser('run-panel')
    run.add_argument('--registration', type=Path, required=True)
    run.add_argument('--input-id', required=True)
    run.add_argument('--gpu-uuid')
    commands.add_parser('study-inputs')
    args = parser.parse_args()
    if args.command in {'prepare', 'run-panel'} and __package__ != '_protea_native_workflow':
        # Module invocation imports the modern package; start a clean filename worker
        # before loading registered legacy source modules or touching model inputs.
        os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]])
    if args.command == 'prepare':
        value = prepare_sources(read(args.config))
        print(canonical(dict(status='prepared_no_inference', manifest=ref(Path(value['root'])/'source-manifest.json'))))
    elif args.command == 'register':
        value = register(read(args.config))
        print(canonical(dict(status='registered_not_launched', registration=ref(Path(value['root'])/'native-registration.json'))))
    elif args.command == 'study-inputs': print(canonical(study_inputs()))
    else:
        reg = read(args.registration)
        verify(reg['source_manifest_receipt']); verify(reg['excluded_groups_receipt'])
        if read(reg['source_manifest_receipt']['path']) != reg['source_manifest']:
            raise ValueError('Embedded source manifest mismatch')
        if read(reg['excluded_groups_receipt']['path']) != reg['excluded_groups']:
            raise ValueError('Embedded exclusion set mismatch')
        spec = next((x for x in reg['inputs'] if x['id'] == args.input_id), None)
        if spec is None: raise ValueError('Unregistered input')
        backend, hooks = native_backend(reg, spec, args.gpu_uuid)
        result = asyncio.run(run_panel(reg, spec, backend, hooks))
        print(canonical(dict(status=result['status'], input_id=spec['id'], counts=result['counts'],
                             panel=ref(Path(reg['root'])/'sealed-native'/spec['id']/'panel.json'))))


if __name__ == '__main__': main()
