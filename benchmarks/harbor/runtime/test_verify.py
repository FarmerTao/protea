import copy
import unittest
from verify import verify

class VerifierTests(unittest.TestCase):
    def setUp(self):
        self.case=dict(seed=47,arm='full',target='IL6_EPI05',parent_sha256='a'*64,max_cycles=1,candidates_per_cycle=4)
        self.data=dict(seed=47,arm='full',target='IL6_EPI05',parent_sha256='a'*64,status='completed',completed_rounds=1,initial_objective=2.0,observations=[dict(round=1,id='a',sequence_sha256='b'*64,objective=1.5,gate_passed=True),dict(round=1,id='b',sequence_sha256='b'*64,objective=0.1,gate_passed=False)])
    def test_duplicate_sequences_allowed_and_failed_gate_excluded(self):
        result=verify(self.case,self.data)
        self.assertEqual((result['observations'],result['unique_sequences'],result['improvement']),(2,1,0.5))
    def test_invalid_records_rejected(self):
        for change in [dict(seed=48),dict(parent_sha256='x'*64),dict(completed_rounds=True),dict(initial_objective=float('nan')),dict(completed_rounds=0),dict(status='running')]:
            with self.subTest(change=change),self.assertRaises(ValueError):verify(self.case,self.data|change)
    def test_invalid_observations_rejected(self):
        for change in [dict(id='a'),dict(round=2),dict(round=True),dict(sequence_sha256='invalid'),dict(objective=float('inf')),dict(gate_passed=1)]:
            data=copy.deepcopy(self.data);data['observations'][1].update(change)
            with self.subTest(change=change),self.assertRaises(ValueError):verify(self.case,data)
    def test_failure_and_censoring_keep_partial_observations(self):
        for status in ['failed','censored']:
            result=verify(self.case,self.data|dict(status=status))
            self.assertEqual(result['status'],status)
            self.assertEqual(result['improvement'],0.5)
    def test_empty_censored_run(self):
        result=verify(self.case,self.data|dict(status='censored',completed_rounds=0,observations=[]))
        self.assertEqual(result['improvement'],0)

if __name__=='__main__':unittest.main()
