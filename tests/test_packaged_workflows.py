"""Package entry points and the legacy-native process boundary survive relocation."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from protein_memory.workflows.protein.infrastructure import native
from protein_memory.workflows import discovery, distillation

FOLDER=Path(native.__file__).parent.parent.parent  # workflows/

@pytest.mark.parametrize('module',['distillation/continuous','distillation/iterative','discovery/campaign','protein/infrastructure/native','protein/infrastructure/shared_admission'])
def test_module_and_file_cli_help_without_experiment_path(module,tmp_path):
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONPATH=str(FOLDER.parents[1]))
    # Convert 'distillation/continuous' to 'protein_memory.workflows.distillation.continuous'
    module_path = 'protein_memory.workflows.' + module.replace('/', '.')
    file_path = FOLDER / (module + '.py')
    for command in ([sys.executable,'-m',module_path,'--help'],
                    [sys.executable,str(file_path),'--help']):
        result=subprocess.run(command,cwd=tmp_path,env=env,text=True,capture_output=True,timeout=15)
        assert result.returncode==0,result.stderr
        assert 'usage:' in result.stdout

@pytest.mark.parametrize('module',['protein/infrastructure/native','protein/infrastructure/cpu_config','protein/infrastructure/processes','protein/infrastructure/configure_once'])
def test_direct_native_worker_does_not_preload_modern_protein_memory(module,tmp_path):
    code='import runpy,sys,json; runpy.run_path(sys.argv[1]); print(json.dumps([k for k in sys.modules if k=="protein_memory" or k.startswith("protein_memory.")]))'
    result=subprocess.run([sys.executable,'-c',code,str(FOLDER/(module+'.py'))],cwd=tmp_path,
        env=dict(os.environ,PYTHONPATH='',PYTHONDONTWRITEBYTECODE='1'),capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)==[]
