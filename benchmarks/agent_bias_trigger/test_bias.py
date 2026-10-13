import math
import tempfile
import unittest
from pathlib import Path
from .bias import make_matrix, validate_positions, check_proposal, Ledger
from .guard import validate_registration

PREP={'sequences':{'A':'ACD','B':'FG'},'mapping':{
    'A':[{'index':i,'redesign':i==2} for i in (1,2,3)],
    'B':[{'index':i,'redesign':False} for i in (1,2)]}}
POS=[{'chain':'A','position':2,'weights':{'Y':2.,'W':.5}}]

class BiasTests(unittest.TestCase):
    def test_hard_exit_and_initialization_are_terminal(self):
        from .guard import seal
        import json
        with tempfile.TemporaryDirectory() as d:
            for name,existing in (('early',False),('hard',True)):
                p=Path(d)/name
                if existing:
                    p.mkdir();(p/'run-status.json').write_text(json.dumps({'status':'running'}))
                r={'output':str(p),'identity':name,'rounds':10,'comparisons_per_round':2}
                seal(r,137)
                self.assertEqual(json.loads((p/'run-status.json').read_text())['status'],'failed')
                self.assertEqual(len((p/'evaluation-slots.jsonl').read_text().splitlines()),40)
                seal(r,137)
                self.assertEqual(len((p/'evaluation-slots.jsonl').read_text().splitlines()),40)

    def test_actual_odds_and_fixed_regions(self):
        from .bias import AA
        for temp in (.1,.2,.3):
            mat=make_matrix(POS,PREP,temp,.5)['complex']
            self.assertAlmostEqual(math.exp(mat['A'][1][AA.index('Y')]/temp),math.sqrt(2))
            self.assertAlmostEqual(math.exp(mat['A'][1][AA.index('W')]/temp),math.sqrt(.5))
            self.assertEqual(sum(abs(x) for c in ('B',) for row in mat[c] for x in row),0)
            self.assertEqual(sum(abs(x) for row in (mat['A'][0],mat['A'][2]) for x in row),0)
    def test_zero_strength_is_exact_baseline(self):
        self.assertEqual(make_matrix(POS,PREP,.2,0),make_matrix([],PREP,.2,1))
    def test_mapping_and_invalid_values(self):
        for p in ([{'chain':'A','position':1,'weights':{'A':2}}], POS*2,
                  [{'chain':'A','position':2,'weights':{'Y':float('nan')}}],
                  [{'chain':'A','position':2,'weights':{'Y':True}}]):
            with self.assertRaises(ValueError):validate_positions(p,PREP['mapping'])
    def test_evidence_binding_and_candidate(self):
        p=dict(action='propose',title='candidate',rationale='speculative test',expected_result='paired scores',contradiction='worse',supporting_ids=['e1'],counterexample_ids=[],positions=POS)
        self.assertEqual(check_proposal(p,PREP['mapping'],['e1'])['positions'],POS)
        with self.assertRaises(ValueError):check_proposal(p,PREP['mapping'],[])
        with self.assertRaises(ValueError):check_proposal({**p,'action':'hold'},PREP['mapping'],['e1'])
    def test_scope_isolation(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'ledger.db';a=Ledger(path,'i','c');a.put('skill',{'version':1});a.db.close()
            with self.assertRaises(ValueError):Ledger(path,'j','c')
    def test_registration_rejects_budget_and_smoke_confusion(self):
        r=dict(arm='strong_text',target='PDL1',kind='h10-agent-bias-trigger-pilot',status='frozen',rounds=10,comparisons_per_round=2,seed=107,sources=[{}],output='/runs/x')
        validate_registration(r,False)
        for x in ({**r,'rounds':20},{**r,'sources':[]},{**r,'comparisons_per_round':3},{**r,'seed':108},{**r,'target':'HER2'},{**r,'kind':'h9-agent-bias-episode-pilot'}):
            with self.assertRaises(ValueError):validate_registration(x,False)
        with self.assertRaises(ValueError):validate_registration(r,True)

if __name__=='__main__':unittest.main()
