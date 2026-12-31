"""Mac Claude startup guidance in command failures and later status views."""

from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from colvia.cli import work_error
from colvia.failure_guidance import MAC_CLAUDE_LOGIN_REQUIRED, specific
from colvia.presentation import human


WORK = 'mac-claude-test'
GROUP_MISMATCH = 'scoped-git-process-group-mismatch'
CLOSURE_UNPROVEN = 'scoped-git-session-closure-unproven'


def interruption(code, **values):
    return dict(dict(work=WORK, stage='start', action='start', work_state='start',
                     project_application='check-required', new_review='none', work_copy='unknown',
                     execution_status='unknown', next_action='check-work-status',
                     command='scoped-git view ' + WORK, first_failure=code,
                     first_failure_step='darwin-active', cleanup_failure=GROUP_MISMATCH), **values)


class MacClaudeGuidanceTests(unittest.TestCase):
    def test_cli_and_status_show_authentication_before_unconfirmed_shutdown(self):
        stopped = interruption(MAC_CLAUDE_LOGIN_REQUIRED,
                               first_failure_diagnostic={'frame_kind': 'system-api-retry', 'check_kind': 'retry-notice'})
        saved = deepcopy(stopped)
        args = SimpleNamespace(group='scoped-git', action='start', work=WORK,
                               scoped_service=SimpleNamespace(failure_status=Mock(return_value=stopped)))
        for language, cause, guard, login, cleanup, expired, restart in (
            ('ko', '인증을 거절했습니다', '에이전트에게 작업 상태', '로그인 안내가 나오면', '정리 실패', '만료', '새 Work를 시작'),
            ('en', 'rejected authentication', 'Ask your agent to check the Work status', 'Sign in yourself', 'Cleanup failed', 'expired', 'start a new Work'),
        ):
            with self.subTest(language=language), patch('colvia.ui_language.ui_language', return_value=language):
                value = {'error': GROUP_MISMATCH}
                work_error(args, value)
                self.assertEqual(value['interruption'], saved)
                self.assertEqual(value['error'], GROUP_MISMATCH)
                status = dict(kind='scoped-git-work', work=WORK, state='start', interruption=stopped)
                for display in (human(value), human(status)):
                    self.assertLess(display.index(cause), display.index(login))
                    self.assertLess(display.index(login), display.index(guard))
                    self.assertLess(display.index(guard), display.index(cleanup))
                    self.assertIn('같은 프로젝트' if language=='ko' else 'same project', display)
                    self.assertNotIn(expired, display)
                    self.assertNotIn(restart, display)
                    self.assertIn('scoped-git view ' + WORK, display)
                    self.assertIn('system-api-retry / retry-notice', display)

    def test_new_work_requires_an_independent_approval_after_early_authentication_failure(self):
        copy = dict(copy='unknown', masking='closed', local_restoration='unknown', v4_review='none')
        stopped = interruption(MAC_CLAUDE_LOGIN_REQUIRED, registered_reaped=True,
                               previous_review=None, pseudonym=copy, last_passed_step='claude-provider-initialized')
        for lang, guard, guidance, retry, restart in (
            ('ko', '이 Work의 종료를 확인하지 못했습니다. 이 Work를 다시 실행하지 마세요. '
                   '사본은 그대로 두고 에이전트에게 이 Work의 상태를 확인해 달라고 요청하세요.',
             '승인한 작업 지시를 보내기 전에 멈췄습니다. 상태 확인 후 에이전트에게 “Claude 로그인을 확인하고 같은 일을 새 Work로 진행해 줘”라고 요청하세요. '
             '사본과 작업 범위는 다시 확인하고 승인해야 합니다.',
             '같은 일을 새 Work로', 'Mac을 재시동'),
            ('en', 'Colvia could not confirm that this Work ended. Do not restart this Work. '
                   'Keep its copy and ask your agent to check this Work’s status.',
             'Colvia stopped before sending the approved task. After checking the status, ask your agent to check your Claude sign-in and start a new Work for the same task. '
             'You will need to review and approve the copy and scope again.',
             'new Work for the same task', 'restart your Mac'),
        ):
            with self.subTest(lang=lang), patch('colvia.ui_language.ui_language', return_value=lang):
                def render(**changes):
                    return human(dict(kind='scoped-git-work', work=WORK, state='start',
                                      interruption=dict(stopped, **changes)))
                args = SimpleNamespace(group='scoped-git', action='start', work=WORK,
                                       scoped_service=SimpleNamespace(failure_status=Mock(return_value=stopped)))
                value = {'error': GROUP_MISMATCH}
                work_error(args, value)
                for message in (human(value), render()):
                    self.assertIn(guard + '\n' + guidance, message)
                    self.assertNotIn(restart, message)
                    self.assertIn(stopped['command'], message)
                for delta in (dict(registered_reaped=False), dict(stage='edit'), dict(new_review='available'),
                              dict(last_passed_step=None), dict(last_passed_step='claude-goal-sent'),
                              dict(last_passed_step='claude-startup-read-verified'),
                              dict(last_passed_step='claude-terminal-verified'),
                              dict(previous_review=dict(revision=1,command='view')), dict(work_copy='edited'),
                              dict(first_failure_step='claude-turn'), dict(cleanup_failure=CLOSURE_UNPROVEN),
                              dict(pseudonym=dict(copy,copy='delivered')),dict(pseudonym=None), dict(pseudonym='unknown'),
                              dict(pseudonym=dict(copy,local_restoration='saved')),
                              dict(first_failure='scoped-git-claude-connection-failed')):
                    with self.subTest(delta=delta):
                        message = render(**delta)
                        self.assertNotIn(retry, message)
                        self.assertNotIn(restart, message)

    def test_mac_causes_remain_visible_with_unconfirmed_cleanup(self):
        cases = (
            ('scoped-git-claude-usage-limited', '사용량 한도', 'usage limit'),
            ('scoped-git-claude-connection-failed', '연결하지 못했거나', 'connection failed'),
            ('scoped-git-claude-read-boundary-unproven', '승인된 범위 안에서만', 'within the approved scope'),
        )
        for code, ko, en in cases:
            stopped = interruption(code, cleanup_failure=CLOSURE_UNPROVEN,
                                   next_action='start-new-work', action_command='scoped-git start ' + WORK)
            for language, cause, guard in (('ko', ko, '같은 요청을 다시 실행하지'),
                                           ('en', en, 'Do not repeat the same request')):
                with self.subTest(language=language, code=code), patch('colvia.ui_language.ui_language', return_value=language):
                    display = human(dict(kind='scoped-git-work', work=WORK, state='start', interruption=stopped))
                    self.assertLess(display.index(cause), display.index(guard))
                    self.assertIn(CLOSURE_UNPROVEN, display)
                    self.assertNotIn(stopped['action_command'], display)

    def test_unlaunched_mac_and_windows_keep_distinct_sign_in_guidance(self):
        stopped = interruption(MAC_CLAUDE_LOGIN_REQUIRED, first_failure_step='claude-managed-policy',
                               execution_status='not-launched', cleanup_failure=None, next_action='resolve-start')
        windows = interruption('scoped-git-claude-usage-limited', first_failure_step='windows-claude-startup',
                               cleanup_failure=CLOSURE_UNPROVEN)
        for language, check, login, refused, windows_closure in (
            ('ko', '로그인을 확인하지 못했습니다', '에이전트에게 로그인을 확인', '인증을 거절했습니다', '종료 여부를 확인할 수 없습니다'),
            ('en', 'could not verify the Claude Code sign-in', 'check your usual Claude Code sign-in', 'rejected authentication', 'could not verify shutdown'),
        ):
            with self.subTest(language=language), patch('colvia.ui_language.ui_language', return_value=language):
                display = human(dict(kind='scoped-git-work', work=WORK, state='start', interruption=stopped))
                self.assertLess(display.index(check), display.index(login))
                self.assertNotIn(refused, display)
                self.assertIn(windows_closure, specific(windows['first_failure'], stopped=windows))
