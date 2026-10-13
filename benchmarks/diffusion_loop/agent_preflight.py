"""One real-model engineering tool round; no biological data or GPU inference."""
import argparse
import asyncio
import json
from pathlib import Path
from pydantic import BaseModel
from opendde_harness.cli._helpers import load_runtime_config,make_provider
from opendde_harness.plugin.protein_design.agents.profiles import AgentProfile,AgentRole
from opendde_harness.plugin.protein_design.agents.session import OpenDDEHarnessStructuredSession
from opendde_harness.plugin.protein_design.tools.agent import ProteinDesignToolRegistry,ToolDefinition,ToolContext

async def execute(config,output):
    if output.exists():raise RuntimeError('Preflight already attempted; inspect original result')
    output.mkdir(parents=True);calls=[]
    def log(name,value):
        with (output/name).open('a') as f:f.write(json.dumps(value,default=str)+'\n')
    runtime=load_runtime_config(str(config),None);provider=make_provider(runtime)
    actual=provider.chat_with_retry
    async def recorded(*args,**kwargs):
        log('provider-input.jsonl',{'args':args,'kwargs':kwargs})
        result=await actual(*args,**kwargs)
        log('provider-output.jsonl',result.model_dump() if hasattr(result,'model_dump') else vars(result))
        return result
    provider.chat_with_retry=recorded
    async def fixture(context,arguments):
        calls.append(arguments);reply={'status':'completed','engineering_fixture':True,'value':'dispatch-ok'};log('tools.jsonl',{'arguments':arguments,'reply':reply});return reply
    class Result(BaseModel):
        observed_value:str
    registry=ProteinDesignToolRegistry([ToolDefinition('inspect_engineering_fixture','Read an explicitly synthetic engineering fixture; no protein computation.',{'type':'object','properties':{},'additionalProperties':False},fixture)])
    session=OpenDDEHarnessStructuredSession(provider,runtime.agents.defaults.model,tool_registry=registry,max_attempts=1)
    profile=AgentProfile(AgentRole.DESIGN,'This is an engineering dispatch test, not a protein experiment. Call inspect_engineering_fixture once and return its value.',Result,(),('inspect_engineering_fixture',),3,tool_call_limits=(('inspect_engineering_fixture',1),))
    status={'kind':'real_agent_engineering_preflight','scientific':False,'gpu_calls':0,'model':runtime.agents.defaults.model,'status':'running'}
    try:
        result=await asyncio.wait_for(session.run(profile,'Run the declared fixture tool once.',tool_context=ToolContext(metadata={'task_id':'diffusion-agent-engineering-20261003'})),180)
        if len(calls)!=1 or result.observed_value!='dispatch-ok':raise ValueError('Actual dispatch/output mismatch')
        status.update(status='passed',tool_calls=len(calls),result=result.model_dump())
    except BaseException as exc:status.update(status='failed',error_type=type(exc).__name__);raise
    finally:
        await session.close();(output/'status.json').write_text(json.dumps(status,indent=2))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--config',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();asyncio.run(execute(a.config,a.output))
