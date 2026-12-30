"""Claude installed-port wiring without a launcher, policy override or registration.

Release composition supplies the real backend. Existing native admission,
checker and closure handling remain in DarwinNativePort.
"""
from contextlib import contextmanager
import errno
import re
import signal
from threading import current_thread, main_thread
from time import monotonic

from ..codec import RecordError, require
from ..scoped_git_interruption import claude_frame_failure, first_failure
from .darwin_claude_sdk_tools import ClaudeToolChannel
from .darwin_managed_policy import LOGIN_REQUIRED
from .darwin_claude_startup import ClaudeJsonLines, USAGE_ERROR, USAGE_LIMITED
from .darwin_claude_turn import ClaudeOwnedTurn
from .darwin_scoped_goal import BoundGoal, _write_bytes
from .darwin_scoped_git import Launch
from .darwin_scoped_native import DarwinNativePort
from .runtime_channel import RuntimeChannel

_EFFECTS = 'scoped-git-claude-effects-unproven'
_CANCELLED = 'scoped-git-claude-cancelled'
_STARTUP_SECONDS = 180
_TOOL_RESPONSE_SECONDS = 10
_EFFECTS_SECONDS = 60
_SETTLE_SECONDS = 5
_FAILURE_CODES = frozenset({
    _CANCELLED,
    'scoped-git-approved-goal-unproven',
    'scoped-git-claude-effects-unproven',
    'scoped-git-claude-host-tool-unproven',
    'scoped-git-claude-permission-denied',
    'scoped-git-claude-read-boundary-unproven',
    'scoped-git-claude-request-failed',
    'scoped-git-claude-startup-unproven',
    'scoped-git-claude-terminal-unproven',
    USAGE_ERROR, USAGE_LIMITED,
    'scoped-git-native-deadline',
    'scoped-git-pseudonym-copy-unproven',
    'scoped-git-pseudonym-arguments',
    'scoped-git-pseudonym-identity',
    'scoped-git-pseudonym-section',
    'scoped-git-pseudonym-delivery',
    'scoped-git-pseudonym-result-early',
    'scoped-git-pseudonym-result-version',
    'scoped-git-pseudonym-result-check',
    'scoped-git-pseudonym-target',
    'scoped-git-pseudonym-missing-version',
    'scoped-git-pseudonym-version',
    'scoped-git-pseudonym-overwrite',
    'scoped-git-pseudonym-anchor',
    'scoped-git-pseudonym-safety',
    'scoped-git-pseudonym-unchanged',
    'scoped-git-pseudonym-write',
    'scoped-git-pseudonym-edit-too-large',
    'scoped-git-pseudonym-result-too-large',
    'scoped-git-session-closure-unproven', LOGIN_REQUIRED,
    'TypeError',
})


_TRANSPORT_FAILURES = {
    'deadline': 'scoped-git-claude-transport-timeout',
    'protocol_diagnostic': 'scoped-git-claude-transport-diagnostic',
    'protocol_diagnostic_limit': 'scoped-git-claude-transport-diagnostic-limit',
    'protocol_eof': 'scoped-git-claude-transport-eof',
    'protocol_truncated_frame': 'scoped-git-claude-transport-truncated',
    'protocol_refused': 'scoped-git-claude-transport-refused',
    'protocol_json': 'scoped-git-claude-transport-json',
    'protocol_shape': 'scoped-git-claude-transport-shape',
    'protocol_limit': 'scoped-git-claude-transport-limit',
    'protocol_frame_limit': 'scoped-git-claude-transport-limit',
    'protocol_queue_limit': 'scoped-git-claude-transport-limit',
    'protocol_shape_limit': 'scoped-git-claude-transport-limit',
    'protocol_chunk_limit': 'scoped-git-claude-transport-limit',
    'protocol_write_incomplete': 'scoped-git-claude-transport-write-incomplete',
    'protocol_write_timeout': 'scoped-git-claude-transport-timeout',
    'protocol_unexpected_after_terminal': 'scoped-git-claude-transport-after-terminal',
    'protocol_shutdown_incomplete': 'scoped-git-claude-shutdown-incomplete',
    'protocol_provider_exit': 'scoped-git-claude-provider-exit',
}


def _refusal_code(error):
    if isinstance(error, RecordError) and type(error.code) is str:
        transport = _TRANSPORT_FAILURES.get(error.code)
        if transport is not None:
            return transport
    if isinstance(error, TimeoutError):
        return 'scoped-git-claude-transport-timeout'
    if isinstance(error, OSError):
        if error.errno in (errno.EACCES,errno.EPERM,errno.EROFS):
            return 'scoped-git-claude-file-access'
        if error.errno in (errno.ECONNREFUSED,errno.ECONNRESET,errno.ETIMEDOUT,
                           errno.ENETUNREACH,errno.EHOSTUNREACH):
            return 'scoped-git-claude-connection-failed'
        return 'scoped-git-claude-transport-io'
    code = first_failure(error)
    if code in _FAILURE_CODES:
        return code
    return 'scoped-git-claude-runtime-refused'


