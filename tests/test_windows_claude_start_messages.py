"""The startup reason must be useful on either Windows path."""
import unittest
from unittest.mock import patch

from colvia.presentation import failure, human_group_workers, protected_interruption_message


class WindowsStartupMessages(unittest.TestCase):
    def test_dedicated_copy_login_and_isolation_have_distinct_actions(self):
        for lang in ('ko', 'en'):
            with self.subTest(language=lang), patch('colvia.ui_language.language_status',
                                                    return_value={'language':lang}):
                command = r'.\colvia.cmd manage protected-tools-login claude-code --pseudonym'
                shown = failure('scoped-git-claude-copy-login-required')
                self.assertIn(command, shown)
                self.assertNotIn(command, failure('scoped-git-agent-login-required'))
                reasons = ('mxc-network','mxc-policy','mxc-stream','host-tool')
                messages = {failure('scoped-git-claude-'+reason+'-unproven') for reason in reasons}
                self.assertEqual(len(messages), len(reasons))
                for message in messages:
                    self.assertIn('Claude Code', message)
                    self.assertNotIn(command, message)

    def test_sign_in_completion_does_not_claim_the_preview_verified_login(self):
        from colvia.protected_tools import tool_setup_message

        for lang, when in (('ko','Work를 시작할 때'), ('en','when the Work starts')):
            with self.subTest(lang=lang), patch('colvia.ui_language.language_status', return_value={'language':lang}):
                self.assertIn(when, tool_setup_message({'state':'login-command-completed'}))

    def test_expired_login_points_to_the_affected_profile(self):
        stopped = dict(work='case', stage='start', work_state='abandoned', execution_status='closed',
                       project_application='not-applied', new_review='none', next_action='start-new-work')
        def render(reason):
            return protected_interruption_message(dict(stopped, first_failure='scoped-git-'+reason))

        command = r'.\colvia.cmd manage protected-tools-login claude-code'
        for lang, usual in (('ko','평소 Claude Code에서'), ('en','your usual Claude Code sign-in')):
            with self.subTest(lang=lang), patch('colvia.ui_language.language_status', return_value={'language':lang}):
                ordinary = render('windows-claude-login-expired')
                copy = render('claude-copy-login-expired')
                mac = render('mac-claude-login-required')
                self.assertIn(command, ordinary)
                self.assertNotIn('--pseudonym', ordinary)
                self.assertIn(command+' --pseudonym', copy)
                self.assertNotIn(usual, ordinary + copy)
                self.assertIn(usual, mac)
                self.assertNotIn(command, mac)

    def test_pseudonym_failures_have_separate_next_steps(self):
        for language, limit in (('ko','한도'), ('en','usage limit')):
            with self.subTest(language=language), patch('colvia.ui_language.language_status',
                                                        return_value={'language':language}):
                prefix = 'scoped-git-claude-'
                self.assertIn(limit, failure(prefix+'usage-limited'))
                self.assertIn('protected-tools-login claude-code --pseudonym', failure(prefix+'copy-login-expired'))
                for key in ('SSL_CERT_FILE', 'SSL_CERT_DIR', 'SSLKEYLOGFILE'):
                    self.assertIn(key, failure(prefix+'mxc-tls-environment'))

    def test_catalog_and_live_init_are_distinct(self):
        for language, catalog, skills, action in [('ko','실행 전에','스킬','권한은 그대로'),
                                                   ('en','before starting','skill','Keep permissions')]:
            with self.subTest(language=language), patch('colvia.ui_language.language_status',
                                                        return_value={'language':language}):
                prefix = 'scoped-git-windows-claude-'
                self.assertIn(catalog, failure(prefix+'catalog-duplicate'))
                for item in ('skills','plugins'):
                    missing = failure(prefix+'init-'+item+'-missing')
                    active = failure(prefix+'init-'+item+'-active')
                    self.assertNotEqual(missing, active)
                    for message in (missing, active):
                        self.assertNotIn(catalog, message)
                        self.assertIn(action, message)
                reason = prefix+'init-skills-missing'
                value = dict(group='g', workers={'a':dict(reason=reason)},
                             worker_outcomes={'a':dict(new_review=False, next_action='inspect-work')})
                rendered = human_group_workers(value)
                self.assertIn(reason, rendered)
                self.assertIn(skills, rendered)
                self.assertIn(action, rendered)

    def test_each_product_reason_survives_drafting_without_user_data(self):
        from colvia.platforms.claude_extensions import WINDOWS_CATALOG_ERRORS
        from colvia.platforms.windows_claude_events import INIT_ERRORS
        from colvia.work_support import report

        for language in ('ko', 'en'):
            with patch('colvia.ui_language.language_status', return_value={'language':language}):
                for code in WINDOWS_CATALOG_ERRORS | INIT_ERRORS:
                    with self.subTest(code=code, language=language):
                        message = failure(code)
                        self.assertIn('Claude Code', message)
                        self.assertNotIn('work report-draft', message)
                        stopped = dict(stage='start', first_failure=code, detail='private fixture')
                        draft = report(dict(state='abandoned', interruption=stopped),
                                       mode='protected', channel='bug', language=language)
                        self.assertEqual(draft['diagnosis']['first_failure'], code)
                        self.assertNotIn('private fixture', str(draft))
