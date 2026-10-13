import copy
import pytest
from protein_memory.memory.trajectory_dream import replay, validate_tree


def tree(ident='t1'):
    return dict(id=ident, scope='test', protocol='p1', complete=True, direction='higher',
        initial_utility=0., initial_observation={'task':'PDL1'}, nodes=[
        dict(id='a', parent_id='root', status='completed', utility=.2, cost=1., action={'temperature':.2}, observation={'secret':'A'}),
        dict(id='b', parent_id='root', status='completed', utility=.8, cost=1., action={'temperature':.3}, observation={'secret':'B'}),
        dict(id='c', parent_id='a', status='failed', utility=None, cost=1., action={'temperature':.4}, observation={'error':'IO'})])


def test_replay_hides_future_and_preserves_dependencies():
    views=[]
    def choose(skills, view):
        views.append(copy.deepcopy(view))
        return dict(action='continue', parent_id=view['available_parents'][0], reason='test')
    result=replay(tree(), [], choose, budget=4)
    assert 'secret' not in str(views[0])
    assert 'B' not in str(views[1])
    assert [x['revealed']['id'] for x in result['trace']]==['a','b','c']
    assert result['failures']==1 and result['final_best']==.8
    assert result['mean_best_so_far']==pytest.approx(.65)
    assert result['new_fold_calls']==result['new_mpnn_calls']==0


def test_replay_unsupported_never_fabricates():
    r=replay(tree(), [], lambda *a:dict(action='continue',parent_id='new_mutant',reason='new'),budget=2)
    assert r['status']=='unsupported' and r['calls']==0 and r['mean_best_so_far'] is None


def test_replay_stop_carries_incumbent_and_scope_is_strict():
    r=replay(tree(), [], lambda *a:dict(action='stop',parent_id=None,reason='enough'),budget=2)
    assert r['calls']==0 and r['mean_best_so_far']==0
    with pytest.raises(ValueError): validate_tree(tree(), 'other', 'p1')
    t=tree();t['nodes'][0]['parent_id']='future'
    with pytest.raises(ValueError):replay(t,[],None,budget=2)

from protein_memory.memory.trajectory_dream import improve

class Agent:
    def __init__(self): self.requests=[]
    def ask(self, phase, payload, contract):
        self.requests.append((phase,copy.deepcopy(payload)))
        if phase=='propose':
            return {'candidates':[{'id':'new','skills':[dict(id='s1',title='stop',when_to_use='test',steps=['Stop'],evidence_ids=['t1:a'],counterexamples=['t1:c failed'],limitations='retrospective')]}]}
        if phase=='select': return dict(candidate_id='new',reason='fewer calls, explicitly selected')
        return dict(action='stop',parent_id=None,reason='test')


def test_agent_evaluates_same_text_and_hides_validation():
    a=Agent(); result=improve([tree()],[tree('validation')],[],a,budget=2)
    assert result['selected']==result['candidates'][1]
    assert result['validation']=='selection_validation'
    assert 'validation' not in str(a.requests[0])
    final=a.requests[-1][1]
    assert all('trace' not in r for r in final['results'])
    assert len(result['replays'])==4


def test_agent_rejects_invented_sources_and_overlap():
    a=Agent()
    with pytest.raises(ValueError): improve([tree()],[tree()],[],a,budget=2)
    def bad(phase,payload,contract):
        value=Agent().ask(phase,payload,contract)
        value['candidates'][0]['skills'][0]['evidence_ids']=['not-real']
        return value
    a.ask=bad
    with pytest.raises(ValueError): improve([tree()],[],[],a,budget=2)

from protein_memory.memory.trajectory_dream import DreamQueue
class Judge:
    def __init__(self,decision='dream'):self.decision=decision;self.points=[]
    def judge(self,point,state,questions):
        self.points.append(point)
        return dict(provider='laya',answers={'decision':{'choice':self.decision}})


def test_queue_background_commit_next_round_and_no_second_judge(tmp_path):
    q=DreamQueue(tmp_path,'test','p1')
    assert q.submit([tree()],budget=2)['status']=='queued'
    assert q.current()['revision']==0
    assert q.submit([tree()])['status']=='unchanged'
    j=Judge();result=q.work_once(judgment=j,agent=Agent())
    assert result['status']=='completed' and result['revision']==1
    assert j.points==['trajectory_dream_trigger']
    assert 'stop' in q.prompt('next round')['prompt']
    assert q.work_once(judgment=j)['status']=='idle'
    assert DreamQueue(tmp_path,'other','p1').current()['skills']==[]