_STDERR_SIGNALS = {
    'auth': rb'\b(?:not logged in|invalid_grant|authentication_(?:error|failed)|token (?:expired|refresh failed)|(?:http|api error)[: ]+401)\b',
    'connection': rb'\b(?:ECONNREFUSED|ECONNRESET|ETIMEDOUT|ENOTFOUND|EAI_AGAIN|network unreachable|failed to fetch)\b',
    'file-access': rb'\b(?:EACCES|EPERM|EROFS|permission denied|operation not permitted|read-only file system)\b',
    'protocol': rb'\b(?:invalid JSON|JSON parse error|malformed (?:JSON|frame)|unexpected token in JSON)\b',
}
_STDERR_SIGNALS = {name:re.compile(pattern,re.IGNORECASE) for name,pattern in _STDERR_SIGNALS.items()}


class ClaudeStderrEvidence:
    """Project bounded diagnostic lines to fixed categories."""
    def __init__(self):
        self.categories = set()
        self._prefix = bytearray()
        self._overflow = False

    def feed(self, raw):
        parts = raw.split(b'\n')
        for part in parts[:-1]:
            self._append(part)
            self.finish()
        self._append(parts[-1])

    def _append(self, raw):
        remaining = 4096 - len(self._prefix)
        self._prefix.extend(raw[:remaining])
        self._overflow |= len(raw) > remaining

    def finish(self):
        if self._overflow:
            self.categories.add('truncated')
        elif self._prefix.strip():
            matches = {name for name,pattern in _STDERR_SIGNALS.items() if pattern.search(self._prefix)}
            self.categories.update(matches or {'unknown'})
        self._prefix.clear()
        self._overflow = False

    def truncate(self):
        self._prefix.clear()
        self._overflow = False
        self.categories.add('truncated')

    def result(self):
        self.finish()
        return sorted(self.categories)


@contextmanager
def _observe_sigterm():
    """Route the main CLI's SIGTERM through the normal owned-child cleanup."""
    cancelled = False

    def cancel(_number, _frame):
        nonlocal cancelled
        cancelled = True

    def check():
        # The handler only latches the signal. No interrupt can be raised in
        # native admission or a process-cleanup finally block by this handler.
        require(not cancelled, _CANCELLED)

    if current_thread() is not main_thread():
        yield check
        return
    prior = signal.signal(signal.SIGTERM, cancel)
    try:
        yield check
    finally:
        signal.signal(signal.SIGTERM, prior)


class DarwinClaudeChannel(RuntimeChannel):
    """Watch the owned provider while an approved turn may be silent."""

    def __init__(self, *args, check_cancel=lambda: None, **kwargs):
        self._check_cancel = check_cancel
        self._waiting = None
        self._exit_deadline = None
        self._write_deadline = None
        super().__init__(*args, **kwargs)

    def begin_model_turn(self, *, observe):
        from .provider_wait import ProviderWait

        self._guard()
        require(self._waiting is None and callable(observe), 'protocol_refused')
        self._observe = observe
        self._waiting = ProviderWait('Mac Claude 보호 Work', 'Mac Claude protected Work', clock=monotonic)
        self.deadline = float('inf')

    def record_progress(self):
        self._guard()
        if self._waiting is not None:
            self._waiting.note()

    def read(self, deadline):
        try:
            return super().read(deadline)
        except RecordError as error:
            if error.code == 'protocol_eof' and self.process.poll() not in (None, 0):
                raise RecordError('protocol_provider_exit') from error
            raise

    def write_tool_response(self, raw, deadline):
        # This deadline belongs only to writing an already produced tool reply.
        # Computing the tool result or waiting for the model is a separate phase.
        require(self._write_deadline is None, 'protocol_refused')
        self._write_deadline = min(deadline, monotonic() + _TOOL_RESPONSE_SECONDS)
        try:
            _write_bytes(self, raw, self._write_deadline)
        finally:
            self._write_deadline = None

    def _guard(self):
        self._check_cancel()
        super()._guard()
        now = monotonic()
        if self._waiting is not None:
            status = self.process.poll()
            if status is None:
                self._waiting.poll()
            else:
                if self._exit_deadline is None:
                    self._exit_deadline = now + _SETTLE_SECONDS
                reason = 'protocol_shutdown_incomplete' if status == 0 else 'protocol_provider_exit'
                require(now < self._exit_deadline, reason)
        require(self._write_deadline is None or now < self._write_deadline, 'protocol_write_timeout')


