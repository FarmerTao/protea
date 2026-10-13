"""Run one immutable real-engineering retrieval witness on registered server assets.

No native generation/design/folding calls. Public source self hits and cross hits
measure wiring and score variation only; they are never unseen-design evidence.
"""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.h34"


import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from protein_memory.retrieval.neighborhood import collect_channel_hits, fit_condition_scaler, retrieve_neighbors
from .h34_features import (FEATURE_NAMES, digest, exclusive, read_ref, ref, runtime_index,
                          source_record, verify)


def witness(config):
    output=Path(config['output']); output.mkdir(parents=True,exist_ok=True)
    claim=output/'witness.claim.json'; result_path=output/'witness.json'
    identity=digest(config)
    if result_path.exists():
        result=json.loads(result_path.read_text())
        if result.get('config_sha256')!=identity: raise ValueError('Witness output belongs to another registration')
        for source in result['receipts']: verify(source)
        return result
    if claim.exists(): raise RuntimeError('Interrupted engineering witness; restart prohibited')
    exclusive(claim,dict(config_sha256=identity,config=config))
    manifest=read_ref(config['source_manifest'])
    started=datetime.now(timezone.utc).isoformat()
    records=[source_record(t,available_at=manifest['prepared_at']) for t in manifest['targets']]
    index=runtime_index(config['runtime'])
    for receipt in config.get('native_panels',[]):
        raw=read_ref(receipt)
        records.append(index.prepare_panel(raw)['retrieval_record'])
    exclusive(output/'records.json',records)
    reports=[]; cross_scores=[]; self_found=0
    for i,record in enumerate(records):
        # Deliberately no family/group exclusions in this explicit engineering
        # check. The production index always restores the registered exclusions.
        query=dict(query_id='engineering:'+record['evidence_id'],kind='complex',mode='exploit',
                   as_of=started,**{k:record[k] for k in ('condition','structure','role_manifest','sequence')})
        cfg=dict(index.thresholds,scaler=fit_condition_scaler(records,FEATURE_NAMES,training_ids=[],as_of=started))
        hits=collect_channel_hits(query,records,cfg,foldseek=index.foldseek,embedder=index.embedder,
                                  foldseek_version=index.foldseek_version,chain_namespace=index.chain_namespace)
        retrieval=retrieve_neighbors(query,records,hits,cfg)
        receipt=dict(schema='h34-retrieval-engineering-query-v1',record_id=record['evidence_id'],
                     query=query,raw_channels=hits,retrieval=retrieval)
        path=output/('query-'+str(i+1).zfill(3)+'.json'); exclusive(path,receipt)
        valid=[r for r in retrieval['neighbors'] if r['channels']['interface'] is not None]
        self_hits=[r for r in valid if r['evidence_id']==record['evidence_id']]
        self_found+=bool(self_hits)
        cross=[r['channels']['interface']['score'] for r in valid if r['evidence_id']!=record['evidence_id']]
        cross_scores.extend(cross)
        reports.append(dict(record_id=record['evidence_id'],receipt=ref(path),
                            channel_status=retrieval['channel_status'],role_valid_interface_count=len(valid),
                            self_hit_found=bool(self_hits),self_interface_scores=[r['channels']['interface']['score'] for r in self_hits],
                            nonself_interface_scores=cross))
    result=dict(schema='h34-retrieval-engineering-witness-v1',config_sha256=identity,
                started_at=started,completed_at=datetime.now(timezone.utc).isoformat(),
                scope='historical source/generated representation engineering only',
                action_support_claim=False,unseen_design_claim=False,query_count=len(records),
                source_count=len(manifest['targets']),generated_count=len(config.get('native_panels',[])),
                self_hit_found_count=self_found,nonself_role_valid_count=len(cross_scores),
                nonself_interface_min=min(cross_scores) if cross_scores else None,
                nonself_interface_max=max(cross_scores) if cross_scores else None,
                nonself_interface_range=max(cross_scores)-min(cross_scores) if cross_scores else None,
                queries=reports,receipts=[ref(output/'records.json'),config['source_manifest'],
                                         *config.get('native_panels',[]),*[r['receipt'] for r in reports]])
    exclusive(result_path,result)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',required=True)
    args=parser.parse_args()
    config=json.loads(Path(args.config).read_text())
    result=witness(config)
    print(json.dumps({k:result[k] for k in ('query_count','self_hit_found_count','nonself_role_valid_count','nonself_interface_range')}))


if __name__=='__main__': main()
