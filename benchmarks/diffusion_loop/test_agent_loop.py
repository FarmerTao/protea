import tempfile
import unittest
from pathlib import Path
from agent_loop import DiffusionTools, verify_smoke, decision_prompt, unobserved
import json
import hashlib

class FakeBackend:
    allowed_strategies=('default','compact')
    async def generate_backbone(self,i,a):return {'status':'completed','kind':'backbone'}
    async def design_sequence(self,i,a):return {'status':'completed','kind':'sequence'}
    async def refold_sequence(self,i,a):return {'status':'completed','kind':'refold','structure_path':'test.cif','structure_sha256':'0'*64}

class TestDispatch(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.d=tempfile.TemporaryDirectory();self.t=DiffusionTools(FakeBackend(),Path(self.d.name),{n:list(range(16)) for n in ('generate_backbone','design_sequence','refold_sequence')},'test', {'p0':{'structure_path':'parent.cif','structure_sha256':'1'*64}})
    async def asyncTearDown(self):self.d.cleanup()
    async def test_chain_and_logged_arguments(self):
        a=await self.t.execute('generate_backbone',{'parent':'p0','strategy':'compact'})
        b=await self.t.execute('design_sequence',{'parent':a['artifact_id'],'temperature':0.2})
        await self.t.execute('refold_sequence',{'parent':b['artifact_id']})
        with self.assertRaises(ValueError):await self.t.execute('refold_sequence',{'parent':b['artifact_id']})
        self.assertEqual(len((Path(self.d.name)/'tool-calls.jsonl').read_text().splitlines()),6)
    async def test_no_quota_rollover(self):
        self.t.round=2
        for _ in range(2):await self.t.execute('generate_backbone',{'parent':'p0','strategy':'default'})
        with self.assertRaises(ValueError):await self.t.execute('generate_backbone',{'parent':'p0','strategy':'default'})
    async def test_parent_binding(self):
        class Capture(FakeBackend):
            async def generate_backbone(self,i,a):
                self.actual=a;return {'status':'completed'}
        b=Capture();self.t.backend=b
        await self.t.execute('generate_backbone',{'parent':'p0','strategy':'default'})
        self.assertEqual(b.actual['parent_structure'],'parent.cif')
        self.assertEqual(b.actual['parent_sha256'],'1'*64)
        with self.assertRaises(ValueError):await self.t.execute('generate_backbone',{'parent':'other-arm','strategy':'default'})

    async def test_round_parent_selection_is_enforced(self):
        self.t.selected_parent='chosen'
        with self.assertRaisesRegex(ValueError,'selected for this round'):
            await self.t.execute('generate_backbone',{'parent':'p0','strategy':'default'})
        self.assertEqual(self.t.budget.calls,[])

    async def test_no_arbitrary_options(self):
        with self.assertRaises(ValueError):await self.t.execute('generate_backbone',{'parent':'p0','strategy':'default','num_designs':100})
        self.assertFalse(self.t.budget.calls)
    async def test_no_third_sequence_per_backbone(self):
        a=await self.t.execute('generate_backbone',{'parent':'p0','strategy':'default'})
        for _ in range(2):await self.t.execute('design_sequence',{'parent':a['artifact_id'],'temperature':0.1})
        with self.assertRaises(ValueError):await self.t.execute('design_sequence',{'parent':a['artifact_id'],'temperature':0.1})

class TestIterationState(unittest.TestCase):
    def test_reflection_and_identity_are_real_next_input(self):
        with tempfile.TemporaryDirectory() as d:
            t=DiffusionTools(FakeBackend(),Path(d),{},'unique-run-full',{'p0':{'structure_path':'x','structure_sha256':'abc'}})
            text=decision_prompt(2,'unique-run-full',t,[],[], 'Try lower MPNN temperature')
            data=json.loads(text)
            self.assertEqual(data['previous_reflection'],'Try lower MPNN temperature')
            self.assertEqual(data['identity'],'unique-run-full')
            self.assertIn('p0',data['population'])
    def test_repeated_windows_do_not_duplicate_evidence(self):
        evidence=[{'attempt_id':'a'},{'attempt_id':'a'},{'attempt_id':'b'}]
        self.assertEqual(unobserved(evidence, {'a'}),[{'attempt_id':'b'}])

class TestSmoke(unittest.TestCase):
    def test_reject_mock_or_missing_artifacts(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'r.json'
            for v in ({'status':'passed','kind':'mock'}, {'status':'passed','kind':'real_gpu_tool_chain','artifacts':[]}):
                p.write_text(json.dumps(v))
                with self.assertRaises(RuntimeError):verify_smoke(p)
    def test_hashes_required(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a';p.write_text('real-artifact-placeholder')
            r=Path(d)/'r.json';r.write_text(json.dumps({'status':'passed','kind':'real_gpu_tool_chain','artifacts':[{'path':str(p),'sha256':'bad'}]*3}))
            with self.assertRaises(RuntimeError):verify_smoke(r)

if __name__=='__main__':unittest.main()
