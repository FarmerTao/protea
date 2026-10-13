"""Read actual trajectories; curves and metrics are provisional until full audit."""
import csv
import hashlib
import json
from pathlib import Path


def curve(history, historical_sequences):
    raw = quality = None
    seen = set()
    rows=[]
    for r in sorted(history,key=lambda r:r['cycle']):
        value=r['objective']
        raw=value if raw is None else min(raw,value)
        gate=r.get('gate_passed',r.get('metadata',{}).get('gate_passed'))
        accepted=gate is True and r.get('population_action')!='quality_rejected'
        if accepted:quality=value if quality is None else min(quality,value)
        seq=r['sequence']
        rows.append({'round':r['cycle']+1,'candidate_id':r['candidate_id'],'loss':value,'gate_passed':gate,
                     'admission':r.get('population_action'),'raw_best':raw,'quality_best':quality,
                     'repeat_current':seq in seen,'historical_replay':seq in historical_sequences,
                     'sequence_sha256':hashlib.sha256(seq.encode()).hexdigest()})
        seen.add(seq)
    return rows


def main():
    base=Path.home()/'.opendde_harness';root=base/'protea/memory-replication-20261002'
    source=json.loads((root/'history.json').read_text())
    old={x[k] for x in source['edges'] for k in ('parent_sequence','sequence')}
    summary=[]
    for launch in json.loads((root/'launch-results.json').read_text()):
        task=base/'protein_design'/launch['task_id'];out=Path(launch['directory'])/'results'
        history=json.loads((task/'search_history.json').read_text()) if (task/'search_history.json').exists() else []
        rows=curve(history,old);folder=Path(launch['directory'])/'analysis';folder.mkdir(exist_ok=True)
        if rows:
            with (folder/'curve.csv').open('w') as f:
                w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
        candidates=[x for x in rows if x['round']>0]
        complete=len(candidates)==20
        metrics={'task_id':launch['task_id'],'condition':Path(launch['directory']).name,'evaluations':len(candidates),
                 'complete_budget':complete,'audit_status':'pending_independent_CIF_provider_scope_audit',
                 'quality_A20':sum(x['quality_best'] for x in candidates)/20 if complete and all(x['quality_best'] is not None for x in candidates) else None,
                 'raw_A20':sum(x['raw_best'] for x in candidates)/20 if complete else None,
                 'best':rows[-1]['raw_best'] if rows else None,'quality_best':rows[-1]['quality_best'] if rows else None,
                 'repeats':sum(x['repeat_current'] for x in candidates),'historical_replays':sum(x['historical_replay'] for x in candidates)}
        (folder/'metrics.json').write_text(json.dumps(metrics,indent=2));summary.append(metrics)
    (root/'metrics.json').write_text(json.dumps(summary,indent=2));print(json.dumps(summary))

if __name__=='__main__':main()
