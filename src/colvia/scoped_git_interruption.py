"""Read-only protected Work status and private first-failure evidence."""

import json
import re
from subprocess import TimeoutExpired
from .codec import RecordError, canonical_bytes
from .codex_copy_diagnostics import FAILURES as CODEX_COPY_FAILURES, MODERATION_FAILURES, codex_diagnostics
from .effects import guard
from .work_interruption import command

_INITIAL_STAGE = {'start':'start','submit':'seal','accept':'apply'}
_STAGES = frozenset(('start','edit','seal','submit','apply'))
_READ_FAILURES = (OSError, ValueError, TypeError, KeyError, TimeoutExpired)
_DIAGNOSTIC = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]{0,127}\Z')


_CLAUDE_FAILURE_STEPS = frozenset({
    'claude-startup', 'claude-goal-send', 'claude-turn', 'claude-effects',
    'claude-result-policy', 'claude-local-review', 'claude-shutdown', 'claude-managed-policy',
})


_CLAUDE_PASSED = frozenset({
    'claude-launch-prepared', 'claude-native-policy', 'claude-startup-request-sent', 'claude-startup-queued',
    'claude-startup-started', 'claude-provider-initialized', 'claude-startup-read-verified',
    'claude-goal-sent', 'claude-terminal-verified', 'claude-effects-verified', 'claude-clean-exit',
})
_CLAUDE_STDERR = frozenset({'auth','connection','file-access','protocol','unknown','truncated'})


def claude_diagnostics(value):
    if type(value) is not dict:
        return {}
    result = {}
    passed = value.get('last_passed_step')
    if type(passed) is str and passed in _CLAUDE_PASSED:
        result['last_passed_step'] = passed
    names = value.get('claude_notice_names')
    if (type(names) is list and 0 < len(names) <= 16
            and all(type(name) is str and len(name) <= 96 and
                    re.fullmatch(r'system\.[A-Za-z][A-Za-z0-9_]{0,63}(?:\.[A-Za-z][A-Za-z0-9_]{0,63})?', name)
                    for name in names)):
        result['claude_notice_names'] = sorted(set(names))
    stderr = value.get('stderr_categories')
    if (type(stderr) is list and 0 < len(stderr) <= len(_CLAUDE_STDERR)
            and all(type(item) is str and item in _CLAUDE_STDERR for item in stderr)):
        result['stderr_categories'] = sorted(set(stderr))
    return result


_CLAUDE_FRAMES = {
    'rate_limit_event': 'rate-limit', 'command_lifecycle': 'command-lifecycle',
    'result': 'result', 'assistant': 'assistant', 'user': 'user',
    'control_request': 'control-request', 'control_response': 'control-response',
}
_CLAUDE_SYSTEM_FRAMES = {
    'init': 'system-init', 'api_retry': 'system-api-retry', 'status': 'system-status',
    'thinking_tokens': 'system-thinking-tokens', 'compact_boundary': 'system-compact-boundary',
    'permission_denied': 'system-permission-denied',
}
_CLAUDE_FRAME_KINDS = frozenset((*_CLAUDE_FRAMES.values(), *_CLAUDE_SYSTEM_FRAMES.values(),
                                 'system-other', 'other', 'unparsed'))
_CLAUDE_CHECK_KINDS = frozenset({
    'json-decode', 'frame-length', 'frame-structure', 'frame-projection', 'queue-limit',
    'rate-limit-shape', 'rate-limit-status', 'session-binding', 'retry-notice',
    'system-notice', 'compaction', 'result-usage', 'command-lifecycle',
    'provider-init', 'provider-plugins', 'provider-skills', 'startup-result', 'startup-read',
})


def claude_frame_kind(frame):
    if type(frame) is not dict:
        return 'other'
    kind = frame.get('type')
    if kind == 'system':
        subtype = frame.get('subtype')
        return _CLAUDE_SYSTEM_FRAMES.get(subtype,'system-other') if type(subtype) is str else 'system-other'
    return _CLAUDE_FRAMES.get(kind,'other') if type(kind) is str else 'other'


def claude_frame_failure(value):
    if (type(value) is dict and set(value) == {'frame_kind','check_kind'}
            and type(value['frame_kind']) is str and value['frame_kind'] in _CLAUDE_FRAME_KINDS
            and type(value['check_kind']) is str and value['check_kind'] in _CLAUDE_CHECK_KINDS):
        return dict(value)
    return None


