"""Synthetic ownership lifecycle only; no Docker, model, or GPU calls."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from protein_memory.workflows.protein.infrastructure import processes


@pytest.fixture
def owned(tmp_path, monkeypatch):
    real_popen = subprocess.Popen
    monkeypatch.setattr(subprocess, 'Popen', real_popen)
    monkeypatch.setattr(processes, '_INSTALLED', None)
    main_pid = os.getpid()
    identities = {main_pid: dict(pid=main_pid, pgid=main_pid, session_id=main_pid,
                                uid=os.getuid(), start_ticks=100, process_state='S')}
    calls = []
    before_launch = []

    class FakePopen:
        def __init__(self, argv, **kwargs):
            for callback in before_launch:
                callback(argv, kwargs)
            self.pid = main_pid + 1000 + len(calls)
            identities[self.pid] = dict(identities[main_pid], pid=self.pid, start_ticks=101 + len(calls))
            self.returncode = None
            self.args = argv
            self._child_created = True
            calls.append((argv, kwargs, self))

        def wait(self, *args, **kwargs):
            self.returncode = 0
            identities.pop(self.pid, None)
            return 0

        def poll(self):
            return self.returncode

        def terminate(self):
            self.returncode = -15
            identities.pop(self.pid, None)

        def kill(self):
            self.returncode = -9
            identities.pop(self.pid, None)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.wait()

        def communicate(self, input=None, timeout=None):
            self.wait()
            return '', ''

    monkeypatch.setattr(processes, '_ORIGINAL_POPEN', FakePopen)
    monkeypatch.setattr(processes, 'process_identity', lambda pid: identities.get(pid))
    folder = tmp_path / 'owned'
    lease = (tmp_path / 'lease').open('w')
    docker = tmp_path / 'docker'
    docker.write_text('synthetic executable')
    monkeypatch.setattr(processes, '_docker_ref', lambda executable, env: dict(path=str(docker), sha256=processes._sha(docker)))
    containers, controls = {}, []
    monkeypatch.setattr(processes, '_inspect', lambda executable, target, *args, **kwargs: containers.get(target))
    monkeypatch.setattr(processes, '_group_members', lambda owner: [])

    def control(argv, *args, **kwargs):
        controls.append(argv)
        if argv[1:3] == ['rm', '-f']:
            cid = argv[3]
            for key, value in list(containers.items()):
                if value['Id'] == cid:
                    del containers[key]
        return 0, '', ''

    monkeypatch.setattr(processes, '_control', control)
    monkeypatch.setenv('PYTHONPATH', '/frozen/runtime-a:/frozen/runtime-b')
    for key in ('PROTEA_OWNERSHIP_DIR', 'PROTEA_LEASE_FD'):
        monkeypatch.setenv(key, '')
    owner = processes.install(folder, lease.fileno())
    value = dict(folder=folder, lease=lease, owner=owner, calls=calls, identities=identities,
                 containers=containers, controls=controls, before_launch=before_launch, docker=docker)
    yield value
    lease.close()


def launch_docker(owned, name='opendde-oneshot-test-123456'):
    proc = subprocess.Popen(['/fake/docker', 'run', '--name', name, '--rm', 'image', 'payload'], start_new_session=True)
    directory = next(path.parent for path in owned['folder'].glob('launches/*/intent.json')
                     if json.loads(path.read_text()).get('container_name') == name)
    intent = json.loads((directory / 'intent.json').read_text())
    return proc, directory, intent


def add_container(owned, directory, intent, cid='a' * 64):
    row = dict(Id=cid, Name='/' + intent['container_name'], Config=dict(Labels={
        processes.OWNER_LABEL: intent['owner_id'], processes.LAUNCH_LABEL: intent['launch_id']}))
    owned['containers'][cid] = owned['containers'][intent['container_name']] = row
    (directory / 'container.cid').write_text(cid)
    return row


def test_python_child_forwards_lease_keeps_group_and_frozen_pythonpath(owned):
    proc = subprocess.Popen([sys.executable, '-u', '/synthetic/child.py', 'argument'], start_new_session=True,
                            pass_fds=(owned['lease'].fileno(),))
    argv, kwargs, _ = owned['calls'][-1]
    assert kwargs['pass_fds'] == (owned['lease'].fileno(),)
    assert kwargs['start_new_session'] is False
    assert kwargs['env']['PYTHONPATH'] == '/frozen/runtime-a:/frozen/runtime-b'
    assert argv[:3] == [sys.executable, '-u', '-c']
    assert json.loads(argv[-1]) == dict(mode='script', target='/synthetic/child.py', args=['argument'])
    proc.wait()
    execution = json.loads(next(owned['folder'].glob('launches/*/execution.json')).read_text())
    assert execution['returncode'] == 0 and execution['identity']['start_ticks'] == 101


def test_env_python_and_module_entries_are_bootstrapped(owned):
    subprocess.Popen(['env', 'PROTEA_BIAS_SAMPLER_RECEIPT=/tmp/fake', sys.executable, '-m', 'synthetic', 'a'])
    argv = owned['calls'][-1][0]
    assert argv[:4] == ['env', 'PROTEA_BIAS_SAMPLER_RECEIPT=/tmp/fake', sys.executable, '-c']
    assert json.loads(argv[-1]) == dict(mode='-m', target='synthetic', args=['a'])


@pytest.mark.parametrize('command', ['lscpu', b'lscpu', Path('lscpu')])
def test_numpy_scalar_executable_retains_ownership_and_completion_receipt(owned, command):
    result = subprocess.run(command, capture_output=True, text=True)
    assert result.returncode == 0
    argv, kwargs, _ = owned['calls'][-1]
    assert argv == ['lscpu']
    assert not kwargs.get('shell')
    assert kwargs['start_new_session'] is False
    assert kwargs['pass_fds'] == (owned['lease'].fileno(),)
    intent_path = next(owned['folder'].glob('launches/*/intent.json'))
    intent = json.loads(intent_path.read_text())
    execution = json.loads((intent_path.parent / 'execution.json').read_text())
    assert intent['original_argv'] == intent['executed_argv'] == ['lscpu']
    assert intent['original_shell_command'] is None
    assert intent['shared_worker_group'] is True
    assert execution['returncode'] == 0


def test_scalar_executable_is_one_literal_path_without_shell_word_splitting(owned):
    command = '/synthetic/tool with spaces; literal argument'
    subprocess.Popen(command, shell=False)
    assert owned['calls'][-1][0] == [command]


def test_scalar_python_still_rejects_unowned_interactive_entrypoint(owned):
    with pytest.raises(processes.OwnershipError, match='Interactive/stdin'):
        subprocess.Popen(sys.executable)
    assert not owned['calls']


@pytest.mark.parametrize('command', ['', b'', []])
def test_empty_command_is_rejected_before_launch(owned, command):
    with pytest.raises(processes.OwnershipError):
        subprocess.Popen(command)
    assert not owned['calls']


def test_scalar_executable_rejects_positional_popen_options(owned):
    with pytest.raises(processes.OwnershipError):
        subprocess.Popen('lscpu', 0)
    assert not owned['calls']


def test_pinned_kernel_git_metadata_shell_is_converted_to_exact_argv(owned):
    subprocess.Popen('git --git-dir /synthetic/vendor/.git rev-parse HEAD', shell=True)
    argv, kwargs, _ = owned['calls'][-1]
    assert argv == ['git', '--git-dir', '/synthetic/vendor/.git', 'rev-parse', 'HEAD']
    assert kwargs['shell'] is False
    assert kwargs['pass_fds'] == (owned['lease'].fileno(),)


def test_env_cannot_override_ownership_identity(owned):
    with pytest.raises(processes.OwnershipError, match='override'):
        subprocess.Popen(['env', 'PROTEA_LEASE_FD=1', sys.executable, 'child.py'])
    assert not owned['calls']


def test_recycled_lease_descriptor_blocks_next_launch(owned, monkeypatch):
    monkeypatch.setattr(processes, '_lease_identity', lambda fd: dict(device=0, inode=0))
    with pytest.raises(processes.OwnershipError, match='lock file'):
        subprocess.Popen(['/synthetic/tool'])
    assert not owned['calls']


@pytest.mark.parametrize('kwargs', [dict(shell=True), dict(preexec_fn=lambda: None), dict(process_group=0), dict(executable='/x')])
@pytest.mark.parametrize('command', [['/synthetic/tool'], '/synthetic/tool'])
def test_unsupported_launch_modes_fail_before_subprocess(owned, kwargs, command):
    with pytest.raises(processes.OwnershipError):
        subprocess.Popen(command, **kwargs)
    assert not owned['calls']


def test_python_source_check_is_not_an_assert():
    argv = processes._python_bootstrap([sys.executable, '-O', 'script.py'], {}, Path(processes.__file__), '0' * 64)
    assert 'assert ' not in argv[-2]
    compile(argv[-2], '<bootstrap>', 'exec')


def test_script_entry_preserves_argv_and_import_root(tmp_path, monkeypatch):
    script = tmp_path / 'script.py'
    script.write_text('')
    seen = []
    monkeypatch.setattr(sys, 'argv', [])
    monkeypatch.setattr(sys, 'path', list(sys.path))
    monkeypatch.setattr(processes.runpy, 'run_path', lambda path, **kw: seen.append((path, kw, list(sys.argv), sys.path[0])))
    processes._run_entry(dict(mode='script', target=str(script), args=['a', 'b']))
    assert seen == [(str(script), dict(run_name='__main__'), [str(script), 'a', 'b'], str(tmp_path))]


def test_docker_intent_precedes_launch_and_records_labels_and_cidfile(owned):
    def check(argv, kwargs):
        paths = list(owned['folder'].glob('launches/*/intent.json'))
        assert len(paths) == 1
        intent = json.loads(paths[0].read_text())
        assert processes.OWNER_LABEL + '=' + owned['owner']['owner_id'] in argv
        assert processes.LAUNCH_LABEL + '=' + intent['launch_id'] in argv
        assert argv[argv.index('--cidfile') + 1] == str(paths[0].parent / 'container.cid')
        assert kwargs['start_new_session'] is False
    owned['before_launch'].append(check)
    _, directory, intent = launch_docker(owned)
    execution = json.loads((directory / 'execution.json').read_text())
    assert execution['identity']['start_ticks'] == 101
    assert intent['original_argv'][1] == 'run'


def test_docker_name_collision_fails_before_launch(owned):
    owned['containers']['occupied'] = dict(Id='b' * 64)
    with pytest.raises(processes.OwnershipError, match='reuse'):
        launch_docker(owned, 'occupied')
    assert not owned['calls']


def test_unowned_docker_rm_is_rejected(owned):
    with pytest.raises(processes.OwnershipError, match='unrecorded'):
        subprocess.Popen(['/fake/docker', 'rm', '-f', 'unrelated'])
    assert not owned['calls']


def test_owned_native_cleanup_uses_verified_full_id(owned):
    proc, directory, intent = launch_docker(owned)
    row = add_container(owned, directory, intent)
    proc.wait()
    subprocess.Popen(['/fake/docker', 'rm', '-f', intent['container_name']])
    argv = owned['calls'][-1][0]
    assert argv == [str(owned['docker']), 'rm', '-f', row['Id']]


def test_foreign_label_refuses_native_container_removal(owned):
    _, directory, intent = launch_docker(owned)
    row = add_container(owned, directory, intent)
    row['Config']['Labels'][processes.OWNER_LABEL] = 'foreign'
    with pytest.raises(processes.OwnershipError, match='ownership'):
        subprocess.Popen(['/fake/docker', 'rm', '-f', intent['container_name']])
    assert len(owned['calls']) == 1


def test_missing_ownership_directory_is_released(tmp_path):
    assert processes.cleanup_owned(tmp_path / 'missing')['complete']


def test_live_worker_group_blocks_cleanup_and_launch_marker(owned, monkeypatch):
    monkeypatch.setattr(processes, '_group_members', lambda owner: [owner['process']])
    result = processes.cleanup_owned(owned['folder'])
    assert not result['complete'] and 'still live' in result['errors'][0]
    assert not owned['controls'] and not (owned['folder'] / 'closed.json').exists()


def test_cleanup_removes_only_exact_owned_id_then_checks_absence(owned):
    proc, directory, intent = launch_docker(owned)
    row = add_container(owned, directory, intent)
    proc.wait()
    result = processes.cleanup_owned(owned['folder'])
    assert result['complete'] and result['removed_container_ids'] == [row['Id']]
    assert owned['controls'] == [[str(owned['docker']), 'rm', '-f', row['Id']]]
    assert not owned['containers']
    with pytest.raises(processes.OwnershipError, match='closed'):
        subprocess.Popen(['/synthetic/tool'])


def test_cleanup_wrong_labels_hold_resources_and_never_remove(owned):
    proc, directory, intent = launch_docker(owned)
    row = add_container(owned, directory, intent)
    row['Config']['Labels'][processes.LAUNCH_LABEL] = 'wrong'
    proc.wait()
    result = processes.cleanup_owned(owned['folder'])
    assert not result['complete'] and not owned['controls']


def test_cleanup_continues_past_one_foreign_container(owned):
    first, first_dir, first_intent = launch_docker(owned, 'first-container')
    foreign = add_container(owned, first_dir, first_intent)
    foreign['Config']['Labels'][processes.OWNER_LABEL] = 'unrelated'
    first.wait()
    second, second_dir, second_intent = launch_docker(owned, 'second-container')
    second_row = add_container(owned, second_dir, second_intent, cid='b' * 64)
    second.wait()
    result = processes.cleanup_owned(owned['folder'])
    assert not result['complete'] and result['removed_container_ids'] == [second_row['Id']]
    assert owned['controls'] == [[str(owned['docker']), 'rm', '-f', second_row['Id']]]


def test_cleanup_deadline_does_not_issue_unbounded_docker_calls(owned, monkeypatch):
    proc, directory, intent = launch_docker(owned)
    add_container(owned, directory, intent)
    proc.wait()
    clock = iter([0, 36])
    monkeypatch.setattr(processes.time, 'monotonic', lambda: next(clock))
    result = processes.cleanup_owned(owned['folder'], grace_seconds=35)
    assert not result['complete'] and not owned['controls']
    assert 'expired' in result['errors'][0]


def test_cleanup_cid_mismatch_is_fail_closed(owned):
    proc, directory, intent = launch_docker(owned)
    add_container(owned, directory, intent)
    (directory / 'container.cid').write_text('b' * 64)
    owned['containers']['b' * 64] = owned['containers'][intent['container_name']]
    proc.wait()
    result = processes.cleanup_owned(owned['folder'])
    assert not result['complete'] and not owned['controls']


def test_cleanup_handles_crash_between_popen_and_execution_receipt(owned):
    proc, directory, intent = launch_docker(owned)
    add_container(owned, directory, intent)
    proc.wait()
    (directory / 'execution.json').unlink()
    result = processes.cleanup_owned(owned['folder'])
    assert result['complete'] and result['container_count'] == 1


def test_cleanup_recovers_empty_cidfile_from_exact_name_and_labels(owned):
    proc, directory, intent = launch_docker(owned)
    row = add_container(owned, directory, intent)
    (directory / 'container.cid').write_text('')
    proc.wait()
    result = processes.cleanup_owned(owned['folder'])
    assert result['complete'] and result['removed_container_ids'] == [row['Id']]


def test_cleanup_does_not_accept_an_escaped_live_launcher(owned):
    proc, directory, intent = launch_docker(owned)
    owned['identities'][proc.pid]['pgid'] = proc.pid
    result = processes.cleanup_owned(owned['folder'])
    assert not result['complete'] and 'launcher remains alive' in result['errors'][0]
    assert not owned['controls']


def test_reused_launcher_pid_is_not_treated_as_owned(owned):
    proc, _, _ = launch_docker(owned)
    owned['identities'][proc.pid] = dict(owned['identities'][proc.pid], start_ticks=9999)
    result = processes.cleanup_owned(owned['folder'])
    assert result['complete'] and not owned['controls']


def test_changed_docker_executable_blocks_cleanup(owned):
    proc, _, _ = launch_docker(owned)
    proc.wait()
    owned['docker'].write_text('changed')
    result = processes.cleanup_owned(owned['folder'])
    assert not result['complete'] and not owned['controls']


def test_inspection_failure_is_not_container_absence(monkeypatch):
    monkeypatch.setattr(processes, '_control', lambda *a, **kw: (1, '', 'permission denied'))
    with pytest.raises(processes.OwnershipError, match='inspection failed'):
        processes._inspect('/fake/docker', 'name')


def test_inspection_reports_explicit_missing_container(monkeypatch):
    monkeypatch.setattr(processes, '_control', lambda *a, **kw: (1, '', 'Error: No such object: name'))
    assert processes._inspect('/fake/docker', 'name') is None
