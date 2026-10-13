"""Read-only real H4 full-arm retrieval preflight; no design/ML Fold calls."""
import asyncio,json,pathlib
from benchmarks.antibody_panel.panel_memory_h4 import PanelMemoryH4
r=pathlib.Path('/home/zkln/.opendde_harness/protea/antibody-panel-20261004')
m=json.loads((r/'H4-shared-history-v1/manifest.json').read_text())
rows=[]
for target,pdb in [('PDL1','5JDS'),('HER2','1N8Z'),('EGFR','1YY9'),('IL7RA','6P50'),('TNF','5M2I')]:
    c=next(x for x in m['cases'] if x['target']==target)
    source=r/'cropped-source-v3'/target/(pdb+'.cif')
    p=PanelMemoryH4(identity='H4-engineering-full-preflight-v1-'+target,arm='full_laya_dream',target=target,protocol={},output=r/'H4-preflight-v1'/('full-'+target),source_pdb=pdb,source_structure=source,query_roles={},target_roles={})
    x=asyncio.run(p.recall(1,{'mode':'constrained_generation'},{'operation':'diffusion_cdr_generation'},c['sequences'][c['heavy_chain']],structure_query_path=source))
    all_ids=set(x['history_selection']['all_case_ids'])
    assert len(all_ids)==5 and len(x['history_record_ids'])==3
    assert set(x['history_record_ids'])<=all_ids and x['history_selection']['fact_bytes']<=6000
    assert set(y['record_id'] for y in x['native_sequence'])<=all_ids
    assert set(y['record_id'] for y in x['native_structure'])<=all_ids
    rows.append({'target':target,'candidate_cases':5,'selected_cases':3,'fact_bytes':x['history_selection']['fact_bytes'],'sequence_hits':len(x['native_sequence']),'role_verified_structure_hits':len(x['native_structure']),'methods':len(x['methods']),'native_sequence_ids':[y['record_id'] for y in x['native_sequence']],'native_structure_ids':[y['record_id'] for y in x['native_structure']]})
print(json.dumps({'status':'passed','rows':rows}))
