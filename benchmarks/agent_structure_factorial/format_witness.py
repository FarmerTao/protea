"""One bounded model-only schema witness; no scientific/tool/fold work."""
import asyncio,json,time
from .config import ROOT,WITNESS_ROOT
from .policy import RoundResult,pair_facts,canonical
from .run import attach_recording
from .budget import ModelBudget
async def main():
    from opendde_harness.cli._helpers import load_runtime_config,make_provider
    from opendde_harness.plugin.protein_design.agents.profiles import AgentProfile,AgentRole
    from opendde_harness.plugin.protein_design.agents.session import OpenDDEHarnessStructuredSession
    from opendde_harness.plugin.protein_design.tools.agent import ToolContext
    original=WITNESS_ROOT/'engineering/h12-engineering-a1'
    state=json.loads((original/'run-status.json').read_text())
    assert state['status']=='completed' and state['worker_exit_code']==0
    folder=WITNESS_ROOT/'engineering/schema-a2';folder.mkdir(exist_ok=False)
    previous=json.loads((WITNESS_ROOT/'engineering/schema-a1/result.json').read_text())['budget'];budget=ModelBudget(100000,36,8000)
    budget.calls=previous['recorded_calls'];budget.completion_tokens=previous['completion_tokens'];budget.conservative_error_tokens=previous['conservative_error_tokens']
    runtime=load_runtime_config('/home/zkln/.opendde_harness/config.json',None);runtime.agents.defaults.model='deepseek/deepseek-v4-flash'
    provider=make_provider(runtime);attach_recording(provider,budget,folder,'h12-engineering-a1-format-only-a2')
    rows=[json.loads(x) for x in (original/'evaluation-slots.jsonl').read_text().splitlines()]
    known={x['evidence_id'] for x in rows}
    inp={'engineering_excluded':True,'exact_pair_facts':pair_facts(rows),'known_ids':sorted(known),
        'remaining_fold_and_tool_calls':0,'remaining_model_budget':budget.snapshot(),
        'instruction':'Choose the final engineering decision from existing evidence. No additional fold/tool is authorized. This is a format witness only; do not claim learned quality benefit.'}
    (folder/'input.json').write_text(json.dumps(inp,indent=2))
    profile=AgentProfile(AgentRole.DESIGN,
        'Return only the required short JSON. next_policy exact executable sampling policy or null, reason one registered enum, evidence_ids up to4known IDs. No prose/free-text field. All facts are predicted proxies, not affinity. No tools are available.',
        RoundResult,(),(),1,max_tokens=8000)
    session=OpenDDEHarnessStructuredSession(provider,'deepseek/deepseek-v4-flash',max_attempts=1)
    result={'status':'failed','kind':'engineering_model_only_format','new_folds':0,'new_tool_calls':0,'at':time.time()}
    try:
        response=await session.run(profile,canonical(inp),tool_context=ToolContext(metadata={'task_id':'h12-engineering-a1-format-only-a2'}))
        if set(response.evidence_ids)-known:raise ValueError('Invented format witness evidence')
        result.update(status='passed',response=response.model_dump())
    except Exception as exc:result.update(error_type=type(exc).__name__,error=str(exc)[:1500])
    finally:
        await session.close();result['budget']=budget.snapshot();(folder/'result.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result))
    if result['status']!='passed':raise RuntimeError('Schema witness failed; no implicit retry')
if __name__=='__main__':asyncio.run(main())
