"""Package entry points and the legacy-native process boundary survive relocation."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from protein_memory.workflows.h34 import h34_native

FOLDER=Path(h34_native.__file__).parent

@pytest.mark.parametrize('module',['h34b_continuous','h34b_iterative','h34_campaign','h34_native','h34_shared_admission'])
def test_module_and_file_cli_help_without_experiment_path(module,tmp_path):
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=str(FOLDER.parents[2]))
    for command in ([sys.executable,'-m','protein_memory.workflows.h34.'+module,'--help'],
                    [sys.executable,str(FOLDER/(module+'.py')),'--help']):
        result=subprocess.run(command,cwd=tmp_path,env=env,text=True,capture_output=True,timeout=15)
        assert result.returncode==0,result.stderr
        assert 'usage:' in result.stdout

@pytest.mark.parametrize('module',['h34_native','h34_cpu_config','h34_processes','h34_configure_once'])
def test_direct_native_worker_does_not_preload_modern_protein_memory(module,tmp_path):
    code='import runpy,sys,json; runpy.run_path(sys.argv[1]); print(json.dumps([k for k in sys.modules if k=="protein_memory" or k.startswith("protein_memory.")]))'
    result=subprocess.run([sys.executable,'-c',code,str(FOLDER/(module+'.py'))],cwd=tmp_path,
        env=dict(os.environ,PYTHONPATH='',PYTHONDONTWRITEBYTECODE='1'),capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)==[]
