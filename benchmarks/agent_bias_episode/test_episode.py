import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from . import run as runner
from .run import Trial
from .bias import Proposal
from .test_bias import PREP, POS
from .episode import build_episode

class EpisodeTests(unittest.IsolatedAsyncioTestCase):
    def trial(self, folder):
        with patch.object(runner,'live_context',return_value={'test_context':True}):
            t=Trial({'identity':'t','arm':'full_protein'},SimpleNamespace(history_prep=PREP,target='PDL1',cdr_positions={'A':{2}}),folder)
        t.round=2
        t.rows=[{'slot':i,'evidence_id':f'e{i}','round':(i-1)//4+1,'status':'failed','failure_stage':'mpnn'} for i in range(1,9)]
        return t
    async def test_candidate_saved_offered_optional_with_only_trigger_judgment(self):
        p=Proposal(action='propose',title='test',rationale='Speculative diagnostic hypothesis.',expected_result='Sequence contrast',contradiction='No benefit',supporting_ids=['e1'],counterexample_ids=['e8'],positions=POS)
        class Session:
            async def run(self,*a,**kw): return p
        with tempfile.TemporaryDirectory() as d:
            t=self.trial(d);points=[]
            async def judge(point,*args):points.append(point);return 'review'
            t.judge=judge
            await t.dream(Session(),None,[r['evidence_id'] for r in t.rows],{})
            self.assertEqual(points,['bias_episode_review']);self.assertEqual(t.active['status'],'candidate')
            self.assertEqual(len(t.ledger.read('skill')),1);self.assertEqual(t.dream_cursor,8)
            t.round=3;t.offer_candidate([r['evidence_id'] for r in t.rows])
            self.assertEqual(t.offered['version'],1);self.assertEqual(t.ledger.read('adoption'),[])
            t.active['context_hash']='other'
            with self.assertRaises(ValueError):t.offer_candidate([r['evidence_id'] for r in t.rows])
            t.ledger.db.close()
    async def test_uncertain_keeps_evidence_cursor_and_does_not_generate(self):
        class Session:
            async def run(self,*a,**kw):raise AssertionError('Should not generate')
        with tempfile.TemporaryDirectory() as d:
            t=self.trial(d)
            async def judge(*a):return 'uncertain'
            t.judge=judge;await t.dream(Session(),None,[],{})
            self.assertEqual(t.dream_cursor,0);self.assertIsNone(t.active)
            view,source=build_episode(t.rows,2,t.dream_cursor,[],None)
            self.assertEqual(view['new_since_reflection']['slots'],8);self.assertEqual(len(view['all_rounds']),2)
            self.assertEqual(source['raw_rows_count'],8);t.ledger.db.close()
    async def test_laya_candidate_and_use_calls_forbidden(self):
        with tempfile.TemporaryDirectory() as d:
            t=self.trial(d)
            for point in ('bias_candidate_trial','bias_applicability'):
                with self.assertRaises(ValueError):await t.judge(point,{}, {})
            t.ledger.db.close()
    def test_all_ten_rounds_and_adverse_evidence_fit_without_splitting(self):
        rows=[]
        for i in range(40):
            rows.append({'evidence_id':f'e{i}','slot':i+1,'round':i//4+1,'pair_id':f'p{i//2}',
                'label':'candidate' if i%2 else 'baseline','status':'completed','design':{'sequences':{'A':'AC'}},
                'attempted_bias':{'temperature':.1,'strength':.5,'positions':POS,'effective_nonzero':True},
                'metrics':{'antigen_binder_pair_iptm_mean':.6,'original_antigen_admission':{'admitted':False,'reason':'original_antigen_ca_clash'}}})
        view,source=build_episode(rows,10,0,[],None)
        self.assertEqual(len(view['all_rounds']),10);self.assertEqual(len(source['pair_details']),20)
        self.assertEqual(view['unresolved']['nonzero_same_sequence_pairs'],20)
        self.assertEqual(view['admission_reasons']['original_antigen_ca_clash'],40)
        self.assertEqual(sum(len(x) for x in source['round_evidence_ids'].values()),40)

if __name__=='__main__':unittest.main()
