"""Explicit management of the executable used for read-only Git observation."""
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import asdict
import hashlib
from pathlib import Path
import re
import time

from .adapters.git import Git, inspect_executable
from .ui_language import ui_text
from .failure_guidance import GIT_VERIFICATION_FAILURES
from .codec import RecordError, canonical_bytes, decode_canonical, require
from .git_source import GIT_PROVIDERS, observe_git_source
from .managed_entry import read_git_registration
from .platforms.observation_port import location


_REVIEW_SECONDS = 900
_GIT_VERSION = re.compile(
    r'git version ([0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9})'
    r'(?:\.windows\.([0-9]{1,9})| \(Apple Git-([0-9]{1,9}(?:\.[0-9]{1,9}){0,3})\))?'
)


def _sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def _registration_plan(home, lease, executable, expires_at):
    raw, previous = read_git_registration(home)
    try:
        path, stamp, digest = inspect_executable(executable)
    except RecordError as error:
        if (home.os_name == 'macos' and Path(executable) == Path('/usr/bin/git')
                and error.code == 'unsafe-metadata-file'):
            raise RecordError('mac-git-launcher-not-registrable') from None
        raise
    plan = {
        'version': 1,
        'home': asdict(location(home.root)),
        'runtime_sha256': _sha256(lease.expected),
        'previous_sha256': _sha256(raw) if raw is not None else None,
        'executable': str(path),
        'executable_stamp': asdict(stamp),
        'sha256': digest,
        'expires_at': expires_at,
    }
    return plan, raw, previous, stamp


def read_git_sources(home):
    path = home.root / 'git-source.json'
    try:
        raw = home.files.read(path, 4096)
    except FileNotFoundError:
        return path, None, {}
    value = decode_canonical(raw)
    require(type(value) is dict and value.keys() == {'version', 'registrations'} and
            type(value['version']) is int and value['version'] == 1, 'managed-git-source-invalid')
    sources = value['registrations']
    require(type(sources) is dict and len(sources) <= 2 and
            all(len(digest) == 64 and all(c in '0123456789abcdef' for c in digest) and
                type(provider) is str and provider in GIT_PROVIDERS
                for digest, provider in sources.items()), 'managed-git-source-invalid')
    return path, raw, sources


def _publish_source(home, saved, previous, current, provider):
    path, raw, sources = saved
    # Preserve the prior receipt until the v1 registration publication succeeds.
    # If interrupted, an unchanged registration can use its original receipt.
    previous_key = _sha256(canonical_bytes(previous))
    records = {previous_key: sources[previous_key]} if previous_key in sources else {}
    current_key = _sha256(canonical_bytes(current))
    if provider is not None:
        records[current_key] = provider
    else:
        records.pop(current_key, None)
    if records != sources:
        data = canonical_bytes(dict(version=1, registrations=records))
        if raw is None:
            home.files.create(path, data)
        else:
            home.files.replace(path, data, raw)


def _publish_git(home, previous_raw, tool):
    path = home.root / 'tools.json'
    data = canonical_bytes(dict(version=1, git=tool))
    if previous_raw is None:
        home.files.create(path, data)
    else:
        home.files.replace(path, data, previous_raw)
    try:
        saved = home.files.read(path, 32 * 1024)
    except (OSError, RecordError) as error:
        raise RecordError('git-registration-outcome-unknown') from error
    require(saved == data, 'git-registration-outcome-unknown')


def _version_number(version):
    match = _GIT_VERSION.fullmatch(version)
    require(match is not None, 'managed-git-version-unsupported')
    base, windows, apple = match.groups()
    vendor = tuple(map(int, (windows or apple or '0').split('.')))
    return tuple(map(int, base.split('.'))), vendor + (0,) * (4 - len(vendor))


class _RegisteredGit(Git):
    def __init__(self, path, *, source, receipts, expected_stamp, expected_sha256, changed=False):
        self._source = source
        self._receipts = receipts
        self.changed_since_registration = changed
        super().__init__(path, expected_stamp=expected_stamp, expected_sha256=expected_sha256)

    @contextmanager
    def guard_executable(self):
        with self._source.guard(), super().guard_executable():
            yield


def registered_origin(git):
    """Identify the verified supplier and registered path for a new Work plan."""
    if not isinstance(git, _RegisteredGit):
        return None
    return _sha256(canonical_bytes(dict(path=str(git.executable), provider=git._source.provider)))


