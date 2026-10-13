import copy
import tempfile
import unittest
from pathlib import Path
from protein_memory.memory.discovery import (candidate,validate_program,evaluate,predict,plan_probe,
    evaluate_probe,remember_event,consolidate,confirmation_receipt,invoke_skill)
from protein_memory.storage.evidence import EvidenceStore

CATALOG={'a':dict(temperature=.1,strength=0,site_scope='all_cdr',mode='none'),
         'b':dict(temperature=.2,strength=.5,site_scope='contact_cdr',mode='plausible_alternative'),
         'c':dict(temperature=.3,strength=1,site_scope='all_cdr',mode='plausible_alternative')}
QUERY=dict(id='q',group='g',context_id='ctx',scope='toy',protocol='test',condition={'reference_utility':.3})
PROPOSAL=dict(id='h',phenomenon='toy effect',new_relative_to='nonlinear score',competing_explanation='reverse sign',
              falsification='alternative predicts contrast better',scope='toy',program=['mul','strength','strength'],
              competitor=['neg','strength'],evidence_ids=['obs'])
def hypothesis():return candidate(PROPOSAL,known_evidence={'obs'},conditions=[QUERY['condition']],catalog=CATALOG)

class ProgramTests(unittest.TestCase):
    def test_composition_and_missing(self):
        self.assertEqual(predict(['if_lt','missing:pre_pair_iptm',.5,1,-1],{},CATALOG['a']),-1)
        self.assertEqual(evaluate(['mul',['add',.1,.2],2],{}),.6000000000000001)
        self.assertTrue(abs(evaluate(['div',1,0],{}))<=1)
    def test_reject_code_outcomes_nonfinite(self):
        for x in ('__import__','changed_utility',float('nan'),True,['foo',1],['add',1],17):
            with self.assertRaises(ValueError):validate_program(x)
    def test_candidate_contract(self):
        self.assertEqual(hypothesis()['status'],'candidate')
        for bad in (dict(PROPOSAL,measured_gain=.5),dict(PROPOSAL,evidence_ids=['fake']),
                    dict(PROPOSAL,competitor=PROPOSAL['program'])):
            with self.assertRaises(ValueError):candidate(bad,known_evidence={'obs'},conditions=[{}],catalog=CATALOG)
        with self.assertRaises(ValueError):candidate(dict(PROPOSAL,program=.1,competitor=.2),known_evidence={'obs'},conditions=[{}],catalog=CATALOG)
        with self.assertRaises(ValueError):candidate(dict(PROPOSAL,program=['add',PROPOSAL['program'],0]),
            known_evidence={'obs'},conditions=[{}],catalog=CATALOG,existing=[PROPOSAL['program']])
    def test_action_descriptors_are_distinct(self):
        action=dict(CATALOG['b'],site_scope='noncontact_cdr')
        self.assertEqual(predict('noncontact_scope',{},action),1)
        self.assertEqual(predict('noncontact_scope',{},CATALOG['b']),0)

class EvidenceTests(unittest.TestCase):
    def test_discriminating_pair_before_outcome(self):
        plan=plan_probe(hypothesis(),QUERY,CATALOG)
        self.assertEqual(plan['actions'],['a','c']);self.assertTrue(plan['opposite_rank'])
        with self.assertRaises(ValueError):plan_probe(hypothesis(),dict(QUERY,outcomes={}),CATALOG)
        report=evaluate_probe(plan,lambda a:{'a':0.,'c':1.}[a])
        self.assertEqual(report['status'],'supports_hypothesis')
        counter=evaluate_probe(plan,lambda a:{'a':1.,'c':0.}[a])
        self.assertEqual(counter['status'],'supports_alternative')
    def test_missing_is_not_zero(self):
        plan=plan_probe(hypothesis(),QUERY,CATALOG)
        r=evaluate_probe(plan,lambda a:None)
        self.assertEqual(r['status'],'missing');self.assertIsNone(r['observed_contrast'])
    def test_append_does_not_replace(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=EvidenceStore(Path(tmp)/'events.db',scope='toy')
            h=remember_event(store,hypothesis())
            report=evaluate_probe(plan_probe(hypothesis(),QUERY,CATALOG),lambda a:None)
            e=remember_event(store,report,sources=[h['id']])
            self.assertNotEqual(h['id'],e['id']);self.assertEqual(store.get(h['id'])['metadata']['event']['status'],'candidate')
    def test_consolidation_preserves_adverse(self):
        states=[dict(QUERY,group='g'+str(i),outcomes={'reference':.5,'a':x}) for i,x in enumerate([.9,.2,None])]
        practices=consolidate(states,'toy')
        self.assertEqual(sum(len(x['evidence_groups']) for x in practices),3)
        self.assertTrue(all(x['origin']=='consolidation' and x['status']=='candidate' for x in practices))
        self.assertEqual(sum(x['action_evidence']['a']['missing'] for x in practices),1)
    def test_confirmation_cannot_use_development_or_overlap(self):
        method=hypothesis();reg=dict(stage='development',method=method,catalog=CATALOG,protocol='test',comparator_id='baseline',alpha=.01,margin=.02,fixed_n=100,excluded_groups=['old'])
        rows=[dict(origin='evaluator',scope='toy',group=str(i),method_utility=1.,comparator_utility=0.,
            method_id=method['id'],method_version=1,program=method['program'],protocol='test',comparator_id='baseline') for i in range(100)]
        with self.assertRaises(ValueError):confirmation_receipt(method,reg,rows)
        reg['stage']='independent_confirmation'
        result=confirmation_receipt(method,reg,rows)
        self.assertEqual(result['status'],'validated');self.assertEqual(result['skill']['origin'],'discovery')
        self.assertEqual(invoke_skill(result['skill'],QUERY),'c')
        wrong=copy.deepcopy(rows);wrong[0]['method_id']='another_method'
        with self.assertRaises(ValueError):confirmation_receipt(method,reg,wrong)
        wrong=copy.deepcopy(rows);wrong[0]['program']=['neg','strength']
        with self.assertRaises(ValueError):confirmation_receipt(method,reg,wrong)
        with self.assertRaises(ValueError):invoke_skill(result['skill'],dict(QUERY,protocol='another_protocol'))
        rows[0]['group']='old'
        with self.assertRaises(ValueError):confirmation_receipt(method,reg,rows)
    def test_small_positive_or_missing_cannot_promote(self):
        method=hypothesis();reg=dict(stage='independent_confirmation',method=method,catalog=CATALOG,protocol='test',comparator_id='baseline',alpha=.05,margin=.02,fixed_n=8,excluded_groups=[])
        rows=[dict(origin='evaluator',scope='toy',group=str(i),method_utility=.6,comparator_utility=.5,
            method_id=method['id'],method_version=1,program=method['program'],protocol='test',comparator_id='baseline') for i in range(8)]
        self.assertIsNone(confirmation_receipt(method,reg,rows)['skill'])
        rows[0]['method_utility']=None
        self.assertEqual(confirmation_receipt(method,reg,rows)['status'],'inconclusive')

if __name__=='__main__':unittest.main()