_NATIVE_FAILURE_STEPS = frozenset({
    'darwin-launch', 'darwin-attach', 'darwin-pre-release-observe', 'darwin-pre-release',
    'darwin-active', 'darwin-active-observe', 'darwin-cleanup',
})
_NATIVE_FAILURE_CODES = CODEX_COPY_FAILURES | frozenset({
    'execution-group-identity-unavailable', 'execution-owned-pipes-required',
    'execution-parent-not-reaped', 'execution-pid-reuse',
    'execution-process-closure-unconfirmed', 'execution-runtime-identity-unavailable',
    'execution-stop-budget', 'execution-stop-deadline',
    'execution-work-process-observation-unavailable',
    'scoped-git-approved-goal-unproven', 'scoped-git-check-entry-unproven',
    'scoped-git-claude-effects-unproven', 'scoped-git-claude-permission-denied',
    'scoped-git-claude-request-failed', 'scoped-git-claude-startup-unproven',
    'scoped-git-launch-policy-unproven', 'scoped-git-native-deadline',
    'scoped-git-process-group-mismatch', 'scoped-git-process-identity-unavailable',
    'scoped-git-process-observation-unavailable', 'scoped-git-session-closure-unproven',
    'scoped-git-mac-claude-login-required', 'scoped-git-claude-usage-limited',
    'scoped-git-claude-usage-unproven', 'scoped-git-claude-read-boundary-unproven',
    'scoped-git-claude-connection-failed', 'scoped-git-claude-transport-timeout',
    'scoped-git-claude-transport-eof', 'scoped-git-claude-transport-refused',
    'scoped-git-claude-transport-truncated', 'scoped-git-claude-transport-diagnostic',
    'scoped-git-claude-transport-diagnostic-limit', 'scoped-git-claude-transport-json',
    'scoped-git-claude-transport-shape', 'scoped-git-claude-transport-limit',
    'scoped-git-claude-transport-write-incomplete', 'scoped-git-claude-transport-after-terminal',
    'scoped-git-claude-transport-io', 'scoped-git-claude-provider-exit',
    'scoped-git-claude-file-access', 'scoped-git-claude-shutdown-incomplete',
    'scoped-git-claude-cancelled', 'scoped-git-claude-host-tool-unproven',
    'scoped-git-claude-terminal-unproven',
    'darwin-os-error', 'darwin-runtime-refused',
})


def claude_failure_step(value):
    return value if type(value) is str and value in _CLAUDE_FAILURE_STEPS else None


def diagnostic(value):
    return value if type(value) is str and _DIAGNOSTIC.fullmatch(value) else None


def first_failure(error):
    # Exception messages can contain project paths, prompts or tool output.
    return diagnostic(error.code if isinstance(error,RecordError) else type(error).__name__)


def _native_code(error):
    code = error.code if isinstance(error, RecordError) else None
    if type(code) is str and code in _NATIVE_FAILURE_CODES:
        return code
    return 'darwin-os-error' if isinstance(error, OSError) else 'darwin-runtime-refused'


def note_native_failure(error, step, *, classified=None):
    previous = getattr(error, '_colvia_native_failure', None)
    if previous is not None:
        return previous
    # Never record exception text or an unrecognised provider value.
    code = classified if type(classified) is str and classified in _NATIVE_FAILURE_CODES else _native_code(error)
    result = (code, step)
    error._colvia_native_failure = result
    return result


def note_native_cleanup(error, first):
    code = _native_code(error)
    error._colvia_native_failure = first or (code, 'darwin-cleanup')
    if first is not None:
        error._colvia_native_cleanup = code


def _command(work, action, *options):
    return command(work,'scoped-git',action,*options)


def unconfirmed(work, action, code):
    return dict(work=work,title=None,stage=_INITIAL_STAGE[action],action=action,
                project_application='check-required',new_review='unknown',
                previous_review=None,execution_status='unknown',
                next_action='check-work-status',command=_command(work,'view'),
                first_failure=diagnostic(code))


def _read(service, path, limit):
    return json.loads(service.authority.files.read(path,limit))


def _path(service, head):
    return service.authority.root/('scoped-stop-'+head.ref.sha256+'.json')


def _read_first(service, head):
    try:
        saved = _read(service,_path(service,head),4096)
        if (type(saved) is dict and saved.get('anchor') == head.ref.sha256
                and saved.get('action') in _INITIAL_STAGE and saved.get('stage') in _STAGES
                and diagnostic(saved.get('first_failure'))):
            return saved
    except _READ_FAILURES:
        pass
    return None