def matches_registered_policy(git, tool, *, origin=None):
    """Verify a prior Git policy against its recorded registration or plan origin."""
    if not isinstance(git, _RegisteredGit) or not isinstance(tool, str):
        return False
    version, separator, digest = tool.rpartition(' sha256:')
    if (not separator or digest == git.sha256 or _GIT_VERSION.fullmatch(version) is None
            or not re.fullmatch('[0-9a-f]{64}', digest)):
        return False
    if _GIT_VERSION.fullmatch(git.version) is None or _version_number(git.version) < _version_number(version):
        return False
    if origin is not None:
        return origin == registered_origin(git)
    prior = dict(path=str(git.executable), version=version, sha256=digest)
    return git._receipts.get(_sha256(canonical_bytes(prior))) == git._source.provider


def captured_git(git):
    origin = registered_origin(git)
    return {'tool':git.identity, **({'git_origin':origin} if origin else {})}


def same_git(git, prior):
    origin = prior.get('git_origin')
    if origin is not None and origin != registered_origin(git):
        return False
    return prior['tool']==git.identity or matches_registered_policy(git,prior['tool'],origin=origin)


def same_context(git, now, prior):
    """Match only the executable separately, never normalize project state."""
    if now==prior:
        return True
    if not same_git(git,prior) or now['tool']!=git.identity:
        return False
    return {k:v for k,v in now.items() if k not in ('tool','git_origin')} == {
        k:v for k,v in prior.items() if k not in ('tool','git_origin')}


def prior_registered_tool(git):
    if isinstance(git,_RegisteredGit) and git.changed_since_registration:
        return git.registration_identity
    return None


def work_git(home, lease, *, publish, _setup_stack=None, root=None):
    """Observe an update from the recorded source, publishing only for a new plan."""
    # Chat registration retains this same exclusive lock through its final
    # settings check and write. It may observe Git but never publish a change.
    if _setup_stack is not None:
        require(not publish and type(_setup_stack) is ExitStack, 'store-readonly')
    with ExitStack() as local:
        owner = local if _setup_stack is None else _setup_stack
        owner.enter_context(home.files.exclusion(home.root / 'management.lock',
                                                 shared=not publish and _setup_stack is None))
        local.enter_context(lease.hold())
        if root is not None:
            from .adapters.git import needs_git
            if not needs_git(root):
                return None
        return _registered_git_locked(home, publish=publish)


def _registered_git_locked(home, *, publish=False):
    """Caller holds management then runtime. Never acquire those locks recursively."""
    raw, previous = read_git_registration(home)
    if previous is None:
        return None
    try:
        path, stamp, sha256 = inspect_executable(previous['path'])
    except (FileNotFoundError, NotADirectoryError) as error:
        raise RecordError('managed-git-missing') from error
    require(path == Path(previous['path']), 'managed-git-path-changed')
    unchanged = sha256 == previous['sha256']
    saved = read_git_sources(home)
    provider = saved[2].get(_sha256(canonical_bytes(previous)))
    require(unchanged or provider is not None, 'managed-git-source-unverified')
    source_guard = (observe_git_source(path, stamp, sha256, strict=provider is not None)
                    if provider is not None or publish else nullcontext())
    with source_guard as source:
        if provider is not None:
            require(source is not None, 'managed-git-source-unverified')
            require(source.provider == provider, 'managed-git-provider-mismatch')
        try:
            if source is not None:
                git = _RegisteredGit(path, source=source, receipts=saved[2], changed=not unchanged,
                                     expected_stamp=stamp, expected_sha256=sha256)
                git.registration_identity = previous['version']+' sha256:'+previous['sha256']
            else:
                git = Git(path, expected_stamp=stamp, expected_sha256=sha256)
        except RecordError as error:
            if not unchanged and error.code == 'git-version-unavailable':
                raise RecordError('managed-git-version-unsupported') from error
            raise
        if unchanged:
            require(git.version == previous['version'], 'managed-git-changed')
        else:
            require(_version_number(git.version) >= _version_number(previous['version']),
                    'managed-git-version-unsupported')
        if publish and (not unchanged or (source is not None and provider is None)):
            tool = dict(path=str(git.executable), version=git.version, sha256=git.sha256)
            with git.guard_executable():
                _publish_source(home, saved, previous, tool, source.provider if source else None)
                if not unchanged:
                    _publish_git(home, raw, tool)
        return git


