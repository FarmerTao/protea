import tempfile
import json
import asyncio
import sys
import unittest
from pathlib import Path
from memory_adapter import DiffusionMemory,create_memory
from backends import CLIBackend

class Store:
    def __init__(self, identity):self.identity={'agent_id':identity};self.calls=[]
    def evolve(self, action, **data):
        self.calls.append((action,data))
        if action=='observe_typed':return {'id':data['episode']['attempt_id']}
        if action=='typed_procedural_advice':return {'items':[],'text':'','task_id':data['task_id'],'protocol_hash':data['protocol_hash']}
        return {'status':'hold'}
    def recall(self,*args,**kwargs):return [{'id':'h2'},{'id':'h1'}]

class IntegrationContract(unittest.IsolatedAsyncioTestCase):
    async def test_observe_dedup_immutable_and_scoped(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store('run-A')
            a=DiffusionMemory(store,'run-A','text',[],{'history_top_k':8},d,store)
            row=dict(attempt_id='a',parent_sha256='0'*64,operation='diffusion',parameters={},sequence='A'*100,refold={},quality_pass=False)
            await a.observe(1,[row]);await a.observe(2,[row])
            self.assertEqual(len(store.calls),1)
            self.assertEqual(store.calls[0][0],'observe_typed')
            with self.assertRaises(ValueError):await a.observe(2,[{**row,'quality_pass':True}])
    async def test_native_history_retrieval_same_full_facts(self):
        with tempfile.TemporaryDirectory() as d:
            h=[{'attempt_id':'h1','record_id':'h1'},{'attempt_id':'h2','record_id':'h2'}]
            a=DiffusionMemory(Store('run-A'),'run-A','text',h,{'history_top_k':8},Path(d)/'a',Store('history'))
            b=DiffusionMemory(Store('run-B'),'run-B','full',h,{'history_top_k':8},Path(d)/'b',Store('history'))
            pop={'p0':{'sequence':'A'*100,'structure_sha256':'0'*64}}
            left=await a.recall(1,pop);right=await b.recall(1,pop)
            self.assertEqual(left['history'],right['history'])
            self.assertEqual([x['record_id'] for x in left['history']],['h2','h1'])
    def test_actual_client_scope_identity_required(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(ValueError,'scope identity'):
                DiffusionMemory(Store('wrong'),'run-A','full',[],{},d,Store('history'))
    async def test_refold_unready_does_not_execute(self):
        with tempfile.TemporaryDirectory() as d:
            b=CLIBackend({},d,'GPU-test')
            with self.assertRaisesRegex(RuntimeError,'no GPU call'):await b.refold_sequence('id',{})
            self.assertEqual(list(Path(d).iterdir()),[])
    async def test_timeout_writes_terminal_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            b=CLIBackend({},d,'GPU-test')
            with self.assertRaises((TimeoutError,asyncio.TimeoutError)):await b.command([sys.executable,'-c','import time;time.sleep(5)'],Path(d),'cpu-timeout',.02)
            data=json.loads((Path(d)/'cpu-timeout-execution.json').read_text())
            self.assertEqual(data['status'],'timeout')
            self.assertIsNotNone(data['exit_code'])
    def test_backend_missing_dependencies_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            b=CLIBackend({},d,'GPU-test')
            with self.assertRaisesRegex(RuntimeError,'Missing registered'):b.preflight()

if __name__=='__main__': unittest.main()
