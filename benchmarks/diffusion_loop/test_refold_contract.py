import unittest
from refold_backend import sequence_request

class MonomerRequest(unittest.TestCase):
    def test_sequence_only_no_template_or_coordinates(self):
        r=sequence_request('A'*100,42)
        self.assertEqual(r,{'name':'input_0000','modelSeeds':[42],'sequences':[{'proteinChain':{'id':['A'],'sequence':'A'*100,'count':1}}],'covalent_bonds':[]})
    def test_invalid_sequence(self):
        for s in ('A'*99,'X'*100):
            with self.assertRaises(ValueError):sequence_request(s,42)

if __name__=='__main__':unittest.main()
