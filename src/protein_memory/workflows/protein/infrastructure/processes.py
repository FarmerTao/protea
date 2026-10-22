"""Owned native subprocesses and Docker containers; importing never installs hooks."""
from __future__ import annotations

# Native workers keep their registered legacy imports in a separate process.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    import types as _types
    __package__ = "_protea_native_workflow"
    _namespace = _types.ModuleType(__package__)
    _namespace.__path__ = [str(_Path(__file__).resolve().parent)]
    _sys.modules.setdefault(__package__, _namespace)
    # Load discovery.common into the legacy namespace for subprocess isolation
    import importlib.util as _util
    _common_path = _Path(__file__).resolve().parents[2] / "discovery" / "common.py"
    _common_spec = _util.spec_from_file_location(f"{__package__}.common", _common_path)
    _common = _util.module_from_spec(_common_spec)
    _sys.modules[f"{__package__}.common"] = _common
    _common_spec.loader.exec_module(_common)


import hashlib
import json
import math
import os
from pathlib import Path
import re
import runpy
import shlex
import shutil
import subprocess
import sys
import time
import uuid

SCHEMA = 'h34-process-ownership-v1'
OWNER_LABEL = 'org.protea.h34.owner'
LAUNCH_LABEL = 'org.protea.h34.launch'
_ORIGINAL_POPEN = subprocess.Popen
_INSTALLED = None


class OwnershipError(RuntimeError):
    pass


