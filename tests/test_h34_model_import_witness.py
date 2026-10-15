"""CPU import-witness guards; fixtures do not import scientific model packages."""
import ast
import hashlib
import json
from pathlib import Path
import sys
import types

import pytest

from protein_memory.workflows.protein.infrastructure import model_import as witness


WORKER = '''import sys
from pathlib import Path
if sys.argv[1] == 'generate':
    from pytorch_lightning import seed_everything
    from boltzgen.resources.main import main
    seed_everything(int(sys.argv[3]), workers=True)
    main(Path(sys.argv[2]), [])
else:
    raise ValueError('Unknown worker operation')
'''


def write_worker(tmp_path, text=WORKER):
    path = tmp_path / 'model_worker.py'
    path.write_text(text)
    return path, hashlib.sha256(text.encode()).hexdigest()


def test_source_matched_imports_never_execute_seed_or_model_calls(tmp_path, monkeypatch):
    path, digest = write_worker(tmp_path)

    def forbidden(*args, **kwargs):
        raise AssertionError('A model/seed function was called')

    lightning = types.ModuleType('pytorch_lightning')
    lightning.seed_everything = forbidden
    boltz = types.ModuleType('boltzgen.resources.main')
    boltz.main = forbidden
    monkeypatch.setitem(sys.modules, 'pytorch_lightning', lightning)
    monkeypatch.setitem(sys.modules, 'boltzgen.resources.main', boltz)
    statements = witness.source_imports(path, digest)
    namespace = {}
    exec(compile(ast.Module(body=statements, type_ignores=[]), str(path), 'exec'), namespace)
    assert namespace['seed_everything'] is forbidden
    assert namespace['main'] is forbidden


@pytest.mark.parametrize('replacement', [
    'from pytorch_lightning import seed_everything, Trainer',
    'from pytorch_lightning import seed_everything as renamed',
    'import pytorch_lightning',
    "raise RuntimeError('must not run')",
])
def test_changed_import_contract_fails_before_execution(tmp_path, replacement):
    path, digest = write_worker(tmp_path, WORKER.replace('from pytorch_lightning import seed_everything', replacement))
    with pytest.raises(witness.WitnessError, match='import contract'):
        witness.source_imports(path, digest)


def test_changed_worker_source_hash_is_rejected(tmp_path):
    path, _ = write_worker(tmp_path)
    with pytest.raises(witness.WitnessError, match='source hash'):
        witness.source_imports(path, '0' * 64)


def test_changed_worker_branch_is_rejected(tmp_path):
    path, digest = write_worker(tmp_path, WORKER.replace("'generate'", "'other'"))
    with pytest.raises(witness.WitnessError, match='generate branch'):
        witness.source_imports(path, digest)


def test_import_witness_requires_actual_completed_owned_lscpu_receipt(tmp_path):
    launch = tmp_path / 'launches' / 'one'
    launch.mkdir(parents=True)
    intent = dict(owner_id='owned', launch_id='one', original_argv=['lscpu'], executed_argv=['lscpu'],
                  original_shell_command=None, shared_worker_group=True)
    execution = dict(owner_id='owned', launch_id='one', returncode=0)
    (launch / 'intent.json').write_text(json.dumps(intent))
    (launch / 'execution.json').write_text(json.dumps(execution))
    assert witness.completed_numpy_launches(tmp_path, 'owned') == ['one']
    execution['returncode'] = 1
    (launch / 'execution.json').write_text(json.dumps(execution))
    with pytest.raises(witness.WitnessError, match='lscpu'):
        witness.completed_numpy_launches(tmp_path, 'owned')


def test_import_witness_rejects_unowned_or_shell_numpy_receipt(tmp_path):
    launch = tmp_path / 'launches' / 'one'
    launch.mkdir(parents=True)
    intent = dict(owner_id='foreign', launch_id='one', original_argv=['lscpu'], executed_argv=['lscpu'],
                  original_shell_command='lscpu', shared_worker_group=True)
    (launch / 'intent.json').write_text(json.dumps(intent))
    (launch / 'execution.json').write_text(json.dumps(dict(owner_id='foreign', launch_id='one', returncode=0)))
    with pytest.raises(witness.WitnessError, match='lscpu'):
        witness.completed_numpy_launches(tmp_path, 'owned')


def test_import_witness_rejects_missing_numpy_execution(tmp_path):
    with pytest.raises(witness.WitnessError, match='lscpu'):
        witness.completed_numpy_launches(tmp_path, 'owned')
