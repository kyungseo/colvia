"""A blocked optional receiver must leave the committed product flow available."""
from contextlib import contextmanager
import errno
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from colvia import auto_notice as auto
from colvia.codec import RecordError
from colvia.platforms.darwin_notices import DarwinNotices
from colvia.ui_language import set_ui_preference, ui_scope
import test_auto_notice as fixtures


@unittest.skipUnless(os.name == 'posix', 'Mac authorization boundary fixture')
class MacNoticeFirstRun(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.FirstConnection()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.case.seed()
        self.home = self.case.home
        self.port = DarwinNotices(self.home)
        self.case.receiver.return_value = self.port

    def test_os_spawn_refusal_keeps_connection_and_has_no_permission_prompt(self):
        blocked = self.case.case.base/'blocked-mac-receiver'
        blocked.write_bytes(b'synthetic receiver is never run')
        blocked.chmod(0o600)
        with ui_scope(self.home):
            set_ui_preference('en')
        with patch.object(self.port, 'verified', return_value=blocked) as verify:
            result = self.case.connect()
            resumed = self.case.case.call('connect-resume', 'add')
            self.assertEqual(verify.call_count, 1)
        self.assertEqual((result['state'], result['notice_setup']), ('connected', 'unconfirmed'))
        self.assertIn('permission to start its notification app', result['notice_hint'])
        self.assertIn('Show the current review', result['notice_hint'])
        self.assertIn('accept the revision you reviewed', result['notice_hint'])
        self.assertNotIn('System Settings', result['notice_hint'])
        self.assertEqual(resumed['state'], 'connected')
        self.assertNotIn('notice_setup', resumed)
        self.assertFalse(self.port.choice())
        self.assertEqual(auto.preference(self.home), 'requested')
        status = self.case.case.call('notice-mode')
        self.assertNotIn('System Settings', status['notice_hint'])

    def test_only_actual_permission_denial_points_to_notification_settings(self):
        with ui_scope(self.home):
            set_ui_preference('ko')
        with patch.object(self.port, 'command', return_value=SimpleNamespace(code=5)):
            result = self.case.connect()
        self.assertEqual(result['state'], 'connected')
        self.assertIn('시스템 설정의 알림에서 Colvia를 허용', result['notice_hint'])
        self.assertIn('현재 검토판 보여줘', result['notice_hint'])
        self.assertFalse(self.port.choice())

    def test_legacy_status_registration_denial_and_timeout_are_distinct(self):
        meanings = {
            1: 'notice-macos-authorization-unconfirmed',
            3: 'notice-macos-receiver-unavailable',
            4: 'notice-macos-registration-failed',
            5: 'notice-macos-permission-denied',
            6: 'notice-macos-authorization-timeout',
            -9: 'notice-macos-launch-failed',
        }
        for process_status, expected in meanings.items():
            with self.subTest(status=process_status), patch.object(
                    self.port, 'command', return_value=SimpleNamespace(code=process_status)):
                with self.assertRaises(RecordError) as error:
                    self.port.change(enable=True)
                self.assertEqual(error.exception.code, expected)
        with patch.object(self.port, 'command', side_effect=RecordError('process-timeout')):
            with self.assertRaisesRegex(RecordError, 'notice-macos-authorization-timeout'):
                self.port.change(enable=True)
        self.assertFalse(self.port.choice())
        self.assertEqual(auto.preference(self.home), 'auto')

    @contextmanager
    def late_result(self, results):
        event = 'd'*32
        with patch.object(self.port, 'verified', return_value=self.home.root/'synthetic'), \
             patch.object(self.port, 'runner', side_effect=results) as runner, ui_scope(self.home):
            set_ui_preference('en')
            first = self.case.connect()
            emit = lambda: self.port.emit_automatic(
                event, lease=None, before_post=lambda: auto.preference(self.home) == 'auto')
            yield first, emit, runner

    def test_late_approval_uses_actual_status_once_then_posts_without_prompt(self):
        def answer(code):
            return SimpleNamespace(code=code)
        with self.late_result(map(answer, [6, 7, 0, 0, 0])) as (first, emit, runner):
            self.assertEqual((first['state'], first['notice_setup']), ('connected','waiting'))
            self.assertIn('allow notifications later', first['notice_hint'])
            self.assertEqual(self.case.case.call('notice-mode')['notice_setup'], 'waiting')
            self.assertNotIn('notice_setup', self.case.case.call('connect-resume','add'))
            self.assertEqual(emit(), 'skipped')
            self.assertFalse(self.port.choice())
            self.assertEqual(emit(), 'emitted')
            self.assertTrue(self.port.choice())
            self.assertEqual(self.case.case.call('notice-mode'), {'mode':'auto'})
            self.assertEqual(emit(), 'emitted')
            self.assertEqual(
                [call.args[0][1] for call in runner.call_args_list],
                ['--authorize','--authorization-status','--authorization-status','--post','--post'])

    def test_outer_timeout_and_late_denial_do_not_request_again(self):
        with self.late_result(
                [RecordError('process-timeout'), SimpleNamespace(code=5)]) as (first, emit, runner):
            self.assertEqual(first['notice_setup'], 'waiting')
            self.assertEqual(emit(), 'skipped')
            self.assertFalse(self.port.choice())
            self.assertEqual(auto.preference(self.home), 'requested')
            self.assertNotIn('notice_setup', self.case.case.call('connect-resume','add'))
            self.assertEqual([call.args[0][1] for call in runner.call_args_list],
                             ['--authorize','--authorization-status'])

    def test_manual_off_during_status_query_wins_against_late_approval(self):
        def responses():
            yield SimpleNamespace(code=6)
            auto.configure(self.home,self.port,SimpleNamespace(command='notice-disable'))
            yield SimpleNamespace(code=0)
        with self.late_result(responses()) as (first, emit, runner):
            self.assertEqual(first['notice_setup'], 'waiting')
            self.assertEqual(emit(), 'skipped')
            self.assertFalse(self.port.choice())
            self.assertEqual(auto.preference(self.home), 'off')
            self.assertEqual([call.args[0][1] for call in runner.call_args_list],
                             ['--authorize','--authorization-status'])

    def test_receiver_error_during_pending_evidence_never_posts_or_claims_permission(self):
        with self.late_result(
                [SimpleNamespace(code=6), SimpleNamespace(code=3)]) as (first, emit, runner):
            self.assertEqual(first['notice_setup'], 'waiting')
            self.assertEqual(emit(), 'skipped')
            self.assertFalse(self.port.choice())
            self.assertEqual(self.case.case.call('notice-mode')['notice_setup'], 'waiting')
            self.assertEqual(runner.call_count, 2)


    def test_mac_registration_status_uses_presentable_channels_and_keeps_preferences(self):
        with self.home.files.exclusion(self.home.root/'management.lock'):
            self.port._write_choice(True)
        auto.set_mode(self.home, 'auto')
        originals = {name: (self.home.root/name).read_bytes()
                     for name in ('notice-choice.json','notice-mode.json')}
        with ui_scope(self.home):
            set_ui_preference('en')

        def settings(code, authorization, alert_setting, alert_style, center):
            raw = json.dumps(dict(version=1, authorization=authorization, alert_setting=alert_setting,
                                  alert_style=alert_style, notification_center_setting=center)).encode()
            return SimpleNamespace(code=code, stdout=raw)

        for response, state, display, hint in [
            (settings(0,'authorized','enabled','banner','enabled'), 'prepared', ('banner','enabled'),
             'Banners are configured'),
            (settings(0,'authorized','enabled','alert','disabled'), 'prepared', ('alert','disabled'),
             'Persistent alerts are configured'),
            (settings(0,'authorized','disabled','banner','enabled'), 'prepared', ('none','enabled'),
             'Notification Center display is enabled'),
            (settings(0,'authorized','enabled','none','disabled'), 'unavailable', ('none','disabled'),
             'Notification Center display is off'),
            (settings(0,'provisional','enabled','banner','enabled'), 'prepared', ('none','enabled'),
             'provisional permission'),
            (settings(5,'denied','enabled','banner','disabled'), 'unavailable', ('none','disabled'),
             'did not grant Colvia permission'),
            (SimpleNamespace(code=3), 'unavailable', None, 'could not verify the notification app'),
            (SimpleNamespace(code=0,stdout=b'not a native settings response'), 'unavailable', None,
             'could not confirm notification setup'),
            (PermissionError(errno.EPERM,'fixture path'), 'unavailable', None,
             'permission to start its notification app'),
        ]:
            with self.subTest(state=state, hint=hint), \
                 patch.object(self.port,'verified',return_value=self.home.root/'inert-app'), \
                 patch.object(self.port,'runner',side_effect=[response]) as runner:
                observed = self.case.case.call('notice-registration-status')
                self.assertEqual(observed['state'],state)
                self.assertIn(hint,observed['notice_hint'])
                self.assertNotIn('fixture path',observed['notice_hint'])
                self.assertEqual(observed['os_registration_observed'], display is not None)
                if display:
                    self.assertEqual((observed['notification_display']['popup'],
                                      observed['notification_display']['notification_center']),display)
                else:
                    self.assertNotIn('notification_display',observed)
                self.assertEqual(runner.call_count,1)
                self.assertEqual(runner.call_args.args[0][1:],['--notification-settings'])
                self.assertEqual(originals,{name:(self.home.root/name).read_bytes() for name in originals})


    def test_manual_enable_failure_retains_the_saved_mode(self):
        auto.set_mode(self.home, 'off')
        parameters = SimpleNamespace(command='notice-enable', mode='auto')
        denied = PermissionError(errno.EPERM, 'private path from runner')
        with patch.object(self.port, 'command', side_effect=denied):
            with self.assertRaises(RecordError) as failure:
                auto.configure(self.home, self.port, parameters)
        self.assertEqual(failure.exception.code, 'notice-macos-launch-denied')
        self.assertNotIn('private path', str(failure.exception))
        self.assertEqual(auto.preference(self.home), 'off')
        self.assertFalse(self.port.choice())


class WorkWithBlockedNotifier(unittest.TestCase):
    def test_ordinary_original_and_revised_review_survive_blocked_launch(self):
        case = fixtures.Alerts()
        case.setUp()
        self.addCleanup(case.doCleanups)
        auto.set_mode(case.home, 'auto')
        denied = PermissionError(errno.EACCES, 'synthetic OS refusal')
        with patch.object(case.port, 'emit', side_effect=denied) as emit:
            first = case.submit()
            self.assertEqual(first['state'], 'review')
            case.service.revise(operation='revise', work='report', receipt=first['receipt'],
                                statement='Adjust the approved report')
            revised_body = 'revised local review'
            (case.root/'report.md').write_text(revised_body)
            second = case.run_cli('ordinary','submit','report','--summary','Revised draft',
                                  '--passed','원본 보존::OK','--passed','집계 대조::OK')
            self.assertEqual(second['state'], 'review')
            self.assertNotEqual(second['receipt'], first['receipt'])
            case.run_cli('ordinary','view','report')
            earlier = case.run_cli('ordinary','content','report','report.md','--revision','1')
            current = case.run_cli('ordinary','content','report','report.md','--revision','2')
            self.assertEqual((earlier['revision'],current['revision']), (1,2))
            self.assertEqual(current['after']['text'], revised_body)
            self.assertNotEqual(earlier['after']['sha256'], current['after']['sha256'])
            self.assertEqual(emit.call_count, 2)
            review = case.run_cli('ordinary','review','report')
            self.assertEqual(review['revision'],2)
            refused = case.run_cli('ordinary','accept','report','--receipt',first['receipt'],
                                   '--statement','Accept only the reviewed revision',code=2)
            self.assertEqual(refused['error'],'stale-result-receipt')
            self.assertEqual(case.service.view('report')['state'],'review')
            accepted = case.run_cli('ordinary','accept','report','--receipt',review['receipt'],
                                    '--statement','Accept the reviewed revision 2')
            self.assertEqual(accepted['state'],'completed')
            exact = case.run_cli('ordinary','accepted','report')
            self.assertEqual(exact['revision'],2)
            self.assertEqual(case.run_cli('ordinary','content','report','report.md','--revision','2'),
                             current)
