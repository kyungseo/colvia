"""Read-only protection preparation shown alongside the existing connection plan."""
import json
from contextlib import ExitStack
from pathlib import Path
from time import monotonic

from .codec import RecordError, require
from .presentation import display_path, failure

_AGENT_NAMES = {'codex': 'Codex', 'claude-code': 'Claude Code'}
_STATES = {
    'ready': '바로 사용 가능',
    'login-required': '전용 로그인 필요',
    'setup-required': '추가 다운로드·공간 준비',
    'unavailable': '현재 환경에서 사용 불가',
}
_READINESS_REASONS = {
    'scoped-git-windows-build-unqualified': ('보호 Work에는 Windows 빌드 26300 이상이 필요합니다. '
                                             'Windows 업데이트를 확인한 뒤 다시 미리보세요.'),
    'scoped-git-mxc-capability-unproven': 'Windows의 MXC 보호 기능을 확인하지 못했습니다. 운영체제와 Colvia 설치를 확인한 뒤 다시 미리보세요.',
    'group-worker-claude-managed-policy-unverified': '회사 Claude 관리 정책을 확인했습니다. 관리자가 보호 Work의 사용 조건을 확인해야 합니다.',
    'scoped-git-claude-managed-unverified': '회사 Claude 관리 정책의 적용 상태를 확인하지 못했습니다. 관리 설정과 사용 범위를 확인해 주세요.',
    'scoped-git-codex-managed-policy-unconfirmed': '이 기기의 Codex 관리 설정을 확인했습니다. 관리자가 보호 Work의 사용 조건을 확인해야 합니다.',
}
_LOGIN_UNKNOWN = 'protected-tool-login-unconfirmed'
_GIT_BLOCKED = 'scoped-git-worktree-required'
GIT_ERRORS = frozenset(('git-prerequisite-required', 'managed-git-changed',
                         'git-registration-replacement-required', 'first-git-use-registration',
                         'qualified-git-required'))


class ConnectionReadinessRefused(RecordError):
    def __init__(self, code, readiness):
        super().__init__(code)
        self.readiness = readiness


def _profiles(home):
    platform = home.os_name, home.architecture
    if platform == ('windows', 'x64'):
        return (('codex', False), ('claude-code', False))
    if platform == ('windows', 'arm64'):
        return (('codex', False), ('codex', True), ('claude-code', False))
    if platform == ('macos', 'arm64'):
        return (('claude-code', True),)
    return (('codex', False), ('claude-code', False))


def _local_policy(home, agent):
    if home.os_name == 'windows':
        from .platforms.windows_scoped_git import _host_env

        environment = _host_env()
        if agent == 'claude-code':
            from .platforms.windows_group_workers import claude_managed_absent

            claude_managed_absent(environment)
        else:
            program_data = environment.get('PROGRAMDATA')
            require(program_data, 'scoped-git-codex-managed-policy-unconfirmed')
            directory = Path(program_data) / 'OpenAI' / 'Codex'
            for name in ('requirements.toml', 'managed_config.toml'):
                try:
                    (directory / name).lstat()
                except FileNotFoundError:
                    continue
                raise RecordError('scoped-git-codex-managed-policy-unconfirmed')
    elif agent == 'claude-code':
        from .platforms.darwin_managed_policy import _local_policy_presence

        require(_local_policy_presence() == (False, False), 'scoped-git-claude-managed-unverified')


