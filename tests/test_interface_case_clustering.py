import json
from types import SimpleNamespace
from pathlib import Path
import pytest
from test_design_family import memory
from protein_memory.retrieval.interface_clustering import parse_clusters
from protein_memory.storage.design_family import build_family


def receipt(ids, groups, excluded=None):
    return dict(method='foldseek-easy-interfacecluster-v1',foldseek_version='fixture',binary_sha256='abc',parameters={},cluster_tsv_sha256='xyz',source_record_hashes={i:i for i in ids},excluded=excluded or [],groups=[dict(case_ids=g,representative_interface_id=g[0]+'_A_D',member_interface_ids=[x+'_A_D' for x in g]) for g in groups])


def test_native_split_is_hard_gate_and_bulk_creates_separate_cases(memory,monkeypatch):
    monkeypatch.setattr('protein_memory.retrieval.interface_clustering.cluster_records',lambda m,ids,**kw:receipt(ids,[['m0','m2'],['m1']]))
    with pytest.raises(ValueError,match='not one native interface cluster'):
        memory.create_design_family(['m0','m1','m2'],title='x',definition='y')
    assert not any(x.get('case_kind')=='protein_design_family' for x in memory.cases())
    result=memory.cluster_design_cases(['m0','m1','m2'],title='x',definition='y')
    assert sorted(len(c['members']) for c in result['cases'])==[1,2]
    for c in result['cases']:
        assert c['membership']['selection']=='foldseek_native_interface_cluster'
        assert c['membership']['source_case_ids']==c['membership']['cluster_proof']['case_ids']
        with pytest.raises(ValueError,match='native cluster_design_cases'):
            memory.add_case({k:v for k,v in c.items() if k!='_artifacts'})


def test_missing_native_assignment_does_not_become_singleton(memory,monkeypatch):
    monkeypatch.setattr('protein_memory.retrieval.interface_clustering.cluster_records',lambda m,ids,**kw:receipt(ids,[],[dict(case_id=i,reason='no_native_interface') for i in ids]))
    result=memory.cluster_design_cases(['m0'],title='x',definition='y')
    assert result['cases']==[]
    with pytest.raises(ValueError):memory.create_design_family(['m0'],title='x',definition='y')


def test_parse_native_interfaces():
    inputs={k:dict(chain_roles={'A':'antigen','D':'binder'},member_ids=[k]) for k in ['s1','s2','s3']}
    parsed=parse_clusters('s1_A_D\ts1_A_D\ns1_A_D\ts2_A_D\ns3_A_D\ts3_A_D\n',inputs)
    assert [x['case_ids'] for x in parsed]==[['s1','s2'],['s3']]
    for text in ['unknown_A_D\ts1_A_D','s1_A_X\ts1_A_D','s1_A_D\ts2_A_D','s1_A_D\ts1_A_D\ns3_A_D\ts1_A_D']:
        with pytest.raises(ValueError):parse_clusters(text,inputs)


def test_command_uses_full_archived_complex_and_preserves_native_receipt(memory,monkeypatch,tmp_path):
    # Reload retrieves the actual function, overriding only the fixture's helper stub.
    import importlib
    mod=importlib.reload(importlib.import_module('protein_memory.retrieval.interface_clustering'))
    binary=tmp_path/'foldseek';binary.write_text('fixture binary')
    memory.foldseek_bin=str(binary)
    monkeypatch.setattr(mod.shutil,'which',lambda x:str(binary))
    calls=[]
    def run(args,**kw):
        calls.append(args)
        if args[1]=='version':return SimpleNamespace(returncode=0,stdout='fixture-version',stderr='')
        assert args[1]=='easy-interfacecluster'
        assert '--interface-lddt-threshold' in args
        inputs=list(Path(args[2]).glob('*'))
        assert len(inputs)==2
        assert all('ALA A' in p.read_text() and 'ALA D' in p.read_text() for p in inputs)
        names=sorted(p.stem for p in inputs)
        Path(args[3]+'_cluster.tsv').write_text(''.join(f'{n}_A_D\t{n}_A_D\n' for n in names))
        return SimpleNamespace(returncode=0,stdout='native stdout',stderr='')
    monkeypatch.setattr(mod.subprocess,'run',run)
    result=mod.cluster_records(memory,['m0','m1','m2'])
    assert len(result['groups'])==2
    assert sorted(len(g['case_ids']) for g in result['groups'])==[1,2]
    saved=list((memory.storage_root/'analyses/interface-clustering').glob('*/receipt.json'))
    assert json.loads(saved[0].read_text())['status']=='completed'
    assert len(calls)==2


def test_historical_manual_cohort_not_recalled_as_native_case(memory,monkeypatch):
    from protein_memory.storage.design_family import family_card
    from conftest import FakeSequenceSearch
    row=dict(id='legacy-cohort',case_kind='protein_design_family',sequence='AAAA',title='old',membership=dict(selection='explicit_member_ids'))
    memory._put('case',row)  # Simulate an archive created by the superseded version.
    assert 'Unqualified historical' in family_card(row)
    monkeypatch.setattr('protein_memory.retrieval.mmseqs.MMseqsSearch',lambda *a,**kw:FakeSequenceSearch())
    assert 'legacy-cohort' not in [h['case_id'] for h in memory.search_by_sequence('AAAA')]
    assert 'legacy-cohort' not in [h['case_id'] for h in memory.search_by_text('old',top_k=20)]
