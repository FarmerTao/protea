"""Dream-only, evidence-grounded operation suggestions. Never selects an Agent action.

Residue classes are descriptive operation labels, not a model of biological effects.
A changed background is always an unvalidated transfer hypothesis.
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone

from protein_memory.storage.evidence import canonical

CLASSES = {**dict.fromkeys('AVLIM', 'aliphatic'), **dict.fromkeys('FYW', 'aromatic'),
           **dict.fromkeys('STNQ', 'polar'), **dict.fromkeys('KRH', 'basic'),
           **dict.fromkeys('DE', 'acidic'), 'G': 'glycine', 'P': 'proline', 'C': 'cysteine'}
VERSION = 'procedural-dream-v1'


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def sequence_sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def moment(value):
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('Evidence cutoff requires a timezone')
    return result


def comparable(a, b):
    return (a['target'], a['conditions'], a['metadata']['evolution']['evaluation']) == (
        b['target'], b['conditions'], b['metadata']['evolution']['evaluation'])


def collect(engine, task_id, child_ids, as_of):
    cutoff = moment(as_of)
    if cutoff > datetime.now(timezone.utc):
        raise ValueError('Dream cutoff cannot be in the future')
    if not task_id or not isinstance(child_ids, list) or not 1 <= len(child_ids) <= 15:
        raise ValueError('Dream requires a task and 1..15 completed child IDs')
    if len(set(child_ids)) != len(child_ids):
        raise ValueError('Duplicate child evidence')
    records, snap = engine.records()
    rows, first = [], None
    for ident in child_ids:
        child = engine.evidence.get(ident) if ident in records else records[ident]
        spec = child['metadata']['evolution']
        parent = engine.evidence.get(spec['parent_id']) if spec['parent_id'] in records else records[spec['parent_id']]
        ps = parent['metadata']['evolution']
        for rec in (child, parent):
            if not rec['metadata']['evolution']['run_id'].startswith(task_id + ':'):
                raise ValueError('Cross-task Dream evidence')
            if snap[3].get(rec['id']) != 'active' or moment(rec['available_at']) > cutoff:
                raise ValueError('Inactive or future evidence')
        if not comparable(child, parent) or (first and not comparable(child, first)):
            raise ValueError('Incomparable Dream protocols')
        first = child
        evaluation = spec['evaluation']
        if evaluation['metric'] != 'loss' or evaluation['direction'] != 'lower':
            raise ValueError('Procedural Dream requires lower-is-better loss')
        before, after = ps['scores']['loss'], spec['scores']['loss']
        if not all(type(v) in (int, float) and math.isfinite(v) for v in (before, after)):
            raise ValueError('Nonfinite loss')
        a, b = parent['sequence'], child['sequence']
        if not a or not b or len(a) != len(b) or any(x not in CLASSES for x in a + b):
            raise ValueError('Complete canonical amino acid sequences required')
        edits = [(i + 1, x, y) for i, (x, y) in enumerate(zip(a, b)) if x != y]
        if len(edits) != 1 or not spec['single_change']:
            raise ValueError('One actual substitution required')
        pos, old, new = edits[0]
        rows.append(dict(evidence_id=ident, parent_id=parent['id'], run_id=spec['run_id'],
                         parent_sequence_sha256=sequence_sha(a), child_sequence_sha256=sequence_sha(b),
                         position_1based=pos, old=old, new=new, parent_loss=before, child_loss=after,
                         delta=after-before, intervention=spec['intervention'],
                         source_class=CLASSES[old], destination_class=CLASSES[new],
                         basis=evaluation['basis'], available_at=child['available_at'],
                         population_action=spec.get('admission', {}).get('population_action', 'unknown'),
                         gate_passed=spec.get('admission', {}).get('gate_passed'),
                         decision_context=spec.get('decision_context', {})))
    return sorted(rows, key=lambda r: r['evidence_id']), first


def synthesize_legacy(engine, *, task_id, child_ids, as_of):
    """Called only by explicit Dream; writes candidate suggestions, never validation."""
    rows, first = collect(engine, task_id, child_ids, as_of)
    key = digest([VERSION, engine.scope, rows, engine.judgment.identity])
    with engine.evidence._db() as db:
        db.execute('CREATE TABLE IF NOT EXISTS pm_procedural_dream_jobs(scope TEXT, key TEXT, result TEXT, PRIMARY KEY(scope,key))')
        old = db.execute('SELECT result FROM pm_procedural_dream_jobs WHERE scope=? AND key=?', (engine.scope, key)).fetchone()
        if old:
            return json.loads(old[0]) if old[0] else dict(
                status='reserved_incomplete', key=key, skills=[], new_fold_calls=0, validation='none')
        # Reserve before external judgment/publication. An interrupted attempt is
        # visible and cannot silently generate another version on retry.
        db.execute('INSERT INTO pm_procedural_dream_jobs VALUES(?,?,NULL)', (engine.scope, key))
    groups = {}
    for row in rows:
        group = (row['intervention'], row['source_class'], row['destination_class'])
        groups.setdefault(group, []).append(row)
    # No fabricated success skill if all observed operations failed.
    proposals = [(g, rs) for g, rs in sorted(groups.items()) if any(r['delta'] < 0 for r in rs)]
    questions = {f'p{i}': dict(type='choice', instructions=(
        'Offer a reversible operation hypothesis based only on these observed loss deltas. '
        'Contradictions and one lineage are not independent validation. Never infer structural mechanisms.'),
        criteria={'offer': 'Offer as unvalidated advisory text', 'hold': 'Insufficient evidence; offer nothing'})
        for i in range(len(proposals))}
    judgment = engine.audit('procedural_dream', {
        'operations': [{'label': list(g), 'deltas': [r['delta'] for r in rs]} for g, rs in proposals],
        'limitations': 'Observed or predicted losses only; no causal or biological validation.'}, questions) if questions else {}
    skills = []
    for i, (group, evidence) in enumerate(proposals):
        if judgment.get('provider') != 'laya' or judgment.get('answers', {}).get(f'p{i}', {}).get('choice') != 'offer':
            continue
        intervention, source, destination = group
        # Include the complete requested window as context, including counterexamples
        # outside this operator. Do not hide failure by selecting successful rows only.
        spec = dict(layer='skill', name='procedure-' + digest([VERSION, rows, group])[:24], version=1,
                    steps=[f'Inspect legal positions for {intervention}; identify {source} residues in the current parent.',
                           f'Consider one {source}-to-{destination} substitution as a hypothesis; choose its position and residue yourself, or reject it.',
                           'Check task constraints and all observed counterexamples. Evaluate the chosen candidate with the unchanged protocol.'],
                    preconditions=first['conditions'], success_criteria='A subsequent evaluation lowers direct-parent loss; independent benefit remains unproven.',
                    failure_modes=['Background-dependent effects', 'Task constraint conflict', 'No loss reduction'],
                    trial_only=True, procedural_dream=dict(version=VERSION, task_id=task_id, as_of=as_of,
                        operator=list(group), evaluation=first['metadata']['evolution']['evaluation'],
                        evidence=evidence, window=rows, judgment=judgment,
                        limitations='Residue classes describe edits, not packing, affinity or causal mechanism.'))
        ids = sorted({r[k] for r in rows for k in ('evidence_id', 'parent_id')})
        record = engine.governance.derived(spec, canonical(spec), first['target'], first['conditions'], ids, 'candidate')
        skills.append(dict(id=record['id'], state='candidate', steps=spec['steps'], evidence=evidence))
    result = dict(status='completed', key=key, skills=skills, new_fold_calls=0,
                  validation='none', window_evidence_ids=[r['evidence_id'] for r in rows], judgment=judgment)
    with engine.evidence._db() as db:
        db.execute('UPDATE pm_procedural_dream_jobs SET result=? WHERE scope=? AND key=?', (canonical(result), engine.scope, key))
    return result


def advice(engine, *, parent_id, intervention, max_bytes=6000):
    """Read current governed candidates; no same-parent requirement for hypotheses."""
    if type(max_bytes) is not int or not 0 <= max_bytes <= 24000:
        raise ValueError('max_bytes must be 0..24000')
    records, snap = engine.records()
    parent = records[parent_id]
    if snap[3].get(parent_id) != 'active':
        raise ValueError('Inactive current parent')
    sequence = parent['sequence'] or ''
    ancestors, cursor = set(), parent_id
    while cursor and cursor not in ancestors:
        ancestors.add(cursor)
        cursor = records[cursor]['metadata']['evolution']['parent_id']
    items, pieces, skipped = [], [], []
    from protein_memory.memory.procedure_skills import advice_items
    for item in advice_items(engine, parent, snap, intervention):
        piece = canonical(item)
        if len(('\n'.join(pieces + [piece])).encode()) > max_bytes:
            skipped.append(item['skill_id'])
            continue
        pieces.append(piece)
        items.append(item)
    for ident, record in sorted(snap[0].items()):
        spec = record.get('metadata', {}).get('memory_design', {})
        dream = spec.get('procedural_dream')
        if not dream or dream.get('version') in {'procedure-v3', 'procedure-v4', 'procedure-v5', 'procedure-v6'} or snap[3].get(ident) not in {'candidate', 'active'}:
            continue
        if dream.get('version') == 'procedural-dream-v2':
            with engine.evidence._db() as db:
                family = db.execute('SELECT payload FROM pm_dream_families WHERE scope=? AND name=?', (engine.scope, spec['name'])).fetchone()
            committed = json.loads(family[0]) if family else {}
            if committed.get('record_id') != ident or committed.get('archived'):
                continue
        # Source lifecycle and complete protocol binding are checked on every read.
        if (record['target'] != parent['target'] or record['conditions'] != parent['conditions']
                or dream['evaluation'] != parent['metadata']['evolution']['evaluation']
                or any(snap[3].get(s) != 'active' for s in spec['source_ids'])
                or dream['operator'][0] != intervention):
            continue
        if dream.get('restriction') == 'exact_parent' and sequence_sha(sequence) not in {r['parent_sequence_sha256'] for r in dream['evidence']}:
            continue
        source_class = dream['operator'][1]
        if not any(CLASSES.get(x) == source_class for x in sequence):
            continue
        relations = []
        for row in dream['evidence']:
            if row['child_sequence_sha256'] == sequence_sha(sequence):
                relation = 'already_observed_child'
            elif row['evidence_id'] in ancestors and sequence[row['position_1based']-1:row['position_1based']] == row['new']:
                relation = 'inherited_edit'
            elif row['parent_sequence_sha256'] == sequence_sha(sequence):
                relation = 'exact_parent'
            else:
                relation = 'new_background_hypothesis'
            relations.append(dict(evidence_id=row['evidence_id'], relation=relation))
        item = dict(skill_id=ident, state=snap[3][ident], steps=spec['steps'], relations=relations,
                    facts=[dict(evidence_id=r['evidence_id'], edit=[r['position_1based'], r['old'], r['new']],
                                parent_loss=r['parent_loss'], child_loss=r['child_loss'], basis=r['basis'])
                           for r in dream['window']], unvalidated=True,
                    notice='Advisory only. Exact/inherited observations are not new actions; choose an untested legal edit yourself or reject this suggestion. New-background effects are unknown.')
        piece = canonical(item)
        if len(('\n'.join(pieces + [piece])).encode()) > max_bytes:
            skipped.append(ident)
            continue
        pieces.append(piece)
        items.append(item)
    text = '\n'.join(pieces)
    with engine.evidence._db() as db:
        engine.governance.audit(db, parent_id, 'procedural_advice', dict(
            offered=[x['skill_id'] for x in items], text_sha256=hashlib.sha256(text.encode()).hexdigest(),
            bytes=len(text.encode()), intervention=intervention))
    return dict(items=items, text=text, bytes=len(text.encode()), skipped_budget=skipped,
                selected_action=None, effect_established=False)


def synthesize(engine, **kwargs):
    from protein_memory.memory.dream_updates import synthesize as update
    return update(engine, **kwargs)
