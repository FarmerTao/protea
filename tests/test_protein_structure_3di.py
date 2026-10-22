"""Synthetic command-contract tests; no real Foldseek computation."""
import json
from pathlib import Path
import subprocess

import pytest

from protein_memory.workflows.protein import structure_3di as three_di
from protein_memory.workflows.protein.features import ref


class Runner:
    def __init__(self, *, fail=None, sequence='ACD', state='WXY', header='input_X'):
        self.fail,self.sequence,self.state,self.header=fail,sequence,state,header
        self.calls=[]

    def __call__(self,argv,**kwargs):
        self.calls.append((argv,kwargs))
        command=argv[1]
        if command==self.fail: return subprocess.CompletedProcess(argv,2,'','fixture failure')
        if command=='version': return subprocess.CompletedProcess(argv,0,'fixture-v1\n','')
        if command=='createdb':
            db=Path(argv[3])
            for suffix in ('','_ss','_h','.index','_ss.index','_h.index'):
                Path(str(db)+suffix).write_text('synthetic db')
        if command=='convert2fasta':
            value=self.state if argv[2].endswith('_ss') else self.sequence
            Path(argv[3]).write_text('>'+self.header+' fixture chain\n'+value+'\n')
        return subprocess.CompletedProcess(argv,0,'completed','')


def fixture(tmp_path,runner=None):
    binary=tmp_path/'foldseek'; binary.write_text('synthetic executable')
    structure=tmp_path/'complex.cif'; structure.write_text('synthetic coordinates')
    rows=[dict(auth='X',label='L1',entity='7',sequence='ACD')]
    extractor=three_di.ThreeDiExtractor(tmp_path/'cache',dict(ref(binary),version='fixture-v1'),
        chain_reader=lambda _:rows,runner=runner or Runner())
    return extractor,ref(structure),rows


def test_source_bound_per_chain_fasta_and_cpu_only_command(tmp_path):
    runner=Runner(); extractor,structure,_=fixture(tmp_path,runner)
    result=extractor.extract(structure)
    assert result['schema']=='h34-3di-v1' and result['status']=='available'
    assert result['structure_sha256']==structure['sha256']
    assert result['chains'][0]['auth_asym_id']=='X'
    assert result['chains'][0]['label_asym_id']=='L1'
    assert result['chains'][0]['sequence']=='WXY'
    assert result['chains'][0]['length']==3
    assert {a['role'] for a in result['artifacts']} >= {'three_di_fasta','amino_acid_fasta','createdb_log'}
    create=next(a for a,_ in runner.calls if a[1]=='createdb')
    assert create[create.index('--gpu')+1]=='0'
    assert create[create.index('--chain-name-mode')+1]=='1'
    assert all(k['env']['CUDA_VISIBLE_DEVICES']=='' for _,k in runner.calls)
    assert extractor.extract(structure)==result
    assert len(runner.calls)==5


@pytest.mark.parametrize('change',[dict(sequence='AAA'),dict(state='WX'),dict(header='input_wrong'),dict(state='AZZ')])
def test_fasta_chain_sequence_and_length_must_match_coordinates(tmp_path,change):
    extractor,structure,_=fixture(tmp_path,Runner(**change))
    result=extractor.extract(structure)
    assert result['status']=='unavailable'
    assert result['chains']==[]
    assert result['reason']


def test_failed_extraction_persists_and_cannot_retry(tmp_path):
    runner=Runner(fail='createdb'); extractor,structure,_=fixture(tmp_path,runner)
    first=extractor.extract(structure)
    assert first['status']=='unavailable' and 'fixture failure' in first['reason']
    runner.fail=None
    assert extractor.extract(structure)==first
    assert len(runner.calls)==2


def test_source_or_binary_changes_are_fatal_before_commands(tmp_path):
    runner=Runner(); extractor,structure,_=fixture(tmp_path,runner)
    Path(structure['path']).write_text('changed')
    with pytest.raises(ValueError): extractor.extract(structure)
    assert not runner.calls


def test_role_manifest_is_checked_without_changing_representation_identity(tmp_path):
    runner=Runner(); extractor,structure,_=fixture(tmp_path,runner)
    manifest={'structure_sha256':structure['sha256'],'chains':{'X':{'auth_asym_id':'X','label_asym_id':'L1'}}}
    first=extractor.extract(structure,role_manifest=manifest)
    assert extractor.extract(structure)==first
    manifest['chains']['X']['label_asym_id']='not-L1'
    with pytest.raises(ValueError): extractor.extract(structure,role_manifest=manifest)
    assert len(runner.calls)==5


def test_cached_artifact_tampering_is_not_repaired(tmp_path):
    runner=Runner(); extractor,structure,_=fixture(tmp_path,runner)
    result=extractor.extract(structure)
    fasta=next(x for x in result['artifacts'] if x['role']=='three_di_fasta')
    Path(fasta['path']).write_text('changed')
    with pytest.raises(ValueError): extractor.extract(structure)
    assert len(runner.calls)==5


def test_duplicate_fasta_identifiers_fail_closed():
    with pytest.raises(ValueError): three_di.parse_fasta('>same\nACD\n>same\nEFG\n')
