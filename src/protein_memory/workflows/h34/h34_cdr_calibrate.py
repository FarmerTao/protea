"""Freeze historical-source-only CDR exploration distance before native acquisition."""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.h34"


import argparse
import copy
from datetime import datetime,timezone
import json
from pathlib import Path

from .h34_cdr import calibrate,cosine_distance
from .h34_features import digest,exclusive,read_ref,ref,runtime_index,source_record,verify


def calibration(config):
    output=Path(config['output']);output.mkdir(parents=True,exist_ok=True)
    final=output/'calibration.json';claim=output/'calibration.claim.json'
    identity=digest(config)
    if final.exists():
        result=json.loads(final.read_text())
        if result['config_sha256']!=identity: raise ValueError('Calibration output belongs to another immutable config')
        for receipt in result['receipts']: verify(receipt)
        value=read_ref(result['calibration'])
        if value['calibration_sha256']!=digest({k:v for k,v in value.items() if k!='calibration_sha256'}):
            raise ValueError('Calibration content hash changed')
        return result
    if claim.exists(): raise RuntimeError('Interrupted source calibration; no retry')
    exclusive(claim,dict(config_sha256=identity,config=config))
    manifest=read_ref(config['source_manifest'])
    if {t['target'] for t in manifest['targets']}!={'PDL1','HER2','EGFR','IL7RA','TNF'} or len(manifest['targets'])!=5:
        raise ValueError('Source calibration must use the exact registered five-target source panel')
    runtime=copy.deepcopy(config['runtime']);runtime['representation_scope']='heavy_cdr_v1'
    if runtime.get('cdr_calibration'): raise ValueError('A new source calibration cannot consume an existing calibration')
    index=runtime_index(runtime,calibration_mode=True)
    records=[]
    for target in manifest['targets']:
        row=source_record(target,available_at=manifest['prepared_at'])
        representation=index.scoped_embedder.encode(row['sequence'],row['cdr_mapping'])
        row.update(representation)
        records.append(row)
    result=calibrate(records)
    result['full_chain_diagnostic']=dict(model=records[0]['full_chain_embedding_model'],
        pair_distances=[dict(first=a['evidence_id'],second=b['evidence_id'],distance=cosine_distance(a['full_chain_embedding'],b['full_chain_embedding']))
                        for i,a in enumerate(records) for b in records[i+1:]],used_for_gating=False)
    result.pop('calibration_sha256');result['calibration_sha256']=digest(result)
    exclusive(output/'source-representations.json',records)
    exclusive(output/'cdr-calibration.json',result)
    final_result=dict(schema='h34-cdr-calibration-run-v1',config_sha256=identity,
                      completed_at=datetime.now(timezone.utc).isoformat(),calibration=ref(output/'cdr-calibration.json'),
                      source_count=len(records),pair_count=result['pair_count'],
                      explore_min_embedding_distance=result['explore_min_embedding_distance'],
                      receipts=[config['source_manifest'],ref(output/'source-representations.json'),ref(output/'cdr-calibration.json')])
    exclusive(final,final_result)
    return final_result


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--config',required=True)
    args=parser.parse_args();result=calibration(json.loads(Path(args.config).read_text()))
    print(json.dumps({k:result[k] for k in ('source_count','pair_count','explore_min_embedding_distance','calibration')}))


if __name__=='__main__':main()
