"""Only verified, allowlisted Work facts may guide a local support draft."""

import json
import unittest

from colvia.work_support import report, render


def draft(language, state, stage, code, action, *, mode='protected', **extra):
    stopped = dict(stage=stage, first_failure=code, next_action=action, new_review='none')
    stopped.update(extra)
    return report(dict(state=state, interruption=stopped), language=language, mode=mode, channel='bug')


class WorkSupportGuidanceTests(unittest.TestCase):
    def test_same_work_instructions_survive_drafting_in_both_languages(self):
        changed = 'scoped-git-codex-runtime-changed'
        for state, stage, code, action, ko, en in (
            ('approval', 'start', 'protected-tool-codex-rg-verification-required',
             'prepare-codex-search', '검색 도구', 'search tool'),
            ('revision', 'start', changed, 'check-codex-and-start', '동반 파일', 'companion files'),
            ('session', 'seal', changed, 'check-records-and-submit', '다시 실행하지', 'Do not rerun'),
        ):
            for lang, text in (('ko', ko), ('en', en)):
                with self.subTest(language=lang, action=action):
                    value = draft(lang, state, stage, code, action)
                    self.assertEqual(value['kind'], 'work-support-draft')
                    self.assertEqual(value['schema_version'], 1)
                    self.assertEqual(value['diagnosis']['next_action'], action)
                    self.assertIn(text, value['next_step'])
                    self.assertIn(text, render(value))
                    self.assertIn(f'- next action · `{action}`', value['draft']['body'])
                    self.assertIn(code, value['draft']['body'])

    def test_conflicting_records_never_prompt_a_second_submission(self):
        for extra in ({'project_application': 'partial'}, {'project_application': 'applied'},
                      {'new_review': 'available'}, {'mode': 'ordinary'}):
            with self.subTest(extra=extra):
                value = draft('en', 'session', 'submit', 'scoped-git-codex-runtime-changed',
                              'check-records-and-submit', **extra)
                self.assertEqual(value['diagnosis']['next_action'], 'check-work-status')
                self.assertNotIn('submit', value['next_step'])

    def test_recorded_steps_have_exact_boundaries(self):
        for step in ('darwin-launch', 'darwin-attach', 'darwin-pre-release-observe', 'darwin-pre-release',
                     'darwin-active', 'darwin-active-observe', 'darwin-cleanup', 'claude-shutdown',
                     'claude-managed-policy', 'app-server-startup', 'native-startup-observation',
                     'native-startup-binding'):
            with self.subTest(step=step):
                value = draft('ko', 'abandoned', 'start', 'scoped-git-claude-startup-unproven',
                              'start-new-work', first_failure_step=step)
                self.assertEqual(value['diagnosis']['first_failure_step'], step)
                self.assertIn(step, value['draft']['body'])

    def test_sign_in_advice_does_not_replace_recovery(self):
        for language, prompt, recovery in (('ko', '로그인', '반영 상태'), ('en', 'sign in', 'recovery')):
            for code in ('scoped-git-claude-copy-login-expired', 'scoped-git-mac-claude-login-required',
                         'scoped-git-windows-claude-login-expired', 'scoped-git-claude-copy-login-required',
                         'scoped-git-codex-login-required'):
                with self.subTest(language=language, code=code):
                    value = draft(language, 'abandoned', 'start', code, 'start-new-work')
                    self.assertIn(prompt, value['next_step'].lower())
                    self.assertIn('Codex' if 'codex' in code else 'Claude', value['failure_summary'])
                    self.assertIn(value['failure_summary'], render(value))
                    partial = draft(language, 'effect', 'apply', code, 'inspect-application',
                                    project_application='partial')
                    self.assertIn(recovery, partial['next_step'])
                    self.assertNotIn(prompt, partial['next_step'].lower())

    def test_unverified_values_and_output_cannot_supply_a_cause_or_action(self):
        secret = 'unknown-private-fixture'
        for code, stage, state in ((secret, 'submit', 'session'),
                                   ('scoped-git-codex-runtime-changed', 'start', 'approval')):
            for lang, uncertainty in (('ko', '확인할 수 없'), ('en', 'unknown')):
                with self.subTest(language=lang, code=code):
                    value = draft(lang, state, stage, code, 'check-records-and-submit',
                                  first_failure_step='darwin-active-' + secret,
                                  last_passed_step=secret, stderr_categories=['file-access', secret],
                                  command=secret, action_command=secret, failure_summary=secret,
                                  title=secret, reason=secret, details=secret, cleanup_failure=secret)
                    self.assertNotIn(secret, render(value) + json.dumps(value))
                    self.assertEqual(value['diagnosis']['next_action'], 'check-work-status')
                    if code == secret:
                        self.assertIn(uncertainty, value['failure_summary'].lower())
                        self.assertNotIn('first_failure', value['diagnosis'])

    def test_normal_and_unavailable_views_do_not_claim_a_failure(self):
        for view in (None, {'state': 'review', 'revision': 1}):
            value = report(view, language='en', mode='ordinary', channel='security')
            self.assertNotIn('failure_summary', value)
            self.assertEqual(value['visibility'], 'private')
            self.assertNotIn('first failure', value['draft']['body'])
            legacy = dict(value)
            legacy.pop('schema_version', None)
            self.assertEqual(render(legacy), render(value))

    def test_ordinary_failure_summary_never_includes_paths_or_contents(self):
        for lang, words in (('ko', '승인 범위 밖'), ('en', 'outside')):
            value = draft(lang, 'active', 'submit', 'outside-scope-change', 'attribute-changes',
                          mode='ordinary', changes=['fixture.txt'], outside_scope=['private-file.txt'])
            self.assertIn(words, value['failure_summary'])
            self.assertNotIn('.txt', render(value) + json.dumps(value))
