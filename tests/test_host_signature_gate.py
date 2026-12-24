"""A failed signature check or control must never admit a tool."""
import subprocess
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from colvia import git_source, protected_tools
from colvia.codec import RecordError
from colvia.presentation import failure


def result(status, error=b''):
    return SimpleNamespace(returncode=status, stderr=error)


class TrustDiagnosis(TestCase):
    def test_live_requirement_and_control(self):
        denied = result(1, b'image: CSSMERR_TP_NOT_TRUSTED\nIn architecture: arm64')
        bad = result(1, b'invalid signature')
        good = result(0)
        host = 'managed-git-host-trust-unavailable'
        unknown = 'managed-git-trust-unavailable'
        invalid = 'managed-git-signature-invalid'
        for replies, error in (
            ([good], None), ([bad], invalid),
            ([result(1, b'CSSMERR_TP_NOT_TRUSTED_fake')], invalid),
            ([result(1, b'invalid signature\nimage: CSSMERR_TP_NOT_TRUSTED')], invalid),
            ([result(-9, b'CSSMERR_TP_NOT_TRUSTED')], unknown),
            ([result(2, b'usage')], unknown),
            ([denied, good], invalid), ([denied, denied], host),
            ([denied, bad], unknown), ([denied, PermissionError()], unknown),
            ([denied, subprocess.TimeoutExpired('codesign', 5)], unknown),
            ([PermissionError()], unknown),
        ):
            with self.subTest(error=error, replies=replies), patch.object(
                    protected_tools, 'run', side_effect=replies) as verify:
                def check():
                    return git_source._signed_details(
                        protected_tools._mac_sign, '/test/git',
                        'anchor apple and identifier "com.apple.git"', diagnose_trust=True)
                if error is None:
                    check()
                else:
                    with self.assertRaises(RecordError) as e:
                        check()
                    self.assertEqual(error, e.exception.code)
                self.assertEqual(len(replies), verify.call_count)
                for call in verify.call_args_list:
                    self.assertEqual(['/usr/bin/codesign', '--verify', '--strict', '-R'], call.args[0][:4])
                    self.assertEqual({'PATH': '/usr/bin:/bin', 'LANG': 'C'}, call.kwargs['env'])
                if len(replies) > 1:
                    self.assertEqual(['=anchor apple', '/usr/bin/codesign'], verify.call_args.args[0][4:])

    def test_recheck_on_every_lookup_and_no_recursive_control(self):
        denied = result(1, b'CSSMERR_TP_NOT_TRUSTED')
        path = next(iter(git_source._APPLE_GIT))
        with patch.object(git_source, 'sys', SimpleNamespace(platform='darwin')), patch.object(
                protected_tools, 'run', side_effect=[denied, denied, result(0), denied, result(0)]) as verify, patch.object(
                git_source, 'inspect_executable', return_value=(path, 'stamp', 'hash')):
            def lookup():
                return git_source.observe_git_source(path, 'stamp', 'hash', strict=True)
            with self.assertRaisesRegex(RecordError, 'managed-git-host-trust-unavailable'):
                with lookup():
                    self.fail('denied Git reached caller')
            with lookup() as source:
                self.assertEqual(git_source._APPLE_GIT[path], source.provider)
            with self.assertRaisesRegex(RecordError, 'managed-git-signature-invalid'):
                with lookup():
                    self.fail('stale success or control admitted rejected Git')
            self.assertEqual(5, verify.call_count)

    def test_host_guidance_only_for_a_matching_control(self):
        from colvia.failure_guidance import specific
        for language, required in (
            ('ko', ('Mac', '조회', '한 번', '직접 승인', '변경 명령')),
            ('en', ('Mac', 'project status', 'explicitly approve', 'one retry', 'Never retry a write')),
        ):
            with patch('colvia.ui_language.ui_language', return_value=language):
                code = 'managed-git-host-trust-unavailable'
                self.assertIsNotNone(specific(code))
                for phrase in required:
                    self.assertIn(phrase, failure(code))
                for argument in ('--json project status', '--accepted', '--resume'):
                    self.assertIn(argument, failure(code))
                for error in ('managed-git-trust-unavailable', 'managed-git-signature-invalid',
                              'managed-git-provider-mismatch', 'managed-git-final-path-mismatch',
                              'protected-tool-host-trust-unavailable'):
                    self.assertIsNotNone(specific(error), error)
                    msg = failure(error).lower()
                    if error in ('managed-git-trust-unavailable', 'managed-git-signature-invalid'):
                        for word in ('permission', 'access', 'grant', '권한'):
                            self.assertNotIn(word, msg, error)
                    for invitation in ('approve one', 'one retry', 'one-time approval',
                                       'request access', 'grant permission', '한 번', '직접 승인'):
                        self.assertNotIn(invitation, msg, error)

    def test_status_exception_is_bounded_in_installed_guidance(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        folder = root / 'adapters' / 'foundation-work'
        for file in ('SKILL.md', 'recovery.md'):
            row, = (line for line in (folder / file).read_text(encoding='utf-8').splitlines()
                    if 'Mac status exception' in line or 'managed-git-host-trust-unavailable' in line)
            self.assertIn('guide work', row)
            self.assertIn('Never escalate except', row)
        work = (folder / 'work.md').read_text(encoding='utf-8')
        self.assertIn('Never grant persistent access', work)
        self.assertIn('Do not run separate verification commands', work)
        rule = work.split('Mac status exception.', 1)[1].split('No other error or operation qualifies.', 1)[0]
        self.assertEqual([line for line in rule.splitlines() if line.startswith('- ')],
                         ['- `--json project status`', '- `--json project status --accepted`',
                          '- `--json project status --resume`'])
        for phrase in ('managed-git-host-trust-unavailable', 'explicit approval', 'retry once',
                       'path, publisher and signature', 'partial result', 'even across turns'):
            self.assertIn(phrase, rule)
        for language, phrases in [('ko', ('한 번만', '배포처', '권한을 늘리거나')),
                                  ('en', ('one run', 'publisher', 'do not grant more access'))]:
            manual = (root / 'manual' / language / 'work.md').read_text(encoding='utf-8')
            for phrase in (*phrases, '--json project status', '--accepted', '--resume'):
                self.assertIn(phrase, manual)

    def test_windows_git_refusal_is_not_a_registration_request(self):
        from colvia.connect_readiness import GIT_ERRORS
        from colvia.git_registration import registration_readiness
        from colvia.platforms.windows_observation import Observer

        observer = Observer(files=SimpleNamespace(api=None))
        code = 'managed-git-final-path-mismatch'
        for error in ('windows-final-path-mismatch', 'windows-final-path-query-unavailable',
                      'windows-final-path-response-invalid', 'windows-reparse-or-changing-file'):
            expected = error.replace('windows-final-', 'managed-git-final-')
            with patch.object(observer, 'opened', side_effect=RecordError(error)):
                with self.assertRaises(RecordError) as exc:
                    with observer.opened_git_executable('git.exe'):
                        self.fail('unexpected executable')
                self.assertEqual(expected, exc.exception.code)
        self.assertIn(code, GIT_ERRORS)
        for language in ('ko', 'en'):
            with patch('colvia.ui_language.ui_language', return_value=language):
                result = registration_readiness(None, None, code=code)
                self.assertEqual('verification-required', result['state'])
                self.assertNotIn('next_command', result)
                self.assertIn('PowerShell', result['message'])
                self.assertEqual(failure(code), result['message'])

    def test_verification_refusals_outrank_planned_registration(self):
        from colvia.failure_guidance import GIT_VERIFICATION_FAILURES
        from colvia.git_registration import registration_readiness
        from colvia.connect_readiness import GIT_ERRORS
        from colvia.progress import FILE_ERRORS
        for code in GIT_VERIFICATION_FAILURES:
            self.assertIn(code, GIT_ERRORS)
            self.assertNotIn(code, FILE_ERRORS)  # never suppress a Git failure as a missing file
            result = registration_readiness(None, None, code=code,
                                            connection_plan={'registration': {'path': 'git'}})
            self.assertEqual(result['code'], code)
            self.assertEqual(result['state'], 'verification-required')
            self.assertTrue(result['message'])
            self.assertNotIn('next_command', result)

    def test_probe_failure_cannot_create_a_provider_receipt(self):
        denied = result(1, b'CSSMERR_TP_NOT_TRUSTED')
        path = next(iter(git_source._APPLE_GIT))
        with patch.object(git_source, 'sys', SimpleNamespace(platform='darwin')), patch.object(
                protected_tools, 'run', side_effect=[denied, denied]) as verify:
            with git_source.observe_git_source(path, 'stamp', 'hash', strict=False) as source:
                self.assertIsNone(source)
            self.assertEqual(2, verify.call_count)

    def test_control_is_only_diagnostic_for_other_mac_tools(self):
        denied = result(1, b'CSSMERR_TP_NOT_TRUSTED')
        for target, replies, reason in (
                ('/test/checker', [denied, denied], 'protected-tool-host-trust-unavailable'),
                ('/test/checker', [denied, result(0)], 'protected-tool-verification-failed'),
                ('/usr/bin/codesign', [denied], 'protected-tool-verification-failed')):
            with patch.object(protected_tools, 'run', side_effect=replies) as verify:
                with self.assertRaisesRegex(RecordError, reason):
                    protected_tools._mac_sign(target, 'anchor apple')
                self.assertEqual(len(replies), verify.call_count)
