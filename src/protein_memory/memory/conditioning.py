"""Conditioning contexts and empirical batches, independent of a design generator.

A shared condition means comparable inputs, never causal support or valid transfer.
Parent lineage is optional and must reference an input actually consumed by design.
"""
import hashlib
import json
import math
import statistics


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def _sha(value):
    return isinstance(value, str) and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


def validate_context(context):
    c = json.loads(canonical(context))
    required = {'schema_version', 'mode', 'target', 'evaluation_protocol', 'experimental_conditions', 'fixed_regions',
                'redesign_regions', 'interface_constraints', 'initial_state', 'parent', 'consumed_inputs'}
    if set(c) != required or c['schema_version'] != 1:
        raise ValueError('Explicit conditioning-context schema required')
    if c['mode'] not in {'sequence_edit', 'partial_diffusion', 'constrained_generation', 'de_novo'}:
        raise ValueError('Unknown conditioning mode')
    if not all(isinstance(c[k], str) and c[k] for k in ('target', 'evaluation_protocol')):
        raise ValueError('Target/task and evaluator identity required')
    if not isinstance(c['experimental_conditions'], dict):
        raise ValueError('Explicit experimental conditions required')
    if not isinstance(c['interface_constraints'], dict):
        raise ValueError('Explicit interface constraints required')
    occupied = set()
    for field in ('fixed_regions', 'redesign_regions'):
        if not isinstance(c[field], list):
            raise ValueError('Region list required')
        for r in c[field]:
            keys = {'chain', 'positions', 'sequence', 'backbone_reference'} if field == 'fixed_regions' else {'chain', 'positions'}
            if set(r) != keys or not isinstance(r['chain'], str) or not r['chain']:
                raise ValueError('Invalid region identity')
            pos = r['positions']
            if not isinstance(pos, list) or not pos or any(type(i) is not int or i < 1 for i in pos) or pos != sorted(set(pos)):
                raise ValueError('Positions must be sorted unique one-based indices')
            sites = {(r['chain'], i) for i in pos}
            if sites & occupied:
                raise ValueError('Fixed/redesign regions must not overlap or repeat')
            occupied |= sites
            if field == 'fixed_regions':
                if not isinstance(r['sequence'], str) or len(r['sequence']) != len(pos) or set(r['sequence']) - set('ACDEFGHIKLMNPQRSTVWY'):
                    raise ValueError('Fixed sequence does not map to its positions')
                if r['backbone_reference'] is not None and not _sha(r['backbone_reference']):
                    raise ValueError('Invalid fixed-backbone reference')
    inputs = c['consumed_inputs']
    if not isinstance(inputs, list):
        raise ValueError('Actual consumed inputs required')
    for x in inputs:
        if set(x) != {'id', 'role', 'sha256'} or not isinstance(x['id'], str) or not x['id'] or x['role'] not in {'sequence', 'initial_structure', 'fixed_constraint', 'target'} or not _sha(x['sha256']):
            raise ValueError('Invalid consumed-input receipt')
    if len({x['id'] for x in inputs}) != len(inputs):
        raise ValueError('Duplicate consumed input ID')
    initial = c['initial_state']
    if initial is not None:
        if set(initial) != {'input_id', 'kind', 'sha256', 'noise_level'} or initial['kind'] not in {'sequence', 'structure'} or not _sha(initial['sha256']):
            raise ValueError('Invalid initial state')
        if not any(x['id'] == initial['input_id'] and x['sha256'] == initial['sha256'] and x['role'] == ('sequence' if initial['kind'] == 'sequence' else 'initial_structure') for x in inputs):
            raise ValueError('Initial state was not consumed with the declared role')
        noise = initial['noise_level']
        if noise is not None and (type(noise) not in (int, float) or not math.isfinite(noise) or noise < 0):
            raise ValueError('Invalid noise level')
    if c['mode'] == 'partial_diffusion' and (initial is None or initial['kind'] != 'structure' or initial['noise_level'] is None):
        raise ValueError('Partial diffusion requires consumed structure and actual noise level')
    if c['mode'] == 'sequence_edit' and (initial is None or initial['kind'] != 'sequence' or initial['noise_level'] is not None):
        raise ValueError('Sequence edit requires consumed sequence, not diffusion noise')
    if c['mode'] in {'constrained_generation', 'de_novo'} and initial is not None:
        raise ValueError('A fixed constraint is not an initial diffusion state')
    if c['mode'] == 'de_novo' and (c['fixed_regions'] or c['parent'] is not None):
        raise ValueError('Unconditional de novo cannot imply a fixed parent')
    if c['parent'] is not None:
        if initial is None or c['parent'] != {'input_id': initial['input_id'], 'sha256': initial['sha256']}:
            raise ValueError('Parent lineage requires the actual consumed initial input')
    return c


def comparison_view(context):
    c = validate_context(context)
    # IDs label provenance; identical fixed inputs need not share a genealogy.
    return {k: (sorted(c[k], key=canonical) if k in {'fixed_regions', 'redesign_regions'} else
                ({q: v for q, v in c[k].items() if q != 'input_id'} if k == 'initial_state' and c[k] else c[k]))
            for k in ('schema_version', 'mode', 'target', 'evaluation_protocol', 'experimental_conditions', 'fixed_regions',
                      'redesign_regions', 'interface_constraints', 'initial_state')}


def context_id(context):
    return digest(comparison_view(context))


def compare_contexts(left, right):
    a, b = comparison_view(left), comparison_view(right)
    different = [k for k in a if a[k] != b[k]]
    return {'comparable': not different, 'differences': different, 'efficacy_established': False}


def summarize_batch(context, operation, parameters, slots, requested_count):
    c = validate_context(context)
    if not isinstance(operation, str) or not operation or not isinstance(parameters, dict):
        raise ValueError('Operation and parameter object required')
    canonical(parameters)
    if type(requested_count) is not int or requested_count < 1 or len(slots) != requested_count:
        raise ValueError('Every requested slot, including unattempted, must be explicit')
    if len({x['slot_id'] for x in slots}) != requested_count:
        raise ValueError('Unique slot IDs required')
    counts = dict(completed=0, failed=0, not_attempted=0)
    scores, passed = [], 0
    for x in slots:
        status = x['status']
        if status not in counts:
            raise ValueError('Batch is not terminal')
        counts[status] += 1
        if status != 'completed':
            if x.get('quality_pass') not in (None, False) or x.get('score') is not None:
                raise ValueError('Failure/unattempted cannot invent an outcome')
            continue
        score = x.get('score')
        if type(x.get('quality_pass')) is not bool or type(score) not in (int, float) or not math.isfinite(score):
            raise ValueError('Completed sample requires finite measured evaluator score and quality flag')
        scores.append(score)
        passed += x['quality_pass']
    return {'context_id': context_id(c), 'operation': operation, 'parameters': parameters,
            'batch_key': digest([comparison_view(c), operation, parameters]),
            'requested': requested_count, **counts, 'quality_pass': passed,
            'quality_yield_per_requested': passed / requested_count,
            'quality_rate_per_completed': passed / counts['completed'] if counts['completed'] else None,
            'score_count': len(scores), 'score_mean_completed': statistics.mean(scores) if scores else None,
            'score_sample_variance_completed': statistics.variance(scores) if len(scores) > 1 else None,
            'causal_improvement_established': False}
