"""Read-only support checks. Only fixed classifications leave this module."""
import re
import sqlite3
from subprocess import TimeoutExpired

from . import scoped_git_interruption as interruption
from .codec import RecordError, require
from .release_protected_tools import supply_for
from .updates.initial_home import require_initial_completion
from .updates.release import inspect_release, require_release_completion
from .updates.space import STAGING_ALLOWANCE, require_space


UNKNOWN = 'unknown'
_READ_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError,
                sqlite3.Error, TimeoutExpired, RecursionError, OverflowError)
_MANAGER_CODES = frozenset({
    'initial-install-recovery-required', 'installation-completion-changed',
    'runtime-entry-selection-changed', 'runtime-selection-changed', 'runtime-root-unavailable',
    'runtime-first-install-claim', 'slot-manifest-mismatch', 'dedicated-runtime-mismatch',
    'manager-home-platform-mismatch', 'uninstall-transition-pending',
    'release-update-recovery-required', 'release-operation-mismatch',
    'release-child-operation-mismatch', 'manager-update-followup-required',
    'manager-update-identity-mismatch', 'update-space-insufficient', 'update-space-query-unavailable',
    'connection-identity-review-required', 'connection-creation-identity-changed',
    'connection-move-review-required', 'workspace-registration-required', 'project-location-changed',
    'project-not-connected', 'stale-or-foreign-binding', 'managed-git-missing', 'managed-git-path-changed',
    'managed-git-changed', 'git-prerequisite-required', 'managed-git-invalid',
    'scoped-git-work-not-found', 'scoped-git-invalid-chain', 'scoped-git-workspace-changed',
    'scoped-git-release-approval-changed', 'invalid-store-id', 'lifecycle-busy',
    'support-local-folder-required', 'support-work-requires-project',
})
_WORK_CODES = interruption._NATIVE_FAILURE_CODES | frozenset({
    'scoped-git-claude-provider-exit', 'scoped-git-claude-login-required',
    'scoped-git-agent-login-required', 'scoped-git-agent-launch-unproven',
    'scoped-git-agent-tools-unproven', 'scoped-git-session-abandoned',
    'scoped-git-release-unqualified', 'scoped-git-closed-session-required',
    'scoped-git-codex-work-idle-timeout', 'scoped-git-check-failed',
    'scoped-git-pseudonym-copy-unproven', 'scoped-git-check-unproven',
    'scoped-git-process-uncontained', 'scoped-git-policy-unproven',
})
_WORK_STATES = frozenset(('plan', 'approval', 'revision', 'start', 'abandoned', 'session',
                          'submission', 'effect', 'released', 'acceptance'))
_UPDATE_DONE = frozenset(('completed', 'updated', 'current'))
_UPDATE_PENDING = frozenset(('download-incomplete', 'prepared', 'activated-unrecorded',
                             'not-activated', 'rolled-back', 'rollback-pending'))


def _allowed(value, choices):
    return value if type(value) is str and value in choices else UNKNOWN


def _version(value):
    if type(value) is str and re.fullmatch(r'[0-9]{1,6}(?:\.[0-9]{1,6}){2}', value):
        return value
    return UNKNOWN


def _failure(error):
    code = _allowed(error.code, _MANAGER_CODES) if isinstance(error, RecordError) else UNKNOWN
    # An interrupted observation is not proof that the operation was refused.
    inconclusive = code in (UNKNOWN, 'lifecycle-busy', 'update-space-query-unavailable')
    return dict(status=UNKNOWN if inconclusive else 'blocked', code=code)


def _check(read):
    try:
        return read() or dict(status='pass')
    except Exception as error:
        return _failure(error)


def _current(home, verified):
    return dict(release=_version(verified.release), os=_allowed(home.os_name, ('windows', 'macos')),
                architecture=_allowed(home.architecture, ('arm64', 'x64')))


def _installation(entry):
    require_initial_completion(entry.home, entry.lease.selection['selected'])


def _recovery(entry):
    target = entry.lease.selection['recovery']
    if target is None:
        return dict(status=UNKNOWN, state='not-configured')
    entry.home.slots.verify(target)
    return dict(status='pass', state='verified')