def _wire_failure(service, chain):
    start = chain.get('start')
    if start is not None:
        try:
            wire = _read(service,service.edit_root(start)/'codex-start-steps.json',8192)
            failure = wire.get('first_refusal')
            if wire.get('version') == 2 and type(failure) is dict:
                return (wire.get('turn_request') == 'acknowledged',diagnostic(failure.get('code')),
                        diagnostic(failure.get('stage')),wire.get('stage')=='approved-edit-completed')
        except (*_READ_FAILURES, AttributeError):
            pass
    return False,None,None,False


class Interruption:
    def __init__(self, action, work, head):
        self.work = work
        self.action = action
        self.stage = _INITIAL_STAGE[action]
        self.heads = {head}
        self.first = None
        self.step = None
        self.cleanup = None
        self.registered_reaped = False
        self.frame_failure = None
        self.claude_diagnostics = {}
        self.codex_diagnostics = {}
        self.copy_edited = False

    def capture(self, error):
        self.codex_diagnostics.update(codex_diagnostics(getattr(error,'_colvia_codex_diagnostics',None)))
        self.claude_diagnostics.update(claude_diagnostics(getattr(error,'_colvia_claude_diagnostics',None)))
        frame = claude_frame_failure(getattr(error,'_colvia_claude_frame_failure',None))
        if frame is not None:
            self.frame_failure = frame
        native = getattr(error, '_colvia_native_failure', None)
        if (type(native) is tuple and len(native) == 2
                and all(type(value) is str for value in native)
                and native[0] in _NATIVE_FAILURE_CODES and native[1] in _NATIVE_FAILURE_STEPS):
            self.first, self.step = native
            cleanup = getattr(error, '_colvia_native_cleanup', None)
            if type(cleanup) is str and cleanup in _NATIVE_FAILURE_CODES:
                self.cleanup = cleanup
            self.registered_reaped = (getattr(error, '_colvia_registered_reaped', None) is True
                                      and 'scoped-git-process-group-mismatch' in (self.first, self.cleanup))

    def details(self, service, chain, code):
        edit, wire_error, wire_step, copy_edited = (_wire_failure(service,chain)
                if self.action=='start' else (False,None,None,False))
        result = dict(action=self.action,stage='edit' if edit else self.stage,
                      first_failure=diagnostic(self.first) or wire_error or diagnostic(code),
                      copy_edited=self.copy_edited or copy_edited)
        result.update(self.claude_diagnostics)
        result.update(self.codex_diagnostics)
        if wire_step is not None or self.step is not None:
            result['first_failure_step'] = wire_step or self.step
        if self.cleanup in _NATIVE_FAILURE_CODES:
            result['cleanup_failure'] = self.cleanup
        if self.registered_reaped:
            result['registered_reaped'] = True
        if self.frame_failure is not None:
            result['first_failure_diagnostic'] = self.frame_failure
        return result

    def remember(self, service, head, details):
        # A sidecar identifies one exact Work head. It cannot act as an
        # execution-closure receipt or authorize any protected operation.
        try:
            path = _path(service,head)
            if not service.authority.files.exists(path):
                service.authority.files.create(path,canonical_bytes(dict(details,anchor=head.ref.sha256)))
        except (OSError, RecordError):
            # Keep the original failure and any evidence already present.
            pass


def _application(service, work, head, chain):
    if 'acceptance' in chain:
        return 'applied'
    if 'effect' not in chain:
        return 'check-required' if head is chain.get('start') else 'not-applied'
    try:
        paths = service.observed_recovery(work,head,chain)['paths']
    except _READ_FAILURES:
        return 'check-required'
    states = set()
    pins = service.preimages(chain['plan'])
    for name, row in paths.items():
        state = row['state']
        if state == 'missing' and pins[name]['entry'] is None:
            state = 'original'
        elif state == 'missing' and row['vacant_path_with_verified_original']:
            state = 'published-permission-pending'
        states.add(state)
    if states == {'published'}:
        return 'applied'
    if states == {'original'}:
        return 'not-applied'
    if ('published-permission-pending' in states or
            {'original','published'}.issubset(states)):
        return 'partial'
    return 'check-required'


