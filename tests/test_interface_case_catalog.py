import asyncio
from types import SimpleNamespace
from test_design_family import memory, pdb
from protein_memory.integrations.harness import HarnessBackend


def test_cumulative_catalog_is_idempotent_and_only_latest_cases_recalled(memory,tmp_path):
    def add(i):
        p=tmp_path/f'q{i}.pdb';pdb(p,3+i)
        memory.add_case(dict(id=f'q{i}',task_id='t',case_kind='protein_design',target='T',protocol='p',
                            sequence='AAAA',structure_path=str(p),chain_roles={'A':'antigen','D':'binder'},outcome={}))
    add(0);add(1)
    first=memory.refresh_interface_cases(task_id='t',target='T',protocol='p')
    assert first['observation_count']==2 and len(first['case_ids'])==1
    assert memory.refresh_interface_cases(task_id='t',target='T',protocol='p')==first
    assert not memory._qualified_case(memory.get_case('q0'))
    add(2)
    second=memory.refresh_interface_cases(task_id='t',target='T',protocol='p')
    assert second['generation']==2 and second['observation_count']==3
    assert not memory._qualified_case(memory.get_case(first['case_ids'][0]))
    hits=memory.search_by_text('interface',target='T',protocol='p',top_k=20)
    assert {h['case_id'] for h in hits}==set(second['case_ids'])


def test_record_cycle_refreshes_only_when_enabled(tmp_path):
    token=tmp_path/'token';token.write_text('x'*48)
    b=HarnessBackend(SimpleNamespace(config=dict(project_id='p',base_url='http://localhost:18815',token_file=str(token),case_formation='native_interface_cluster'),services=SimpleNamespace(user_id='u',agent_id='a')))
    calls=[]
    def rpc(op,args=None,**kw):
        calls.append((op,args))
        if op=='refresh_interface_cases':return dict(status='ready',case_ids=['interface-case-test'])
        raise AssertionError(op)
    b._rpc=rpc
    c=SimpleNamespace(target='T',objective_key='loss',minimize=True,fold_backend=None,fold_options=None,design_type='antibody',metadata={'task_dir':str(tmp_path)})
    asyncio.run(b.record_cycle(task_id='t',cycle=1,config=c,parent=None,candidates=[],skill_id=None))
    assert calls[0][0]=='refresh_interface_cases'
    assert (tmp_path/'interface-case-catalogs/cycle-0001.json').is_file()
