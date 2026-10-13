"""Real MMseqs2 and Foldseek receipts; raw artifacts stay under server /data.

Foldseek assignment parsing follows protein_memory.retrieval.protein, with
explicit biological chain-role filtering before ranking.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import time


def write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def server_output(path):
    path = Path(path).resolve()
    if not path.is_relative_to('/data'):
        raise ValueError('Experimental artifacts must remain under server /data')
    return path


def prepare(source, work):
    import gemmi
    source, work = Path(source), server_output(work)
    out = work / 'assets'
    out.mkdir(parents=True, exist_ok=False)
    prepared = json.loads((source / 'assets/h4-prepared.json').read_text())
    rows = json.loads(next((source / 'prefix').glob('*/feedback.jsonl')).read_text().splitlines()[0])
    prep = json.loads((Path(rows['original']['design']['mpnn_input_path']) / 'input.json').read_text())
    paths = {}
    for path, sha in prepared['artifact_hashes'].items():
        if digest(path) != sha:
            raise ValueError('Frozen source changed')
        paths[sha] = path
    roles = {ch: prep['roles'].get(ch, 'antigen') for ch in prep['sequences']}
    editable = {ch: [r['index'] for r in prep['mapping'][ch] if r['redesign']]
                for ch in prep['roles']}
    card_positions = {}
    for ch, start, end, *_ in prepared['query_card']['cdr_bands']:
        card_positions.setdefault(ch, []).extend(range(start, end + 1))
    if editable != card_positions:
        raise ValueError('Prefix preparation differs from fixed source editable masks')
    records = {}
    cards = {'query': prepared['query_card'], **prepared['cards']}
    for rid, card in cards.items():
        raw = Path(paths[card['structure_sha256']])
        model = gemmi.read_structure(str(raw))[0]
        normalized = gemmi.Structure()
        normalized.add_model(gemmi.Model('1'))
        sequences = {}
        for ch in roles:
            if rid == 'query':
                keyed = {(r.subchain, r.label_seq): r for c in model for r in c if r.label_seq is not None}
                src = prep['source_chain_map'].get(ch, ch)
                residues = [keyed[(src, m['source_label_position'])] for m in prep['mapping'][ch]]
            else:
                residues = [r for r in model[ch] if gemmi.find_tabulated_residue(r.name).is_amino_acid()]
            if len(residues) != len(prep['mapping'][ch]):
                raise ValueError('Case/source chain lengths differ')
            sequences[ch] = ''.join(gemmi.find_tabulated_residue(r.name).one_letter_code for r in residues)
            chain = gemmi.Chain(ch)
            for i, residue in enumerate(residues, 1):
                r = residue.clone(); r.seqid = gemmi.SeqId(i, ' ')
                chain.add_residue(r)
            normalized[0].add_chain(chain)
        dest = out / (rid + '.pdb')
        normalized.write_pdb(str(dest))
        records[rid] = {'path': str(dest), 'sha256': digest(dest), 'source': str(raw),
                        'source_sha256': digest(raw), 'roles': roles, 'sequences': sequences,
                        'editable': editable}
    # Eligibility is fixed target, matching antigen, roles and residue mapping.
    for rid in prepared['text_order']:
        for ch, role in roles.items():
            if role == 'antigen' and records[rid]['sequences'][ch] != records['query']['sequences'][ch]:
                raise ValueError('Historical antigen differs from the fixed query')
    manifest = {'schema': 'native-retrieval-v1', 'target': 'PDL1', 'records': records,
                'prepared': prepared, 'source_root': str(source), 'historical_score_used_in_ranking': False}
    write(work / 'manifest.json', manifest)
    return {'cases': len(prepared['text_order']), 'manifest': str(work / 'manifest.json')}


def native(command, folder, name):
    started = time.time()
    proc = subprocess.run(command, capture_output=True, text=True, timeout=600,
                          env={**os.environ, 'OMP_NUM_THREADS': '2', 'CUDA_VISIBLE_DEVICES': ''})
    (folder / (name + '.stdout')).write_text(proc.stdout)
    (folder / (name + '.stderr')).write_text(proc.stderr)
    receipt = {'argv': command, 'returncode': proc.returncode, 'started_at': started,
               'finished_at': time.time(), 'executable_sha256': digest(command[0])}
    write(folder / (name + '.receipt.json'), receipt)
    if proc.returncode:
        raise RuntimeError(name + ' failed; inspect server receipt and stderr')


def aligned_cdr(row, query, target, chain):
    qstart, tstart = int(row['qstart']), int(row['tstart'])
    qa, ta = row['qaln'], row['taln']
    if len(qa) != len(ta):
        raise ValueError('Invalid native alignment')
    qp, tp = qstart - 1, tstart - 1
    positions = set(query['editable'][chain]); target_positions = set(target['editable'][chain])
    covered, same = set(), 0
    for qaa, taa in zip(qa, ta):
        if qaa != '-':
            qp += 1
            if query['sequences'][chain][qp - 1] != qaa:
                raise ValueError('Native query alignment mismatches FASTA')
        if taa != '-':
            tp += 1
            if target['sequences'][chain][tp - 1] != taa:
                raise ValueError('Native target alignment mismatches FASTA')
        if qaa != '-' and taa != '-' and qp in positions and tp in target_positions:
            covered.add(qp); same += qaa == taa
    if qp != int(row['qend']) or tp != int(row['tend']):
        raise ValueError('Native alignment coordinates inconsistent')
    return {'identity': same / len(covered) if covered else None,
            'coverage': len(covered) / len(positions), 'matched': same,
            'covered': len(covered), 'total': len(positions)}


def mmseqs(manifest, executable, folder):
    records = manifest['records']; query = records['query']
    fasta_query, fasta_target = folder / 'query.fasta', folder / 'cases.fasta'
    fasta_query.write_text(''.join(f'>query_{ch}\n{query["sequences"][ch]}\n' for ch in query['editable']))
    fasta_target.write_text(''.join(f'>{rid}_{ch}\n{r["sequences"][ch]}\n'
                                  for rid, r in records.items() if rid != 'query' for ch in r['editable']))
    fields = 'query,target,fident,qstart,qend,tstart,tend,qaln,taln,qcov,tcov,evalue,bits'
    output = folder / 'mmseqs.tsv'
    native([executable, 'easy-search', str(fasta_query), str(fasta_target), str(output),
            str(folder / 'mmseqs-tmp'), '--format-output', fields, '-a', '--threads', '2',
            '--max-seqs', '1000', '-s', '7.5'], folder, 'mmseqs')
    chain_hits = {}
    for line in output.read_text().splitlines():
        values = line.split('\t')
        if len(values) != len(fields.split(',')):
            raise ValueError('Unexpected MMseqs2 output schema')
        row = dict(zip(fields.split(','), values))
        ch = row['query'].removeprefix('query_'); rid, tc = row['target'].rsplit('_', 1)
        if rid not in records or ch not in query['editable']:
            raise ValueError('Unknown native sequence hit')
        if query['roles'][ch] != records[rid]['roles'].get(tc):
            continue
        if ch != tc:
            raise ValueError('Same-role duplicate chains require explicit mapping')
        evidence = aligned_cdr(row, query, records[rid], ch)
        key = (rid, ch)
        if key in chain_hits:
            raise ValueError('Ambiguous chain alignment')
        chain_hits[key] = {**evidence, 'native': row}
    results = {}
    for rid in manifest['prepared']['text_order']:
        hits = [chain_hits[(rid, ch)] for ch in query['editable'] if (rid, ch) in chain_hits]
        total = sum(len(v) for v in query['editable'].values())
        covered = sum(h['covered'] for h in hits); matched = sum(h['matched'] for h in hits)
        results[rid] = {'score': matched / total if hits else None,
                        'cdr_identity': matched / covered if covered else None,
                        'cdr_coverage': covered / total, 'chains': hits,
                        'meaning': 'aligned editable identity times coverage; not outcome probability'}
    return results


def valid_interface(qchains, tchains, qroles, troles):
    q, t = qchains.split(','), tchains.split(',')
    if len(q) != len(t) or len(q) < 2:
        return False
    if any(a not in qroles or b not in troles or qroles[a] != troles[b] for a, b in zip(q, t)):
        return False
    present = {qroles[c] for c in q}
    return 'antigen' in present and bool(present - {'antigen'})


def foldseek(manifest, executable, folder):
    import shutil
    records = manifest['records']; targets = folder / 'foldseek-targets'; targets.mkdir()
    for rid, record in records.items():
        if rid != 'query':
            shutil.copyfile(record['path'], targets / (rid + '.pdb'))
    output = folder / 'foldseek.tsv'
    fields = 'query,target,interfacelddt,qchains,tchains,complexassignid,complexqtmscore,complexttmscore,qcomplexcoverage,tcomplexcoverage'
    native([executable, 'easy-interfacesearch', records['query']['path'], str(targets),
            str(output), str(folder / 'foldseek-tmp'), '--format-output', fields,
            '--threads', '2'], folder, 'foldseek')
    reports = []
    for line in Path(str(output) + '_report').read_text().splitlines():
        c = line.split('\t')
        if len(c) not in (9, 14):
            raise ValueError('Unexpected Foldseek assignment report schema')
        reports.append((c[0], c[1], c[2], c[3], c[-1]))
    hits = {rid: {} for rid in manifest['prepared']['text_order']}; rejected = []
    for line in output.read_text().splitlines():
        c = line.split('\t')
        if len(c) != 10:
            raise ValueError('Unexpected Foldseek output schema')
        q, target, score, qc, tc, assignment, *raw = c
        if not qc or not tc:
            matching = [r for r in reports if r[4] == assignment
                        and q in {r[0] + '_' + ch for ch in r[2].split(',')}
                        and target in {r[1] + '_' + ch for ch in r[3].split(',')}]
            if len(matching) != 1:
                raise ValueError('Ambiguous or missing Foldseek assignment')
            q, target, qc, tc, assignment = matching[0]
        rid = next((rid for rid in hits if target == rid or target.startswith((rid + '.', rid + '_'))), None)
        if rid is None:
            raise ValueError('Unknown Foldseek target')
        values = [float(v) for v in [score, *raw]]
        if any(not math.isfinite(v) or not 0 <= v <= 1 for v in values):
            raise ValueError('Invalid Foldseek score')
        detail = {'score': values[0], 'query_chains': qc, 'target_chains': tc,
                  'assignment': assignment, 'query_tm': values[1], 'target_tm': values[2],
                  'query_coverage': values[3], 'target_coverage': values[4]}
        if not valid_interface(qc, tc, records['query']['roles'], records[rid]['roles']):
            rejected.append({'id': rid, **detail, 'reason': 'biological_role_mismatch'}); continue
        hits[rid][(q, target, qc, tc, assignment)] = detail
    results = {}
    for rid, assignments in hits.items():
        rows = sorted(assignments.values(), key=lambda x: -x['score'])
        results[rid] = {'score': rows[0]['score'] if rows else None, 'assignments': rows,
                        'chain_roles_verified': bool(rows), 'metric': 'interfacelddt'}
    write(folder / 'foldseek-role-rejections.json', rejected)
    return results


def fused_order(manifest, seq, struct):
    prepared = manifest['prepared']; ids = prepared['text_order']
    local = {r['record_id']: r['local_score'] for r in prepared['rank_evidence']['rows']}
    channels = {'text': {rid: len(ids) - i for i, rid in enumerate(ids)},
                'mmseqs': {rid: seq[rid]['score'] for rid in ids},
                'foldseek': {rid: struct[rid]['score'] for rid in ids}, 'local': local}
    evidence = {rid: {'ranks': {}, 'rrf': 0.} for rid in ids}
    for name, scores in channels.items():
        for rid, value in scores.items():
            if value is None:
                evidence[rid]['ranks'][name] = None; continue
            rank = 1 + sum(v is not None and v > value for v in scores.values())
            evidence[rid]['ranks'][name] = rank
            evidence[rid]['rrf'] += 1 / (60 + rank)
    order = sorted(ids, key=lambda rid: (-evidence[rid]['rrf'], ids.index(rid)))
    return order, evidence


def history(manifest, order):
    prepared = manifest['prepared']; ids = order[:3]
    facts = '\n---\n'.join('CASE_ID=' + rid + '\n' + prepared['cases'][rid] for rid in ids)
    cards = {'query': prepared['query_card'], 'cases': {rid: prepared['cards'][rid] for rid in ids},
             'cdr_band_columns': 'chain,start,end,residue_count,observed_CA,contact_count',
             'meaning': 'CA<=8A contact proxy; coverage is completeness, not confidence or affinity'}
    if len(facts.encode()) > 6000 or len(json.dumps(cards, separators=(',', ':')).encode()) > 2500:
        raise ValueError('Whole-case/cards fixed input budget exceeded')
    return {'history_record_ids': ids, 'history_text': facts, 'structure_features': cards,
            'query_reference': 'fixed source', 'selection_method': 'MMseqs2 + Foldseek interface + text/local RRF',
            'evidence_applicability': {
                'target': 'PDL1',
                'source_context': 'fixed constrained-generation source; NOT a consumed sequence parent',
                'scope': 'same frozen H4 five-case pool only',
                'positive_and_negative_outcomes': 'retained in whole selected cases',
                'transfer_status': 'historical proxy observations; new-result benefit UNVERIFIED',
                'fixed_pool_record_ids': sorted(prepared['cases'])}}


def evidence_history(manifest, seq, struct, order, rank):
    payload = history(manifest, order)
    payload['native_retrieval_evidence'] = {
        rid: {'mmseqs_cdr_identity': seq[rid]['cdr_identity'],
              'mmseqs_cdr_coverage': seq[rid]['cdr_coverage'],
              'foldseek_interfacelddt': struct[rid]['score'],
              'foldseek_chain_roles_verified': struct[rid]['chain_roles_verified'],
              'ranks': rank[rid]['ranks']}
        for rid in order[:3]}
    payload['retrieval_interpretation'] = 'Similarity evidence only; a missing hit is unknown, never affinity or a quality verdict.'
    return payload


def render(work):
    work = server_output(work)
    manifest = json.loads((work / 'manifest.json').read_text())
    path = work / 'native-retrieval/retrieval.json'; result = json.loads(path.read_text())
    result['history'] = evidence_history(manifest, result['mmseqs'], result['foldseek'], result['order'], result['rank_evidence'])
    result['rendered_from_existing_native_receipts'] = True
    write(path, result); write(work / 'design-history.json', result['history'])
    return {'status': 'rendered_existing_native_evidence', 'new_tool_calls': 0}


def retrieve(work, mmseqs_bin, foldseek_bin):
    work = server_output(work); manifest = json.loads((work / 'manifest.json').read_text())
    for record in manifest['records'].values():
        if digest(record['path']) != record['sha256'] or digest(record['source']) != record['source_sha256']:
            raise ValueError('Retrieval input changed')
    folder = work / 'native-retrieval'; folder.mkdir(exist_ok=False)
    seq = mmseqs(manifest, mmseqs_bin, folder)
    struct = foldseek(manifest, foldseek_bin, folder)
    order, rank = fused_order(manifest, seq, struct)
    payload = evidence_history(manifest, seq, struct, order, rank)
    result = {'status': 'completed_native', 'mmseqs': seq, 'foldseek': struct,
              'order': order, 'rank_evidence': rank, 'history': payload,
              'new_model_calls': 0, 'new_folds': 0, 'scientific_benefit_established': False}
    write(folder / 'retrieval.json', result)
    write(work / 'design-history.json', payload)
    return {'status': result['status'], 'cases': len(order),
            'sequence_hits': sum(r['score'] is not None for r in seq.values()),
            'interface_hits': sum(r['score'] is not None for r in struct.values()),
            'output': str(folder / 'retrieval.json')}


if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('mode', choices=['prepare', 'retrieve', 'render'])
    p.add_argument('--work', required=True); p.add_argument('--source')
    p.add_argument('--mmseqs'); p.add_argument('--foldseek'); a = p.parse_args()
    print(json.dumps(prepare(a.source, a.work) if a.mode == 'prepare' else
                     render(a.work) if a.mode == 'render' else retrieve(a.work, a.mmseqs, a.foldseek)))
