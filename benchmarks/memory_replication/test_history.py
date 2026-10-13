import asyncio
import json
from types import SimpleNamespace
from history_session import HistoricalSession, historical_block

ROW={'record_id':'old','parent_sequence':'AAA','sequence':'ABA','edit':'A2B','parent_loss':2.0,'loss':2.2,'delta':.2,'gate_passed':False,'admission':'quality_rejected','hypothesis':'unvalidated claim','source_run':'past:1'}

def test_none_has_no_history():
    assert historical_block([ROW],'AAA','none')==('',[])

def test_equal_evidence_base():
    assert historical_block([ROW],'AAA','text')==historical_block([ROW],'AAA','protein')

def test_budget_preserves_whole_rows():
    text,rows=historical_block([ROW],'AAA','text',budget=50)
    assert not text and not rows

def test_negative_result_not_removed():
    text,rows=historical_block([ROW],'AAA','protein')
    assert 'quality_rejected' in text and 'gate=False' in text and rows==[ROW]

def test_no_memory_prompt_output_unchanged(tmp_path):
    class Base:
        async def run(self,profile,prompt,**kwargs):
            assert prompt=='CURRENT';return {'unchanged':True}
    x=object.__new__(HistoricalSession);x.original=Base();x.plan={'condition':'none','task_id':'new','history_sha256':'fixed'};x.directory=tmp_path
    result=asyncio.run(x.run(SimpleNamespace(role='design'),'CURRENT',tool_context=SimpleNamespace(metadata={'task_id':'new','parent':{'sequence':'AAA'},'cycle':0})))
    assert result=={'unchanged':True}
    assert json.loads((tmp_path/'history-offers.jsonl').read_text())['offered_ids']==[]

def test_curve_quality_and_replay_are_separate():
    from collect import curve
    h=[{'cycle':-1,'candidate_id':'init','objective':2.,'gate_passed':True,'population_action':'initial','sequence':'AAA'},
       {'cycle':0,'candidate_id':'bad','objective':1.,'gate_passed':True,'population_action':'quality_rejected','sequence':'ABA'},
       {'cycle':1,'candidate_id':'ok','objective':1.5,'gate_passed':True,'population_action':'retained','sequence':'ACA'}]
    rows=curve(h,{'ABA'})
    assert rows[-1]['raw_best']==1. and rows[-1]['quality_best']==1.5
    assert rows[1]['historical_replay'] and not rows[2]['historical_replay']
