"""Own a gated Darwin editing child and a separate sealed checker.

The release supplies a native backend with a pre-execution policy handshake.
This module has no fallback launcher and is not a qualification registry.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import selectors
from threading import get_ident
from time import monotonic

from ..codec import RecordError, canonical_bytes, require
from ..execution import schema
from ..scoped_git_interruption import note_native_cleanup, note_native_failure
from .codex_managed_policy import MANAGED_POLICY_ISSUES as CODEX_MANAGED_POLICY_ISSUES
from .darwin_claude_startup import CLAUDE_STREAM_IMAGE_SHA256, ClaudeJsonLines, begin_claude
from .darwin_work_processes import DarwinWorkProcesses
from .darwin_managed_policy import ClaudeManagedPolicyRefused, admit_claude_management
from .darwin_scoped_goal import BoundGoal, CodexPolicyReadback, GoalDelivery
from .darwin_scoped_process import AppliedPolicy, DarwinScopedProcess, ProcessPolicy
from .runtime_channel import RuntimeChannel

_POLICY = 'scoped-git-launch-policy-unproven'
_CHECK = 'scoped-git-check-entry-unproven'
_CLOSURE = 'scoped-git-session-closure-unproven'
_OUTPUT_LIMIT = 512 * 1024
_CLAUDE_AUTH_OVERRIDES = frozenset((
    'ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_BASE_URL', 'CLAUDE_CODE_OAUTH_TOKEN',
    'CLAUDE_CODE_USE_VERTEX', 'CLAUDE_CODE_USE_BEDROCK', 'CLAUDE_CODE_USE_FOUNDRY',
))


@dataclass(frozen=True)
class NativePolicy:
    policy_sha256: str
    boundary_sha256: str

    def __post_init__(self):
        schema.sha(self.policy_sha256)
        schema.sha(self.boundary_sha256)


@dataclass(frozen=True)
class BoundChild:
    """Owned child waiting for release after native policy has been applied."""

    process: object
    applied: AppliedPolicy
    release: object


def directory_pin(value):
    path = Path(value)
    require(path.is_absolute() and path.resolve(strict=True) == path and path.is_dir(), _CHECK)
    info = path.stat()
    return (str(path), str(info.st_dev), str(info.st_ino))


@dataclass(frozen=True)
class SealedInvocation:
    sealed: tuple
    scratch: tuple
    argv: tuple
    input_sha256: str

    def digest(self):
        return sha256(canonical_bytes({
            'sealed': list(self.sealed), 'scratch': list(self.scratch), 'argv': list(self.argv),
            'input_sha256': self.input_sha256,
        })).hexdigest()


def drain_checker(process, observe, *, deadline):
    process.stdin.close()
    buffers = {stream: bytearray() for stream in (process.stdout, process.stderr)}
    with selectors.DefaultSelector() as reads:
        for stream in buffers:
            os.set_blocking(stream.fileno(), False)
            reads.register(stream, selectors.EVENT_READ)
        next_observation = monotonic()
        while reads.get_map() or process.poll() is None:
            now = monotonic()
            require(now < deadline, 'scoped-git-check-timeout')
            if now >= next_observation:
                observe()
                next_observation = monotonic() + .25
            for key, _ in reads.select(max(0, min(.10, deadline - monotonic()))):
                try:
                    part = os.read(key.fd, 65536)
                except BlockingIOError:
                    continue
                if not part:
                    reads.unregister(key.fileobj)
                    continue
                output = buffers[key.fileobj]
                require(len(output) + len(part) <= _OUTPUT_LIMIT, 'scoped-git-check-output-limit')
                output.extend(part)
        observe()
    return tuple(raw.decode('utf-8', errors='replace') for raw in buffers.values())


class DarwinNativePort:
    """Bind launch, policy, image and closure before emitting Work results.

    spawn must use the supplied one-use launch callback synchronously and
    return that waiting child. The callback registers the Popen before handing
    it to the backend.
    claude_managed_policy supplies trusted file/MDM/server admission before
    spawn; provider output and project configuration cannot supply it.
    confirm_checker is a native observation of the applied invocation policy.
    claude_startup_fixtures supplies only synthetic marker paths for the
    applied session policy. The controller observes the provider channel.
    editor_turn opens the recognized provider channel and finishes it cleanly.
    begin_editor calls before_thread on the initialized channel with no
    pending frames, then opens the Codex thread and drains startup frames.
    None of those callbacks can originate in a Work or provider process.
    """

    def __init__(self, backend, *, editor_policy, checker_policy, supports_expanded_plan=False, processes=None):
        require(type(editor_policy) is NativePolicy and type(checker_policy) is NativePolicy, _POLICY)
        self.backend = backend
        self.editor_policy, self.checker_policy = editor_policy, checker_policy
        self.supports_expanded_plan = supports_expanded_plan is True
        self.processes = DarwinWorkProcesses() if processes is None else processes

    def inspect(self, tools):
        require(set(tools) == {'agent', 'mxc', 'checker'}, _POLICY)
        for role in tools:
            schema.sha(tools[role]['sha256'])
        self.backend.inspect(tools)

    @contextmanager
    def _bound(self, kind, request, pin, tools, deadline, *, classify=None):
        expected = ProcessPolicy(request.digest(), pin.policy_sha256, tools[kind]['sha256'],
                                 pin.boundary_sha256, os.getpid())
        provider_launch = request.launch if type(request) is BoundGoal else request
        if kind == 'agent' and getattr(provider_launch, 'provider', None) == 'claude-code':
            admit_claude_management(self.backend, request, expected, deadline)
        started = owner = None
        requested = False
        launching = True
        launching_thread = get_ident()
        closure = {}
        first = None
        step = 'darwin-launch'

        def observe():
            try:
                owner.observe()
            except Exception as error:
                note_native_failure(error, 'darwin-active-observe')
                raise

        def register(process):
            nonlocal started
            started = process

        def launch(argv, *, cwd, env):
            nonlocal requested
            require(launching and not requested and get_ident() == launching_thread, _POLICY)
            requested = True
            if kind == 'agent' and type(request) is BoundGoal and request.launch.provider == 'claude-code':
                require(monotonic() < deadline, 'scoped-git-native-deadline')
                require(type(argv) in (list,tuple) and tuple(argv)==provider_launch.argv
                        and argv and argv[0]==tools['agent']['path']
                        and cwd in (provider_launch.cwd,str(provider_launch.cwd)), _POLICY)
                require(type(env) is dict and not _CLAUDE_AUTH_OVERRIDES.intersection(env),
                        'scoped-git-claude-auth-environment-unproven')
                wrap = getattr(self.backend,'claude_owned_argv',None)
                native_argv = wrap(provider_launch.argv,env) if callable(wrap) else provider_launch.argv
                return self.processes.launch(native_argv, cwd=provider_launch.cwd, env=dict(env),
                                             register=register)
            return self.processes.launch(argv, cwd=cwd, env=env, register=register)

        try:
            try:
                child = self.backend.spawn(kind, request, expected, tools, deadline, launch)
            finally:
                launching = False
            require(type(child) is BoundChild and started is not None and child.process is started, _POLICY)
            owner = DarwinScopedProcess(self.processes, started, expected)
            step = 'darwin-attach'
            owner.attach(child.applied)
            step = 'darwin-pre-release-observe'
            owner.observe()
            step = 'darwin-pre-release'
            if kind == 'checker':
                proof = self.backend.confirm_checker(request, child.applied)
                require(type(proof) is dict and proof.get('invocation_sha256') == request.digest()
                        and proof.get('input_sha256') == request.input_sha256
                        and proof.get('sealed_complete') is True and proof.get('network_denied') is True, _CHECK)
            require(monotonic() < deadline, 'scoped-git-native-deadline')
            require(callable(child.release), _POLICY)
            child.release()
            step = 'darwin-active'
            yield child.process, observe, closure, child.applied
        except ClaudeManagedPolicyRefused:
            # Only admission above can establish a managed pre-spawn refusal.
            # A backend error cannot claim this, even without a registered child.
            refusal = RecordError(_POLICY)
            first = note_native_failure(refusal, step)
            raise refusal from None
        except Exception as error:
            # Use the same provider classification even when finish() later raises.
            code = classify(error) if step == 'darwin-active' and classify is not None else None
            first = note_native_failure(error, step, classified=code)
            raise
        finally:
            try:
                if owner is not None:
                    closure.update(owner.finish())
                elif started is not None:
                    try:
                        self.processes.discard_owned(started)
                    except Exception as error:
                        raise RecordError(_CLOSURE) from error
                    raise RecordError(_CLOSURE)
            except Exception as error:
                # Preserve the primary diagnostic while letting unsafe closure
                # retain the original exception and block every later effect.
                note_native_cleanup(error, first)
                raise

    def start(self, launch, tools):
        deadline = monotonic() + 180
        with self._bound('agent', launch, self.editor_policy, tools, deadline) as (process, observe, closure, _):
            channel = RuntimeChannel(process, deadline=deadline)
            try:
                result = self.backend.editor_turn(launch, channel, observe, deadline)
                observe()
            finally:
                channel.close()
        require(type(result) is dict, _POLICY)
        return {'launch_sha256': launch.digest(), 'session': launch.session, 'child': 'closed',
                'policy_sha256': self.editor_policy.policy_sha256, 'closure': closure,
                'exit': closure['returncode'], 'provider': result.get('provider'),
                'provider_session_id': result.get('provider_session_id'), 'probes': result.get('probes')}

    def start_approved(self, launch, goal, tools):
        bound = BoundGoal(launch,goal)
        deadline = monotonic() + 180
        claude = launch.provider == 'claude-code'
        goal_attempted = False
        closure = None
        try:
            with self._bound('agent', bound, self.editor_policy, tools, deadline) as (process, observe, closure, applied):
                require(type(applied) is AppliedPolicy and applied.policy.launch_sha256 == bound.digest(),
                        'scoped-git-approved-goal-unproven')
                lines = None
                if claude:
                    rate_session = launch.session if applied.policy.image_sha256 == CLAUDE_STREAM_IMAGE_SHA256 else None
                    lines = ClaudeJsonLines(rate_limit_session=rate_session)
                channel = RuntimeChannel(process, deadline=deadline, json_lines=lines)
                try:
                    readback = None
                    if claude:
                        prepare = getattr(self.backend,'claude_startup_fixtures',None)
                        require(callable(prepare),'scoped-git-claude-read-boundary-unproven')
                        fixtures = prepare(launch,applied)
                        startup, readback = begin_claude(launch,channel,applied,fixtures,observe,deadline)
                        session = readback.session
                    else:
                        codex_policy = CodexPolicyReadback(channel, cwd=launch.edit, observe=observe, deadline=deadline)
                        startup, session = self.backend.begin_editor(
                            launch, channel, observe, deadline, before_thread=codex_policy.before_thread)
                        codex_policy.before_goal()
                    goal_attempted = True
                    goal_digest = GoalDelivery(bound).send(channel,applied,startup,session,
                                                           observe=observe,deadline=deadline,claude_startup=readback)
                    probes = self.backend.finish_editor(launch,channel,session,goal_digest,observe,deadline)
                    if claude:
                        require(type(probes) is dict,_POLICY)
                        probes = dict(probes,claude_pre_goal_read={'pass':True,'sha256':readback.sha256})
                    observe()
                finally:
                    channel.close()
        except (OSError, RecordError, ValueError) as error:
            codex_start_issue = (not claude and isinstance(error, RecordError)
                                 and error.code in CODEX_MANAGED_POLICY_ISSUES)
            if goal_attempted or not closure or not (claude or codex_start_issue):
                raise
            refused = {'launch_sha256':launch.digest(), 'session':launch.session, 'child':'closed',
                       'closure':closure, 'pre_goal_refused':True}
            if codex_start_issue:
                refused['start_issue'] = error.code
            return refused
        return {'launch_sha256':launch.digest(), 'session':launch.session, 'child':'closed',
                'policy_sha256':self.editor_policy.policy_sha256, 'closure':closure, 'exit':closure['returncode'],
                'provider':startup, 'provider_session_id':session, 'probes':probes,
                **({} if claude else {'codex_feature_audit':codex_policy.audit}),
                'approved_goal_sha256':goal_digest, 'bound_launch_sha256':bound.digest()}

    def check(self, sealed, scratch, argv, tools, expected):
        schema.sha(expected)
        sealed_pin, scratch_pin = directory_pin(sealed), directory_pin(scratch)
        require(not sealed.is_relative_to(scratch) and not scratch.is_relative_to(sealed), _CHECK)
        require(type(argv) is tuple and bool(argv) and all(type(arg) is str and '\0' not in arg for arg in argv), _CHECK)
        request = SealedInvocation(sealed_pin, scratch_pin, argv, expected)
        deadline = monotonic() + 60
        with self._bound('checker', request, self.checker_policy, tools, deadline) as (process, observe, closure, _):
            stdout, stderr = drain_checker(process, observe, deadline=deadline)
        require(directory_pin(sealed) == sealed_pin and directory_pin(scratch) == scratch_pin, _CHECK)
        return {'input_sha256': expected, 'sealed_complete': True, 'closed': True, 'closure': closure,
                'network_denied': True, 'exit': closure['returncode'], 'stdout': stdout, 'stderr': stderr}