def _sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _write(path, value, exclusive=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode()
    if exclusive:
        with path.open('xb') as handle:
            handle.write(data); handle.flush(); os.fsync(handle.fileno())
    else:
        temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
        try:
            with temporary.open('xb') as handle:
                handle.write(data); handle.flush(); os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    descriptor = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _read(path):
    return json.loads(Path(path).read_text())


def process_identity(pid):
    try:
        path = Path('/proc') / str(pid)
        fields = (path / 'stat').read_text().rsplit(')', 1)[1].split()
        return dict(pid=pid, start_ticks=int(fields[19]), pgid=int(fields[2]),
                    session_id=int(fields[3]), process_state=fields[0],
                    uid=path.stat().st_uid)
    except (FileNotFoundError, ProcessLookupError):
        return None


def _same_process(current, saved):
    return current is not None and all(current[k] == saved[k] for k in ('pid', 'start_ticks', 'uid'))


def _lease_identity(fd):
    stat = os.fstat(fd)
    return dict(device=stat.st_dev, inode=stat.st_ino)


def _group_members(owner):
    saved = owner['process']
    leader = process_identity(saved['pid'])
    if leader and not _same_process(leader, saved):
        raise OwnershipError('Worker PID was reused; process-group ownership is unverified')
    rows = []
    for path in Path('/proc').iterdir():
        if path.name.isdigit():
            row = process_identity(int(path.name))
            if (row and row['pgid'] == saved['pgid'] and row['session_id'] == saved['session_id']
                    and row['start_ticks'] >= saved['start_ticks'] and row['process_state'] != 'Z'):
                rows.append(row)
    return rows


def _owner(folder):
    value = _read(Path(folder) / 'owner.json')
    if (value.get('schema') != SCHEMA or not re.fullmatch('[0-9a-f]{32}', value.get('owner_id', ''))
            or Path(value.get('folder', '')).resolve() != Path(folder).resolve()
            or value['process']['pid'] != value['process']['pgid']
            or value['process']['pid'] != value['process']['session_id']):
        raise OwnershipError('Invalid worker ownership receipt')
    return value


def _control(argv, timeout=30, lease_fd=None):
    options = dict(stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                   text=True, start_new_session=False)
    if lease_fd is not None:
        options['pass_fds'] = (lease_fd,)
    proc = _ORIGINAL_POPEN(argv, **options)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except BaseException:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill(); proc.wait(timeout=2)
        raise
    return proc.returncode, stdout, stderr


def _inspect(docker, target, timeout=30, lease_fd=None):
    code, stdout, stderr = _control([docker, 'container', 'inspect', target], timeout, lease_fd)
    if code:
        if re.search(r'No such (?:object|container):', stderr, re.IGNORECASE):
            return None
        raise OwnershipError('Docker inspection failed: ' + stderr.strip()[:500])
    values = json.loads(stdout)
    if not isinstance(values, list) or len(values) != 1:
        raise OwnershipError('Ambiguous Docker container inspection')
    return values[0]


def _docker_ref(executable, env):
    path = shutil.which(executable, path=env.get('PATH'))
    if not path:
        raise OwnershipError('Docker executable is unavailable')
    path = str(Path(path).resolve())
    return dict(path=path, sha256=_sha(path))


def _verified_docker(intent):
    receipt = intent['docker']
    if _sha(receipt['path']) != receipt['sha256']:
        raise OwnershipError('Recorded Docker executable changed')
    return receipt['path']


def _cid(folder):
    path = Path(folder) / 'container.cid'
    if not path.exists():
        return None
    value = path.read_text().strip()
    if not value:
        return None
    if not re.fullmatch('[0-9a-f]{64}', value):
        raise OwnershipError('Malformed owned Docker CID file')
    return value


def _verified_container(intent, launch_dir, target=None, timeout=30, lease_fd=None):
    docker = _verified_docker(intent)
    saved_path = Path(launch_dir) / 'container.json'
    saved = _read(saved_path) if saved_path.exists() else None
    cid = _cid(launch_dir)
    if saved and cid and saved['container_id'] != cid:
        raise OwnershipError('Docker CID file differs from ownership receipt')
    expected_id = saved['container_id'] if saved else cid
    row = _inspect(docker, target or expected_id or intent['container_name'], timeout, lease_fd)
    if row is None:
        return None
    labels = (row.get('Config') or {}).get('Labels') or {}
    actual_id = row.get('Id', '')
    if (not re.fullmatch('[0-9a-f]{64}', actual_id)
            or row.get('Name', '').removeprefix('/') != intent['container_name']
            or labels.get(OWNER_LABEL) != intent['owner_id']
            or labels.get(LAUNCH_LABEL) != intent['launch_id']
            or (expected_id is not None and actual_id != expected_id)):
        raise OwnershipError('Container ownership does not match the recorded name, ID, and labels')
    _write(saved_path, dict(schema=SCHEMA, owner_id=intent['owner_id'], launch_id=intent['launch_id'],
                            container_name=intent['container_name'], container_id=actual_id))
    return actual_id


def _command_index(argv):
    if Path(argv[0]).name != 'env':
        return 0
    index = 1
    while index < len(argv) and re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*=.*', argv[index], re.DOTALL):
        if argv[index].split('=', 1)[0] in ('PROTEA_OWNERSHIP_DIR', 'PROTEA_LEASE_FD', 'PYTHONPATH'):
            raise OwnershipError('An env launcher cannot override ownership or frozen Python imports')
        index += 1
    if index == len(argv) or argv[index].startswith('-'):
        raise OwnershipError('Unsupported env launcher form')
    return index


def _python_bootstrap(argv, env, hook_path, hook_sha):
    index = _command_index(argv)
    executable = argv[index]
    if not re.fullmatch(r'python(?:\d+(?:\.\d+)*)?', Path(executable).name):
        return argv
    tail, flags = list(argv[index + 1:]), []
    while tail and tail[0].startswith('-') and tail[0] not in ('-c', '-m', '-'):
        flag = tail.pop(0)
        if flag in ('-h', '--help', '-V', '--version'):
            return argv
        if flag in ('-W', '-X'):
            if not tail:
                raise OwnershipError('Incomplete Python interpreter option')
            flags.extend([flag, tail.pop(0)])
        elif flag in ('-B', '-u', '-E', '-s', '-S', '-I', '-O', '-OO', '-b', '-bb', '-d', '-q', '-P'):
            flags.append(flag)
        elif flag.startswith(('-W', '-X')) and len(flag) > 2:
            flags.append(flag)
        else:
            raise OwnershipError('Unsupported Python interpreter option: ' + flag)
    if not tail or tail[0] == '-':
        raise OwnershipError('Interactive/stdin Python cannot establish descendant ownership')
    mode = 'script'
    if tail[0] in ('-c', '-m'):
        mode = tail.pop(0)
    if not tail:
        raise OwnershipError('Missing Python entrypoint')
    payload = dict(mode=mode, target=tail[0], args=tail[1:])
    code = (
        'import hashlib,importlib.util,json,sys\n'
        f'p={str(hook_path)!r};b=open(p,"rb").read()\n'
        f'if hashlib.sha256(b).hexdigest()!={hook_sha!r}: raise RuntimeError("Ownership hook source changed")\n'
        's=importlib.util.spec_from_file_location("protein_memory_processes",p)\n'
        'm=importlib.util.module_from_spec(s);sys.modules["protein_memory_processes"]=m\n'
        'exec(compile(b,p,"exec"),m.__dict__);m.install();m._run_entry(json.loads(sys.argv[1]))\n'
    )
    return [*argv[:index], executable, *flags, '-c', code, json.dumps(payload, separators=(',', ':'))]


def _run_entry(payload):
    target, arguments = payload['target'], payload['args']
    sys.argv = [target if payload['mode'] != '-c' else '-c', *arguments]
    if payload['mode'] == 'script':
        if not getattr(sys.flags, 'safe_path', False):
            sys.path[0] = str(Path(target).resolve().parent)
        runpy.run_path(target, run_name='__main__')
    elif payload['mode'] == '-m':
        runpy.run_module(target, run_name='__main__', alter_sys=True)
    elif payload['mode'] == '-c':
        namespace = dict(__name__='__main__', __package__=None, __builtins__=__builtins__)
        exec(compile(target, '<string>', 'exec'), namespace)
    else:
        raise OwnershipError('Unknown Python bootstrap entrypoint')


def _name_record(folder, name):
    return Path(folder) / 'names' / (hashlib.sha256(name.encode()).hexdigest() + '.json')


def _docker_command(argv, index, folder, owner, launch_id, launch_dir, env, lease_fd):
    tail = argv[index + 1:]
    if not tail:
        raise OwnershipError('Missing Docker operation')
    command = tail[0]
    docker = _docker_ref(argv[index], env)
    metadata = dict(docker=docker)
    if command == 'run':
        if any(arg == '--cidfile' or arg.startswith('--cidfile=') for arg in tail):
            raise OwnershipError('Docker CID file must be assigned by the ownership hook')
        for arg in tail:
            if OWNER_LABEL in arg or LAUNCH_LABEL in arg:
                raise OwnershipError('Docker ownership labels must be assigned by the hook')
        names = [tail[i + 1] for i, arg in enumerate(tail[:-1]) if arg == '--name']
        names += [arg.split('=', 1)[1] for arg in tail if arg.startswith('--name=')]
        if len(names) > 1:
            raise OwnershipError('Ambiguous Docker name')
        name = names[0] if names else 'h34-' + owner['owner_id'][:12] + '-' + launch_id[:12]
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{1,127}', name):
            raise OwnershipError('Invalid owned Docker name')
        if _inspect(docker['path'], name, lease_fd=lease_fd) is not None:
            raise OwnershipError('Refusing to reuse an existing Docker container name')
        _write(_name_record(folder, name), dict(launch_id=launch_id, container_name=name), exclusive=True)
        additions = ['--label', OWNER_LABEL + '=' + owner['owner_id'], '--label', LAUNCH_LABEL + '=' + launch_id,
                     '--cidfile', str(launch_dir / 'container.cid')]
        if not names:
            additions.extend(['--name', name])
        metadata.update(container_name=name)
        argv = [*argv[:index + 2], *additions, *argv[index + 2:]]
    elif command in ('rm', 'kill'):
        permitted = {'-f', '--force'} if command == 'rm' else set()
        targets = [arg for arg in tail[1:] if arg not in permitted]
        if len(targets) != 1 or targets[0].startswith('-'):
            raise OwnershipError('Only one exact owned container may be removed or killed')
        name = targets[0]
        record_path = _name_record(folder, name)
        if not record_path.exists():
            raise OwnershipError('Refusing to control an unrecorded Docker container')
        record = _read(record_path)
        original_dir = Path(folder) / 'launches' / record['launch_id']
        intent = _read(original_dir / 'intent.json')
        docker = intent['docker']
        metadata['docker'] = docker
        actual_id = _verified_container(intent, original_dir, lease_fd=lease_fd)
        if actual_id is None:
            argv = [docker['path'], 'container', 'inspect', name]
        else:
            argv = [docker['path'], command, *(['-f'] if command == 'rm' else []), actual_id]
        metadata.update(controlled_launch_id=record['launch_id'], controlled_container_id=actual_id)
    elif command not in ('inspect', 'version', '--version', 'info', 'ps', 'images'):
        raise OwnershipError('Untracked Docker operation is prohibited: ' + command)
    return argv, metadata


def install(ownership_dir=None, lease_fd=None):
    """Install the worker-only hook. Frozen PYTHONPATH and kernel source files stay intact."""
    global _INSTALLED
    folder = Path(ownership_dir or os.environ['PROTEA_OWNERSHIP_DIR']).resolve()
    fd = int(lease_fd if lease_fd is not None else os.environ['PROTEA_LEASE_FD'])
    lease_identity = _lease_identity(fd)
    if _INSTALLED is not None:
        if _INSTALLED != (str(folder), fd):
            raise OwnershipError('Ownership hook already belongs to another worker')
        return _owner(folder)
    identity = process_identity(os.getpid())
    if identity is None:
        raise OwnershipError('Linux process identity is required for owned native launches')
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'owner.json'
    hook_path, hook_sha = Path(__file__).resolve(), _sha(__file__)
    if path.exists():
        owner = _owner(folder)
        if (identity['pgid'] != owner['process']['pgid'] or identity['session_id'] != owner['process']['session_id']
                or identity['uid'] != owner['process']['uid'] or identity['start_ticks'] < owner['process']['start_ticks']
                or owner['hook_source'] != dict(path=str(hook_path), sha256=hook_sha)
                or owner['lease_identity'] != lease_identity):
            raise OwnershipError('Child process does not belong to the recorded worker')
    else:
        if identity['pid'] != identity['pgid'] or identity['pid'] != identity['session_id']:
            raise OwnershipError('Ownership root must be an isolated worker session leader')
        owner = dict(schema=SCHEMA, owner_id=uuid.uuid4().hex, folder=str(folder), process=identity,
                     lease_identity=lease_identity, hook_source=dict(path=str(hook_path), sha256=hook_sha))
        _write(path, owner, exclusive=True)
    if (folder / 'closed.json').exists():
        raise OwnershipError('Worker ownership has already been closed')
    os.environ['PROTEA_OWNERSHIP_DIR'] = str(folder)
    os.environ['PROTEA_LEASE_FD'] = str(fd)

    class OwnedPopen(_ORIGINAL_POPEN):
        def __init__(self, args, *positional, **kwargs):
            self._ownership_launch = None
            original_shell_command = None
            if kwargs.get('shell') and isinstance(args, str):
                parsed = shlex.split(args)
                if (len(parsed) == 5 and parsed[:2] == ['git', '--git-dir']
                        and Path(parsed[2]).is_absolute() and parsed[3:] == ['rev-parse', 'HEAD']):
                    original_shell_command = args
                    args = parsed
                    kwargs['shell'] = False
            if positional or not args:
                raise OwnershipError('Owned launch requires a nonempty command and keyword options')
            if kwargs.get('shell') or kwargs.get('preexec_fn') or kwargs.get('executable'):
                raise OwnershipError('Shell, pre-exec, and executable overrides cannot establish ownership')
            if isinstance(args, (str, bytes, os.PathLike)):
                # POSIX shell=False treats a scalar as one executable, never shell words.
                args = [args]
            if kwargs.get('process_group') not in (None, -1):
                raise OwnershipError('Native subprocesses must retain the worker process group')
            if (folder / 'closed.json').exists():
                raise OwnershipError('Worker ownership has already been closed')
            current = process_identity(os.getpid())
            if not current or current['pgid'] != owner['process']['pgid'] or current['session_id'] != owner['process']['session_id']:
                raise OwnershipError('Launching interpreter escaped its owned worker group')
            if _lease_identity(fd) != owner['lease_identity']:
                raise OwnershipError('Lease descriptor no longer refers to the owned lock file')
            environment = dict(os.environ if kwargs.get('env') is None else kwargs['env'])
            environment.update(PROTEA_OWNERSHIP_DIR=str(folder), PROTEA_LEASE_FD=str(fd))
            kwargs.update(env=environment, start_new_session=False, close_fds=True,
                          pass_fds=tuple(sorted({*kwargs.get('pass_fds', ()), fd})))
            original = [os.fsdecode(arg) for arg in args]
            argv, launch_id = list(original), uuid.uuid4().hex
            launch_dir = folder / 'launches' / launch_id
            launch_dir.mkdir(parents=True, exist_ok=False)
            index = _command_index(argv)
            metadata = {}
            if Path(argv[index]).name == 'docker':
                argv, metadata = _docker_command(argv, index, folder, owner, launch_id, launch_dir, environment, fd)
            argv = _python_bootstrap(argv, environment, hook_path, hook_sha)
            intent = dict(schema=SCHEMA, owner_id=owner['owner_id'], launch_id=launch_id,
                          parent=current, original_argv=original, executed_argv=argv,
                          original_shell_command=original_shell_command,
                          shared_worker_group=True, **metadata)
            _write(launch_dir / 'intent.json', intent, exclusive=True)
            self._ownership_launch = (launch_dir, intent)
            try:
                super().__init__(argv, **kwargs)
                launched = process_identity(self.pid)
                if launched and (launched['pgid'] != owner['process']['pgid'] or launched['session_id'] != owner['process']['session_id']):
                    raise OwnershipError('Child launch escaped its owned worker group')
                self._ownership_identity = launched
                self._save_ownership()
            except BaseException as exc:
                _write(launch_dir / 'launch-error.json', dict(error_type=type(exc).__name__, error=str(exc)))
                if getattr(self, '_child_created', False) and self.poll() is None:
                    self.terminate()
                raise

        def _save_ownership(self):
            if self._ownership_launch is not None and hasattr(self, 'pid'):
                directory, intent = self._ownership_launch
                _write(directory / 'execution.json', dict(schema=SCHEMA, owner_id=owner['owner_id'],
                        launch_id=intent['launch_id'], pid=self.pid,
                        identity=getattr(self, '_ownership_identity', None), returncode=self.returncode))

        def wait(self, *args, **kwargs):
            value = super().wait(*args, **kwargs)
            self._save_ownership()
            return value

    subprocess.Popen = OwnedPopen
    _INSTALLED = (str(folder), fd)
    return owner


def cleanup_owned(folder, grace_seconds=35):
    """After worker-group drain, remove only exact owned containers and verify absence."""
    folder = Path(folder)
    result = dict(complete=False, errors=[], launch_count=0, container_count=0, removed_container_ids=[])
    if not folder.exists():
        return dict(result, complete=True)
    try:
        if not math.isfinite(grace_seconds) or grace_seconds <= 0:
            raise OwnershipError('A positive bounded cleanup grace period is required')
        deadline = time.monotonic() + grace_seconds

        def remaining():
            seconds = deadline - time.monotonic()
            if seconds <= 0:
                raise OwnershipError('Owned resource cleanup grace period expired')
            return seconds

        owner = _owner(folder)
        if _group_members(owner):
            raise OwnershipError('Worker group is still live; refuse container cleanup before launchers stop')
        _write(folder / 'closed.json', dict(schema=SCHEMA, owner_id=owner['owner_id']))
        for directory in sorted((folder / 'launches').glob('*')):
            try:
                if not directory.is_dir():
                    raise OwnershipError('Unexpected ownership launch entry')
                intent_path = directory / 'intent.json'
                if not intent_path.exists():
                    # Preparation errors occur before any child can be launched.
                    continue
                intent = _read(intent_path)
                if (intent.get('schema') != SCHEMA or intent.get('owner_id') != owner['owner_id']
                        or intent.get('launch_id') != directory.name or not intent.get('shared_worker_group')):
                    raise OwnershipError('Invalid launch ownership receipt')
                result['launch_count'] += 1
                execution_path = directory / 'execution.json'
                if execution_path.exists():
                    execution = _read(execution_path)
                    if execution.get('owner_id') != owner['owner_id'] or execution.get('launch_id') != directory.name:
                        raise OwnershipError('Execution receipt differs from its owned launch')
                    saved = execution.get('identity')
                    if saved:
                        current = process_identity(saved['pid'])
                        if _same_process(current, saved) and current['process_state'] != 'Z':
                            raise OwnershipError('Recorded launcher remains alive outside the drained worker group')
                if 'container_name' not in intent:
                    continue
                result['container_count'] += 1
                cid = _verified_container(intent, directory, timeout=remaining())
                if cid is not None:
                    code, _, stderr = _control([_verified_docker(intent), 'rm', '-f', cid], timeout=remaining())
                    if code:
                        raise OwnershipError('Owned container removal failed: ' + stderr.strip()[:500])
                    result['removed_container_ids'].append(cid)
                    if _verified_container(intent, directory, target=cid, timeout=remaining()) is not None:
                        raise OwnershipError('Owned container still exists after removal')
            except Exception as exc:
                result['errors'].append(directory.name + ': ' + type(exc).__name__ + ': ' + str(exc))
        if _group_members(owner):
            raise OwnershipError('Worker group became live during cleanup')
        result['complete'] = not result['errors']
    except Exception as exc:
        result['errors'].append(type(exc).__name__ + ': ' + str(exc))
    try:
        _write(folder / 'cleanup.json', result)
    except Exception as exc:
        result['complete'] = False
        result['errors'].append('Cleanup receipt: ' + str(exc))
    return result