def _tools(entry):
    # Catalog eligibility alone says nothing about a login or an installed agent.
    profiles = []
    for agent in ('claude-code', 'codex'):
        for pseudonym in (False, True):
            key = (entry.home.os_name, entry.home.architecture, agent, pseudonym)
            if supply_for(key, entry=entry) is not None:
                profiles.append(agent + ('-pseudonym' if pseudonym else '-protected'))
    return dict(status='pass' if profiles else UNKNOWN, profiles=profiles)


def _update(entry, operation):
    if operation is None:
        require_release_completion(entry.home, entry.lease.selection['selected'])
        return dict(status='pass')
    result = inspect_release(entry.home, operation)
    state = _allowed(result['state'], _UPDATE_DONE | _UPDATE_PENDING | {'subsequently-changed'})
    status = 'pass' if state in _UPDATE_DONE else 'blocked' if state in _UPDATE_PENDING else UNKNOWN
    return dict(status=status, state=state)


def _work(service, work):
    # Status needs the authenticated head and enrollment, never a submitted
    # document, current file, projected edit, grant or local result.
    head, chain = service.status_chain(work)
    state = _allowed(head.ref.kind.removeprefix('scoped-git.'), _WORK_STATES)
    stop = interruption._read_first(service, head)
    pending = state in ('start', 'effect', 'released')
    status = ('blocked' if stop or state == 'abandoned' else
              UNKNOWN if pending or state == UNKNOWN else 'pass')
    application = ('applied' if 'acceptance' in chain else
                   UNKNOWN if pending or 'effect' in chain else 'not-applied')
    result = dict(status=status, state=state, project_application=application,
                  review='available' if 'submission' in chain else 'none')
    if stop:
        result.update(first_failure=_allowed(stop.get('first_failure'), _WORK_CODES),
                      stage=_allowed(stop.get('stage'), interruption._STAGES),
                      step=_allowed(stop.get('first_failure_step'),
                                    interruption._CLAUDE_FAILURE_STEPS | interruption._NATIVE_FAILURE_STEPS))
    admission = chain['plan'].payload.get('admission')
    if type(admission) is dict:
        result['planned'] = dict(os=_allowed(admission.get('os'), ('macos', 'windows')),
                                 architecture=_allowed(admission.get('architecture'), ('arm64', 'x64')),
                                 agent=_allowed(admission.get('agent'), ('codex', 'claude-code')))
    return result


def _project(entry, checks, root, work):
    from .scoped_git import ScopedGitWork
    require(root.is_absolute() and '..' not in root.parts, 'support-local-folder-required')
    if root.drive:
        from .storage.windows import local_path
        local_path(root)
    authority, store, workspace = entry.workspace(root, readonly=True, allow_registration=False)
    try:
        if work is not None:
            service = ScopedGitWork(store, workspace, authority)
            checks['work'] = _check(lambda: _work(service, work))
    finally:
        store.close()


def diagnose(args, entry):
    entry.lease.check()
    home = entry.home
    checks = dict(installation=_check(lambda: _installation(entry)),
                  recovery=_check(lambda: _recovery(entry)),
                  update=_check(lambda: _update(entry, args.update)),
                  tool_catalog=_check(lambda: _tools(entry)),
                  staging_space=_check(lambda: require_space(home.root, STAGING_ALLOWANCE, 'slot-expand')))
    if args.project_root is not None:
        if args.work is not None:
            checks['work'] = dict(status=UNKNOWN)
        checks['connection'] = _check(lambda: _project(entry, checks, args.project_root, args.work))
    entry.lease.check()
    return dict(version=1, current=_current(home, entry.lease.verified), checks=checks)


def unavailable(error):
    # No trusted home to inspect. In particular do not discover another one.
    from .managed_entry import current_platform
    try:
        system, arch = current_platform()
    except _READ_ERRORS:
        system, arch = UNKNOWN, UNKNOWN
    return dict(version=1, current=dict(release=UNKNOWN, os=system, architecture=arch),
                checks={'installation': _failure(error)})
