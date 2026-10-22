"""Source-matched, CPU-only installed-model import witness; never invokes a model."""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.protein.infrastructure"


import argparse
import ast
import fcntl
import hashlib
import importlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from . import processes


class WitnessError(RuntimeError):
    pass


def source_imports(path, expected_sha):
    path = Path(path)
    source = path.read_bytes()
    if hashlib.sha256(source).hexdigest() != expected_sha:
        raise WitnessError('Model worker source hash changed')
    tree = ast.parse(source, filename=str(path))
    condition = ast.parse("sys.argv[1] == 'generate'", mode='eval').body
    branches = [node for node in tree.body if isinstance(node, ast.If)
                and ast.dump(node.test) == ast.dump(condition)]
    if len(branches) != 1:
        raise WitnessError('Expected one exact generate branch')
    expected = ast.parse('from pytorch_lightning import seed_everything\n'
                         'from boltzgen.resources.main import main\n').body
    statements = branches[0].body[:2]
    if [ast.dump(node) for node in statements] != [ast.dump(node) for node in expected]:
        raise WitnessError('Model worker import contract changed')
    return statements


def completed_numpy_launches(folder, owner_id):
    launches = []
    for path in Path(folder).glob('launches/*/intent.json'):
        intent = json.loads(path.read_text())
        if intent.get('original_argv') != ['lscpu']:
            continue
        execution_path = path.parent / 'execution.json'
        execution = json.loads(execution_path.read_text()) if execution_path.exists() else {}
        if (intent.get('executed_argv') != ['lscpu'] or intent.get('original_shell_command') is not None
                or not intent.get('shared_worker_group') or intent.get('owner_id') != owner_id
                or execution.get('owner_id') != owner_id or intent.get('launch_id') != path.parent.name
                or execution.get('launch_id') != path.parent.name or execution.get('returncode') != 0):
            raise WitnessError('NumPy lscpu launch lacks a successful owned execution receipt')
        launches.append(path.parent.name)
    if not launches:
        raise WitnessError('NumPy import did not produce an owned lscpu execution receipt')
    return sorted(launches)


def _check_hook(expected_sha):
    path = Path(processes.__file__).resolve()
    if path != Path(__file__).resolve().with_name('h34_processes.py') or processes._sha(path) != expected_sha:
        raise WitnessError('Ownership hook source differs from the isolated witness bundle')
    return dict(path=str(path), sha256=expected_sha)


def _worker(output, lease_fd):
    request = json.loads((output / 'request.json').read_text())
    hook = _check_hook(request['hook_sha256'])
    if os.environ.get('CUDA_VISIBLE_DEVICES') != '' or not sys.dont_write_bytecode:
        raise WitnessError('Import witness requires an empty CUDA mask and disabled bytecode writes')
    statements = source_imports(request['model_worker'], request['model_worker_sha256'])
    if 'numpy.testing._private.utils' in sys.modules:
        raise WitnessError('NumPy testing helper was imported before the ownership hook')
    numpy_spec = importlib.util.find_spec('numpy')
    if numpy_spec is None or numpy_spec.origin is None:
        raise WitnessError('Installed NumPy is unavailable')
    numpy_helper = Path(numpy_spec.origin).resolve().parent / 'testing' / '_private' / 'utils.py'
    if processes._sha(numpy_helper) != request['numpy_helper_sha256']:
        raise WitnessError('Installed NumPy helper source hash changed')
    owner = processes.install(output / 'ownership', lease_fd)

    def no_network(event, args):
        if event in ('socket.connect', 'socket.connect_ex'):
            raise WitnessError('Network connections are prohibited in the CPU import witness')

    sys.addaudithook(no_network)
    namespace = {}
    exec(compile(ast.Module(body=statements, type_ignores=[]), request['model_worker'], 'exec'), namespace)
    importlib.import_module('boltzgen.task.predict.predict')
    helper = sys.modules.get('numpy.testing._private.utils')
    if helper is None or Path(helper.__file__).resolve() != numpy_helper:
        raise WitnessError('The source-matched NumPy helper was not imported')
    modules = {}
    for name in ('numpy', 'numpy.testing._private.utils', 'pytorch_lightning',
                 'boltzgen.resources.main', 'boltzgen.task.predict.predict'):
        module = sys.modules[name]
        path = Path(module.__file__).resolve()
        modules[name] = dict(path=str(path), sha256=processes._sha(path),
                             version=getattr(module, '__version__', None))
    processes._write(output / 'worker-result.json', dict(
        schema='h34-model-import-witness-v1', passed=True, owner_id=owner['owner_id'],
        hook_source=hook, model_python=sys.executable, python_version=sys.version,
        model_worker=dict(path=request['model_worker'], sha256=request['model_worker_sha256']),
        modules=modules, cuda_visible_devices=os.environ['CUDA_VISIBLE_DEVICES'],
        pythonpath=os.environ.get('PYTHONPATH'), fixture_lease_only=True,
        executed_model_or_seed_functions=False,
        numpy_launches=completed_numpy_launches(output / 'ownership', owner['owner_id'])), exclusive=True)


