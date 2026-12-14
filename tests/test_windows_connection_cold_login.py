import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from colvia.codec import RecordError
from colvia.connect_readiness import _windows_login, _windows_login_status


class ColdSignInTests(TestCase):
    def test_both_read_only_status_probes_retry_under_same_verified_image(self):
        home = Path('C:/synthetic login home')
        program = home / 'agent.exe'
        image = SimpleNamespace(path=program.name)
        held = []

        @contextmanager
        def hold(*args):
            held.append(image)
            try:
                yield
            finally:
                held.pop()

        results = {
            'codex': ('login', 'CODEX_HOME', b'', b'Logged in using ChatGPT\n'),
            'claude-code': ('auth', 'CLAUDE_CONFIG_DIR', json.dumps(dict(
                loggedIn=True, configDirectory=str(home), authMethod='claude.ai',
                apiProvider='firstParty')).encode(), b''),
        }
        for agent, (action, home_key, stdout, stderr) in results.items():
            with self.subTest(agent=agent):
                observed = []
                def run(argv, *, cwd, env, seconds, output_limit):
                    self.assertEqual([str(program), action, 'status'], argv)
                    self.assertEqual((home, str(home), [image]), (cwd, env[home_key], held))
                    self.assertEqual(16384 if agent == 'codex' else 32768, output_limit)
                    observed.append(seconds)
                    if seconds == 10:
                        raise RecordError('process-timeout')
                    return SimpleNamespace(code=0, stdout=stdout, stderr=stderr)

                service = SimpleNamespace(files=object(), key=('windows', 'arm64', agent),
                                          _login_home=lambda:home, _verify_signature=object())
                with patch('colvia.platforms.windows_scoped_git._host_env',
                           return_value={'SYSTEMROOT':'C:/Windows'}), patch(
                           'colvia.platforms.windows_scoped_git._agent_env', return_value={}), patch(
                           'colvia.platforms.windows_protected_tool_sources.open_image', side_effect=hold), patch(
                           'colvia.platforms.windows_process.run', side_effect=run):
                    self.assertTrue(_windows_login(service, agent, (image,), program, home))
                self.assertEqual([10, 30], observed)
                self.assertEqual([], held)

    def test_second_timeout_reports_unconfirmed_without_attempting_login(self):
        with patch('colvia.platforms.windows_process.run', side_effect=RecordError('process-timeout')) as run:
            with self.assertRaisesRegex(RecordError, 'protected-tool-login-check-timeout'):
                _windows_login_status(['agent.exe', 'login', 'status'], cwd='.', env={}, output_limit=100)
        self.assertEqual([10, 30], [call.kwargs['seconds'] for call in run.call_args_list])

    def test_no_retry_on_cancellation_output_or_unproved_shutdown(self):
        for code in ('process-cancelled', 'windows-child-closure-unknown',
                     'windows-pipe-closure-unknown', 'process-output-limit'):
            with self.subTest(code=code), patch('colvia.platforms.windows_process.run',
                                                side_effect=RecordError(code)) as run:
                with self.assertRaisesRegex(RecordError, code):
                    _windows_login_status(['agent.exe', 'auth', 'status'], cwd='.', env={}, output_limit=100)
                run.assert_called_once()
