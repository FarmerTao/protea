import asyncio,json
from pathlib import Path
from types import SimpleNamespace
from session import ProceduralSession

def test_advisory_preserves_agent_output_and_late_dream_is_future_only(tmp_path):
    async def scenario():
        task=tmp_path/'task';task.mkdir();out=tmp_path/'results';out.mkdir()
        (task/'protea-evolution.jsonl').write_text(json.dumps({'candidate_id':'p','record_id':'parent'})+'\n')
        returned={'mutation':'agent-choice'};calls=[]
        class Agent:
            async def run(self,profile,prompt,**kw):calls.append(prompt);return returned
        class Store:
            def evolve(self,action,**kw):return {'text':'optional evidence','items':[{'skill_id':'skill-1'}]}
        s=ProceduralSession(Agent(),store=Store(),task=task,directory=out)
        gate=asyncio.Event()
        async def dream(cutoff):await gate.wait();s.ready.add(cutoff)
        s.dream=dream
        def kw(cycle):return {'tool_context':SimpleNamespace(metadata={'task_id':'task','cycle':cycle,'parent':{'candidate_id':'p'}})}
        assert await s.run(SimpleNamespace(role='design'),'base',**kw(10)) is returned
        assert calls[-1]=='base'
        gate.set();await s.jobs[10]
        assert await s.run(SimpleNamespace(role='design'),'base',**kw(11)) is returned
        assert 'optional evidence' in calls[-1]
        assert await s.run(SimpleNamespace(role='reflect'),'reflection') is returned
        assert calls[-1]=='reflection'
    asyncio.run(scenario())

def test_future_or_incomplete_window_is_rejected(tmp_path):
    async def scenario():
        task=tmp_path/'task';task.mkdir();out=tmp_path/'results';out.mkdir()
        (task/'search_history.json').write_text('[]')
        s=ProceduralSession(None,store=None,task=task,directory=out)
        try:await s.dream(10)
        except ValueError:return
        raise AssertionError('Incomplete window accepted')
    asyncio.run(scenario())
