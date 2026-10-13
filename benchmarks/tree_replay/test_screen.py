import copy
import pytest
from screen import replay,POLICIES

def tree():
 return [{'candidate_id':'r','parent_id':None,'cycle':-1,'sequence':'AAA','objective':5.},
 {'candidate_id':'a','parent_id':'r','cycle':0,'sequence':'BAA','objective':6.},
 {'candidate_id':'b','parent_id':'r','cycle':1,'sequence':'CAA','objective':4.},
 {'candidate_id':'c','parent_id':'r','cycle':2,'sequence':'ABA','objective':3.}]

@pytest.mark.parametrize('policy',POLICIES)
def test_hidden_labels(policy):
 h=tree();changed=copy.deepcopy(h);changed[2]['objective']=-500
 assert replay(h,policy,2)['curve'][0]['id']==replay(changed,policy,2)['curve'][0]['id']
 assert replay(h,policy,2)['curve'][1]['id']==replay(changed,policy,2)['curve'][1]['id']

def test_failure_position():
 assert [x['id'] for x in replay(tree(),'avoid_failed_position',3)['curve']]==['a','c','b']

def test_budget():
 r=replay(tree(),'recorded_order',10);assert r['A10'] is None and not r['complete']

def test_bad_edit():
 h=tree();h[1]['sequence']='BBB'
 with pytest.raises(ValueError):replay(h,'recorded_order')