def _windows_login(service, agent, images, program, directory, *, selected_codex=None):
    from .platforms.windows_process import run
    from .platforms.windows_protected_tool_sources import open_image
    from .platforms.windows_scoped_git import _agent_env, _host_env

    home = service._login_home()
    with ExitStack() as held:
        if selected_codex is not None:
            held.enter_context(service.hold_verified_codex(selected_codex))
        for image in images:
            held.enter_context(open_image(service.files, directory / image.path, image, service.key[1],
                                          service._verify_signature))
        if agent == 'codex':
            env = dict(_host_env(), CODEX_HOME=str(home))
            env['PATH'] = str(Path(env['SYSTEMROOT']) / 'System32')
            observed = run([str(program), 'login', 'status'], cwd=home, env=env, seconds=10, output_limit=16384)
            # The pinned CLI emits the status to stderr. No status body leaves this function.
            if observed.code == 0 and not observed.stdout.strip() and observed.stderr.strip() == b'Logged in using ChatGPT':
                return True
            if observed.code == 1 and not observed.stdout.strip() and observed.stderr.strip() == b'Not logged in':
                return False
        else:
            env = dict(_agent_env(), CLAUDE_CONFIG_DIR=str(home))
            observed = run([str(program), 'auth', 'status'], cwd=home, env=env, seconds=10, output_limit=32768)
            value = json.loads(observed.stdout)
            require(type(value) is dict and type(value.get('loggedIn')) is bool, _LOGIN_UNKNOWN)
            if observed.code in (0, 1) and value['loggedIn'] is False:
                return False
            require(observed.code == 0 and value.get('configDirectory') == str(home), _LOGIN_UNKNOWN)
            return value.get('authMethod') == 'claude.ai' and value.get('apiProvider') == 'firstParty'
    raise RecordError(_LOGIN_UNKNOWN)


def _dedicated_login(service, agent):
    from .platforms.observation_port import file_stamp

    service._release_catalog()
    require(service._home_ready(), _LOGIN_UNKNOWN)
    if agent == 'codex' and service.key[0] == 'windows':
        selected = service.current_verified_codex()
        require(selected is not None, _LOGIN_UNKNOWN)
        return _windows_login(service, agent, (), Path(selected['path']), None, selected_codex=selected)
    packages, installed = service._choices()
    require(not service._existing_agent_required() or installed is not None, _LOGIN_UNKNOWN)
    _, name, relative = next(role for role in service.supply.roles if role[0] == 'agent')
    package = next(item for item in packages if item.name == name)
    if installed is None:
        require(service._ready(package), _LOGIN_UNKNOWN)
    directory = installed or service._folder(package)
    program = directory / relative
    if service.key[0] == 'windows':
        return _windows_login(service, agent, package.images, program, directory)

    from .platforms.darwin_claude_pptx import environment
    from .platforms.darwin_claude_pptx_backend import claude_server_policy

    image = next(item for item in package.images if item.path == relative)
    before = file_stamp(program)
    service._verified_image(program, image)
    require(file_stamp(program) == before, _LOGIN_UNKNOWN)
    home = service._login_home()
    env = dict(environment(home), CLAUDE_CONFIG_DIR=str(home))
    status, evidence = claude_server_policy(str(program), env, monotonic() + 11, home)
    require(file_stamp(program) == before, _LOGIN_UNKNOWN)
    if status == 'absent':
        return True
    local = evidence.get('status') or {}
    if local.get('logged_in') is False:
        return False
    require(not evidence.get('caches_before'), 'scoped-git-claude-managed-unverified')
    raise RecordError(_LOGIN_UNKNOWN)


def readiness_reason(code):
    return {'code':code, 'message':_READINESS_REASONS.get(code) or failure(code)}


def _unavailable(base, code):
    return dict(base, state='unavailable', reason=readiness_reason(code))


def _tools_summary(value):
    # Include only user-facing metrics and command names, never receipts, paths, or status bodies.
    keys = ('state', 'tools', 'download_bytes', 'local_copy_bytes', 'required_bytes', 'available_bytes',
            'recovery_command', 'prepare_command', 'login_command', 'required_members',
            'qualified_agent_version', 'standalone_install_reference', 'rg_verification_download_max_bytes')
    return {key:value[key] for key in keys if key in value}


