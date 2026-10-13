import unittest
from unittest.mock import patch
from run import gpu_idle
class SharedGpu(unittest.TestCase):
    @patch('run.time.sleep')
    @patch('run.subprocess.check_output',return_value='20000, 85, 60000')
    def test_shared_occupied_accepted(self,call,sleep):
        x=gpu_idle('GPU-fixture');self.assertEqual(len(x),3);self.assertEqual(x[0]['used_mib'],20000)
    @patch('run.time.sleep')
    @patch('run.subprocess.check_output',return_value='60000, 0, 21000')
    def test_insufficient_free_rejected(self,call,sleep):
        with self.assertRaises(RuntimeError):gpu_idle('GPU-fixture')
    @patch('run.time.sleep')
    @patch('run.subprocess.check_output',return_value='20000, 85, 60000')
    def test_exclusive_mode_remains_strict(self,call,sleep):
        with self.assertRaises(RuntimeError):gpu_idle('GPU-fixture',shared=False)
if __name__=='__main__':unittest.main()