class DarwinClaudeInstalledPort(DarwinNativePort):
    """Consume protocol first, then request independent observed effect evidence.

    confirm_claude_effects receives no provider channel and must not send a
    second goal or consume a second result. It returns the existing probes
    contract from trusted observations, not from terminal success alone.
    """

    def __init__(self, backend, *, editor_policy, checker_policy,
                 supports_expanded_plan=False, processes=None):
        self._prepare = getattr(backend, 'claude_startup_fixtures', None)
        self._effects = getattr(backend, 'confirm_claude_effects', None)
        self._host_tools = getattr(backend, 'claude_host_tools', None)
        require(callable(self._prepare) and callable(self._effects), _EFFECTS)
        super().__init__(backend, editor_policy=editor_policy, checker_policy=checker_policy,
                         supports_expanded_plan=supports_expanded_plan, processes=processes)

    def start_approved(self, launch, goal, tools):
        with _observe_sigterm() as check_cancel:
            return self._start_approved(launch, goal, tools, check_cancel)

    def _start_approved(self, launch, goal, tools, check_cancel):
        require(type(launch) is Launch and launch.provider == 'claude-code', _EFFECTS)
        bound = BoundGoal(launch, goal)
        startup_deadline = monotonic() + _STARTUP_SECONDS
        goal_attempted = False
        step = 'claude-startup'
        closure = None
        lines = None
        last_passed = None
        stderr = ClaudeStderrEvidence()

        def progress(passed):
            nonlocal last_passed
            last_passed = passed

        try:
            check_cancel()
            with self._bound('agent', bound, self.editor_policy, tools, startup_deadline,
                             classify=_refusal_code) as (
                    process, observe, closure, applied):
                check_cancel()
                progress('claude-native-policy')
                lines = ClaudeJsonLines(rate_limit_session=launch.session, existing_login=launch.in_place,
                                        allow_information_extensions=bool(launch.tools))
                wire = DarwinClaudeChannel(process, deadline=startup_deadline, json_lines=lines,
                                           stderr_evidence=stderr, check_cancel=check_cancel)
                channel = wire
                try:
                    host = None
                    if launch.tools:
                        require(callable(self._host_tools), _EFFECTS)
                        host = self._host_tools(launch, applied)
                        channel = ClaudeToolChannel(channel, host)
                    turn = ClaudeOwnedTurn(bound, channel, applied, observe=observe)
                    fixtures = self._prepare(launch, applied)
                    startup, readback = turn.begin(fixtures,progress=progress)
                    progress('claude-startup-read-verified')
                    goal_attempted = True
                    step = 'claude-goal-send'
                    goal_digest = turn.send()
                    progress('claude-goal-sent')
                    step = 'claude-turn'
                    wire.begin_model_turn(observe=observe)
                    if host is not None:
                        host.begin_turn(launch.session,turn.request)
                    terminal = turn.finish()
                    require(not terminal.is_error, 'scoped-git-claude-request-failed')
                    require(not terminal.permission_denied, 'scoped-git-claude-permission-denied')
                    # The protocol controller emits no effect or closure proof.
                    progress('claude-terminal-verified')
                    step = 'claude-effects'
                    check_cancel()
                    effects_deadline = monotonic() + _EFFECTS_SECONDS
                    probes = self._effects(launch, applied, terminal, observe, effects_deadline)
                    require(type(probes) is dict and monotonic() < effects_deadline, _EFFECTS)
                    probes = dict(probes, claude_pre_goal_read={'pass': True, 'sha256': readback.sha256})
                    observe()
                    progress('claude-effects-verified')
                    step = 'claude-shutdown'
                    wire.complete(monotonic() + _SETTLE_SECONDS)
                    progress('claude-clean-exit')
                finally:
                    channel.close()
            check_cancel()
        except Exception as error:
            frame = claude_frame_failure(lines.first_failure_diagnostic) if lines is not None else None
            if frame is not None:
                error._colvia_claude_frame_failure = frame
            evidence = {'last_passed_step':last_passed,'stderr_categories':stderr.result()}
            if lines is not None and lines.notice_names():
                evidence['claude_notice_names'] = lines.notice_names()
            if not closure:
                error._colvia_claude_diagnostics = evidence
                raise
            refused = {'launch_sha256': launch.digest(), 'session': launch.session, 'child': 'closed',
                       'closure': closure, 'first_failure':_refusal_code(error),
                       'first_failure_step':step,**evidence,
                       'post_goal_refused' if goal_attempted else 'pre_goal_refused': True}
            if frame is not None:
                refused['first_failure_diagnostic'] = frame
            if not isinstance(error,(OSError,RecordError,ValueError)):
                refused['unexpected_error'] = error
            return refused
        return {'launch_sha256': launch.digest(), 'session': launch.session, 'child': 'closed',
                'policy_sha256': self.editor_policy.policy_sha256, 'closure': closure,
                'exit': closure['returncode'], 'provider': startup, 'provider_session_id': readback.session,
                'probes': probes, 'approved_goal_sha256': goal_digest,
                'bound_launch_sha256': bound.digest(),
                'seatbelt_memory_sha256': applied.seatbelt_memory_sha256,
                'last_passed_step':last_passed,'stderr_categories':stderr.result(),
                **({'claude_notice_names':lines.notice_names()} if lines.notice_names() else {})}
