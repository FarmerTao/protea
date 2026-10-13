import asyncio
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace as S
from protein_memory.adapters.exact_evidence import EvidenceSession, START, END, render


def test_no_history_is_byte_identical(tmp_path):
    task=tmp_path/'task';task.mkdir()
    history=[dict(candidate_id='root',parent_id=None,cycle=-1,sequence='PPP',objective=2.)]
    (task/'search_history.json').write_text(json.dumps(history))
    assert render(history,'root',0) is None
    class Inner:
        async def run(self,profile,prompt,**kw):self.prompt=prompt;return self
    inner=Inner();wrapper=EvidenceSession(inner,task=task,directory=tmp_path/'results')
    prompt='before'+START+'\nnone\n\n'+END+'\nafter'
    result=asyncio.run(wrapper.run(S(role='design'),prompt,tool_context=S(metadata=dict(task_id='task',parent={'candidate_id':'root'},cycle=0))))
    assert result is inner and inner.prompt == prompt
    event=json.loads((tmp_path/'results/exact-evidence.jsonl').read_text())
    assert not event['replaced'] and event['input_sha256']==event['output_sha256']


def test_dream_schedule_and_control(tmp_path):
    path=Path('/data/tyy/dev/protein_memory/integrations/opendde/procedural/session.py')
    spec=importlib.util.spec_from_file_location('procedural_session_test',path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    class Inner:
        async def run(self,profile,prompt,**kw):self.prompts.append(prompt);return self.result
        def __init__(self):self.prompts=[];self.result=object()
    class Session(m.ProceduralSession):
        def journal(self):return [{'candidate_id':'root','record_id':'r'}]
        async def dream(self,cutoff):self.observed.append(cutoff)
    async def execute(enabled):
        inner=Inner();s=Session(inner,store=None,task=tmp_path/'task',directory=tmp_path,enabled=enabled,cutoffs=(5,10,15));s.observed=[]
        for c in range(20):
            result=await s.run(S(role='design'),'same',tool_context=S(metadata=dict(task_id='task',parent={'candidate_id':'root'},cycle=c)))
            assert result is inner.result
            await asyncio.sleep(0)
        await s.finish(True)
        assert inner.prompts==['same']*20
        return s.observed
    assert asyncio.run(execute(True))==[5,10,15,20]
    assert asyncio.run(execute(False))==[]
