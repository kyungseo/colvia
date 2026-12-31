"""One direct, pinned Claude invocation per fresh Windows process container.

The caller qualifies the native images and holds them across auth and the SDK
turn. Each invocation checks those identities again. No child receives the
source, grant, credentials from the ambient environment or a host transport.
"""
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import UUID

from ..codec import RecordError, canonical_bytes, require
from ..execution.guards import reject_duplicate_keys
from ..release_protected_tools import windows_mxc_image
from ..scoped_git_records import digest
from .windows_architecture import (native_group_process, require_group_architecture,
                                   require_windows_protection_build)
from .windows_claude_copy_mxc_policy import ERROR, effective_sha256, layout, request, system_environment
from .windows_claude_copy_mxc_wire import exchange
from .windows_codex_mxc_check import _InvocationAudit, _strict_fields, probe_process_container
from .windows_job import PrimaryTokenObservation
from .windows_scoped_git import _NATIVE_MACHINE, opened_tool


class _Audit(_InvocationAudit):
    """Require the same MXC log, live Job member and retained exit handle."""
    torn_down = False
    admitted = False

    def poll(self):
        try:
            super().poll()
        except (OSError, ValueError, RecursionError, KeyError):
            raise RecordError(ERROR) from None

    def _audit(self, record):
        super()._audit(record)
        if record['event'] == 'mxc.NetworkPolicyApplied':
            # Sample while this exact handle is live, even for a short auth status.
            self.live()
        if record['event'] == 'mxc.SandboxTornDown':
            require(not self.torn_down and self.node_exit is not None and _strict_fields(record, {
                'backend': 'processcontainer', 'tier': 'base-container', 'identity': self.network_identity,
                'pid': self.identity.pid, 'status': 'success', 'firewall_rules_removed': 0,
                'firewall_removal_ok': True, 'preserve_policy': False}), ERROR)
            self.torn_down = True

    def live(self):
        require(self.network_identity is not None and self.node_exit is None and
                self.child.confirm_identity() == self.identity, ERROR)
        if not self.admitted:
            token = self.child._read_primary_token()
            require(type(token) is PrimaryTokenObservation and token.app_container is True
                    and token.elevated is False and
                    native_group_process(self.child.handle) == self.architecture, ERROR)
            self.admitted = True

    def finish(self, wrapper_exit):
        super().finish(wrapper_exit)
        require(self.admitted and self.torn_down, ERROR)


def _fixed(kind, tools, architecture):
    require(kind in ('auth', 'sdk') and architecture in _NATIVE_MACHINE, ERROR)
    require(tools['mxc']['sha256'] == windows_mxc_image(architecture).sha256, ERROR)
    digest(tools['agent']['sha256'])
    return dict(kind=kind, architecture=architecture, agent_sha256=tools['agent']['sha256'],
                mxc_sha256=tools['mxc']['sha256'], policy_applied=True, same_job_image_and_handle=True,
                app_container=True, elevated=False, teardown=True, streams_complete=True)


def verify_proof(proof, *, kind, tools, architecture):
    """Check the sealed proof's exact shape and bindings without opening any local profile."""
    fixed = _fixed(kind, tools, architecture)
    hashes = {'policy_sha256', 'request_sha256', 'scope_sha256', 'argv_sha256'}
    keys = fixed.keys() | hashes | {'job', 'exit'}
    if kind == 'auth':
        keys.add('authenticated')
    require(_strict_fields(proof, fixed) and proof.keys() == keys, ERROR)
    for key in hashes:
        digest(proof[key])
    job = proof['job']
    require(_strict_fields(job, {'active': 0, 'root_exited': True}) and
            set(job) == {'active', 'total', 'root_exited'} and type(job['total']) is int
            and 2 <= job['total'] <= 0xffffffff, ERROR)
    require(type(proof['exit']) is int, ERROR)
    if kind == 'auth':
        require(type(proof['authenticated']) is bool and
                (proof['exit'] == 0 or proof['exit'] == 1 and not proof['authenticated']) and
                proof['argv_sha256'] == _hash([tools['agent']['path'], 'auth', 'status']), ERROR)
    else:
        require(proof['exit'] == 0, ERROR)
    return True


def _hash(value):
    return sha256(canonical_bytes(value)).hexdigest()


