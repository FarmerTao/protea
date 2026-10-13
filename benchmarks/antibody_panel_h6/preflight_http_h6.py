"""Real HTTP replay of excluded smoke receipts. Zero new Fold; no retry."""
import asyncio,json,hashlib
from pathlib import Path
from benchmarks.antibody_panel_h6.memory_h6 import PanelMemoryH6
from benchmarks.antibody_panel_h6.protocol import evidence_protocol
from benchmarks.antibody_panel_h6.panel_agent_h6 import live_context,native_query_sequence
from benchmarks.antibody_panel_h5.backend_h5 import PanelBackendH5
ROOT=Path('/data/tyy/protea-h6-design-20261005')
async def main():
 out=ROOT/'preflight/http-h6';out.mkdir(exist_ok=False)
 results=[]
 for paradigm in ('llm_cdr_edit','diffusion_cdr_generation'):
  smoke=ROOT/'preflight-tool'/f'h6-tool-smoke-HER2-{paradigm}-full_protein-a1'
  receipt=json.loads((smoke/'smoke-receipt.json').read_text())
  if receipt['status']!='completed' or receipt['slot_status'].count('completed')!=1:raise RuntimeError('Tool smoke incomplete')
  for arm in ('strong_text','full_protein'):
   identity='h6-http-contract-'+paradigm+'-'+arm
   o=out/identity;o.mkdir()
   backend=PanelBackendH5(target='HER2',output=o/'tools',gpu_uuid='GPU-56897672-b162-90c3-fcc2-b8dbd556b971')
   protocol=evidence_protocol(backend,paradigm,[str(ROOT),'/home/zkln/.opendde_harness/protea/antibody-panel-20261004/cropped-source-v3'])
   memory=PanelMemoryH6(study_arm=arm,identity=identity,target='HER2',protocol=protocol,output=o/'memory',source_pdb=backend.pdb,source_structure=backend.cropped_path,query_roles={},target_roles={})
   parent=None
   if paradigm=='llm_cdr_edit':
    parent=o/'source.json';parent.write_text(json.dumps(backend.original_sequences))
   ctx=live_context(backend,paradigm,parent)
   _,sequence=native_query_sequence(backend,backend.original_sequences)
   recall=await memory.recall(1,ctx,{'operation':paradigm,'selected_input_id':'source' if parent else None},sequence,structure_query_path=backend.cropped_path)
   row=dict(identity=identity,arm=arm,paradigm=paradigm,history_ids=recall['history_record_ids'],native_sequence=len(recall['native_sequence']),native_structure=len(recall['native_structure']))
   if arm=='full_protein':
    for file in sorted((smoke/'agent/observations').glob('*/receipt.json')):
     episode=json.loads(file.read_text())['batch'];episode['receipt']={'path':str(file),'sha256':hashlib.sha256(file.read_bytes()).hexdigest()}
     reply=await memory.observe(1,episode)
     if not reply['metadata']['context_evolution']['episode'].get('sequence_lineage') and episode['slots'][0]['status']=='completed':raise RuntimeError('H6 service missing verified sequence links')
    dream=await memory.dream(1,offline=True)
    if dream.get('status') in ('failed','judgment_error'):raise RuntimeError('Dream failed: '+json.dumps(dream))
    reply=memory.store.evolve('context_procedural_advice',task_id=identity,protocol_hash=memory.protocol_hash,context=ctx,conditions=ctx['experimental_conditions'],parameters={'operation':paradigm},max_bytes=2400)
    if reply.get('task_id')!=identity:raise RuntimeError('Advice identity differs')
    row.update(observations=len(memory.observed_ids),dream=dream,advice=reply)
   results.append(row)
   (out/'results.json').write_text(json.dumps(results,indent=2))
 print(json.dumps({'status':'passed','paths':len(results),'fold_calls':0}))
if __name__=='__main__':asyncio.run(main())
