"""Connection preflight displays independently verified local conditions."""
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from colvia.codec import RecordError
from colvia.connect_readiness import (_dedicated_login, _profile_readiness, _windows_login,
                                      connection_readiness_lines, preview_connection_readiness)


class ConnectionReadinessTests(TestCase):
    def setUp(self):
        self.entry = SimpleNamespace(home=SimpleNamespace(os_name='windows', architecture='x64'))
        self.tools = dict(download_bytes=0, local_copy_bytes=0, required_bytes=0, available_bytes=100,
                          tools=[], recovery_command='manage protected-tools-preview codex',
                          prepare_command='manage protected-tools-prepare codex',
                          login_command='manage protected-tools-login codex')

    def preview(self, tool_state, *, auth=True, policy=None):
        with patch('colvia.managed_scoped_git.qualified_profile'), \
             patch('colvia.connect_readiness._local_policy', side_effect=policy), \
             patch('colvia.protected_tools.ProtectedTools') as product, \
             patch('colvia.connect_readiness._dedicated_login', return_value=auth) as login:
            product.return_value.preview.return_value = dict(self.tools, state=tool_state)
            result = _profile_readiness(self.entry, 'codex', False)
        self.assertEqual(int(tool_state == 'ready' and policy is None), login.call_count)
        product.return_value.prepare.assert_not_called()
        product.return_value.login.assert_not_called()
        return result

    def test_local_login_and_missing_home_have_distinct_readbacks(self):
        ready = self.preview('ready')
        self.assertEqual(('ready', 'confirmed-locally'), (ready['state'], ready['login']))
        missing = self.preview('ready', auth=False)
        self.assertEqual(('login-required', 'required'), (missing['state'], missing['login']))
        self.assertEqual(self.tools['login_command'], missing['next_command'])
        unset = self.preview('home-setup-required')
        self.assertEqual(('login-required', 'home-required'), (unset['state'], unset['login']))
        self.assertEqual(self.tools['recovery_command'], unset['next_command'])

    def test_first_use_starts_with_preview_and_preserves_the_selected_mode(self):
        for lang in ('ko', 'en'):
            for agent in ('claude-code', 'codex'):
                for copy in (False, True):
                    suffix = agent + (' --pseudonym' if copy else '')
                    preview = 'manage protected-tools-preview ' + suffix
                    login = 'manage protected-tools-login ' + suffix
                    tools = dict(self.tools, recovery_command=preview, login_command=login,
                                 prepare_command='manage protected-tools-prepare ' + suffix,
                                 receipt='private-receipt')
                    with self.subTest(lang=lang, agent=agent, copy=copy), \
                         patch('colvia.ui_language.language_status', return_value={'language':lang}), \
                         patch('colvia.managed_scoped_git.qualified_profile'), \
                         patch('colvia.connect_readiness._local_policy'), \
                         patch('colvia.protected_tools.setup_service') as service:
                        for state in ('home-setup-required', 'download-required', 'local-setup-required',
                                      'space-required'):
                            service.return_value.preview.return_value = dict(tools, state=state)
                            row = _profile_readiness(self.entry, agent, copy)
                            self.assertEqual(preview, row['next_command'])
                            info = dict(os='windows', architecture='x64', git=dict(message='ready'), profiles=[row])
                            lines = connection_readiness_lines(info)
                            self.assertIn(preview, lines)
                            help_text = '연결을 마친 뒤' if lang == 'ko' else 'After connecting'
                            self.assertTrue(any(help_text in line and r'.\colvia.cmd' in line
                                                for line in lines[:lines.index(preview)]))
                            self.assertNotIn('private-receipt', str(row))
                            self.assertNotIn('protected-tools-prepare', '\n'.join(lines))
                            if state == 'home-setup-required':
                                self.assertLess(lines.index(preview), lines.index(login))
                            else:
                                self.assertNotIn(login, lines)
                        service.return_value.prepare.assert_not_called()
                        service.return_value.login.assert_not_called()

    def test_public_mac_copy_stops_before_local_policy_or_login(self):
        self.entry.home.os_name, self.entry.home.architecture = 'macos', 'arm64'
        with (patch('colvia.connect_readiness._local_policy') as policy,
              patch('colvia.protected_tools.setup_service') as service):
            row = _profile_readiness(self.entry,'codex',True)
            self.assertEqual(row['state'],'unavailable')
            self.assertEqual(row['reason']['code'],'scoped-git-release-unqualified')
            self.assertNotIn('next_command',row)
            policy.assert_not_called()
            service.assert_not_called()

    @patch('colvia.managed_scoped_git.qualified_profile', return_value=('trial',{}))
    def test_trial_mac_codex_copy_setup_does_not_claim_a_verified_sign_in(self, _profile):
        self.entry.home.os_name, self.entry.home.architecture = 'macos', 'arm64'
        preview = 'manage protected-tools-preview codex --pseudonym'
        login = 'manage protected-tools-login codex --pseudonym'
        tools = dict(self.tools, authentication='dedicated-codex-login', recovery_command=preview,
                     login_command=login, prepare_command='manage protected-tools-prepare codex --pseudonym',
                     receipt='private-receipt')
        for lang, heading, claim in (
                ('ko', 'Codex · 가명 사본 · 도구 준비됨 · 로그인 미확인', '전용 로그인 확인됨'),
                ('en', 'Codex · Pseudonymous copy · Tools ready · Sign-in not checked', 'Dedicated sign-in verified')):
            for state, present in (('home-setup-required', False), ('ready', False), ('ready', True)):
                with (self.subTest(lang=lang, state=state, present=present),
                      patch('colvia.ui_language.ui_language', return_value=lang),
                      patch('colvia.protected_tools.setup_service') as service,
                      patch('colvia.connect_readiness._dedicated_login') as probe):
                    setup = service.return_value
                    setup.preview.return_value = dict(tools, state=state)
                    setup.login_present.return_value = present
                    row = _profile_readiness(self.entry, 'codex', True)
                    info = dict(os='macos', architecture='arm64', git=dict(message='OK'), profiles=[row])
                    lines = connection_readiness_lines(info)
                    text = '\n'.join(lines)
                    self.assertNotIn(claim, text)
                    self.assertNotIn('private-receipt', text)
                    self.assertNotIn('protected-tools-prepare', text)
                    self.assertNotIn('colvia.cmd', text)
                    if present:
                        self.assertEqual(('ready', 'not-checked'), (row['state'], row['login']))
                        self.assertIn(heading, lines)
                        self.assertIn('ChatGPT', text)
                        self.assertNotIn(login, lines)
                        self.assertIn('work preview', lines)
                    else:
                        self.assertLess(text.index('./colvia'), text.index(login))
                        if state == 'home-setup-required':
                            self.assertLess(lines.index(preview), lines.index(login))
                        else:
                            self.assertNotIn(preview, lines)
                    probe.assert_not_called()
                    setup.prepare.assert_not_called()
                    setup.login.assert_not_called()

    def test_space_and_policy_do_not_run_provider_status_or_change_preparation(self):
        space = self.preview('space-required')
        blocked = self.preview('ready', policy=RecordError('scoped-git-codex-managed-policy-unconfirmed'))
        self.assertEqual('setup-required', space['state'])
        self.assertEqual('unavailable', blocked['state'])
        self.assertEqual('scoped-git-codex-managed-policy-unconfirmed', blocked['reason']['code'])
        info = {'os':'windows', 'architecture':'x64', 'git':{'message':'Git ready'}, 'profiles':[space, blocked]}
        lines = connection_readiness_lines(info)
        self.assertIn('Codex · 일반 보호 Work · 추가 다운로드·공간 준비', lines)
        self.assertIn('Codex · 일반 보호 Work · 현재 환경에서 사용 불가', lines)
        self.assertTrue(any('Codex 관리 설정' in line and '관리자' in line for line in lines))

    def test_default_readiness_reports_official_install_without_probing_fixed_download(self):
        with patch('colvia.managed_scoped_git.qualified_profile'), patch('colvia.connect_readiness._local_policy'), \
             patch('colvia.protected_tools.ProtectedTools') as product:
            product.return_value = SimpleNamespace(preview=lambda: {
                'state':'agent-choice-required','error':'protected-tool-agent-choice-required',
                'required_members':['bin/codex.exe']})
            shown = _profile_readiness(self.entry, 'codex', False)
        self.assertEqual('unavailable',shown['state'])
        self.assertEqual(['bin/codex.exe'],shown['tools']['required_members'])
        self.assertNotIn('fixed_choice',shown)
        self.assertNotIn('next_command',shown)
        product.assert_called_once_with(self.entry,'codex',False)

    def test_windows_codex_login_checks_private_home_under_verified_handle(self):
        home = Path('C:/test-home')
        image = SimpleNamespace(path='bin/codex.exe')
        service = SimpleNamespace(files=object(), key=('windows', 'x64', 'codex'),
                                  _login_home=lambda:home, _verify_signature=object())
        held = []

        @contextmanager
        def open_image(*_):
            held.append(True)
            try:
                yield
            finally:
                held.pop()

        def status(argv, *, cwd, env, **_):
            self.assertEqual([str(home / image.path), 'login', 'status'], argv)
            self.assertEqual((home, str(home), [True]), (cwd, env['CODEX_HOME'], held))
            return SimpleNamespace(code=0, stdout=b'', stderr=b'Logged in using ChatGPT\n')

        with patch('colvia.platforms.windows_scoped_git._host_env', return_value={'SYSTEMROOT':'C:/Windows'}), \
             patch('colvia.platforms.windows_protected_tool_sources.open_image', side_effect=open_image), \
             patch('colvia.platforms.windows_process.run', side_effect=status):
            self.assertTrue(_windows_login(service, 'codex', (image,), home / image.path, home))
        self.assertEqual([], held)

    def test_shared_codex_login_observation_is_bound_to_one_preview_and_exact_image(self):
        from unittest.mock import Mock

        plan = {'plan': {'topology': {'kind': 'git'}}}
        ready = {**self.tools, 'state': 'ready'}
        image = {'path': 'C:/fixture/codex.exe', 'version': '0.175.0', 'sha256': 'a' * 64,
                 'rg_sha256': 'b' * 64, 'rg_size': 512}
        home_path = Path('C:/fixture/manager/codex-home')
        for architecture, changed, homes in (
            ('arm64', False, ['first', 'first', 'first']),
            ('x64', False, ['first', 'first', 'first']),
            ('x64', True, ['first', 'first', 'first', 'first']),
            ('x64', False, ['first', 'first', 'replaced', 'replaced']),
        ):
            with self.subTest(architecture=architecture, changed=changed, homes=homes):
                entry = SimpleNamespace(home=SimpleNamespace(os_name='windows', architecture=architecture))
                files = Mock()
                files.directory_identity.side_effect = [[identity] for identity in homes]
                regular = Mock(files=files, key=('windows', architecture, 'codex', False))
                pseudonym = Mock(files=files, key=('windows', architecture, 'codex', True))
                claude = Mock()
                claude.preview.return_value = dict(self.tools, state='home-setup-required')
                for service, selected in ((regular, image), (pseudonym, {**image, 'sha256': 'c' * 64} if changed else image)):
                    service.preview.return_value = ready
                    service._home_ready.return_value = True
                    service._login_home.return_value = home_path
                    service.current_verified_codex.return_value = selected
                needs_second_probe = changed or homes[0] != homes[-1]
                with (
                    patch('colvia.platforms.windows_architecture.require_windows_protection_build'),
                    patch('colvia.git_registration.registration_readiness', return_value={}),
                    patch('colvia.managed_scoped_git.qualified_profile') as profile,
                    patch('colvia.connect_readiness._local_policy') as policy,
                    patch('colvia.protected_tools.ProtectedTools', side_effect=[regular, pseudonym, claude]),
                    patch('colvia.connect_readiness._windows_login', side_effect=[True, False]) as login,
                ):
                    result = preview_connection_readiness(entry, plan, None)
                regular.current_verified_codex.assert_called_once_with()
                pseudonym.current_verified_codex.assert_called_once_with()
                self.assertEqual(3, profile.call_count)
                self.assertEqual(3, policy.call_count)
                self.assertEqual(2 if needs_second_probe else 1, login.call_count)
                self.assertEqual(['ready', 'login-required' if needs_second_probe else 'ready'],
                                 [r['state'] for r in result['profiles'][:2]])

        shared_files = Mock()
        shared_files.directory_identity.return_value = ['original']
        service = Mock(files=shared_files, key=('windows', 'x64', 'codex', False))
        service._home_ready.return_value = True
        service._login_home.return_value = home_path
        service.current_verified_codex.return_value = image
        service.preview.return_value = ready
        claude = Mock()
        claude.preview.return_value = dict(self.tools, state='home-setup-required')
        with (
            patch('colvia.platforms.windows_architecture.require_windows_protection_build'),
            patch('colvia.git_registration.registration_readiness', return_value={}),
            patch('colvia.managed_scoped_git.qualified_profile'),
            patch('colvia.connect_readiness._local_policy'),
            patch('colvia.protected_tools.ProtectedTools', side_effect=[service, service, claude] * 2),
            patch('colvia.connect_readiness._windows_login', return_value=True) as login,
        ):
            preview_connection_readiness(self.entry, plan, None)
            preview_connection_readiness(self.entry, plan, None)
        self.assertEqual(2, login.call_count)

    def test_two_claude_modes_share_only_one_exact_login_observation(self):
        from unittest.mock import Mock
        from colvia.release_protected_tools import SUPPLIES

        supply = SUPPLIES[('windows','x64','claude-code',False)]
        service = Mock(supply=supply, key=('windows','x64','claude-code',False))
        service._home_ready.return_value = True
        service._choices.return_value = supply.packages, Path('installed')
        service._login_home.return_value = Path('dedicated')
        service.files.directory_identity.return_value = [7,8]
        cache = {}
        def observe():
            return _dedicated_login(service, 'claude-code', login_observations=cache)
        with (patch('colvia.platforms.observation_port.file_stamp',return_value='one') as stamp,
              patch('colvia.connect_readiness._windows_login',side_effect=[True,False,True,False]) as status):
            self.assertTrue(observe())
            service.key = (*service.key[:3], True)
            self.assertTrue(observe())
            status.assert_called_once()
            stamp.return_value = 'two'
            self.assertFalse(observe())
            service.files.directory_identity.return_value = [7,9]
            self.assertTrue(observe())
            cache.clear()
            self.assertFalse(observe())
            self.assertEqual(status.call_count,4)

    def test_mac_claude_login_checks_only_colvia_config(self):
        home = Path('/private/fixture/colvia/claude-home')
        directory = Path('/private/fixture/colvia/cache')
        image = SimpleNamespace(path='claude')
        package = SimpleNamespace(name='claude', images=(image,))
        service = SimpleNamespace(key=('macos','arm64','claude-code'),
            supply=SimpleNamespace(roles=(('agent','claude','claude'),)),
            _login_home=lambda:home, _release_catalog=lambda:None, _home_ready=lambda:True,
            _existing_agent_required=lambda:False, _choices=lambda:((package,),None),
            _ready=lambda _:True, _folder=lambda _:directory, _verified_image=lambda *args:None)

        def status(agent, env, _deadline, cwd):
            self.assertEqual((str(directory/'claude'), str(home), home), (agent, env['CLAUDE_CONFIG_DIR'], cwd))
            return 'absent', {'status': {'logged_in': True}}

        with (
            patch('colvia.platforms.observation_port.file_stamp', return_value='same'),
            patch('colvia.platforms.darwin_claude_pptx.environment', return_value={'HOME':'/ordinary'}),
            patch('colvia.platforms.darwin_claude_pptx_backend.claude_server_policy', side_effect=status),
        ):
            self.assertTrue(_dedicated_login(service, 'claude-code'))

    def test_windows_build_refusal_precedes_git_and_agent_checks(self):
        host = 'colvia.platforms.windows_architecture.sys'
        with (
            patch(host, SimpleNamespace(platform='win32', getwindowsversion=lambda: SimpleNamespace(build=26200))),
            patch('colvia.git_registration.registration_readiness', return_value={'message':'Git 확인 필요'}),
            patch('colvia.connect_readiness._profile_readiness') as agent,
        ):
            status = preview_connection_readiness(self.entry, None, None, git_error='managed-git-changed')
        agent.assert_not_called()
        self.assertEqual('Git 확인 필요', status['git']['message'])
        self.assertEqual([('codex', False), ('codex', True), ('claude-code', False), ('claude-code', True)],
                         [(row['agent'], row['pseudonym']) for row in status['profiles']])
        self.assertFalse(status['profiles'][-1]['supported'])
        for profile in status['profiles'][:-1]:
            self.assertEqual('unavailable', profile['state'])
            self.assertEqual('scoped-git-windows-build-unqualified', profile['reason']['code'])
            self.assertNotIn('next_command', profile)
        self.assertTrue(any('26300 이상' in line and 'Windows 업데이트' in line
                            for line in connection_readiness_lines(status)))

    def test_windows_minimum_reaches_existing_readiness(self):
        host = 'colvia.platforms.windows_architecture.sys'
        preview = {'plan':{'topology':{'kind':'git'}}}
        with (
            patch(host, SimpleNamespace(platform='win32', getwindowsversion=lambda: SimpleNamespace(build=26300))),
            patch('colvia.git_registration.registration_readiness', return_value={'message':'Git 확인'}),
            patch('colvia.connect_readiness._profile_readiness', return_value={'state':'ready'}) as agent,
        ):
            result = preview_connection_readiness(self.entry, preview, self.tools)
        self.assertEqual([('codex', False), ('codex', True), ('claude-code', False)],
                         [call.args[1:] for call in agent.call_args_list])
        self.assertEqual(['ready']*3 + ['unavailable'], [row['state'] for row in result['profiles']])

    def test_shows_both_modes_even_when_git_is_unavailable(self):
        for os_name, arch, supported in (
                ('windows', 'arm64', [True, True, True, False]),
                ('windows', 'x64', [True, True, True, False]),
                ('macos', 'arm64', [False, False, False, True])):
            self.entry.home.os_name, self.entry.home.architecture = os_name, arch
            with (self.subTest(os=os_name, arch=arch),
                  patch('colvia.platforms.windows_architecture.require_windows_protection_build'),
                  patch('colvia.git_registration.registration_readiness', return_value={}),
                  patch('colvia.connect_readiness._profile_readiness') as probe):
                info = preview_connection_readiness(self.entry, {'plan': {'topology': {'kind': 'plain'}}}, None)
                probe.assert_not_called()
                self.assertEqual(supported, [row['supported'] for row in info['profiles']])
                for row, ok in zip(info['profiles'], supported):
                    self.assertEqual('unavailable', row['state'])
                    self.assertEqual('scoped-git-worktree-required' if ok else 'scoped-git-release-unqualified',
                                     row['reason']['code'])
                    self.assertNotIn('next_command', row)
                for lang, modes, label in (
                        ('ko', ('일반 보호 Work', '가명 사본'), '이 버전에서 지원하지 않음'),
                        ('en', ('Standard protected Work', 'Pseudonymous copy'), 'Not supported in this release')):
                    with patch('colvia.ui_language.ui_language', return_value=lang):
                        lines = connection_readiness_lines(info)
                    for index, ok in enumerate(supported):
                        name = 'Codex' if index < 2 else 'Claude Code'
                        prefix = name + ' · ' + modes[index % 2] + ' · '
                        visible = [line for line in lines if line.startswith(prefix)]
                        self.assertEqual(1, len(visible))
                        self.assertEqual(not ok, visible[0].endswith(label))

    def test_display_agrees_with_actual_release_admission_for_every_combination(self):
        from colvia.managed_scoped_git import qualified_profile

        self.entry.lease = SimpleNamespace(verified=SimpleNamespace(release='0.7.1'))
        for system, arch in (('windows','x64'), ('windows','arm64'), ('macos','arm64')):
            self.entry.home.os_name, self.entry.home.architecture = system, arch
            with (patch('colvia.managed_scoped_git.current_platform', return_value=(system, arch)),
                  patch('colvia.platforms.windows_architecture.native_windows_architecture', return_value=arch),
                  patch('colvia.platforms.windows_architecture.require_windows_protection_build'),
                  patch('colvia.git_registration.registration_readiness',return_value={})):
                # A plain folder prevents any provider login or local account read.
                info = preview_connection_readiness(self.entry, {'plan': {'topology': {'kind': 'plain'}}}, None)
                self.assertEqual(4, len(info['profiles']))
                for row in info['profiles']:
                    key = system, arch, row['agent']
                    with self.subTest(key=key, copy=row['pseudonym']):
                        try:
                            profile, _ = qualified_profile(key, pseudonym=row['pseudonym'])
                        except RecordError as error:
                            self.assertEqual('scoped-git-release-unqualified', error.code)
                            self.assertFalse(row['supported'])
                        else:
                            self.assertTrue(profile)
                            self.assertTrue(row['supported'])

    def test_windows_copy_requires_a_qualified_release_before_an_account_probe(self):
        for arch in ('x64', 'arm64'):
            self.entry.home.architecture = arch
            for version in ('0.7.0', '0.7.1', '0.7.2', '0.7.3', None):
                supported = version in ('0.7.1', '0.7.2')
                self.entry.lease = SimpleNamespace(verified=SimpleNamespace(release=version))
                with (self.subTest(architecture=arch, release=version),
                      patch('colvia.platforms.windows_architecture.require_windows_protection_build'),
                      patch('colvia.git_registration.registration_readiness', return_value={}),
                      patch('colvia.connect_readiness._profile_readiness', return_value={'state':'ready'}) as probe):
                    info = preview_connection_readiness(self.entry, {'plan':{'topology':{'kind':'git'}}}, None)
                    self.assertIs(info['profiles'][-1]['supported'], supported)
                    self.assertEqual(probe.call_count, 4 if supported else 3)
                    self.assertEqual(('claude-code', supported), probe.call_args.args[1:])

    def test_no_probe_for_missing_release_combinations(self):
        self.entry.home.os_name, self.entry.home.architecture = 'macos', 'arm64'
        with (patch('colvia.git_registration.registration_readiness', return_value={}),
              patch('colvia.connect_readiness._profile_readiness', return_value={'state':'ready'}) as probe):
            info = preview_connection_readiness(self.entry, {'plan': {'topology': {'kind': 'git'}}}, None)
        self.assertEqual([('claude-code', True)], [c.args[1:] for c in probe.call_args_list])
        self.assertEqual(['unavailable'] * 3 + ['ready'], [row['state'] for row in info['profiles']])


    def test_windows_os_refusal_is_visible_before_login(self):
        with (
            patch('colvia.managed_scoped_git.qualified_profile'),
            patch('colvia.connect_readiness._local_policy'),
            patch('colvia.protected_tools.ProtectedTools') as product,
            patch('colvia.connect_readiness._dedicated_login') as login,
        ):
            product.return_value.preview.return_value = dict(state='verification-required',
                error='scoped-git-windows-build-unqualified')
            status = _profile_readiness(self.entry, 'codex', False)
        self.assertEqual('unavailable', status['state'])
        self.assertEqual('scoped-git-windows-build-unqualified', status['reason']['code'])
        login.assert_not_called()
