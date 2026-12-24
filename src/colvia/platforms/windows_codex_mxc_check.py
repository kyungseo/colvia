"""Observe one pinned Windows Codex sealed Node execution."""

from contextlib import contextmanager, ExitStack
from hashlib import sha256
import json
from pathlib import Path, PureWindowsPath
import re

from ..codec import RecordError, canonical_bytes, decode_canonical, require
from .codex_managed_policy import require_response
from .windows_job import JobSnapshot, PrimaryTokenObservation
from .windows_process import run
from .windows_scoped_git import _CHECK_SECONDS, _MANAGED_CHECK_SECONDS

_ERROR = 'scoped-git-codex-check-policy-unproven'
_BACKEND = 'processcontainer'
_TIER = 'base-container'
_LOG_LIMIT = 128 * 1024
_LINE_LIMIT = 8192
_LOG_LINE = re.compile(rb'\[\d{1,20}\] (.*)')
_PROCESS_CREATED = re.compile(rb'process created \(PID: ([1-9]\d{0,9})\)')
# The pinned file sink timestamps the formatted PID's individual fragments.
_PROCESS_CREATED_FRAGMENTS = re.compile(
    rb'process created \(PID: \[\d{1,20}\] ([1-9]\d{0,9})\[\d{1,20}\] \)')
_NETWORK = {'egress': {'default': 'deny'}, 'ingress': {'default': 'deny', 'hostLoopback': 'deny'}}
_LIFECYCLE = {'destroyOnExit': True, 'preservePolicy': False}
_UI = {'disable': False, 'clipboard': 'none', 'injection': False}
_BASE_UI = {'isolation': 'container', 'desktopSystemControl': False, 'systemSettings': 'none', 'ime': False}


def _strict_fields(record, expected):
    return type(record) is dict and all(type(record.get(key)) is type(value) and record[key] == value
                                        for key, value in expected.items())


def probe_process_container(executable, env, *, runner=run):
    """Check host capability with the caller's already verified MXC image."""
    error_code = 'scoped-git-mxc-capability-unproven'
    executable = Path(executable)
    try:
        result = runner([str(executable), '--probe'], cwd=executable.parent, env=env,
                        seconds=10, output_limit=64 * 1024)
        require(result.code == 0 and not result.stderr, error_code)
        report = json.loads(result.stdout, object_pairs_hook=_unique_pairs)
    except (OSError, ValueError, RecordError) as error:
        raise RecordError(error_code) from error
    require(_strict_fields(report, {'tier': _TIER, 'needsDaclAugmentation': False}) and
            _strict_fields(report.get('probes'), {'baseContainerApiPresent': True,
                                                 'baseContainerSupportsDenyPaths': True}), error_code)


def _absolute(path):
    require(type(path) is str and len(path) > 3 and str(PureWindowsPath(path)) == path and
            PureWindowsPath(path).is_absolute() and path[1:3] == ':\\' and
            '\x00' not in path and not any(part in ('.', '..') for part in PureWindowsPath(path).parts), _ERROR)
    return PureWindowsPath(path)