def preview_registration(home, lease, executable):
    with lease.hold():
        plan, _, previous, _ = _registration_plan(home, lease, executable, int(time.time()) + _REVIEW_SECONDS)
    unchanged = previous is not None and previous['path'] == plan['executable'] and previous['sha256'] == plan['sha256']
    continuity = ('exact-executable' if unchanged else
                  'source-unverified' if previous is not None else 'first-registration')
    return dict(state='preview', plan=plan, receipt=_sha256(canonical_bytes(plan)), continuity=continuity,
                previous=previous, replacement_required=previous is not None and not unchanged,
                version=previous['version'] if unchanged else None,
                version_check=[plan['executable'], '--version'])


def registration_readiness(home, git, *, code=None, connection_plan=None):
    """Explain existing identity and replacement without launching a changed executable."""
    if code in GIT_VERIFICATION_FAILURES:
        from .failure_guidance import specific
        return dict(state='verification-required', continuity='source-unverified', code=code,
                    message=specific(code))
    if isinstance(git, _RegisteredGit) and git.changed_since_registration:
        return dict(state='ready', continuity='verified-provider', version=git.version,
                    message=ui_text('기존 경로에서 같은 배포처의 Git 업데이트를 확인했습니다.',
                                    'Verified a Git update from the same publisher at the registered path.'))
    if git is not None:
        return dict(state='ready', continuity='exact-executable', version=git.version,
                    message=git.version + ui_text(' 등록 확인됨', ' registration verified'))
    if connection_plan is not None and connection_plan.get('registration') is not None:
        return dict(state='registration-required', continuity='first-registration',
                    message=ui_text('이 연결 계획을 승인하면 선택한 Git을 함께 등록합니다.', 'Approving this connection plan also registers the selected Git.'))
    if code is None or code in ('git-prerequisite-required', 'qualified-git-required'):
        return dict(state='registration-required', continuity='first-registration',
                    message=ui_text('Git 등록이 필요합니다. 일반 폴더 연결은 그대로 진행할 수 있습니다.', 'Git registration is required. You can still connect this as a regular folder.'),
                    next_command='manage git-register-preview ABSOLUTE_GIT_PATH')
    try:
        _, previous = read_git_registration(home)
    except (OSError, RecordError):
        previous = None
    result = dict(state='replacement-required' if previous else 'verification-required',
                  continuity='source-unverified', code=code,
                  message=ui_text('Git 실행 파일의 동일성을 확인할 수 없습니다. 설치를 확인하고 기존 교체 등록 절차를 사용하세요.', 'Colvia could not verify the Git executable’s identity. Check the installation, then use the existing replacement registration process.'),
                  next_command='manage git-register-preview ABSOLUTE_GIT_PATH')
    if previous is not None:
        result['previous'] = previous
        try:
            path, _, digest = inspect_executable(previous['path'])
        except (OSError, RecordError):
            pass
        else:
            result['observed'] = dict(path=str(path), sha256=digest, version=None)
    return result


def register_git(home, lease, plan, receipt, *, replace=False):
    with home.files.exclusion(home.root / 'management.lock'), lease.hold():
        return register_locked(home, lease, plan, receipt, replace=replace)


def register_locked(home, lease, plan, receipt, *, replace=False, approved=False):
    require(type(plan) is dict and type(plan.get('executable')) is str and
            type(plan.get('expires_at')) is int and _sha256(canonical_bytes(plan)) == receipt,
            'git-registration-review-changed')
    if not approved:
        require(0 < plan['expires_at'] - int(time.time()) <= _REVIEW_SECONDS,
                'git-registration-review-changed')
    current, previous_raw, previous, stamp = _registration_plan(
        home, lease, plan['executable'], plan['expires_at'])
    require(current == plan, 'git-registration-review-changed')
    same = previous is not None and previous['path'] == plan['executable'] and previous['sha256'] == plan['sha256']
    if same:
        return dict(state='already-registered', **previous)
    require(previous is None or replace, 'git-registration-replacement-required')
    path = plan['executable']
    with observe_git_source(Path(path), stamp, plan['sha256']) as source:
        git = Git(path, expected_sha256=plan['sha256'], expected_stamp=stamp)
        tool = dict(path=str(git.executable), sha256=git.sha256, version=git.version)
        with git.guard_executable():
            if source is not None:
                _publish_source(home, read_git_sources(home), previous, tool, source.provider)
            _publish_git(home, previous_raw, tool)
    return dict(state='registered', **tool)