def observation(service, head, chain, work, *, fallback=None):
    state = head.ref.kind.removeprefix('scoped-git.')
    from .scoped_git_records import held_mac_codex_copy

    plan = chain['plan'].payload
    pseudonym = None
    if 'pseudonym_grant' in plan:
        from .platforms.windows_pseudonym_work import pseudonym_status

        try:
            pseudonym = pseudonym_status(service,plan)
        except _READ_FAILURES:
            pseudonym = dict(masking='unknown',copy='unknown',local_restoration='unknown')
        pseudonym['v4_review'] = 'available' if 'submission' in chain else 'none'
    details = _read_first(service,head) or fallback
    if details is None:
        if state in ('start','abandoned'):
            edit, failure, step, copy_edited = _wire_failure(service,chain)
            details = dict(action='start',stage='edit' if edit else 'start',
                           first_failure=failure or diagnostic(head.payload.get('reason')),
                           first_failure_step=step,copy_edited=copy_edited)
        elif state in ('effect','released'):
            details = dict(action='accept',stage='apply',first_failure=None)
        elif pseudonym is not None and state in ('session','submission','acceptance'):
            # Add safe milestone status to the normal review without replacing it.
            return None
        else:
            return None
    result = {key:details[key] for key in ('action','stage','first_failure')}
    result.update(claude_diagnostics(details))
    result.update(codex_diagnostics(details))
    step = diagnostic(details.get('first_failure_step'))
    if step:
        result['first_failure_step'] = step
    if step in _NATIVE_FAILURE_STEPS:
        cleanup = details.get('cleanup_failure')
        if type(cleanup) is str and cleanup in _NATIVE_FAILURE_CODES:
            result['cleanup_failure'] = cleanup
        if (details.get('registered_reaped') is True
                and 'scoped-git-process-group-mismatch' in (result['first_failure'], result.get('cleanup_failure'))):
            result['registered_reaped'] = True
    frame = claude_frame_failure(details.get('first_failure_diagnostic'))
    if frame is not None:
        result['first_failure_diagnostic'] = frame
    title = '가명 사본 Work' if pseudonym is not None else plan['title']
    result.update(work=work,title=title,work_state=state,
                  project_application=_application(service,work,head,chain),
                  command=_command(work,'view'),next_action='check-work-status',
                  execution_status='unknown',previous_review=None)
    revision = chain.get('revision')
    number = revision.payload['number'] if revision is not None else 1
    submitted = 'submission' in chain
    result['new_review'] = 'available' if submitted and details['action'] != 'accept' else 'none'
    previous = number if submitted and details['action']=='accept' else number-1
    if previous > 0:
        result['previous_review'] = dict(revision=previous,
                                        command=_command(work,'view','--revision',str(previous)))
    if state in ('effect','released'):
        result.update(next_action='inspect-application',action_command=_command(work,'recovery-preview'))
    elif (pseudonym is not None and state in ('approval','revision','session','abandoned')
          and held_mac_codex_copy(plan.get('admission'))):
        result['next_action'] = 'check-work-status'
    elif state == 'abandoned':
        if result['first_failure'] not in MODERATION_FAILURES:
            result['next_action'] = 'start-new-work'
    elif state == 'submission':
        result['next_action'] = 'open-review'
    elif (state in ('approval','revision') and details['action']=='start' and
          result['first_failure']=='protected-tool-codex-rg-verification-required'):
        result['next_action'] = 'prepare-codex-search'
    elif result['first_failure'] == 'scoped-git-codex-runtime-changed':
        if state in ('approval','revision') and details['action']=='start':
            result.update(next_action='check-codex-and-start',action_command=_command(work,'start'))
        elif state=='session' and details['action']=='submit':
            result.update(next_action='check-records-and-submit',action_command=_command(work,'submit'))
    if state == 'start':
        try:
            receipt = service.closed_start_evidence(head)
            guard(service.store)
        except _READ_FAILURES:
            pass
        else:
            result.update(execution_status=receipt['child'],next_action='resolve-start',
                          action_command=_command(work,'resolve-start'))
    if state in ('session','submission','effect','acceptance','released'):
        result['execution_status'] = 'closed'  # Verified work-copy session.
    if state == 'abandoned':
        result['execution_status'] = 'closed'
        try:
            result['execution_status'] = service.closed_start_evidence(chain['start'])['child']
        except _READ_FAILURES:
            pass
    if state in ('approval','revision'):
        result['execution_status'] = 'not-launched'
    result['work_copy'] = 'edited' if submitted or details.get('copy_edited') is True else 'unknown'
    if state in ('approval','revision') or result['execution_status']=='not-launched':
        result['work_copy'] = 'not-edited'
    if pseudonym is not None:
        result['pseudonym'] = pseudonym
        if pseudonym['local_restoration']=='saved':
            result['work_copy'] = 'edited'
        if pseudonym['masking']=='waiting' and state=='start' and result['next_action']=='check-work-status':
            result['next_action'] = 'check-local-mask'
        if pseudonym['masking']=='closed' and pseudonym['copy']=='unknown' and state=='abandoned':
            pseudonym['copy'] = 'not-delivered'
            result['work_copy'] = 'not-edited'
    return result
