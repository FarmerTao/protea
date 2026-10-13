"""Once-only paired Laya review of frozen real prefixes; no design or Fold."""
import argparse
import os
import hashlib
import json
from pathlib import Path
from datetime import datetime, timezone

from protein_memory.memory.conditioning import context_id, summarize_batch, canonical
from protein_memory.memory.context_dream_h6 import ContextAdapter
from protein_memory.memory.experience_packets_h6 import review_packets as repaired_packets
from protein_memory.memory.dream_gate import review_gate
from protein_memory.memory import experience_packets
from protein_memory.judgment import LayaJudgment
from .typed_parameters import bind_slot_parameters


def make_rows(case, repaired):
    rows=[]
    available=next(x['original_receipt']['batch']['context'] for x in case['rows'] if x['original_receipt'])
    grid=(dict(sampling_steps=[350,500],mpnn_temperature=[.1,.2,.3]) if case['paradigm']=='diffusion_cdr_generation'
          else dict(chain=sorted({x['slot']['parameters']['chain'] for x in case['rows'] if x['slot'].get('parameters')}),
                    position=sorted({x['slot']['parameters']['position'] for x in case['rows'] if x['slot'].get('parameters')}),
                    amino_acid=list('ACDEFGHIKLMNPQRSTVWY')))
    for item in case['rows']:
        slot=item['slot']
        if not item['original_receipt']:
            if not repaired:continue
            c=json.loads(json.dumps(available));c.update(mode='constrained_generation',initial_state=None,parent=None)
            c['consumed_inputs']=[x for x in c['consumed_inputs'] if x['role']=='fixed_constraint']
            batch=dict(attempt_id=case['identity']+':slot:'+str(slot['slot']),context=c,
                operation='context_conditioned_design_batch',requested_count=1,
                slots=[dict(slot_id=str(slot['slot']),status='not_attempted',quality_pass=False,score=None)])
        else:
            batch=json.loads(json.dumps(item['original_receipt']['batch']))
        params=bind_slot_parameters(case['paradigm'],slot,grid) if repaired else batch['parameters']
        summary=summarize_batch(batch['context'],batch['operation'],params,batch['slots'],1)
        batch.update(parameters=params,context_id=context_id(batch['context']),summary=summary,
            evidence_id=case['identity']+':'+str(slot['slot']),classification=('supported' if summary['quality_pass'] else
                'inconclusive' if summary['not_attempted'] else 'adverse'))
        if repaired:
            batch['sequence_lineage']={k:hashlib.sha256(canonical(v).encode()).hexdigest()
                for k,v in [('parent',item.get('lineage',{}).get('parent_sequences')),('child',item.get('lineage',{}).get('child_sequences'))] if v}
        rows.append(batch)
    return rows


def main():
    parser=argparse.ArgumentParser();parser.add_argument('registration',type=Path);parser.add_argument('--preflight',action='store_true');args=parser.parse_args()
    reg=json.loads(args.registration.read_text())
    if reg['status']!='frozen' or reg['kind']!='h6-paired-prefix-review-v1':raise ValueError('Unregistered replay')
    for ref in reg['sources']:
        if hashlib.sha256(Path(ref['path']).read_bytes()).hexdigest()!=ref['sha256']:raise ValueError('Frozen source changed')
    source=json.loads(Path(reg['input']).read_text())
    if len(source['cases'])!=5 or source['cutoff_slot']!=20:raise ValueError('Fixed five-prefix experiment required')
    scope={};exec(Path(reg['old_packet_source']).read_text(),scope);old_packets=scope['review_packets'];new_packets=repaired_packets
    counts=[]
    for case in source['cases']:
        for repaired in (False,True):
            facts=ContextAdapter().facts(make_rows(case,repaired))
            packets=(new_packets if repaired else old_packets)(facts)
            counts.append(dict(case=case['identity'],arm='repaired' if repaired else 'original',packets=len(packets)))
    if counts!=reg['packet_budget']:raise ValueError('Packet count differs from registration')
    if args.preflight:
        print(json.dumps(dict(status='no_model_preflight',packet_budget=counts)));return
    output=Path(reg['output']);output.mkdir(parents=True,exist_ok=False)
    (output/'registration.json').write_text(json.dumps(reg,indent=2))
    (output/'status.json').write_text(json.dumps(dict(status='running',pid=os.getpid(),started_at=datetime.now(timezone.utc).isoformat())))
    judge=LayaJudgment(base_url=reg['laya_url'],timeout=60)
    results=[]
    class Audit:
        def audit(self,point,state,questions):
            response=judge.judge(point,state,questions)
            with (output/'provider-receipts.jsonl').open('a') as f:f.write(json.dumps(dict(case=current['identity'],arm=arm,point=point,state=state,questions=questions,response=response))+'\n')
            return response
    for index,current in enumerate(source['cases']):
        # Balanced deterministic order; no second attempt after errors/hold.
        for arm in (['original','repaired'] if index%2==0 else ['repaired','original']):
            rows=make_rows(current,arm=='repaired')
            experience_packets.review_packets=new_packets if arm=='repaired' else old_packets
            try:
                result=review_gate(Audit(),rows,None,adapter=ContextAdapter())
                facts=ContextAdapter().facts(rows)
                result.update(case=current['identity'],arm=arm,observations=len(rows),
                    distinct_parameters=len({canonical(r['parameters']) for r in rows}),
                    packets=experience_packets.review_packets(facts),facts=facts)
            except Exception as exc:
                result=dict(case=current['identity'],arm=arm,status='failed',error_type=type(exc).__name__,error=str(exc))
            finally:experience_packets.review_packets=new_packets
            results.append(result)
            (output/'results.json').write_text(json.dumps(results,indent=2))
    (output/'status.json').write_text(json.dumps(dict(status='completed',finished_at=datetime.now(timezone.utc).isoformat(),arms=len(results),fold_calls=0,skills_published=0)))


if __name__=='__main__':main()
