"""Read evaluator-owned BoltzGen outputs, never infer filter success from rank files."""
import csv
import hashlib
import json
import math
import re
from pathlib import Path


def collect(output: Path, round_index: int):
    if type(round_index) is not int or round_index < 1:
        raise ValueError('Invalid round index')
    output = output.resolve()
    table = output/'final_ranked_designs/all_designs_metrics.csv'
    score_dir = output/'intermediate_designs_inverse_folded/esmfold2_scores'
    with table.open() as stream:
        records = list(csv.DictReader(stream))
    observations, ids = [], set()
    for row in records:
        ident = row['id']
        if not re.fullmatch(r'[A-Za-z0-9_.-]+', ident) or ident in ids or ident in {'.','..'}:
            raise ValueError('Invalid or duplicate design ID')
        ids.add(ident)
        if row['pass_filters'] not in {'True','False'}:
            raise ValueError('Missing or ambiguous filter verdict')
        sequence = row['designed_sequence']
        if not sequence or not re.fullmatch('[ACDEFGHIKLMNPQRSTVWY]+', sequence):
            raise ValueError('Invalid designed protein sequence')
        request = json.loads((score_dir/f'{ident}.input.json').read_text())
        score = json.loads((score_dir/f'{ident}.json').read_text())
        digest = hashlib.sha256(json.dumps(request, sort_keys=True, allow_nan=False).encode()).hexdigest()
        if score['input_hash'] != digest or row['esmfold2_input_hash'] != digest:
            raise ValueError('Scoring request identity mismatch')
        for key, expected in [('model_revision','8fc3ff471022fdce52c77030685eb775de0c00a3'),('esmc_revision','af1602ba7406f521b11bf8f81d52af378cde09e4'),('esm_version','3.4.1.post1')]:
            if score[key] != expected or request[key] != expected:
                raise ValueError('Scoring model identity mismatch')
        design = output/'intermediate_designs_inverse_folded'/f'{ident}.cif'
        design_hash = hashlib.sha256(design.read_bytes()).hexdigest()
        if design_hash != score['design_sha256'] or design_hash != request['design_sha256']:
            raise ValueError('Scored structure differs from submitted design')
        value = score['metrics']['esmfold2_ipsae_min']
        if type(value) not in (int,float) or not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError('Invalid interface score')
        if not math.isclose(float(row['esmfold2_ipsae_min']), value, abs_tol=1e-6):
            raise ValueError('CSV and evaluator score differ')
        observations.append(dict(id=f'r{round_index}-{ident}',round=round_index,
            sequence_sha256=hashlib.sha256(sequence.encode()).hexdigest(),
            objective=1-value,objective_name='one_minus_esmfold2_ipsae_min',
            gate_passed=row['pass_filters']=='True',evaluator_input_hash=digest,
            structure_sha256=design_hash))
    return observations

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('output',type=Path)
    parser.add_argument('--round',type=int,default=1)
    args=parser.parse_args()
    print(json.dumps(collect(args.output,args.round),indent=2,allow_nan=False))
