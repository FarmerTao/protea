"""One excluded Dream-only repair from sealed engineering evidence; ZERO new folds."""
import argparse,asyncio,json
from pathlib import Path
from .guard import ROOT,digest
from .budget import ModelBudget
from .run import Trial,attach_recording
from .prompts import LEARN_PROMPT
from protein_memory.memory.sampling_policy import Proposal
from benchmarks.agent_bias_trigger.backend import BiasBackend

async def main(attempt):
    from opendde_harness.cli._helpers import load_runtime_config,make_provider
    from opendde_harness.plugin.protein_design.agents.profiles import AgentProfile,AgentRole
    from opendde_harness.plugin.protein_design.agents.session import OpenDDEHarnessStructuredSession
    donor=ROOT/'engineering/a1';folder=ROOT/f'engineering/dream-witness-a{attempt}';folder.mkdir(exist_ok=False)
    run=json.loads((donor/'registration.json').read_text())
    state=json.loads((donor/'run-status.json').read_text());prior=state['model_budget']
    if attempt>1:
        previous=ROOT/f'engineering/dream-witness-a{attempt-1}'
        prior=json.loads((previous/'result.json').read_text())['model_budget']
    budget=ModelBudget(run['completion_token_limit'],run['provider_call_limit'],8000)
    budget.calls=prior['recorded_calls'];budget.completion_tokens=prior['completion_tokens']
    budget.conservative_error_tokens=prior.get('conservative_error_tokens',0)
    if prior.get('blocked'):
        outputs=[json.loads(x)['response'] for x in (previous/'provider-outputs.jsonl').read_text().splitlines()]
        if len(outputs)!=1 or (outputs[-1].get('error_classification') or {}).get('category')!='no_node':
            raise RuntimeError('Cannot continue an unknown-usage budget block')
        budget.conservative_error_tokens+=8000
    runtime=load_runtime_config('/home/zkln/.opendde_harness/config.json',None);runtime.agents.defaults.model=run['model']
    provider=make_provider(runtime);attach_recording(provider,budget,folder,run['identity'])
    backend=BiasBackend(target=run['target'],output=folder/'tools',gpu_uuid=run['gpu_uuid'])
    trial=Trial(run,backend,folder);trial.round=1
    for line in (donor/'evaluation-slots.jsonl').read_text().splitlines():trial.save_row(json.loads(line))
    inp=json.loads((donor/'dream-inputs.jsonl').read_text().splitlines()[-1])['input']
    session=OpenDDEHarnessStructuredSession(provider,run['model'],max_attempts=2)
    profile=AgentProfile(AgentRole.REFLECTION,LEARN_PROMPT,Proposal,(),(),1,max_tokens=8000)
    result={'status':'running','engineering_excluded':True,'donor':str(donor),
            'donor_slots_sha256':digest(donor/'evaluation-slots.jsonl'),'new_refold_slots':0,
            'continued_budget_from':str((previous if attempt>1 else donor)/'model-budget.jsonl'),'original_failed_dream_preserved':True}
    try:
        original=json.loads(json.loads((donor/'provider-outputs.jsonl').read_text().splitlines()[-1])['response']['content'])
        result['format_only_repair_from_sealed_original']=True
        await trial.dream(session,profile,inp['known_evidence_ids'],inp['historical_memory'],locked_proposal=original)
        dreams=trial.ledger.read('dream')
        if not dreams or dreams[-1]['status']!='completed':raise RuntimeError('Repair Dream not completed')
        result.update(status='completed',dream_action=dreams[-1]['proposal']['action'],skills_saved=len(trial.skills))
        if trial.active:
            trial.round=2;trial.offer_candidate(inp['known_evidence_ids'])
            result.update(optional_candidate_offered=trial.offered['version'])
    except Exception as exc:
        result.update(status='failed',error_type=type(exc).__name__,error=str(exc)[:1500]);raise
    finally:
        result['model_budget']=budget.snapshot();(folder/'result.json').write_text(json.dumps(result,indent=2))
        await session.close();trial.ledger.db.close()
    (ROOT/'engineering/ready-dream-witness.json').write_text(json.dumps({'path':str(folder),'result_sha256':digest(folder/'result.json')},indent=2))
    print(json.dumps(result))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--attempt',type=int,choices=range(1,6),default=1);a=p.parse_args();asyncio.run(main(a.attempt))
