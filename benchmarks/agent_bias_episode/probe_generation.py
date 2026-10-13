"""One excluded, read-only-evidence structured Dream contract probe; no publication."""
import asyncio
import dataclasses
import json
from pathlib import Path
from .run import loggable, Trial
from .bias import Proposal,LEARN_PROMPT,canonical,check_proposal
from .guard import ROOT
from .episode import build_episode
from benchmarks.antibody_panel.panel_memory import append

async def main():
    from opendde_harness.cli._helpers import load_runtime_config,make_provider
    from opendde_harness.plugin.protein_design.agents.profiles import AgentProfile,AgentRole
    from opendde_harness.plugin.protein_design.agents.session import OpenDDEHarnessStructuredSession
    from opendde_harness.plugin.protein_design.tools.agent import ToolContext
    folder=ROOT/'generation-contract-v1';folder.mkdir(exist_ok=False)
    witness=ROOT/'engineering/a1'
    rows=[json.loads(x) for x in (witness/'evaluation-slots.jsonl').read_text().splitlines()]
    original=json.loads((witness/'agent-inputs.jsonl').read_text().splitlines()[0])['input']
    inp={**original,'known_evidence_ids':[r['evidence_id'] for r in rows]+original['history']['history_record_ids'],
         'context_hash':rows[0]['context_hash'],'historical_memory':original['history'],
         'whole_episode':build_episode(rows,1,0,[],None)[0],
         'comparisons':[Trial.compact(r) for r in rows],'active_skill':None,'version_history':[],
         'note':'Excluded schema probe. No candidate will be published. Hold is allowed.'}
    runtime=load_runtime_config('/home/zkln/.opendde_harness/config.json',None)
    runtime.agents.defaults.model='deepseek/deepseek-v4-flash'
    provider=make_provider(runtime);call=provider.chat_with_retry
    async def recorded(*args,**kw):
        append(folder/'provider-inputs.jsonl',{'args':loggable(args),'kwargs':loggable(kw)})
        r=await call(*args,**kw)
        append(folder/'provider-outputs.jsonl',{'response':loggable(r) if dataclasses.is_dataclass(r) or hasattr(r,'model_dump') else loggable(vars(r))})
        return r
    provider.chat_with_retry=recorded
    session=OpenDDEHarnessStructuredSession(provider,'deepseek/deepseek-v4-flash',max_attempts=2)
    try:
        profile=AgentProfile(AgentRole.REFLECTION,LEARN_PROMPT,Proposal,(),(),1,max_tokens=13000)
        out=await session.run(profile,canonical(inp),tool_context=ToolContext(metadata={'task_id':'h9-excluded-generation-contract-v1'}))
        prep=json.loads(Path(rows[0]['design']['mpnn_input_path'],'input.json').read_text())
        result=check_proposal(out.model_dump(),prep['mapping'],inp['known_evidence_ids'])
        if result['action'] not in ('propose','hold'):raise ValueError('No active Skill for update')
        (folder/'result.json').write_text(json.dumps({'status':'completed','proposal':result,'published':False},indent=2))
    except Exception as exc:
        (folder/'result.json').write_text(json.dumps({'status':'failed','error_type':type(exc).__name__,'error':str(exc)[:1500]}));raise
    finally:await session.close()

if __name__=='__main__':asyncio.run(main())
