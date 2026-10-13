import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from .run import Trial, loggable
from .bias import Proposal
from .test_bias import PREP,POS

class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_failed_mpnn_keeps_requested_bias_and_budget(self):
        class Backend:
            history_prep=PREP;target='PDL1'
            async def generate_backbone(self,*a,**kw):return {'call_id':'real-backbone-reference'}
            async def design_sequence(self,*a,**kw):raise RuntimeError('simulated tool failure')
        with tempfile.TemporaryDirectory() as d,patch('benchmarks.agent_bias_repaired.run.live_context',return_value={'test_context':True}):
            trial=Trial({'identity':'t','arm':'full_protein','comparisons_per_round':2,'seed':104},Backend(),d);trial.round=1
            await trial.compare(dict(temperature=.2,strength=.5,positions=POS,skill_version=None))
            self.assertEqual([r['status'] for r in trial.rows],['failed','failed'])
            compact=trial.compact(trial.rows[1]);self.assertEqual(compact['positions'],POS)
            self.assertFalse(compact['parameters_consumed'])
            trial.close_round();self.assertEqual([r['slot'] for r in trial.rows],[1,2,3,4])
            trial.ledger.db.close()
    async def test_suspend_and_revision_preserve_family_history(self):
        base=dict(title='x',rationale='speculative',expected_result='better paired score',contradiction='worse',supporting_ids=[],counterexample_ids=[])
        proposals=iter([Proposal(**base,action='propose',positions=POS),Proposal(**base,action='suspend',positions=[]),Proposal(**base,action='propose',positions=POS)])
        class Session:
            async def run(self,*a,**kw):return next(proposals)
        with tempfile.TemporaryDirectory() as d,patch('benchmarks.agent_bias_repaired.run.live_context',return_value={'test_context':True}):
            b=SimpleNamespace(history_prep=PREP,target='PDL1',cdr_positions={'A':{2}})
            trial=Trial({'identity':'t','arm':'full_protein'},b,d)
            async def judge(point,*args):return 'review' if point=='bias_episode_review' else 'allow'
            trial.judge=judge
            await trial.dream(Session(),None,[],{});self.assertEqual(trial.active['version'],1)
            await trial.dream(Session(),None,[],{});self.assertIsNone(trial.active)
            self.assertEqual(len(trial.skills),1)
            await trial.dream(Session(),None,[],{});self.assertEqual(trial.active['version'],2)
            self.assertEqual(trial.active['replaces'],1);self.assertEqual(len(trial.ledger.read('skill')),2)
            trial.ledger.db.close()

if __name__=='__main__':unittest.main()
