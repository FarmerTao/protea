import unittest
from tool_budget import ToolBudget

class TestToolBudget(unittest.TestCase):
    def test_failure_spends_budget(self):
        b=ToolBudget(backbone_limit=1); b.reserve('generate_backbone','a');b.finish('a',False)
        with self.assertRaises(ValueError):b.reserve('generate_backbone','b')
    def test_complete_chain(self):
        b=ToolBudget()
        for tool,i,parent in [('generate_backbone','a',None),('design_sequence','b','a'),('refold_sequence','c','b')]:
            b.reserve(tool,i,parent);b.finish(i,True)
        self.assertEqual(b.artifacts['c'],'refold')
    def test_other_scope_and_failed_parent_rejected(self):
        b=ToolBudget(); b.reserve('generate_backbone','a');b.finish('a',False)
        for parent in ('a','other-arm-backbone'):
            with self.assertRaises(ValueError):b.reserve('design_sequence','b',parent)
    def test_duplicate_completion_and_unknown_tool_rejected(self):
        b=ToolBudget();b.reserve('generate_backbone','a');b.finish('a',True)
        with self.assertRaises(ValueError):b.finish('a',True)
        with self.assertRaises(ValueError):b.reserve('shell','x')

if __name__=='__main__':unittest.main()
