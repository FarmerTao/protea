"""Consumer regression tests: pending evidence, real adapter parsing and Dream publication."""
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from . import run as runner
from .run import Trial
from .bias import Proposal
from .test_bias import PREP,POS
from protein_memory.judgment import LayaJudgment

class TriggerContractTests(unittest.IsolatedAsyncioTestCase):
    def trial(self,folder,probability=.9985,old_choice='hold',complete=True):
        with patch.object(runner,'live_context',return_value={'test_context':True}):
            t=Trial({'identity':'t','arm':'full_protein'},SimpleNamespace(history_prep=PREP,target='PDL1',cdr_positions={'A':{2}}),folder)
        t.round=2
        t.rows=[{'slot':i,'evidence_id':f'e{i}','round':(i-1)//4+1,'status':'failed','failure_stage':'mpnn'} for i in range(1,9)]
        def transport(payload):
            key,spec=next(iter(payload['questions'].items()))
            answer=({'type':'noul','noul':probability,'confidence':probability} if spec['type']=='noul'
                    else {'type':'choice','choice':old_choice,'confidence':.8291,'probabilities':{'hold':.8291,'review':.0955,'uncertain':.0754}})
            return {'model':'laya-rl-agent','answers':{key:answer},'context_complete':complete,'usage':{'input_tokens':281,'output_tokens':0}}
        t.laya=LayaJudgment(transport=transport)
        return t

    class Session:
        async def run(self,*args,**kwargs):
            return Proposal(action='propose',title='Diagnostic sampler contrast',rationale='Speculative explanation of observed tool failures.',
                expected_result='A matched comparison may expose sampler response.',contradiction='No difference in observed samples.',
                supporting_ids=['e1'],counterexample_ids=['e8'],positions=POS)

    async def test_boolean_laya_response_starts_real_dream_lifecycle(self):
        with tempfile.TemporaryDirectory() as folder:
            t=self.trial(folder)
            await t.dream(self.Session(),None,[f'e{i}' for i in range(1,9)],{})
            self.assertEqual(len(t.ledger.read('skill')),1)
            self.assertEqual(t.ledger.read('dream')[-1]['status'],'completed')
            self.assertEqual(t.dream_cursor,8)
            t.round=3;t.offer_candidate([f'e{i}' for i in range(1,9)])
            self.assertEqual(t.offered['version'],1)
            self.assertEqual(t.ledger.read('adoption'),[])
            t.ledger.db.close()

    async def test_completed_reflection_cannot_retrigger_even_if_classifier_would_say_yes(self):
        with tempfile.TemporaryDirectory() as folder:
            t=self.trial(folder,old_choice='review');t.dream_cursor=8;t.last_dream_action='hold'
            await t.dream(self.Session(),None,[f'e{i}' for i in range(1,9)],{})
            self.assertEqual(t.ledger.read('skill'),[])
            self.assertEqual(t.ledger.read('laya'),[])
            self.assertEqual(t.ledger.read('dream')[-1]['status'],'hold')
            t.ledger.db.close()

    async def test_unattempted_slots_are_not_observed_experiments(self):
        with tempfile.TemporaryDirectory() as folder:
            t=self.trial(folder,old_choice='review')
            for row in t.rows:row.update(status='not_attempted')
            await t.dream(self.Session(),None,[f'e{i}' for i in range(1,9)],{})
            self.assertEqual(t.ledger.read('skill'),[])
            self.assertEqual(t.ledger.read('laya'),[])
            t.ledger.db.close()

    async def test_laya_no_is_respected_with_new_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            t=self.trial(folder,probability=.2)
            await t.dream(self.Session(),None,[f'e{i}' for i in range(1,9)],{})
            self.assertEqual(t.ledger.read('skill'),[])
            self.assertEqual(t.ledger.read('dream')[-1]['status'],'hold')
            self.assertEqual(t.dream_cursor,0)
            t.ledger.db.close()

    async def test_incomplete_classifier_context_is_error_and_never_invokes_dream(self):
        with tempfile.TemporaryDirectory() as folder:
            t=self.trial(folder,complete=False)
            with self.assertRaises(RuntimeError):await t.dream(self.Session(),None,[f'e{i}' for i in range(1,9)],{})
            self.assertEqual(t.ledger.read('skill'),[])
            t.ledger.db.close()

if __name__=='__main__':unittest.main()
