"""Read-only verification of the excluded real GPU/Agent witness."""
import argparse
import json
import sqlite3
from pathlib import Path
from .guard import digest
from .bias import make_matrix

def check(folder):
    p=Path(folder)
    status=json.loads((p/'run-status.json').read_text())
    rows=[json.loads(x) for x in (p/'evaluation-slots.jsonl').read_text().splitlines()]
    if status['status']!='completed' or len(rows)!=2 or any(x['status']!='completed' for x in rows):
        raise ValueError('Real paired full-chain witness is incomplete')
    if [x['label'] for x in rows]!=['baseline','candidate']:raise ValueError('Wrong paired labels')
    if rows[0]['design']['backbone_id']!=rows[1]['design']['backbone_id']:raise ValueError('Unmatched backbone')
    if rows[0]['design']['seed']!=rows[1]['design']['seed']:raise ValueError('Unmatched MPNN seeds')
    receipts=[]
    for row in rows:
        d=row['design'];r=row['result']
        for key in ('sampler_receipt','probabilities','bias','design','fasta'):
            if digest(d[key+'_path'])!=d[key+'_sha256']:raise ValueError('Tool artifact changed: '+key)
        receipt=json.loads(Path(d['sampler_receipt_path']).read_text())
        import numpy as np
        prep=json.loads((Path(d['mpnn_input_path'])/'input.json').read_text())
        matrix=make_matrix(d['positions'],prep,d['temperature'],d['strength'])['complex']
        order=np.load(d['probabilities_path'])['chain_order'][0].tolist()
        expected=np.concatenate([np.asarray(matrix[c],dtype=np.float32) for c in order])
        if not np.allclose(expected,np.asarray(receipt['actual_bias'][0]),rtol=0,atol=1e-7):raise ValueError('Current adapter differs from real witness')
        if not receipt['probs_finite']:raise ValueError('Nonfinite sampling probabilities')
        if not row['metrics'].get('sequence_binding_verified'):raise ValueError('Refold sequence not bound')
        if not Path(r['structure_path']).is_file():raise ValueError('Real refold structure missing')
        receipts.append(receipt)
    if receipts[0]['nonzero']!=0 or receipts[1]['nonzero']<=0:raise ValueError('No real nonzero candidate bias')
    laya=[json.loads(x) for x in (p/'laya.jsonl').read_text().splitlines() if json.loads(x)['event']=='response']
    if not laya or any(x['result'].get('provider')!='laya' or x['result'].get('context_complete') is not True for x in laya):raise ValueError('Laya real context witness missing')
    with sqlite3.connect('file:'+str(p/'memory.sqlite3')+'?mode=ro',uri=True) as db:
        scopes=db.execute('select distinct identity,context from events').fetchall()
        dreams=[json.loads(x[0]) for x in db.execute("select payload from events where kind='dream'")]
    if len(scopes)!=1 or scopes[0][0]!=status['identity']:raise ValueError('Scope mismatch')
    if not dreams or any(x['status']=='failed' for x in dreams):raise ValueError('Dream judgment/Agent error')
    inputs=[json.loads(x) for x in (p/'provider-inputs.jsonl').read_text().splitlines()]
    if not inputs or any(x['identity']!=status['identity'] for x in inputs):raise ValueError('Missing actual Agent provider binding')
    return {'status':'passed','identity':status['identity'],'real_refolds':2,
        'actual_nonzero_bias':receipts[1]['nonzero'],'scope':scopes[0][0],
        'dream_statuses':[x['status'] for x in dreams],
        'provider_requests':len(inputs),'laya_requests':len(laya),
        'scientific_benefit_established':False}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('folder');a=p.parse_args()
    print(json.dumps(check(a.folder),indent=2))
