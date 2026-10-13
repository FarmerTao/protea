"""Once-only real Laya -> Dream -> optional candidate offer; excluded from science."""
import asyncio,dataclasses,json,time,hashlib,shutil
from pathlib import Path

ROOT=Path('/data/tyy/protea-dream-trigger-repair-20261006')
FOLDER=ROOT/'engineering'/'live-dream-v1'
IDENTITY='dream-trigger-engineering-PDL1-v1'

def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

async def main():
    from benchmarks.agent_bias_episode.run import Trial,loggable
    from benchmarks.agent_bias_episode.bias import Proposal,LEARN_PROMPT,canonical
    from benchmarks.agent_bias_episode.backend import BiasBackend
    from benchmarks.antibody_panel.panel_memory import append
    from opendde_harness.cli._helpers import load_runtime_config,make_provider
    from opendde_harness.plugin.protein_design.agents.profiles import AgentProfile,AgentRole
    from opendde_harness.plugin.protein_design.agents.session import OpenDDEHarnessStructuredSession
    FOLDER.mkdir(parents=True,exist_ok=False)
    source=Path('/data/tyy/protea-agent-bias-episode-20261006/runs/h9-agent-bias-PDL1-s106-full_protein')
    rows=[json.loads(x) for x in (source/'evaluation-slots.jsonl').read_text().splitlines() if json.loads(x).get('round',99)<=2]
    original=json.loads((source/'agent-inputs.jsonl').read_text().splitlines()[0])['input']
    backend=BiasBackend(target='PDL1',output=FOLDER/'tools',gpu_uuid='GPU-4b61613d-f396-13c5-5b03-6e184232c536')
    trial=Trial({'identity':IDENTITY,'arm':'full_protein','seed':99107,'comparisons_per_round':1},backend,FOLDER)
    if any(r['context_hash']!=trial.context_hash for r in rows):raise ValueError('Borrowed episode context mismatch')
    trial.rows=rows;trial.round=2
    known=sorted({r['evidence_id'] for r in rows}|set(original['history']['history_record_ids']))
    sources=[{'path':str(p),'sha256':digest(p)} for p in (ROOT/'runtime').rglob('*.py')]
    manifest={'status':'registered_engineering_excluded','identity':IDENTITY,'policy':'pending-outcome-v1',
              'real_source_episode':str(source),'borrowed_evaluations':len(rows),'source_rows_sha256':hashlib.sha256(canonical(rows).encode()).hexdigest(),
              'context_hash':trial.context_hash,'provider_model':'deepseek/deepseek-v4-flash',
              'reflection_calls_budget':1,'format_correction_max_attempts':2,'new_fold_budget':0,
              'published_or_scientific':False,'sources':sources,'at':time.time()}
    (FOLDER/'registration.json').write_text(json.dumps(manifest,indent=2))
    (FOLDER/'borrowed-episode.json').write_text(json.dumps(rows,indent=2))
    runtime=load_runtime_config('/home/zkln/.opendde_harness/config.json',None)
    runtime.agents.defaults.model='deepseek/deepseek-v4-flash'
    provider=make_provider(runtime);call=provider.chat_with_retry
    async def recorded(*args,**kwargs):
        append(FOLDER/'provider-inputs.jsonl',{'at':time.time(),'identity':IDENTITY,'args':loggable(args),'kwargs':loggable(kwargs)})
        result=await call(*args,**kwargs)
        append(FOLDER/'provider-outputs.jsonl',{'at':time.time(),'identity':IDENTITY,'response':loggable(result) if dataclasses.is_dataclass(result) or hasattr(result,'model_dump') else loggable(vars(result))})
        return result
    provider.chat_with_retry=recorded
    session=OpenDDEHarnessStructuredSession(provider,'deepseek/deepseek-v4-flash',max_attempts=2)
    profile=AgentProfile(AgentRole.REFLECTION,LEARN_PROMPT,Proposal,(),(),1,max_tokens=13000)
    (FOLDER/'run-status.json').write_text(json.dumps({'status':'running','identity':IDENTITY,'at':time.time()}))
    try:
        await trial.dream(session,profile,known,original['history'])
        trial.round=3;trial.offer_candidate(known)
        result={'status':'completed','identity':IDENTITY,'dreams':trial.ledger.read('dream'),
                'skills_saved':len(trial.ledger.read('skill')),'offers':trial.ledger.read('offer'),
                'skill':trial.offered,'context_hash':trial.context_hash,'new_folds':0,
                'optional_agent_adoption_not_tested_yet':True,'benefit_established':False}
        # Verify cursor deduplication through the real repaired consumer. An
        # already reflected episode must not make a second classifier/model call.
        laya_before=len(trial.ledger.read('laya'))
        await trial.dream(session,profile,known,original['history'])
        result['dedup_no_second_laya_call']=len(trial.ledger.read('laya'))==laya_before
        result['dreams_after_dedup']=trial.ledger.read('dream')
        if not result['dedup_no_second_laya_call']:raise ValueError('Duplicate reflection invoked Laya')
        for row in sources:
            if digest(row['path'])!=row['sha256']:raise ValueError('Probe snapshot changed')
        (FOLDER/'result.json').write_text(json.dumps(result,indent=2))
        (FOLDER/'run-status.json').write_text(json.dumps({'status':'completed','identity':IDENTITY,'at':time.time()}))
        print(json.dumps({k:v for k,v in result.items() if k not in ('skill','dreams','dreams_after_dedup')},indent=2))
    except Exception as exc:
        (FOLDER/'run-status.json').write_text(json.dumps({'status':'failed','identity':IDENTITY,'error_type':type(exc).__name__,'error':str(exc)[:1500],'at':time.time()}));raise
    finally:
        await session.close();trial.ledger.db.close()

if __name__=='__main__':asyncio.run(main())
