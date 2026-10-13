"""Outcome-independent condition ranking; full statistics remain visible."""
import copy
import json
import math

PAYLOAD_BYTES = 240000

def bounded_json(value):
    text = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    if len(text.encode('utf-8')) > PAYLOAD_BYTES:
        raise ValueError('Payload exceeds registered 240000-byte bound; not truncated')
    return text

def statistics(records):
    groups = {}
    for r in records:
        groups.setdefault(r['action_id'], []).append(r)
    out = {}
    for action, rs in sorted(groups.items()):
        measured = [r for r in rs if r['reward'] is not None]
        out[action] = {
            'observed_n': len(measured), 'missing_n': len(rs) - len(measured),
            'mean_reward': sum(r['reward'] for r in measured) / len(measured) if measured else None,
            'positive_n': sum(r['reward'] > 0 for r in measured),
            'negative_n': sum(r['reward'] < 0 for r in measured),
            'zero_n': sum(r['reward'] == 0 for r in measured),
            'all_evidence_ids': [r['pair_id'] for r in rs],
            'nonpositive_evidence': [{'id': r['pair_id'], 'reward': r['reward']} for r in measured if r['reward'] <= 0],
            'missing_evidence_ids': [r['pair_id'] for r in rs if r['reward'] is None],
            'scope': 'all own available pairs; observational aggregate, not conditional causal advantage',
        }
    return out

def similarity(query, candidate):
    components = {}
    for key in ('contact_fraction', 'mean_alternative_probability', 'coverage'):
        a, b = query.get(key), candidate.get(key)
        if a is not None and b is not None:
            if not (math.isfinite(a) and math.isfinite(b) and 0 <= a <= 1 and 0 <= b <= 1):
                raise ValueError('Invalid normalized condition feature')
            components[key] = 1 - abs(a - b)
    for key in ('epitope', 'contact_positions'):
        if key in query and key in candidate:
            a, b = set(map(tuple, query[key])), set(map(tuple, candidate[key]))
            components[key] = len(a & b) / len(a | b) if a | b else 1.0
    a, b = query.get('cdr_sequence'), candidate.get('cdr_sequence')
    if a and b and len(a) == len(b):
        components['cdr_identity'] = sum(x == y for x, y in zip(a, b)) / len(a)
    return {'score': sum(components.values()) / len(components) if components else None,
            'components': components, 'missing': not components}

def packet(records, current, conditioned=True):
    ids = [r['pair_id'] for r in records]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate evidence identity')
    ranked = [{'id': r['pair_id'], **similarity(current, r.get('condition', {}))} for r in records]
    ranked.sort(key=lambda x: (x['score'] is None, -(x['score'] or 0), x['id']))
    ordering = ([x['id'] for x in ranked] if conditioned else ids)
    nearest = ordering[:3]
    recent = ids[-3:]
    valid = [r for r in records if r['reward'] is not None]
    extremes = ([max(valid, key=lambda r: (r['reward'], r['pair_id']))['pair_id'],
                 min(valid, key=lambda r: (r['reward'], r['pair_id']))['pair_id']] if valid else [])
    selected = list(dict.fromkeys(nearest + recent + extremes))
    selected = list(dict.fromkeys(selected + ordering))[:min(8, len(ids))]
    by = {r['pair_id']: r for r in records}
    result = {'schema': 'protein-condition-evidence-v1', 'current_condition': copy.deepcopy(current),
              'selected_experiments': [copy.deepcopy(by[x]) for x in selected],
              'all_action_statistics': statistics(records),
              'selection': {'conditioned': conditioned, 'nearest_or_oldest': nearest, 'recent': recent, 'extremes': extremes,
                            'rankings': ranked, 'total_available': len(records),
                            'selected_ids': selected, 'omitted_ids': [x for x in ids if x not in selected]},
              'limitation': 'Fixed geometric similarity, not a learned causal action-value estimator; all raw evidence retained on disk.'}
    bounded_json(result)
    return result

def provider_packet(value):
    result=copy.deepcopy(value)
    result['selection']={k:v for k,v in result['selection'].items() if k not in ('rankings','conditioned')}
    return result

def condition_from_original(original, backend_geometry):
    """Only already observed original data. Never receives changed outcomes."""
    import numpy as np
    from pathlib import Path
    prep = json.loads((Path(original['mpnn_input_path']) / 'input.json').read_text())
    g = backend_geometry(prep['pdb_path'], prep)
    positions = [(c, x['index'] - 1) for c in sorted(prep['roles']) for x in prep['mapping'][c] if x['redesign']]
    seq = ''.join(original['sequences'][c][i] for c, i in positions)
    with np.load(original['probabilities_path']) as native:
        # Maximum non-realized residue probability; explicitly tied to native alphabet.
        alphabet = 'ACDEFGHIKLMNPQRSTVWYX'
        order = native['chain_order'][0].tolist()
        probs = native['probs'][0]
        offsets = {}; offset = 0
        for chain in order:
            offsets[chain] = offset
            offset += len(prep['sequences'][chain])
        alternatives = []
        for chain, index in positions:
            row = probs[offsets[chain] + index].astype(float).copy()
            row[alphabet.index(original['sequences'][chain][index])] = 0
            row[-1] = 0
            alternatives.append(float(row.max()))
    sites = g['sites']
    return {'contact_fraction': sum(x['contact'] for x in sites) / len(sites) if sites else None,
            'mean_alternative_probability': sum(alternatives) / len(alternatives) if alternatives else None,
            'coverage': g['coverage'], 'epitope': g['epitope'],
            'contact_positions': [[x['chain'], x['position']] for x in sites if x['contact']],
            'cdr_sequence': seq, 'backbone_id': original['backbone_id'],
            'meaning': 'Generated backbone CA<=8A proxy plus already observed original MPNN probabilities; not changed result or affinity'}

def cpu_checks():
    records = [{'pair_id': f'p{i}', 'action_id': 'a1' if i % 2 else 'a2',
                'reward': None if i == 9 else (i - 5) / 10,
                'condition': {'contact_fraction': i / 10}} for i in range(10)]
    original = copy.deepcopy(records)
    p = packet(records, {'contact_fraction': .5})
    assert records == original and len(p['selected_experiments']) <= 8
    assert 'rankings' not in provider_packet(p)['selection'] and 'conditioned' not in provider_packet(p)['selection']
    assert 'rankings' in p['selection']
    assert p['selection']['nearest_or_oldest'][0] == 'p5'
    assert len(packet(records, {}, False)['selected_experiments']) == len(p['selected_experiments']) == 8
    assert p['all_action_statistics']['a1']['missing_n'] == 1
    assert len(p['all_action_statistics']['a2']['all_evidence_ids']) == 5
    assert p['all_action_statistics']['a2']['negative_n'] == 3
    altered = copy.deepcopy(records)
    for r in altered: r['reward'] = 100
    assert packet(altered, {'contact_fraction': .5})['selection']['rankings'] == p['selection']['rankings']
    assert similarity({}, {})['score'] is None
    assert not packet([], {})['selected_experiments']
    try: bounded_json({'x': 'x' * PAYLOAD_BYTES})
    except ValueError: pass
    else: raise AssertionError('Oversize payload not rejected')
    return ['packet_counterexamples_complete', 'outcome_independent_similarity', 'missing_distinct', 'payload_guard', 'input_not_mutated','ranking_metadata_audit_only']
