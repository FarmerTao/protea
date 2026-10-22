"""Review regressions: publication, isolated workers and Laya input completeness."""
import json
from pathlib import Path
import sys

import pytest

from protein_memory.judging.judgment import LayaJudgment
from protein_memory.memory import two_path_distillation as distill
from protein_memory.workflows.protein.infrastructure import native
from protein_memory.workflows.distillation.iterative import durable

QUESTIONS={'decision':dict(type='choice',criteria={'promote':'Promote','hold':'Hold'})}


def test_explicit_incomplete_context_cannot_authorize_a_decision():
    reply=dict(context_complete=False,answers={'decision':dict(type='choice',choice='promote',confidence=.99)})
    result=LayaJudgment(transport=lambda _:reply).judge('review',{},QUESTIONS)
    assert result['provider']!='laya'
    assert result['answers']=={}
    assert result['status']=='judgment_error'


def test_context_integrity_receipt_survives_success():
    reply=dict(context_complete=True,context_max_len=2048,answers={'decision':dict(type='choice',choice='hold',confidence=.8)})
    result=LayaJudgment(transport=lambda _:reply).judge('review',{},QUESTIONS)
    assert result['context_complete'] is True
    assert result['context_max_len']==2048
    assert result['status']=='completed'


def test_invalid_json_never_creates_a_published_artifact(tmp_path):
    target=tmp_path/'SUBMITTED.json'
    with pytest.raises(ValueError):distill.write_new(target,{'broken':float('nan')})
    assert not target.exists()
    durable(target,{'fixed':True})
    assert distill.read(target)=={'fixed':True}


def test_interrupted_publication_is_retryable_and_never_overwrites(tmp_path,monkeypatch):
    target=tmp_path/'feedback.json'
    import os
    original=os.fsync
    monkeypatch.setattr(os,'fsync',lambda _:(_ for _ in ()).throw(OSError('interrupted before publication')))
    with pytest.raises(OSError):durable(target,{'done':True})
    assert not target.exists()
    monkeypatch.setattr(os,'fsync',original)
    durable(target,{'done':True})
    with pytest.raises(FileExistsError):distill.write_new(target,{'replaced':True})
    assert distill.read(target)=={'done':True}


def test_source_identity_resolves_archive_aliases_without_weakening_hashes(tmp_path):
    actual=tmp_path/'archive'/'source.py';actual.parent.mkdir();actual.write_text('pass\n')
    alias=tmp_path/'old';alias.symlink_to(actual.parent,target_is_directory=True)
    old=native.ref(alias/'source.py')
    old['path']=str(alias/'source.py')
    observed=native.ref(actual)
    native.verify_imported_sources([old],[observed])
    with pytest.raises(ValueError):native.verify_imported_sources([old],[dict(observed,sha256='0'*64)])
    with pytest.raises(ValueError):native.verify_imported_sources([old,dict(observed,sha256='0'*64)],[observed])
    foreign=tmp_path/'foreign.py';foreign.write_text('pass\n')
    with pytest.raises(ValueError):native.verify_imported_sources([old],[native.ref(foreign)])


@pytest.mark.parametrize('arguments',[
    ['run-panel','--registration','not-opened.json','--input-id','synthetic'],
    ['prepare','--config','not-opened.json'],
])
def test_module_native_commands_reexec_before_reading_config(arguments,monkeypatch):
    class Reexecuted(BaseException):pass
    calls=[]
    def execute(program,argv):
        calls.append((program,argv));raise Reexecuted()
    monkeypatch.setattr(native.os,'execv',execute)
    monkeypatch.setattr(sys,'argv',['module',*arguments])
    with pytest.raises(Reexecuted):native.main()
    assert calls==[(sys.executable,[sys.executable,str(Path(native.__file__).resolve()),*arguments])]


def test_shared_module_worker_preserves_placement_wrapper_on_reexec(monkeypatch):
    from protein_memory.workflows.protein.infrastructure import shared_admission as shared
    class Reexecuted(BaseException):pass
    calls=[]
    def execute(program,argv):calls.append(argv);raise Reexecuted()
    monkeypatch.setattr(shared.os,'execv',execute)
    monkeypatch.setattr(sys,'argv',['module','run-panel','--input-id','synthetic'])
    with pytest.raises(Reexecuted):shared.main()
    assert calls[0][1]==str(Path(shared.__file__).resolve())


@pytest.mark.parametrize('name',['protein.infrastructure.configure_once','protein.infrastructure.cpu_config'])
def test_configuration_module_cli_isolates_before_parsing_or_native_work(name,monkeypatch):
    import os,runpy,importlib.util
    class Reexecuted(BaseException):pass
    calls=[]
    def execute(program,argv):calls.append(argv);raise Reexecuted()
    monkeypatch.setattr(os,'execv',execute)
    monkeypatch.setattr(sys,'argv',['module','--help'])
    module='protein_memory.workflows.'+name.replace('.', '.')
    with pytest.raises(Reexecuted):runpy.run_module(module,run_name='__main__')
    assert calls[0][1]==str(Path(importlib.util.find_spec(module).origin).resolve())
