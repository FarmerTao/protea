from benchmarks.antibody_panel_h6.memory_h6 import H6Store
from protein_memory.remote import RemoteMemoryStore

def test_dynamic_rpc_forward_and_unknown_pre_action_parameters(monkeypatch):
    calls=[]
    def dynamic(self,name):
        return lambda *a,**kw:calls.append((name,a,kw)) or {'ok':True}
    monkeypatch.setattr(RemoteMemoryStore,'__getattr__',dynamic)
    store=H6Store(base_url='http://unused',scope='test',agent_id='test')
    assert store.evolve('dream',task_id='x')=={'ok':True}
    store.evolve('context_procedural_advice',parameters={'operation':'llm_cdr_edit','selected_input_id':'source'})
    assert calls[-1][2]['parameters']==dict(operation='llm_cdr_edit',parameters_present=False,chain=None,position=None,amino_acid=None)
    store.evolve('context_procedural_advice',parameters={'operation':'diffusion_cdr_generation'})
    assert calls[-1][2]['parameters']==dict(operation='diffusion_cdr_generation',parameters_present=False,sampling_steps=None,mpnn_temperature=None)

def test_interrupted_budget_is_retained_without_fake_evaluations(tmp_path):
    import json
    from benchmarks.antibody_panel_h6.panel_run_h6 import save_budget_ledger
    (tmp_path/'agent').mkdir()
    (tmp_path/'agent/evaluation-slots.jsonl').write_text(json.dumps({'slot':1,'status':'failed','metrics':None})+'\n')
    save_budget_ledger(tmp_path,{'identity':'isolated','paradigm':'llm_cdr_edit'})
    result=json.loads((tmp_path/'terminal-budget.json').read_text())
    assert result['raw_slots']==1 and result['unattempted_remainder']==39
    assert len(result['slots'])==40
    assert all(x['status']=='not_attempted' for x in result['slots'][1:])
