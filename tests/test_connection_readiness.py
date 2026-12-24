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
                          tools=[], prepare_command='manage protected-tools-prepare codex',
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
        self.assertEqual(self.tools['prepare_command'], unset['next_command'])

    def test_space_and_policy_do_not_run_provider_status_or_change_preparation(self):
        space = self.preview('space-required')
        blocked = self.preview('ready', policy=RecordError('scoped-git-codex-managed-policy-unconfirmed'))
        self.assertEqual('setup-required', space['state'])
        self.assertEqual('unavailable', blocked['state'])
        self.assertEqual('scoped-git-codex-managed-policy-unconfirmed', blocked['reason']['code'])
        info = {'os':'windows', 'architecture':'x64', 'git':{'message':'Git ready'}, 'profiles':[space, blocked]}
        lines = connection_readiness_lines(info)
        self.assertIn('Codex · 추가 다운로드·공간 준비', lines)
        self.assertIn('Codex · 현재 환경에서 사용 불가', lines)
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
        self.assertEqual([('codex', False), ('codex', True), ('claude-code', False)],
                         [(row['agent'], row['pseudonym']) for row in status['profiles']])
        for profile in status['profiles']:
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
        self.assertEqual(['ready']*3, [row['state'] for row in result['profiles']])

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
