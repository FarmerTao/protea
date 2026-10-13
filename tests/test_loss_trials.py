"""Synthetic wiring tests, not scientific results."""
import pytest
from protein_memory import MemoryStore
from protein_memory.judgment import LayaJudgment

EVAL = dict(provenance="test", metric="loss", direction="lower", min_delta=0.1, pose_max=2., basis="predicted", settings={"strategy_policy":"loss-only-trial-v1"})

def test_trial_early_reuse_withdraw_and_isolation(tmp_path, everos_server):
    calls=[]
    def reply(payload):
        calls.append(payload)
        assert set(payload["state"]) == {"operation", "parent_loss", "child_loss"}
        return {"answers":{"decision":{"type":"choice","choice":"retain","confidence":.9}}}
    m=MemoryStore(tmp_path/'test.db',scope='trial',base_url=everos_server['url'],judgment=LayaJudgment(base_url='',transport=reply))
    def observe(run, seq, loss, **kw):
        return m.evolve('observe',run_id=run,target='T',conditions={'construct':'a'},evaluation=EVAL,scores={'loss':loss},sequence=seq,**kw)
    root=observe('r','AAA',2.,experiment_group='g')['record']
    good=observe('g','ASA',1.9999,parent_id=root['id'],intervention='adjust_loop',single_change=True,irmsd_to_parent=50.)
    assert good['evolution']['updates'][0]['decision']=='trial'
    query=dict(target='T',sequence='AAA',evaluation=EVAL,conditions={'construct':'a'})
    skills=m.evolve('trial_skills',**query)
    assert len(skills)==1
    assert m.get(skills[0]['id'])['governance']['state']=='candidate'
    with pytest.raises(ValueError): m.export_skill(skills[0]['id'])
    assert m.evolve('trial_skills',**{**query,'target':'OTHER'})==[]
    assert m.evolve('trial_skills',**{**query,'evaluation':{**EVAL,'provenance':'other'}})==[]
    assert m.evolve('consolidate')['updates']==[]
    assert m.evolve('trial_skills', **{**query, 'sequence': 'ASA'}) == []
    other=observe('other','ATA',2.1,parent_id=root['id'],intervention='adjust_loop',single_change=True)
    assert other['evolution']['updates'][0]['decision'] == 'no_improvement'
    assert len(m.evolve('trial_skills', **query)) == 1
    bad=observe('b','ASA',2.1,parent_id=root['id'],intervention='adjust_loop',single_change=True)
    assert bad['evolution']['updates'][0]['decision']=='withdrawn'
    assert m.evolve('trial_skills',**query)==[]
    assert m.get(skills[0]['id'])['governance']['state']=='archived'
    assert calls == []
    assert bad["evolution"]["updates"][0]["withdrawn_id"] == skills[0]["id"]
    unchanged = observe("equal", "SSA", 1.9999, parent_id=good["record"]["id"], intervention="adjust_loop", single_change=True)
    update = unchanged["evolution"]["updates"][0]
    assert update["decision"] == "no_improvement"
    assert update["withdrawn_id"] is None
    assert update["judgment"]["method"] == "numeric_loss_comparison"
    assert calls == []
