"""Explicit management of the executable used for read-only Git observation."""
from dataclasses import asdict
import hashlib
from pathlib import Path
import time

from .adapters.git import Git, inspect_executable
from .ui_language import ui_text
from .codec import RecordError, canonical_bytes, decode_canonical, require
from .git_source import GIT_PROVIDERS, observe_git_source
from .managed_entry import configured_git, read_git_registration
from .platforms.observation_port import location


_REVIEW_SECONDS = 900


def _sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def _registration_plan(home, lease, executable, expires_at):
    raw, previous = read_git_registration(home)
    path, stamp, digest = inspect_executable(executable)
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


def work_git(home, lease, *, publish):
    """A new Work can adopt an updated image from its recorded verified source."""
    with home.files.exclusion(home.root / 'management.lock'), lease.hold():
        raw, previous = read_git_registration(home)
        if previous is None:
            return None
        path, stamp, sha256 = inspect_executable(previous['path'])
        unchanged = sha256 == previous['sha256']
        source = read_git_sources(home)
        prior_provider = source[2].get(_sha256(canonical_bytes(previous)))
        if unchanged and (prior_provider is not None or not publish):
            return configured_git(home)
        require(unchanged or prior_provider is not None, 'managed-git-changed')
        with observe_git_source(path, stamp, sha256) as provider:
            require(unchanged or provider == prior_provider, 'managed-git-changed')
            git = Git(path, expected_stamp=stamp, expected_sha256=sha256)
            if unchanged:
                require(git.version == previous['version'], 'managed-git-changed')
            if publish:
                tool = dict(path=str(git.executable), version=git.version, sha256=git.sha256)
                _publish_source(home, source, previous, tool, provider)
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
    with observe_git_source(Path(path), stamp, plan['sha256']) as provider:
        git = Git(path, expected_sha256=plan['sha256'], expected_stamp=stamp)
        tool = dict(path=str(git.executable), sha256=git.sha256, version=git.version)
        if provider is not None:
            _publish_source(home, read_git_sources(home), previous, tool, provider)
        _publish_git(home, previous_raw, tool)
    return dict(state='registered', **tool)