def _effective_policy_sha256(raw, node_path, log, *, editable=None, maximum_seconds=_CHECK_SECONDS):
    # MXC 1.1 projects the effective, parsed policy and omits argv and env.
    # The independently pinned request retains those as well. Only the sealed
    # request form with literal paths and no parser-side aliases is supported.
    request = decode_canonical(raw)
    fixed = {'version': '1.0.0', 'containment': _BACKEND, 'lifecycle': _LIFECYCLE,
             'network': _NETWORK, 'ui': _UI, 'processContainer': {'ui': _BASE_UI}}
    require(_strict_fields(request, fixed) and request.keys() == fixed.keys() | {'process', 'filesystem'}, _ERROR)
    process, fs = request['process'], request['filesystem']
    require(type(process) is dict and process.keys() == {'cwd', 'commandLine', 'env', 'timeout'} and
            type(process['commandLine']) is str and bool(process['commandLine']) and
            type(process['env']) is list and all(type(row) is str for row in process['env']), _ERROR)
    require_response(type(process['timeout']) is int and 0 < process['timeout'] <= maximum_seconds * 1000,
                     _ERROR, 'node.mxc-policy-request-timeout')
    require(type(fs) is dict and fs.keys() == {'readonlyPaths', 'readwritePaths', 'deniedPaths'} and
            all(type(rows) is list for rows in fs.values()) and
            len(fs['readonlyPaths']) == (4 if editable is None else 3) and
            len(fs['readwritePaths']) == (1 if editable is None else 2) and
            len(fs['deniedPaths']) == 1, _ERROR)
    cwd, node, private_log = map(_absolute, (process['cwd'], node_path, str(log)))
    readonly, scratch, denied = fs['readonlyPaths'], fs['readwritePaths'][0], fs['deniedPaths'][0]
    allowed = fs['readwritePaths']
    paths = [_absolute(path) for path in [*readonly, *allowed, denied]]
    require(len(set(paths)) == len(paths) and paths[:2] == [cwd, node] and
            all(private_log != path and not private_log.is_relative_to(path) for path in paths), _ERROR)
    if editable is not None:
        target = _absolute(str(editable))
        require(_absolute(allowed[1]) == target and target != cwd and target.is_relative_to(cwd) and
                not target.is_relative_to(_absolute(scratch)), _ERROR)
    policy = {
        'containment': _BACKEND, 'containerId': '', 'workingDirectory': process['cwd'],
        'scriptTimeout': process['timeout'], 'lifecycle': {'destroy_on_exit': True, 'preserve_policy': False},
        'policy': {
            'least_privilege_mode': False, 'capabilities': [], 'readwrite_paths': allowed,
            'readonly_paths': readonly, 'enumerate_paths': [], 'denied_paths': [denied],
            'network_egress': {'default': 'deny', 'allow': [], 'deny': []},
            'network_ingress': {'default': 'deny', 'host_loopback': 'deny'},
            'allowed_proxy_peer': None, 'ui': _UI, 'base_process_ui': _BASE_UI, 'capture_denials': None,
        },
        'proxy': {'enabled': False, 'address': None, 'port': None},
        'lxc': {'distribution': '', 'release': ''}, 'seatbelt': None, 'wslc': None, 'windowsSandbox': None,
    }
    return sha256(json.dumps(policy, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _unique_pairs(pairs):
    record = dict(pairs)
    require(len(record) == len(pairs), _ERROR)
    return record


class _InvocationAudit:
    def __init__(self, stream, resources, policy_sha256, node_path, *, work_job=None, before_file_input=None):
        self.stream = stream
        self.resources = resources
        self.policy_sha256 = policy_sha256
        self.node_path_sha256 = sha256(node_path.encode('utf-16-le')).hexdigest()
        self.job = self.child = self.identity = self.network_identity = self.node_exit = None
        self.offset = 0
        self.work_job = work_job
        self.before_file_input = before_file_input
        self.work_child = None
        self.work_token = None
        self.pending = b''
        self.policy_seen = self.psec_seen = False

    def attach(self, child):
        require(self.job is None, _ERROR)
        self.job = child.duplicate_observation_handles()
        self.resources.callback(self.job.close)
        require(self.job.matches_assigned_child() and self.job.snapshot() == JobSnapshot(1, 1, False), _ERROR)
        self.start_time = self.job.creation_filetime()
        self.final_job = None

    def poll(self):
        require(self.job is not None, _ERROR)
        self.stream.seek(self.offset)
        data = self.stream.read(_LOG_LIMIT - self.offset + 1)
        self.offset += len(data)
        require(self.offset <= _LOG_LIMIT, _ERROR)
        *lines, self.pending = (self.pending + data).split(b'\n')
        require(len(self.pending) <= _LINE_LIMIT, _ERROR)
        for line in lines:
            self._line(line)

    def _line(self, line):
        match = _LOG_LINE.fullmatch(line)
        require_response(len(line) <= _LINE_LIMIT and match is not None, _ERROR, 'node.mxc-log-frame')
        message = match[1]
        if message == b'process security environment created (processmodel.dll)':
            require(self.policy_seen and not self.psec_seen and self.child is None, _ERROR)
            self.psec_seen = True
        elif message.startswith(b'process created (PID:'):
            created = _PROCESS_CREATED.fullmatch(message) or _PROCESS_CREATED_FRAGMENTS.fullmatch(message)
            require(self.psec_seen and self.child is None and created is not None, _ERROR)
            pid = int(created[1])
            require(1 < pid <= 0xffffffff and pid != self.job.pid, _ERROR)
            try:
                self.child = self.job.open_member(pid)
            except (RecordError, OSError) as error:
                require_response(False, _ERROR, 'node.same-job-live-handle')
            self.resources.callback(self.child.close)
            identity = self.child.identity
            require_response(identity.pid == pid and identity.creation_filetime >= self.start_time and
                    identity.image_path_sha256 == self.node_path_sha256 and not self.child.exited(),
                    _ERROR, 'node.same-job-image')
            self.identity = identity
            if self.work_job is not None:
                member = self.work_job.open_member(pid)
                require(member is not None,_ERROR)
                self.resources.callback(member.close)
                require(member.identity == identity and self.work_job.matches_assigned_child(),_ERROR)
                self.work_child = member
        elif message.startswith(b'{"event":"mxc.'):
            record = json.loads(message, object_pairs_hook=_unique_pairs)
            self._audit(record)

    def _audit(self, record):
        event = record['event']
        common = {'backend': _BACKEND, 'tier': _TIER}
        if event == 'mxc.PolicyHash':
            require_response(not self.policy_seen and self.child is None and _strict_fields(record, {
                'backend': _BACKEND, 'config_schema_version': '1.0.0',
                'policy_hash': 'sha256:' + self.policy_sha256}), _ERROR, 'node.mxc-policy-fingerprint')
            self.policy_seen = True
        elif event == 'mxc.NetworkPolicyApplied':
            identity = record.get('identity')
            require_response(self.identity is not None and self.network_identity is None and
                    identity in ('redacted', 'CLI') and _strict_fields(record, {
                        **common, 'enforcement_mode': 'capabilities', 'default_policy': 'block',
                        'proxy_port': 0, 'firewall_rules_created': 0,
                        'firewall_applied': False, 'status': 'success'}), _ERROR, 'node.mxc-policy-applied')
            self.network_identity = identity
        elif event == 'mxc.ProcessExited':
            code = record.get('exit_code')
            require(self.network_identity is not None and self.node_exit is None and
                    type(code) is int and 0 <= code <= 0xffffffff and _strict_fields(record, {
                        **common, 'identity': self.network_identity, 'pid': self.identity.pid}), _ERROR)
            self.node_exit = code
        elif event == 'mxc.SandboxTornDown':
            require(record.get('status') != 'failure', _ERROR)
        elif event in ('mxc.ConfigRejected', 'mxc.ProcessTimedOut', 'mxc.ProcessKillFailed'):
            raise RecordError(_ERROR)

    def allow_file_input(self, healthy):
        healthy()
        self.poll()
        if self.network_identity is None or self.work_child is None:
            return False
        require(self.work_token is None and self.work_child.identity == self.identity and
                not self.work_child.exited(),_ERROR)
        token = self.work_child._read_primary_token()
        require(type(token) is PrimaryTokenObservation and token.app_container is True
                and token.elevated is False,_ERROR)
        if self.before_file_input is not None:
            self.before_file_input()
            healthy()
            require(not self.work_child.exited() and self.work_child.confirm_identity() == self.identity, _ERROR)
        self.work_token = token
        return True

    def finish(self, wrapper_exit):
        self.poll()
        require_response(not self.pending and self.node_exit is not None and self.child.identity == self.identity,
                         _ERROR, 'node.mxc-exit-receipt')
        job = self.job.snapshot()
        require_response(job.total >= 2 and job.root_exited and job.active == 0,
                         _ERROR, 'node.same-job-closure')
        require_response(self.child.exit_code() == self.node_exit == wrapper_exit,
                         _ERROR, 'node.same-handle-exit')
        if self.work_job is not None:
            require(self.work_child is not None and self.work_child.identity == self.identity and
                    self.work_child.exit_code() == self.node_exit and self.work_token is not None,_ERROR)
        self.final_job = {'total': job.total, 'active': job.active, 'root_exited': job.root_exited}


@contextmanager
def observe_final_node(files, request, raw, node_path):
    """Pin a private SDK log outside every path exposed to the child."""
    with _observe_node(files, request, raw, node_path, maximum_seconds=_MANAGED_CHECK_SECONDS) as pair:
        yield pair


@contextmanager
def observe_seal_probe_node(files, request, raw, node_path):
    with _observe_node(files, request, raw, node_path, seal_probe=True) as pair:
        yield pair


@contextmanager
def observe_job_file_edit(files, request, raw, node_path, work_job, editable, receive, *, before_file_input=None):
    with _observe_node(files,request,raw,node_path,work_job=work_job,editable=editable,
                       before_file_input=before_file_input) as (log,audit):
        yield log,audit
    receive((audit.policy_sha256,audit.identity,audit.work_token))


@contextmanager
def _observe_node(files, request, raw, node_path, *, work_job=None, editable=None,
                  before_file_input=None, seal_probe=False, maximum_seconds=_CHECK_SECONDS):
    log = (request.with_suffix('.audit.log') if seal_probe or work_job is not None
           else request.with_name('check-wxc.log'))
    try:
        expected = _effective_policy_sha256(raw, str(node_path), log, editable=editable,
                                            maximum_seconds=maximum_seconds)
        create_output = getattr(files,'create_private_output',files.create)
        create_output(log, b'')
        with ExitStack() as resources:
            api = files.api
            resources.enter_context(api.ancestors(log))
            handle = resources.enter_context(api.opened(log, access=0x80020000, share=3))
            before = api.state(handle, log)
            api.private(handle)
            require(not before['directory'] and before['links'] == 1 and before['size'] == 0, _ERROR)
            stream = resources.enter_context(files._stream_handle(handle))
            observation = _InvocationAudit(stream, resources, expected, str(node_path),work_job=work_job,
                                           before_file_input=before_file_input)
            yield log, observation
            after = api.state(handle, log)
            require(after['identity'] == before['identity'] and after['links'] == 1 and
                    not after['directory'] and after['size'] == observation.offset, _ERROR)
            require_response(observation.final_job is not None, _ERROR, 'node.same-job-closure')
            evidence = (request.with_suffix('.evidence.json') if seal_probe or work_job is not None
                        else log.with_name('check-node-evidence.json'))
            create_output(evidence, canonical_bytes({
                'policy_sha256': expected, 'policy_applied': observation.network_identity is not None,
                'same_job_image_and_handle': observation.identity is not None,
                'exit': observation.node_exit, 'job': observation.final_job,
                **({'node_identity': observation.identity.record()} if seal_probe else {}),
            }))
    except RecordError as error:
        if error.code in (_ERROR, 'windows-child-closure-unknown', 'windows-pipe-closure-unknown',
                          'process-timeout', 'process-output-limit'):
            raise
        raise RecordError(_ERROR) from error
    except (OSError, ValueError, KeyError, RecursionError) as error:
        raise RecordError(_ERROR) from error
