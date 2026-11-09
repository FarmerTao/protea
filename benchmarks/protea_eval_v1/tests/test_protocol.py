import copy
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]

def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'runtime' / (name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

score = load('evaluate').score

class ScoreTests(unittest.TestCase):
    def setUp(self):
        self.task = dict(task_id='synthetic', protocol_sha256='a'*64, initial_sha256='b'*64,
                         candidate_budget=4, minimize=True, initial_objective=2.0,
                         calibration_iqr=0.5, goal=1.5, required_checks=['fixed', 'interface'])
        self.data = dict(task_id='synthetic', protocol_sha256='a'*64, initial_sha256='b'*64,
                         status='censored', candidate_slots_used=2,
                         observations=[dict(slot=i, request_id=f'e{i}', status='ok', sequence_sha256='c'*64,
                                            objective=v, checks=dict(fixed=True, interface=g))
                                       for i,v,g in [(1,0.1,False),(2,1.4,True)]],
                         calls=[dict(request_id='llm1',component='dream',cost_usd=None)])
    def test_gate_before_score_duplicates_and_censoring(self):
        s=score(self.task,self.data)
        self.assertEqual((s['success'],s['first_pass_slot'],s['unique_sequences']),(1,2,1))
        self.assertAlmostEqual(s['normalized_auc'],0.9)
        self.assertFalse(s['workflow_completed'])
        self.assertIsNone(s['total_cost_usd'])
    def test_failed_run_keeps_prior_success(self):
        self.data['status']='failed'
        self.assertEqual(score(self.task,self.data)['success'],1)
    def test_unscorable_is_not_silently_dropped(self):
        self.data['status']='not_evaluable'
        s=score(self.task,self.data)
        self.assertEqual(s['success'],0)
        self.assertIsNone(s['normalized_auc'])
    def test_invalid_receipts(self):
        for change in [dict(task_id='wrong'),dict(candidate_slots_used=True),dict(candidate_slots_used=5)]:
            with self.subTest(change=change),self.assertRaises(ValueError):score(self.task,self.data|change)
        for field,value in [('objective',float('nan')),('checks',{'fixed':True}),('request_id','e1')]:
            d=copy.deepcopy(self.data);d['observations'][1][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):score(self.task,d)
    def test_zero_scale_and_unknown_evaluation(self):
        self.task['calibration_iqr']=0
        self.data['observations'][1]={'slot':2,'request_id':'e2','status':'unknown'}
        s=score(self.task,self.data)
        self.assertIsNone(s['normalized_auc']);self.assertEqual(s['success'],0)
        self.assertTrue(s['right_censored'])
    def test_maximize_direction(self):
        self.task.update(minimize=False,initial_objective=1.0,goal=1.3)
        self.assertEqual(score(self.task,self.data)['success'],1)
    def test_double_billing_is_rejected(self):
        self.data['calls']*=2
        with self.assertRaises(ValueError):score(self.task,self.data)
    def test_release_gate_rejects_unbound_and_modified_artifacts(self):
        gate=load('plan').release_errors
        self.assertTrue(gate({'status':'draft','acceptance':{'dream':False}},[{'id':'T1','status':'unbound'}]))
        self.assertTrue(gate({'status':'frozen','acceptance':{'dream':True}},[{'id':'T1','status':'verified','artifacts':[{'path':'/does-not-exist','sha256':'a'*64}]}]))

if __name__=='__main__':unittest.main()
