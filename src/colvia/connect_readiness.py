"""Read-only protection preparation shown alongside the existing connection plan."""
import json
from contextlib import ExitStack
from pathlib import Path
from time import monotonic

from .ui_language import ui_text
from .failure_guidance import GIT_VERIFICATION_FAILURES
from .codec import RecordError, require
from .presentation import display_path, failure

_AGENT_NAMES = {'codex': 'Codex', 'claude-code': 'Claude Code'}
_STATES = {
    'ready': ('바로 사용 가능', 'Ready'),
    'login-required': ('전용 로그인 필요', 'Dedicated sign-in required'),
    'setup-required': ('추가 다운로드·공간 준비', 'Download or storage preparation required'),
    'unavailable': ('현재 환경에서 사용 불가', 'Unavailable on this device'),
}
_READINESS_REASONS = {
    'protected-tool-login-check-timeout': (
        '전용 로그인 상태 조회가 끝나지 않았습니다. 에이전트 업데이트나 보안 검사가 끝난 뒤 다시 미리보세요.',
        'The dedicated sign-in check did not finish. Preview again after the agent update or security scan completes.',
    ),
    'scoped-git-unsupported-target': (
        '선택한 파일 형식을 이 보호 Work 경로에서 처리할 수 없어 작업을 시작하지 않았습니다. 기존 계획과 선택한 대상 파일을 확인한 뒤 다시 미리보세요.',
        'This protected Work path cannot process the selected file type. No Work was started. Check the existing plan and selected targets, then preview again.',
    ),
    'scoped-git-invalid-check': (
        '검사 명령의 대상이 검사 입력과 일치하지 않습니다. 검사 입력과 명령을 확인한 뒤 다시 미리보세요.',
        'The check command does not match the check inputs. Check both and preview again.'),
    'scoped-git-unavailable-index': (
        'Git 인덱스를 확인하지 못했습니다. 진행 중인 Git 작업과 프로젝트 연결을 확인한 뒤 다시 미리보세요.',
        'Colvia could not verify the Git index. Check pending Git operations and the project connection, then preview again.'),
    'scoped-git-attribute-or-ignore-unsupported': (
        'Git 속성 또는 제외 규칙을 확인할 수 없거나 지원하지 않는 설정이 있습니다. 대상 경로와 규칙을 확인해 주세요.',
        'A Git attribute or ignore rule is unsupported or could not be verified. Check the target path and rules.'),
    'scoped-git-first-commit-required': (
        '현재 브랜치의 기준 커밋을 찾지 못했습니다. 기존 브랜치라면 참조를 확인하세요. 새 브랜치라면 첫 커밋에 넣을 파일을 확인하고 별도로 승인한 뒤 다시 미리보세요.',
        'No base commit was found. Check the ref for an existing branch. For a new branch, review the files for the first commit, approve it separately, then preview again.',
    ),
    'unmerged-index': (
        'Git에 해결하지 않은 충돌이 있습니다. 충돌을 해결한 뒤 작업을 다시 미리 보세요.',
        'Git has unresolved conflicts. Resolve them, then preview the Work again.'),
    'git-observation-unavailable': (
        'Git 상태를 확인할 수 없습니다. 저장소와 현재 브랜치를 확인한 뒤 같은 Work를 다시 미리보세요.',
        'Colvia could not verify the Git state. Check the repository and branch, then preview the same Work again.',
    ),
    'scoped-git-windows-build-unqualified': (
        '보호 Work에는 Windows 빌드 26300 이상이 필요합니다. Windows 업데이트를 확인한 뒤 다시 미리보세요.',
        'Protected Work requires Windows build 26300 or later. Check Windows Update, then preview again.'),
    'scoped-git-mxc-capability-unproven': (
        'Windows의 MXC 보호 기능을 확인하지 못했습니다. 운영체제와 Colvia 설치를 확인한 뒤 다시 미리보세요.',
        'Colvia could not verify Windows MXC protections. Check Windows and the Colvia installation, then preview again.'),
    'group-worker-claude-managed-policy-unverified': (
        '회사 Claude 관리 정책을 확인했습니다. 관리자가 보호 Work의 사용 조건을 확인해야 합니다.',
        'A managed Claude policy was found. Ask the administrator to verify that protected Work is allowed.'),
    'scoped-git-claude-managed-unverified': (
        '회사 Claude 관리 정책의 적용 상태를 확인하지 못했습니다. 관리 설정과 사용 범위를 확인해 주세요.',
        'Colvia could not verify the managed Claude policy. Check the settings and permitted scope.'),
    'scoped-git-codex-managed-policy-unconfirmed': (
        '이 기기의 Codex 관리 설정을 확인했습니다. 관리자가 보호 Work의 사용 조건을 확인해야 합니다.',
        'Managed Codex settings were found. Ask the administrator to verify that protected Work is allowed.'),
}
_LOGIN_UNKNOWN = 'protected-tool-login-unconfirmed'
_GIT_BLOCKED = 'scoped-git-worktree-required'
GIT_ERRORS = GIT_VERIFICATION_FAILURES | frozenset((
    'git-prerequisite-required', 'managed-git-changed', 'git-registration-replacement-required',
    'first-git-use-registration', 'qualified-git-required',
))