def _profile_readiness(entry, agent, pseudonym):
    from .managed_scoped_git import qualified_profile
    from .protected_tools import ProtectedTools

    key = entry.home.os_name, entry.home.architecture, agent
    base = {'agent':agent, 'pseudonym':pseudonym}
    try:
        qualified_profile(key, pseudonym=pseudonym)
        _local_policy(entry.home, agent)
        service = ProtectedTools(entry, agent, pseudonym)
        preview = service.preview()
        value = dict(base, tools=_tools_summary(preview))
        if preview['state'] in ('download-required', 'local-setup-required', 'space-required'):
            if preview['state'] == 'space-required':
                code = 'protected-tool-space-required'
                value['reason'] = {'code':code, 'message':failure(code)}
            return dict(value, state='setup-required', next_command=preview['prepare_command'])
        if preview['state'] == 'home-setup-required':
            return dict(value, state='login-required', login='home-required', next_command=preview['prepare_command'],
                        login_command=preview['login_command'])
        if preview['state'] == 'ready':
            if _dedicated_login(service, agent):
                return dict(value, state='ready', login='confirmed-locally', next_command='work preview')
            return dict(value, state='login-required', login='required', next_command=preview['login_command'])
        return _unavailable(value, preview.get('error', 'protected-tool-source-unavailable'))
    except (OSError, KeyError, ValueError) as error:
        code = error.code if isinstance(error, RecordError) else _LOGIN_UNKNOWN
        return _unavailable(base, code)


def preview_connection_readiness(entry, preview, git, *, git_error=None):
    from .git_registration import registration_readiness

    plan = preview['plan'] if preview is not None else {}
    initializing = plan.get('action') == 'first-connect-git'
    git_workspace = initializing or plan.get('topology', {}).get('kind') == 'git'
    info = registration_readiness(entry.home, git, code=git_error, connection_plan=plan if initializing else None)
    block = git_error or (None if git_workspace else _GIT_BLOCKED)
    if entry.home.os_name == 'windows':
        from .platforms.windows_architecture import require_windows_protection_build

        try:
            require_windows_protection_build()
        except RecordError as error:
            block = error.code
    profiles = [
        _unavailable({'agent':agent, 'pseudonym':pseudonym}, block)
        if block else _profile_readiness(entry, agent, pseudonym)
        for agent, pseudonym in _profiles(entry.home)
    ]
    return {'kind':'connection-readiness', 'os':entry.home.os_name, 'architecture':entry.home.architecture,
            'git':info, 'profiles':profiles}


def connection_readiness_lines(info):
    lines = ['보호 Work 준비 · ' + info['os'] + ' ' + info['architecture']]
    git = info['git']
    lines.append('Git · ' + git['message'])
    if previous := git.get('previous'):
        lines.append('등록한 Git · ' + display_path(previous['path']) + ' · ' + previous['version'] +
                     ' · SHA-256 ' + previous['sha256'])
    if observed := git.get('observed'):
        lines.append('현재 Git · ' + display_path(observed['path']) + ' · SHA-256 ' + observed['sha256'])
        if observed.get('version') is None:
            lines.append('변경된 실행 파일의 버전은 출처를 확인한 뒤 조회하세요.')
    if git.get('next_command'):
        lines.append(git['next_command'])
    for row in info['profiles']:
        agent = _AGENT_NAMES[row['agent']] + (' 가명 사본' if row['pseudonym'] else '')
        lines.append(agent + ' · ' + _STATES[row['state']])
        if 'reason' in row:
            lines.append(row['reason']['message'])
        if row['state'] == 'ready':
            lines.append('전용 로그인 확인됨. 시작 시 보호 조건을 다시 확인합니다.')
        if row.get('login') == 'home-required':
            lines.append('전용 홈을 준비한 뒤 터미널에서 공식 로그인을 확인하세요.')
        if 'login_command' in row:
            lines.append(row['login_command'])
        if row['state'] == 'login-required':
            lines.append('평소 에이전트 로그인은 유지됩니다.')
        tools = row.get('tools', {})
        if members := tools.get('required_members'):
            lines.append('공식 설치 구성품 · ' + ', '.join(members))
        if guide := tools.get('standalone_install_reference'):
            lines.append('공식 standalone 설치 안내 · ' + guide)
        if 'download_bytes' in tools:
            for key, label in (('download_bytes', '내려받을 크기'), ('local_copy_bytes', '복사할 크기'),
                               ('required_bytes', '필요한 공간'), ('available_bytes', '현재 여유 공간')):
                lines.append(f'{label} · {tools[key]:,}바이트')
        if maximum := tools.get('rg_verification_download_max_bytes'):
            lines.append(f'검색 도구 확인용 공식 ZIP · 최대 {maximum:,}바이트')
        if row.get('next_command'):
            lines.append(row['next_command'])
    return lines
