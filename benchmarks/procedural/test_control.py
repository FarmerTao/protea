import asyncio,json
from types import SimpleNamespace
from control_run import NoDreamSession

def test_no_dream_calls_or_action_override(tmp_path):
    async def run():
        task=tmp_path/'task';task.mkdir();out=tmp_path/'out';out.mkdir()
        (task/'protea-evolution.jsonl').write_text(json.dumps({'candidate_id':'p','record_id':'r'})+'\n')
        result={'mutation':'chosen by agent'};prompts=[]
        class Store:
            def evolve(self,*a,**kw):raise AssertionError('Control must not synthesize or request procedural advice')
        class Agent:
            async def run(self,profile,prompt,**kw):prompts.append(prompt);return result
        s=NoDreamSession(Agent(),store=Store(),task=task,directory=out)
        for cycle in [0,10,11,19]:
            context=SimpleNamespace(metadata={'task_id':'task','cycle':cycle,'parent':{'candidate_id':'p'}})
            assert await s.run(SimpleNamespace(role='design'),'same prompt',tool_context=context) is result
            await asyncio.sleep(0)
        await s.finish(True)
        assert not s.ready and prompts==['same prompt']*4
        assert json.loads((out/'dream-020/status.json').read_text())['status']=='disabled_control'
    asyncio.run(run())