def _check_sdk_args(argv, agent):
    # Require a task-free startup. The SDK protocol owns the first user frame.
    from .claude_extensions import disabled_plugins
    from .windows_claude_copy import _argv

    try:
        require(type(argv) is list and all(type(s) is str for s in argv), ERROR)
        settings = json.loads(argv[argv.index('--settings')+1], object_pairs_hook=reject_duplicate_keys)
        # The submitted map includes the host's permanent denials. Count only
        # additional IDs on rebuild, then compare the entire command exactly.
        disabled = settings['enabledPlugins']
        require(type(disabled) is dict and all(value is False for value in disabled.values()), ERROR)
        additions = tuple(disabled.keys() - disabled_plugins().keys())
        session = UUID(argv[-1])
        require(session.version == 4 and argv == _argv(agent, additions, str(session)), ERROR)
    except (ValueError, TypeError, KeyError, IndexError, RecursionError):
        raise RecordError(ERROR) from None


def _directory(stack, files, path, *, empty):
    api = files.api
    stack.enter_context(api.ancestors(path))
    handle = stack.enter_context(api.opened(path))
    state = api.state(handle, path)
    api.check_final_path(handle, path, exact=True)
    api.private(handle, directory=True)
    require(state['directory'] and (not empty or not any(path.iterdir())), ERROR)
    return list(state['identity'])


def _run(*, kind, files, directory, profile, tools, architecture, denied, checkpoint,
         argv, interact=None, validate=None):
    checkpoint()
    fixed = _fixed(kind, tools, architecture)
    require_windows_protection_build()
    require_group_architecture(architecture)
    paths = layout(directory, profile, denied, tools)
    directory, profile = Path(directory), Path(profile)
    require(directory.name == kind and directory.parent.parent == profile.parent and
            profile.parent/'authorities' in paths[3], ERROR)
    work, scratch = directory/'work', directory/'scratch'
    system = system_environment(os.environ['SYSTEMROOT'], architecture)
    with ExitStack() as stack:
        profile_id = _directory(stack, files, profile, empty=False)
        _directory(stack, files, directory, empty=True)
        for role in ('agent', 'mxc'):
            tool = tools[role]
            actual = stack.enter_context(opened_tool(tool['path'], role, files=files,
                                                    expected_machine=_NATIVE_MACHINE[architecture]))
            require(tool == actual, ERROR)
        mxc = tools['mxc']['path']
        probe_process_container(mxc, system)
        for path in (work, scratch):
            files.create_directory(path)
            _directory(stack, files, path, empty=True)
        config = request(kind, paths, argv, system)
        payload = canonical_bytes(config)
        request_file, log = directory/'request.json', directory/'mxc.log'
        files.create_private_output(request_file, payload)
        pinned = stack.enter_context(files.read_stream(request_file, len(payload)))
        require(pinned.read(len(payload)+1) == payload, ERROR)
        files.create_private_output(log, b'')
        api = files.api
        handle = stack.enter_context(api.opened(log, access=0x80020000, share=3))
        before = api.state(handle, log)
        api.private(handle)
        require(not before['directory'] and before['links'] == 1 and before['size'] == 0, ERROR)
        stream = stack.enter_context(files._stream_handle(handle))
        audit = _Audit(stream, stack, effective_sha256(config), tools['agent']['path'])
        audit.architecture = architecture
        checkpoint()
        require(not any(work.iterdir()) and not any(scratch.iterdir()), ERROR)
        code, status, result = exchange([mxc, '--log-file', str(log), str(request_file)],
                                        work, system, architecture, audit, checkpoint,
                                        config['process']['timeout']/1000, interact)
        after = api.state(handle, log)
        require(after['identity'] == before['identity'] and after['links'] == 1 and
                not after['directory'] and after['size'] == audit.offset and audit.final_job is not None
                and files.directory_identity(profile) == profile_id, ERROR)
        proof = dict(fixed, argv_sha256=_hash(argv), request_sha256=sha256(payload).hexdigest(),
                     policy_sha256=audit.policy_sha256, exit=code, job=audit.final_job,
                     scope_sha256=_hash([str(profile), profile_id, config['filesystem']['deniedPaths']]))
        if kind == 'auth':
            result = validate(status, code)
            proof['authenticated'] = result
        verify_proof(proof, kind=kind, tools=tools, architecture=architecture)
        checkpoint()
    return result, proof


def run_auth(*, files, directory, profile, tools, architecture, denied, checkpoint, validate):
    require(callable(validate), ERROR)
    return _run(kind='auth', files=files, directory=directory, profile=profile, tools=tools,
                architecture=architecture, denied=denied, checkpoint=checkpoint, validate=validate,
                argv=[tools['agent']['path'], 'auth', 'status'])


def run_sdk(*, files, directory, profile, tools, architecture, denied, checkpoint, argv, interact, inputs):
    require(type(inputs) is dict and not inputs and callable(interact), ERROR)
    _check_sdk_args(argv, tools['agent']['path'])
    return _run(kind='sdk', files=files, directory=directory, profile=profile, tools=tools,
                architecture=architecture, denied=denied, checkpoint=checkpoint,
                argv=list(argv), interact=interact)
