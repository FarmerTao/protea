"""Import ALL fixed calibration outcomes into isolated native historical memory."""
import argparse
import hashlib
import json
from pathlib import Path
from protein_memory.remote import RemoteMemoryStore

def main():
    p=argparse.ArgumentParser();p.add_argument('--calibration',type=Path,required=True);p.add_argument('--memory-url',required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if a.output.exists():raise RuntimeError('Frozen history import already attempted; inspect original receipts')
    ledger=json.loads(a.calibration.read_text())
    if ledger.get('status')!='completed' or ledger.get('kind')!='real_gpu_calibration':raise ValueError('Successful fixed calibration required')
    rows=ledger['sequence_slots']
    if len(rows)!=8 or len({x['attempt_id'] for x in rows})!=8:raise ValueError('All eight calibration slots required')
    a.output.mkdir(parents=True);history=[]
    store=RemoteMemoryStore(base_url=a.memory_url,scope='diffusion-calibration-20261003',app_id='protein-design',agent_id='protea-diffusion-calibration-20261003')
    try:
        for row in rows:
            # Unconditional calibration is factual history, never fake typed parent-edit evidence.
            content=json.dumps({'task':'de-novo-monomer-100','operation':'unconditional_calibration_mpnn_refold',**row},sort_keys=True)
            record=store.remember(content,target='de-novo-monomer-100',kind='case')
            if not record.get('id'):raise ValueError('Native historical record ID missing')
            item=dict(row,record_id=record['id']);history.append(item)
            with (a.output/'import-receipts.jsonl').open('a') as f:f.write(json.dumps({'attempt_id':row['attempt_id'],'record':record})+'\n')
        (a.output/'history.json').write_text(json.dumps(history,indent=2))
        (a.output/'manifest.json').write_text(json.dumps({'status':'completed','history_sha256':hashlib.sha256((a.output/'history.json').read_bytes()).hexdigest(),'calibration_sha256':hashlib.sha256(a.calibration.read_bytes()).hexdigest(),'count':8,'cross_arm_policy':'same immutable H, native retrieval','scope':'diffusion-calibration-20261003'},indent=2))
    except Exception as exc:
        (a.output/'error.json').write_text(json.dumps({'status':'failed','error_type':type(exc).__name__,'completed_imports':len(history)}));raise
if __name__=='__main__':main()