class ConnectionReadinessRefused(RecordError):
    def __init__(self, code, readiness):
        super().__init__(code)
        self.readiness = readiness


def _profiles(home):
    platform = home.os_name, home.architecture
    if platform in (('windows', 'x64'), ('windows', 'arm64')):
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


def _windows_login_status(argv, *, cwd, env, output_limit):
    from .platforms.windows_process import run

    try:
        return run(argv, cwd=cwd, env=env, seconds=10, output_limit=output_limit)
    except RecordError as error:
        if error.code != 'process-timeout':
            raise
    # Only a proved Job/pipe shutdown can surface process-timeout. Retry this
    # read-only probe once for a cold launch, while the same images are held.
    try:
        return run(argv, cwd=cwd, env=env, seconds=30, output_limit=output_limit)
    except RecordError as error:
        if error.code != 'process-timeout':
            raise
        raise RecordError('protected-tool-login-check-timeout') from None


def _windows_login(service, agent, images, program, directory, *, selected_codex=None):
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
            observed = _windows_login_status([str(program), 'login', 'status'], cwd=home, env=env, output_limit=16384)
            # The pinned CLI emits the status to stderr. No status body leaves this function.
            if observed.code == 0 and not observed.stdout.strip() and observed.stderr.strip() == b'Logged in using ChatGPT':
                return True
            if observed.code == 1 and not observed.stdout.strip() and observed.stderr.strip() == b'Not logged in':
                return False
        else:
            env = dict(_agent_env(), CLAUDE_CONFIG_DIR=str(home))
            observed = _windows_login_status([str(program), 'auth', 'status'], cwd=home, env=env, output_limit=32768)
            value = json.loads(observed.stdout)
            require(type(value) is dict and type(value.get('loggedIn')) is bool, _LOGIN_UNKNOWN)
            if observed.code in (0, 1) and value['loggedIn'] is False:
                return False
            require(observed.code == 0 and value.get('configDirectory') == str(home), _LOGIN_UNKNOWN)
            return value.get('authMethod') == 'claude.ai' and value.get('apiProvider') == 'firstParty'
    raise RecordError(_LOGIN_UNKNOWN)


def _dedicated_login(service, agent, *, codex_observations=None):
    from .platforms.observation_port import file_stamp

    service._release_catalog()
    require(service._home_ready(), _LOGIN_UNKNOWN)
    if agent == 'codex' and service.key[0] == 'windows':
        selected = service.current_verified_codex()
        require(selected is not None, _LOGIN_UNKNOWN)
        program = Path(selected['path'])
        if codex_observations is None:
            return _windows_login(service, agent, (), program, None, selected_codex=selected)
        # The two Windows Codex profiles report the same local account sign-in.
        # Each profile still verifies its release, tools and the selected image.
        home = service._login_home()
        home_id = tuple(service.files.directory_identity(home))
        key = (home, home_id, program, selected['sha256'], selected['version'],
               selected['rg_sha256'], selected['rg_size'])
        if key not in codex_observations:
            status = _windows_login(service, agent, (), program, None, selected_codex=selected)
            require(tuple(service.files.directory_identity(home)) == home_id, _LOGIN_UNKNOWN)
            codex_observations[key] = status
        return codex_observations[key]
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
    label = _READINESS_REASONS.get(code)
    return {'code':code, 'message':ui_text(*label) if label else failure(code)}


def _unavailable(base, code):
    return dict(base, state='unavailable', reason=readiness_reason(code))


def _tools_summary(value):
    # Include only user-facing metrics and command names, never receipts, paths, or status bodies.
    keys = ('state', 'tools', 'download_bytes', 'local_copy_bytes', 'required_bytes', 'available_bytes',
            'recovery_command', 'prepare_command', 'login_command', 'required_members',
            'qualified_agent_version', 'standalone_install_reference', 'rg_verification_download_max_bytes')
    return {key:value[key] for key in keys if key in value}


