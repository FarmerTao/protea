"""Admission gates. Does not create evidence or waive missing native acceptance."""
import argparse,json,time
from pathlib import Path
from .launch import CAMPAIGN_ROOT,ROOT,RUNTIME,STAGE,digest,freeze,schedule

def ready(engineering):
    queue=json.loads((CAMPAIGN_ROOT/'QUEUE.json').read_text())
    if queue.get('scientific_admission_hold'):raise ValueError('Queue admission hold: '+queue['scientific_admission_hold'])
    if RUNTIME != CAMPAIGN_ROOT/'runtime-science':raise ValueError('Freeze independent runtime-science first')
    native=json.loads(Path(engineering).read_text())
    if native.get('status')!='passed' or native.get('science') is not False:raise ValueError('Excluded native witness absent/failed')
    if native.get('budget',{}).get('recorded_calls')!=4:raise ValueError('Native model witness count differs')
    for name,sha in native['code_sha256'].items():
        if digest(RUNTIME/'benchmarks/sla_memory'/name)!=sha:raise ValueError('Native-tested code changed: '+name)
    retrieved=native.get('interface_skill_retrieval',{})
    if retrieved.get('status')!='completed' or not retrieved.get('selected_ids'):raise ValueError('Native interface retrieval witness absent')
    docs=json.loads((CAMPAIGN_ROOT/'implement-stage/HOST09_DOC_REPLAY_FINAL.json').read_text())
    if docs['exit_code']!=0 or not docs['executed_verbatim']:raise ValueError('Exact final doc replay failed')
    sync=json.loads((CAMPAIGN_ROOT/'MAIN_SOURCE_SYNC.json').read_text())
    if sync['status']!='passed':raise ValueError('Canonical08 source sync incomplete')
    for row in sync['files']:
        if digest(row['runtime'])!=row['sha256'] or digest(row['canonical'])!=row['sha256']:raise ValueError('Source sync changed')
    review=json.loads((CAMPAIGN_ROOT/'implement-stage/IFACE_SWEEP_R2.json').read_text())
    if review.get('undeclared') or review.get('stale_rows'):raise ValueError('Unresolved assumption findings')
    cpu=json.loads((CAMPAIGN_ROOT/'implement-stage/PLACEHOLDER_F4_smoke.json').read_text())
    if cpu['stage']!='F4' or not cpu['fixture_only']:raise ValueError('CPU fixture receipt absent')
    if STAGE!='s1':
        prior=CAMPAIGN_ROOT/('s1' if STAGE=='s2' else 's2')/'FINAL_AUDIT.json'
        audit=json.loads(prior.read_text())
        if not audit.get('terminal_processes_exited') or audit.get('integrity_issues'):raise ValueError('Prior stage native/private audit incomplete or failed')
    if not (ROOT/'cohort-09.json').exists():freeze()
    value={'status':'passed','cohort_sha256':digest(ROOT/'cohort-09.json'),'at':time.time(),'engineering':str(engineering),'assurance':'same-family/provisional; not scientific efficacy'}
    with (ROOT/'READY.json').open('x') as stream:json.dump(value,stream,indent=2)
    return value

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--engineering',required=True);p.add_argument('--launch',action='store_true');a=p.parse_args()
    print(json.dumps(ready(a.engineering)))
    if a.launch:schedule()