def _drain_fixture_group(identity):
    """Only the newly created fixture session may receive signals."""
    if not identity or identity['pid'] != identity['pgid'] or identity['pid'] != identity['session_id']:
        raise WitnessError('Cannot verify the isolated import worker session')
    owner = dict(process=identity)
    members = processes._group_members(owner)
    if not members:
        return False
    for sig, grace in ((signal.SIGTERM, 3), (signal.SIGKILL, 3)):
        if not processes._group_members(owner):
            return True
        try:
            os.killpg(identity['pgid'], sig)
        except ProcessLookupError:
            pass
        deadline = time.monotonic() + grace
        while processes._group_members(owner) and time.monotonic() < deadline:
            time.sleep(0.05)
    if processes._group_members(owner):
        raise WitnessError('Owned import-worker group did not drain')
    return True


def run_witness(args):
    if sys.platform != 'linux':
        raise WitnessError('The owned installed-model witness requires Linux')
    _check_hook(args.hook_sha256)
    source_imports(args.model_worker, args.model_worker_sha256)
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    request = dict(model_worker=str(Path(args.model_worker).resolve()),
                   model_worker_sha256=args.model_worker_sha256, hook_sha256=args.hook_sha256,
                   numpy_helper_sha256=args.numpy_helper_sha256, fixture_lease_only=True,
                   timeout_seconds=args.timeout_seconds, witness_source_sha256=processes._sha(__file__))
    processes._write(output / 'request.json', request, exclusive=True)
    result = dict(schema='h34-model-import-witness-v1', passed=False, errors=[],
                  request=request, output=str(output), fixture_lease_only=True)
    environment = dict(os.environ, CUDA_VISIBLE_DEVICES='', PYTHONDONTWRITEBYTECODE='1',
                       HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', OMP_NUM_THREADS='1',
                       XDG_CACHE_HOME=str(output / 'cache'), TORCH_HOME=str(output / 'cache' / 'torch'))
    with (output / 'fixture-not-a-gpu-lease.lock').open('xb') as lease, \
            (output / 'stdout.log').open('xb') as stdout, (output / 'stderr.log').open('xb') as stderr:
        fcntl.flock(lease.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        proc, identity = None, None
        try:
            proc = subprocess.Popen([sys.executable, '-B', str(Path(__file__).resolve()),
                                     '--worker-output', str(output), '--lease-fd', str(lease.fileno())],
                                    env=environment, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
                                    start_new_session=True, pass_fds=(lease.fileno(),))
            identity = processes.process_identity(proc.pid)
            code = proc.wait(timeout=args.timeout_seconds)
            result['returncode'] = code
            if code:
                raise WitnessError('Installed-model import worker failed; see stderr.log')
            worker = json.loads((output / 'worker-result.json').read_text())
            if worker.get('passed') is not True:
                raise WitnessError('Import worker did not report success')
            result['worker'] = worker
        except Exception as exc:
            result['errors'].append(type(exc).__name__ + ': ' + str(exc))
        finally:
            if proc is not None:
                try:
                    if _drain_fixture_group(identity):
                        result['errors'].append('Import witness required termination of remaining owned processes')
                    proc.wait(timeout=5)
                except Exception as exc:
                    result['errors'].append(type(exc).__name__ + ': ' + str(exc))
            cleanup = processes.cleanup_owned(output / 'ownership', grace_seconds=10)
            result['cleanup'] = cleanup
            if not cleanup['complete']:
                result['errors'].append('Fixture ownership cleanup is incomplete')
            if not result['errors']:
                owner = processes._owner(output / 'ownership')
                result['numpy_launches'] = completed_numpy_launches(output / 'ownership', owner['owner_id'])
                result['passed'] = True
            processes._write(output / 'result.json', result, exclusive=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output')
    parser.add_argument('--model-worker')
    parser.add_argument('--model-worker-sha256')
    parser.add_argument('--hook-sha256')
    parser.add_argument('--numpy-helper-sha256')
    parser.add_argument('--timeout-seconds', type=int, default=180)
    parser.add_argument('--worker-output', help=argparse.SUPPRESS)
    parser.add_argument('--lease-fd', type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker_output is not None:
        _worker(Path(args.worker_output), args.lease_fd)
        return 0
    if any(getattr(args, field) is None for field in
           ('output', 'model_worker', 'model_worker_sha256', 'hook_sha256', 'numpy_helper_sha256')):
        parser.error('output and all source/hash arguments are required')
    if not 1 <= args.timeout_seconds <= 600:
        parser.error('timeout-seconds must be between 1 and 600')
    result = run_witness(args)
    print(json.dumps(dict(passed=result['passed'], output=result['output'], errors=result['errors']), sort_keys=True))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
