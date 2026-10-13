"""Real parent structures/sequences and a bounded native local-edit domain."""
import copy
import hashlib
import json
from pathlib import Path

def value(row):
    if row['status'] != 'completed': return None
    m = row['metrics']
    return m['antigen_binder_pair_iptm_mean'] if m['original_antigen_admission']['admitted'] else 0.0

class Pool:
    def __init__(self, rows, capacity):
        if capacity not in (1, 3): raise ValueError('Unregistered lineage capacity')
        complete = [copy.deepcopy(x) for x in rows if x['status'] == 'completed']
        complete.sort(key=lambda x: (-value(x), -x['metrics']['antigen_binder_pair_iptm_mean'], x['evidence_id']))
        self.members = []; seen = set()
        for row in complete:
            seq = json.dumps(row['design']['sequences'], sort_keys=True)
            if seq not in seen:
                seen.add(seq); self.members.append(row)
            if len(self.members) == capacity: break
        if not self.members: raise ValueError('No actual completed prefix candidate')
        self.capacity = capacity; self.steps = 0

    def choose(self):
        index = self.steps % len(self.members)
        self.steps += 1
        return index, copy.deepcopy(self.members[index])

    def observe(self, index, original, changed):
        parent = self.members[index]; choices = [x for x in (original, changed) if value(x) is not None]
        best = max(choices, key=lambda x: (value(x), x['evidence_id'])) if choices else parent
        improved = value(best) > value(parent)
        if improved: self.members[index] = copy.deepcopy(best)
        return {'branch': index, 'parent_id': parent['evidence_id'],
                'retained_id': self.members[index]['evidence_id'], 'improved': improved,
                'parent_utility': value(parent), 'retained_utility': value(self.members[index]),
                'capacity': self.capacity, 'actual_branches': len(self.members)}

def prepare_parent(parent, output):
    import gemmi
    import numpy as np
    design = parent['design']; result = parent['result']
    prior = json.loads((Path(design['mpnn_input_path']) / 'input.json').read_text())
    structure = gemmi.read_structure(result['structure_path'])
    if hashlib.sha256(Path(result['structure_path']).read_bytes()).hexdigest() != result['structure_sha256']:
        raise ValueError('Parent structure changed')
    for chain, seq in design['sequences'].items():
        residues = [r for r in structure[0][chain] if gemmi.find_tabulated_residue(r.name).is_amino_acid()]
        actual = ''.join(gemmi.find_tabulated_residue(r.name).one_letter_code for r in residues)
        if actual != seq: raise ValueError('Real parent sequence/structure mismatch')
        for index, residue in enumerate(residues, 1): residue.seqid = gemmi.SeqId(index, ' ')
    with np.load(design['probabilities_path']) as data:
        order = data['chain_order'][0].tolist(); probs = data['probs'][0]
        offset = 0; candidates = []; alphabet = 'ACDEFGHIKLMNPQRSTVWYX'
        for chain in order:
            for row in prior['mapping'][chain]:
                if not row['redesign']: continue
                i = row['index'] - 1; weights = probs[offset + i].astype(float).copy()
                weights[alphabet.index(design['sequences'][chain][i])] = 0; weights[-1] = 0
                alt = float(weights.max())
                if alt >= .05: candidates.append((alt, chain, i + 1))
            offset += len(prior['sequences'][chain])
    candidates.sort(key=lambda x: (-x[0], x[1], x[2]))
    positions = [[c, i] for _, c, i in candidates[:3]]
    if not positions: raise ValueError('No probability-reachable local parent edit; spent failed pair')
    allowed = set(map(tuple, positions)); output = Path(output); output.mkdir(parents=True, exist_ok=False)
    pdb = output / 'complex.pdb'; pdb.write_text(structure.make_pdb_string())
    fixed = {c: [x['index'] for x in xs if (c, x['index']) not in allowed] for c, xs in prior['mapping'].items()}
    (output / 'fixed.json').write_text(json.dumps({'complex': fixed}))
    # Preserve full source CDR mapping for evaluation; only fixed.json restricts sampling.
    prep = {**copy.deepcopy(prior), 'input_cif': result['structure_path'],
            'input_sha256': result['structure_sha256'], 'pdb_path': str(pdb),
            'sequences': copy.deepcopy(design['sequences']), 'local_edit_positions': positions,
            'parent_evidence_id': parent['evidence_id'], 'parent_design_path': design['design_path'],
            'local_sampling_only': True}
    (output / 'input.json').write_text(json.dumps(prep, indent=2))
    return {'call_id': parent['evidence_id'] + ':local-parent', 'mpnn_input_path': str(output),
            'structure_path': result['structure_path'], 'parent_evidence_id': parent['evidence_id'],
            'local_edit_positions': positions, 'input_sha256': result['structure_sha256']}

def cpu_checks():
    def row(i, u):
        return {'status': 'completed', 'evidence_id': str(i), 'design': {'sequences': {'A': str(i)}},
                'metrics': {'antigen_binder_pair_iptm_mean': u, 'original_antigen_admission': {'admitted': True}}}
    p = Pool([row(0, .1), row(1, .3), row(2, .2)], 3)
    i, parent = p.choose(); assert parent['evidence_id'] == '1'
    p.observe(i, row(3, .25), row(4, .4)); assert p.members[i]['evidence_id'] == '4'
    assert p.choose()[1]['evidence_id'] == '2'
    old = copy.deepcopy(p.members); p.observe(1, row(5, .1), row(6, .1)); assert p.members == old
    assert len(Pool([row(0, .1), row(1, .3)], 1).members) == 1
    return ['parent_retention_strict_improvement', 'round_robin_distinct_lineages', 'shared_local_executor_contract']

class LocalBank:
    """Private per-pair cache; never shares diverged parents between arms."""
    def __init__(self, root, backend, pool):
        from .bank import SharedBank
        self.store = SharedBank(root, backend)
        self.backend = backend; self.pool = pool; self.selected = {}

    async def backbone(self, ri, ci, seed):
        key = f'r{ri}-c{ci}-parent'
        if key not in self.selected:
            self.selected[key] = self.pool.choose()
        index, parent = self.selected[key]
        async def prepare():
            artifact = prepare_parent(parent, self.store.root / key)
            artifact['call_id'] = key
            artifact['structure_sha256'] = parent['result']['structure_sha256']
            artifact['lineage_branch'] = index
            return artifact
        entry, reused = await self.store.obtain(key, prepare)
        if entry['status'] != 'completed': raise RuntimeError('Cached local parent failure: ' + entry['error'])
        artifact = entry['value']; self.backend.artifacts[artifact['call_id']] = artifact
        return artifact, reused, entry

    async def baseline(self, *args):
        return await self.store.baseline(*args)

    def observe(self, ri, ci, original, changed):
        key = f'r{ri}-c{ci}-parent'
        index, parent = self.selected[key]
        return self.pool.observe(index, original, changed)