def test_queue_wait_error_and_immutable_history(tmp_path):
    q=DreamQueue(tmp_path,'test','p1');q.submit([tree()])
    assert q.work_once(judgment=Judge('wait'))['status']=='wait'
    assert q.current()['revision']==0
    changed=tree();changed['nodes'][0]['utility']=9
    with pytest.raises(ValueError):q.submit([changed])
    q.submit([tree('t2')])
    class Broken:
        def judge(self,*a):return dict(provider='rules',fallback='HTTPError')
    assert q.work_once(judgment=Broken())['status']=='failed'
    assert q.current()['revision']==0


def test_bridge_loads_current_revision_without_adoption_judge(tmp_path):
    from protein_memory.adapters.design_bridge import DesignMemoryBridge
    class Store:
        def __init__(self):self.calls=[]
        def evolve(self,name,**kwargs):
            self.calls.append(name)
            return {'revision':2,'skills':[{'id':'s','steps':['Use recorded evidence']}]} if name=='dream_skills' else {'status':'queued'}
    s=Store();b=DesignMemoryBridge(s,audit_path=tmp_path/'events.jsonl',dream_protocol='p1')
    b.set_parent(target='PDL1',parent={},cycle=1)
    assert 'Use recorded evidence' in b.begin_round('task')
    assert s.calls==['dream_skills']
    b.complete_trajectory(tree())
    assert s.calls[-1]=='dream'


def test_real_queue_online_round_background_next_round(tmp_path):
    from protein_memory.adapters.design_bridge import TrajectoryDesignLoop
    q=DreamQueue(tmp_path,'test','p1');prompts=[]
    def online(prompt):
        prompts.append(prompt)
        return tree('t1' if len(prompts)==1 else 't2')
    host=TrajectoryDesignLoop(q,online,replay_budget=2)
    assert host.run_round('design')['loaded_revision']==0
    q.work_once(judgment=Judge(),agent=Agent())
    assert host.run_round('design')['loaded_revision']==1
    assert 'stop' in prompts[1] and 'stop' not in prompts[0]
    assert len(q.status())==2


def test_interrupted_job_is_visible_not_automatically_retried(tmp_path):
    q=DreamQueue(tmp_path,'test','p1');job=q.submit([tree()])['job_id']
    with q.db() as db:db.execute('UPDATE jobs SET status="running" WHERE id=?',(job,))
    assert q.work_once(judgment=Judge())['status']=='idle'
    assert q.status()[0]['status']=='interrupted'


def test_actual_store_tool_scope_and_round_delivery(tmp_path):
    from protein_memory.storage.everos import EverOSMemory
    from protein_memory.adapters.agent_tools import AgentTools
    from protein_memory.adapters.design_bridge import DesignMemoryBridge
    s=EverOSMemory(tmp_path/'evidence.db',scope='test',base_url='http://127.0.0.1:9')
    tools=AgentTools(s)
    definition=next(x for x in tools.definitions() if x['function']['name']=='memory_evolve')
    choices=definition['function']['parameters']['properties']['data']['anyOf']
    assert any('development' in choice['required'] and 'protocol' in choice['required'] for choice in choices)
    assert tools.call('memory_evolve',dict(action='dream',data=dict(development=[tree()],protocol='p1',budget=2)))['status']=='queued'
    q=s.evolution._trajectory_queue('p1')
    assert q.scope!=s.scope
    assert q.work_once(judgment=Judge(),agent=Agent())['status']=='completed'
    bridge=DesignMemoryBridge(s,audit_path=tmp_path/'bridge.jsonl',dream_protocol='p1')
    bridge.set_parent(target='PDL1',parent={},cycle=1)
    assert 'stop' in bridge.begin_round('design')
    bad=tree('bad');bad['scope']='other'
    with pytest.raises(ValueError):tools.call('memory_evolve',dict(action='dream',data=dict(development=[bad],protocol='p1')))


def test_trigger_summary_keeps_large_prompt_out_of_laya():
    from protein_memory.memory.trajectory_dream import trigger_summary,encoded
    t=tree();t['nodes'][0]['observation']['prompt']='x'*50000
    summary=trigger_summary(t)
    assert len(encoded(summary))<1000 and summary['failed']==1
    assert 'x'*100 not in encoded(summary)
