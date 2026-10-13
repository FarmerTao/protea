import asyncio
from types import SimpleNamespace
import pytest
from live_run import TenBudget
from budget import BudgetOrchestrator,CardSession

def test_fold_budget_rejects_twelfth(monkeypatch):
    obj=object.__new__(TenBudget);obj.ledger=[{}]*11
    with pytest.raises(ValueError,match='Eleven'):
        asyncio.run(obj._fold_cycle('task',None,[{}]))

def test_eleventh_is_forwarded_unchanged(monkeypatch):
    obj=object.__new__(TenBudget);obj.ledger=[{}]*10
    candidate=[{'candidate_id':'x'}];answer=object();calls=[]
    async def fake(self,task,config,candidates,*,stop_event=None):
        calls.append((task,candidates));return answer
    monkeypatch.setattr(BudgetOrchestrator,'_fold_cycle',fake)
    assert asyncio.run(obj._fold_cycle('task',None,candidate)) is answer
    assert calls==[('task',candidate)]

@pytest.mark.parametrize('role',['design','reflect'])
def test_agent_result_never_overridden(tmp_path,role):
    result=object()
    class Agent:
        _model="fake"
        def _system_message(self,p):return 'system'
        def _user_message(self,p,s):return p
        def _definitions(self,p,s):return []
        async def run(self,p,prompt,**kwargs):
            self.prompt=prompt;return result
    agent=Agent();wrapper=CardSession(agent,directory=tmp_path,card={'content':'OPTIONAL','content_sha256':'test'})
    profile=SimpleNamespace(role=role,model='fake',max_tokens=50)
    # CardSession may serialize arbitrary outputs via default=str.
    got=asyncio.run(wrapper.run(profile,'ordinary'))
    assert got is result
    assert ('OPTIONAL' in agent.prompt)==(role=='design')