def _profile_readiness(entry, agent, pseudonym, *, codex_observations=None):
    from .managed_scoped_git import qualified_profile
    from .protected_tools import setup_service

    key = entry.home.os_name, entry.home.architecture, agent
    base = {'agent':agent, 'pseudonym':pseudonym}
    try:
        qualified_profile(key, pseudonym=pseudonym)
        _local_policy(entry.home, agent)
        service = setup_service(entry, agent, pseudonym)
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
            if preview.get('authentication') == 'existing-claude-login':
                return dict(value, state='ready', login='existing-claude-login', next_command='work preview')
            if _dedicated_login(service, agent, codex_observations=codex_observations):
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
    if not git_workspace and not git_error and git is None and plan.get('topology', {}).get('kind') == 'plain':
        info = dict(state='not-required', continuity='not-checked',
                    message=ui_text('일반 폴더 연결에는 Git이 필요하지 않습니다.',
                                    'You can connect this folder without Git.'))
    block = git_error or (None if git_workspace else _GIT_BLOCKED)
    if entry.home.os_name == 'windows':
        from .platforms.windows_architecture import require_windows_protection_build

        try:
            require_windows_protection_build()
        except RecordError as error:
            block = error.code
    codex_observations = {}
    profiles = [
        _unavailable({'agent':agent, 'pseudonym':pseudonym}, block)
        if block else _profile_readiness(entry, agent, pseudonym, codex_observations=codex_observations)
        for agent, pseudonym in _profiles(entry.home)
    ]
    return {'kind':'connection-readiness', 'os':entry.home.os_name, 'architecture':entry.home.architecture,
            'git':info, 'profiles':profiles}


def connection_readiness_lines(info):
    lines = [ui_text('보호 Work 준비 · ', 'Protected Work readiness · ') + info['os'] + ' ' + info['architecture']]
    git = info['git']
    lines.append('Git · ' + git['message'])
    if previous := git.get('previous'):
        lines.append(ui_text('등록한 Git · ', 'Registered Git · ') + display_path(previous['path']) + ' · ' + previous['version'] +
                     ' · SHA-256 ' + previous['sha256'])
    if observed := git.get('observed'):
        lines.append(ui_text('현재 Git · ', 'Current Git · ') + display_path(observed['path']) + ' · SHA-256 ' + observed['sha256'])
        if observed.get('version') is None:
            lines.append(ui_text('변경된 실행 파일의 버전은 출처를 확인한 뒤 조회하세요.', 'Verify the source of the changed executable before checking its version.'))
    if git.get('next_command'):
        lines.append(git['next_command'])
    for row in info['profiles']:
        agent = _AGENT_NAMES[row['agent']] + (ui_text(' 가명 사본', ' pseudonym copy') if row['pseudonym'] else '')
        lines.append(agent + ' · ' + ui_text(*_STATES[row['state']]))
        if 'reason' in row:
            lines.append(row['reason']['message'])
        if row.get('login') == 'existing-claude-login':
            lines.append(ui_text('평소 Claude Code 로그인을 사용합니다. 이 미리보기에서는 로그인 상태를 조회하지 않습니다.',
                                 'Colvia uses your regular Claude Code sign-in. This preview does not check the sign-in status.'))
        elif row['state'] == 'ready':
            lines.append(ui_text('전용 로그인 확인됨. 시작 시 보호 조건을 다시 확인합니다.', 'Dedicated sign-in verified. Colvia checks the protections again when the Work starts.'))
        if row.get('login') == 'home-required':
            lines.append(ui_text('전용 홈을 준비한 뒤 터미널에서 공식 로그인을 확인하세요.', 'Prepare the dedicated home, then verify the official sign-in from the terminal.'))
        if 'login_command' in row:
            lines.append(row['login_command'])
        if row['state'] == 'login-required':
            lines.append(ui_text('평소 에이전트 로그인은 유지됩니다.', 'Your regular agent sign-in is preserved.'))
        tools = row.get('tools', {})
        if members := tools.get('required_members'):
            lines.append(ui_text('공식 설치 구성품 · ', 'Official installation components · ') + ', '.join(members))
        if guide := tools.get('standalone_install_reference'):
            lines.append(ui_text('공식 standalone 설치 안내 · ', 'Official standalone installation guide · ') + guide)
        if 'download_bytes' in tools:
            for key, label in (('download_bytes', ui_text('내려받을 크기', 'Download size')), ('local_copy_bytes', ui_text('복사할 크기', 'Copy size')),
                               ('required_bytes', ui_text('필요한 공간', 'Space required')), ('available_bytes', ui_text('현재 여유 공간', 'Free space'))):
                lines.append(ui_text(f'{label} · {tools[key]:,}바이트', f'{label} · {tools[key]:,} bytes'))
        if maximum := tools.get('rg_verification_download_max_bytes'):
            lines.append(ui_text(f'검색 도구 확인용 공식 ZIP · 최대 {maximum:,}바이트', f'Official search tool verification ZIP · up to {maximum:,} bytes'))
        if row.get('next_command'):
            lines.append(row['next_command'])
    return lines
