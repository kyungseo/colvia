"""Real local records and fake OS delivery. No account, agent, or GUI required."""
import json
import os
from contextlib import closing, redirect_stdout
from hashlib import sha256
from io import StringIO
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from colvia import auto_notice as auto, cli, notice_dispatch
from colvia.codec import RecordError, canonical_bytes
from colvia.notice_routes import notice_presentation
from colvia.ui_language import ui_scope, set_ui_preference
import test_notice_origin as fixture
import test_scoped_git_candidate as protected
import test_grouped_acceptance as groups


class Port:
    receiver_identity = dict(id='test', version=1)

    def __init__(self):
        self.calls = []

    def check(self, identity):
        if identity != self.receiver_identity:
            raise RuntimeError()

    def emit(self, event):
        self.calls.append(event)
        return 'emitted'


class Alerts(unittest.TestCase):
    slot = fixture.ReturnTests.slot
    plan = fixture.ReturnTests.plan
    start = fixture.ReturnTests.start

    def setUp(self):
        fixture.ReturnTests.setUp(self)
        self.port = Port()
        self.enterContext(patch('colvia.notice_manager.receiver', return_value=self.port))
        self.start_dispatch = notice_dispatch.start
        self.dispatch = self.enterContext(patch.object(notice_dispatch, 'start', side_effect=notice_dispatch.deliver))

    def run_cli(self, *args, code=0):
        with redirect_stdout(StringIO()) as out:
            actual = cli.main(['--json','--root',str(self.root),*args],entry=self.entry)
        self.assertEqual(actual,code,out.getvalue()[:180])
        return json.loads(out.getvalue())

    def submit(self, *options):
        (self.root/'report.md').write_text('private draft')
        return self.run_cli(*options,'ordinary','submit','report','--summary','private summary',
                            '--passed','원본 보존::OK','--passed','집계 대조::OK')

    def test_submission_returns_while_device_delivery_is_pending(self):
        from threading import Event, Thread

        auto.set_mode(self.home, 'auto')
        pending = []
        entered, release = Event(), Event()
        statuses = []
        def queue(*args):
            pending.append(args)
            return 'queued'

        self.dispatch.side_effect = queue
        result = self.submit()
        self.assertEqual('review', result['state'])
        self.assertEqual(1, len(pending))
        self.assertEqual([], self.port.calls)
        entry, event, nonce = pending[0]
        with self.assertRaisesRegex(RecordError, 'notice-dispatch-invalid'):
            notice_dispatch.deliver(entry, event, '0'*32)

        def delayed(identifier):
            entered.set()
            if not release.wait(2):
                raise TimeoutError()
            self.port.calls.append(identifier)
            return 'emitted'

        with patch.object(self.port, 'emit', side_effect=delayed):
            worker = Thread(target=lambda: statuses.append(notice_dispatch.deliver(*pending[0])))
            worker.start()
            try:
                self.assertTrue(entered.wait(2))
                self.assertEqual('review', self.service.view('report')['state'])
                self.assertEqual('already-attempted', notice_dispatch.deliver(*pending[0]))
            finally:
                release.set()
                worker.join(2)
        self.assertEqual(['emitted'], statuses)
        self.assertEqual([event], self.port.calls)
        self.assertEqual('review', self.service.view('report')['state'])

    def test_disabled_pending_delivery_never_retries(self):
        auto.set_mode(self.home, 'auto')
        self.dispatch.side_effect = lambda *args: 'queued'
        self.submit()
        args = self.dispatch.call_args.args
        auto.set_mode(self.home, 'off')
        self.assertEqual('skipped', notice_dispatch.deliver(*args))
        auto.set_mode(self.home, 'auto')
        self.assertEqual('already-attempted', notice_dispatch.deliver(*args))
        self.assertEqual([], self.port.calls)
        self.assertEqual('review', self.service.view('report')['state'])

    def test_detached_dispatch_does_not_wait_or_inherit_credentials(self):
        import subprocess
        from pathlib import Path

        body = b'compiled native launcher'
        manifest = canonical_bytes(dict(inventory=[
            dict(path='native/colvia', mode='100755', size=len(body), sha256=sha256(body).hexdigest())
        ]))
        slot = SimpleNamespace(slot='one', manifest_sha256=sha256(manifest).hexdigest())
        files = SimpleNamespace(read=lambda path, limit: manifest if path.name=='manifest.json' else body)
        home = SimpleNamespace(os_name='macos', files=files, root=Path('/synthetic'),
                               slots=SimpleNamespace(root=Path('/synthetic/runtime')))
        entry = SimpleNamespace(home=home, lease=SimpleNamespace(verified=slot, check=lambda:None))
        with (
            patch.dict(os.environ, {'CODEX_THREAD_ID':fixture.FIRST,'PROVIDER_API_KEY':'synthetic-secret'}),
            patch('subprocess.Popen') as spawn,
        ):
            self.assertEqual('queued', self.start_dispatch(entry,'1'*32,'2'*32))
        call = spawn.call_args
        self.assertEqual(['/synthetic/runtime/slots/one/native/colvia','--management-root','/synthetic','manage',
                          'notice-auto-deliver','1'*32,'2'*32],call.args[0])
        self.assertTrue(call.kwargs['start_new_session'])
        self.assertEqual(subprocess.DEVNULL, call.kwargs['stdout'])
        self.assertNotIn('CODEX_THREAD_ID',call.kwargs['env'])
        self.assertNotIn('PROVIDER_API_KEY',call.kwargs['env'])
        self.assertEqual([],spawn.return_value.mock_calls)

    def test_legacy_or_requested(self):
        self.assertEqual(auto.preference(self.home),'requested')
        self.submit()
        self.assertEqual(self.port.calls, [])

    def test_ordinary_detail_hides_file_when_its_submitted_body_becomes_protected(self):
        auto.set_mode(self.home, 'auto')
        self.submit()
        event, = self.port.calls
        details = self.routes.details(event, self.entry)
        self.assertEqual(details['original']['files'], ['report.md'])

        authority = self.home.authority(self.store.project)
        owner = authority.root / 'pseudonym-work'
        self.home.files.create_directory(owner)
        raw = canonical_bytes({'source_sha256': sha256(b'private draft').hexdigest()})
        grant = owner / sha256(raw).hexdigest()
        self.home.files.create_directory(grant)
        self.home.files.create(grant / 'grant.json', raw)

        # The file has changed since notification, but the previous submission is immutable.
        (self.root / 'report.md').write_text('public replacement')
        details = self.routes.details(event, self.entry)
        self.assertTrue(details['workspace_connected'])
        self.assertEqual(details['original']['revision'], 1)
        self.assertNotIn('report.md', json.dumps(details))
        self.assertNotIn('private summary', json.dumps(details))
        self.assertEqual(notice_presentation(details['original'], details['current'], connected=True)['files'], [])

    def test_normalized_ordinary_detail_uses_the_sealed_body(self):
        auto.set_mode(self.home, 'auto')
        marker = 'SyntheticPrivateBodyMarker'
        body = f'# Private\n\n{marker}\n'.encode()
        alternate = b'\xef\xbb\xbf' + body.replace(b'\n', b'\r\n')
        (self.root/'report.md').write_bytes(alternate)
        self.run_cli('ordinary', 'submit', 'report', '--summary', marker,
                     '--passed', '원본 보존::OK', '--passed', '집계 대조::OK')
        event, = self.port.calls
        self.assertEqual(['report.md'], self.routes.details(event, self.entry)['original']['files'])
        authority = self.home.authority(self.store.project)
        owner = authority.root/'pseudonym-work'
        self.home.files.create_directory(owner)
        raw = canonical_bytes({'source_sha256': sha256(body).hexdigest()})
        grant = owner/sha256(raw).hexdigest()
        self.home.files.create_directory(grant)
        self.home.files.create(grant/'grant.json', raw)

        (self.root/'report.md').write_text('public replacement')
        details = self.routes.details(event, self.entry)['original']
        self.assertNotIn('report.md', details['files'])
        self.assertNotIn('summary', details)

        with patch('colvia.knowledge_longtext.LOCAL_TEXT_LIMIT', 1):
            details = self.routes.details(event, self.entry)['original']
        self.assertTrue(details['protection_unavailable'])
        self.assertNotIn('files', details)
        self.assertNotIn('summary', details)

    def test_submit_revise_click_and_old_revision(self):
        auto.set_mode(self.home,'auto')
        with patch.dict(os.environ,{'CODEX_THREAD_ID':fixture.FIRST,'CLAUDE_CODE_SESSION_ID':''}):
            first = self.submit('--notice-client','codex-app')
        self.assertEqual(len(self.port.calls),1)
        event, = self.port.calls
        raw = canonical_bytes(self.routes.read(event))
        for text in ['private', 'report.md', fixture.FIRST,str(self.root)]:
            self.assertNotIn(text.encode(),raw)
        original = self.routes.details(event,self.entry,original_only=True,route_digest=sha256(raw).hexdigest())
        self.assertEqual(original['revision'],1)
        self.assertNotIn('files', original)
        self.assertNotIn('summary', original)
        self.assertEqual(self.service.view('report')['state'],'review')
        self.assertEqual(self.routes.details(event,self.entry,chat_view=True)['chat']['session_id'],fixture.FIRST)
        args = SimpleNamespace(group='ordinary',action='submit',work='report')
        self.assertEqual(auto.after(self.entry,self.store,self.workspace,args,first),'already-attempted')
        self.service.revise(operation='revise',work='report',receipt=first['receipt'],statement='Please adjust')
        self.submit()
        self.assertEqual(len(self.port.calls),2)
        details = self.routes.details(event,self.entry)
        self.assertEqual((details['original']['revision'],details['current']['revision']),(1,2))
        self.assertFalse(details['click_accepts'])
        self.assertTrue(details['workspace_connected'])
        self.assertEqual(details['original']['summary'], 'private summary')
        self.assertEqual(details['original']['files'], ['report.md'])
        self.assertEqual(notice_presentation(details['original'], details['current'], connected=True)['files'],
                         ['report.md'])
        with patch('colvia.workspace.LocalWorkspace.verify', side_effect=RecordError('workspace-disconnected')):
            disconnected = self.routes.details(event, self.entry)
        self.assertFalse(disconnected['workspace_connected'])
        self.assertNotIn('summary', disconnected['original'])
        self.assertNotIn('files', disconnected['original'])
        with ui_scope(self.home):
            for language, text in [('ko','검토'), ('en','review')]:
                set_ui_preference(language)
                view=notice_presentation(original,details['current'],connected=True)
                self.assertIn(text,view['status'])
                self.assertIn('이전 판' if language == 'ko' else 'Earlier revision',view['status'])
        self.run_cli('ordinary','view','report')
        self.assertEqual(len(self.port.calls),2)

    def test_user_guidance_outside_scope_emits_review_with_separate_confirmation(self):
        auto.set_mode(self.home, 'auto')
        (self.root/'AGENTS.md').write_text('private user instruction')
        review = self.submit()
        item, = review['excluded_changes']['items']
        self.assertEqual((item['path'], item['attention']), ('AGENTS.md', 'instructions'))
        self.assertNotIn('private user instruction', str(review))
        event, = self.port.calls
        self.assertEqual(self.routes.details(event,self.entry)['original']['signal'], 'review')
        denied = self.run_cli('ordinary','accept','report','--receipt',review['receipt'],
                              '--statement','Accept','--confirm-excluded',code=2)
        self.assertEqual(denied['error'], 'confirm-excluded-instructions')

    def test_decision_and_interruption(self):
        auto.set_mode(self.home,'auto')
        self.assertEqual(self.run_cli('work','attention','report','--kind','ordinary')['notification'],'emitted')
        self.run_cli('work','attention','report','--kind','ordinary')
        self.assertEqual(len(self.port.calls),1)
        failed=self.run_cli('ordinary','submit','report','--summary','incomplete',code=2)
        self.assertIn('error',failed)
        self.assertEqual(len(self.port.calls),1)
        (self.root/'report.md').write_text('draft')
        (self.root/'AGENTS.md').write_text('<!-- colvia:managed:start -->\ndamaged instructions\n')
        result=self.run_cli('ordinary','submit','report','--summary','test',
                            '--passed','원본 보존::OK','--passed','집계 대조::OK',code=2)
        self.assertEqual(result['error'],'outside-scope-change')
        self.assertEqual(len(self.port.calls),2)
        self.assertEqual(self.routes.details(self.port.calls[-1],self.entry)['original']['signal'],'blocked')

    def test_failure_preserves_result_without_retry(self):
        auto.set_mode(self.home,'auto')
        with patch.object(self.port,'emit',side_effect=OSError('no acknowledgement')) as emit:
            result=self.submit()
            self.assertEqual(result['state'],'review')
            args=SimpleNamespace(group='ordinary',action='submit',work='report')
            self.assertEqual(auto.after(self.entry,self.store,self.workspace,args,result),'already-attempted')
            emit.assert_called_once()

    def test_disable_during_check_and_explicit_delivery(self):
        auto.set_mode(self.home,'auto')
        with patch.object(self.port,'check',side_effect=lambda ident:auto.set_mode(self.home,'requested')):
            self.submit()
        self.assertEqual(self.port.calls,[])
        auto.set_mode(self.home,'auto')
        for action in ('prepare','start','run','notify'):
            self.assertIsNone(auto.after(self.entry,self.store,self.workspace,
                                         SimpleNamespace(group='delivery',action=action),{'state':'review'}))
        self.assertEqual(self.port.calls,[])

    def test_bound_and_stale(self):
        auto.set_mode(self.home,'auto')
        with patch.object(self.port,'emit_bound',create=True,return_value='emitted') as bound:
            self.submit()
            (event,digest),_ = bound.call_args
        route=self.routes.read(event)
        self.assertEqual(digest,auto.fingerprint(route))
        with self.assertRaises(RecordError):
            self.routes.details(event,self.entry,route_digest='0'*64)
        with self.assertRaises(RecordError):
            auto.details(self.home,self.entry,self.store,dict(route,generation='stale'),original_only=False,chat_view=True)
        with self.assertRaises(RecordError):
            auto.validate(dict(route,session='not-a-route-field'))


    def test_duplicate_race_and_opaque_identifier(self):
        from concurrent.futures import ThreadPoolExecutor

        auto.set_mode(self.home,'auto')
        with patch.object(auto,'_publish',return_value='emitted') as capture:
            self.submit()
            route = capture.call_args.args[1]
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(auto._publish,self.entry,route,None) for _ in range(2)]
            self.assertEqual(sorted(f.result() for f in futures),['already-attempted','emitted'])
        event, = self.port.calls
        self.assertRegex(event, '^[0-9a-f]{32}$')
        path=self.routes.root/(event+'.json')
        path.write_bytes(canonical_bytes(dict(route,signal='blocked')))
        with self.assertRaises(RecordError):
            self.routes.read(event)

    def test_bad_mode_blocks_enable_before_registration_but_can_stop_delivery(self):
        path = self.home.root / auto.MODE_FILE
        self.home.files.create(path, b'{}')
        from unittest.mock import MagicMock
        port = MagicMock()
        port.change.return_value = {'state': 'disabled'}
        args = SimpleNamespace(command='notice-enable', mode='auto')
        with self.assertRaises(RecordError):
            auto.configure(self.home, port, args)
        port.change.assert_not_called()
        args.command = 'notice-disable'
        self.assertFalse(auto.configure(self.home, port, args)['mode_saved'])
        port.change.assert_called_once_with(enable=False)
        self.assertEqual(path.read_bytes(), b'{}')

    def test_disable_silences_automatic_delivery_before_native_change(self):
        auto.set_mode(self.home,'auto')
        def disable(*, enable):
            self.assertFalse(enable)
            self.assertEqual(auto.preference(self.home),'off')
            raise OSError('interrupted')
        with self.assertRaises(OSError):
            auto.configure(self.home, SimpleNamespace(change=disable), SimpleNamespace(command='notice-disable'))
        self.submit()
        self.assertEqual(self.port.calls,[])

    def test_settings_damage_does_not_fail_submission(self):
        auto.set_mode(self.home,'auto')
        (self.home.root/auto.MODE_FILE).write_bytes(b'{}')
        self.assertEqual(self.submit()['state'],'review')
        self.assertEqual(self.port.calls,[])

    def test_rejected_receipt_never_published_and_read_commands_stay_quiet(self):
        result=self.submit()
        auto.set_mode(self.home,'auto')
        for action in ('list','view','history','content','review','progress','plan','submit'):
            args=SimpleNamespace(group='ordinary',action=action,work='report')
            auto.after(self.entry,self.store,self.workspace,args,dict(result,receipt='wrong'))
        self.assertEqual(self.port.calls,[])

    def test_chat_view_v2_and_localized_detail(self):
        auto.set_mode(self.home,'auto')
        self.submit()
        event,=self.port.calls
        unbound=self.routes.details(event,self.entry,chat_view=True)
        self.assertIsNone(unbound['chat'])
        self.assertTrue(unbound['workspace_connected'])
        self.assertEqual(self.service.view('report')['state'],'review')


class ProtectedAlert(unittest.TestCase):
    def test_protected_submission(self):
        case=protected.ScopedGitTests('test_apply_reviewed_bytes_only_and_replay_without_duplicate')
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.addCleanup(case.tearDown)
        case.ready()
        result=case.cli('submit')
        with closing(case.authority.store()) as store:
            with patch.object(auto,'preference',return_value='auto'), patch.object(auto,'_publish',return_value='emitted') as publish:
                status=auto._send(SimpleNamespace(home=None),store,SimpleNamespace(workspace=case.workspace),'protected',
                                  case.work_name,'review',result,None)
                self.assertEqual(status,'emitted')
                route=publish.call_args.args[1]
                auto.validate(route)
                self.assertEqual(auto.details(None,None,store,route,original_only=True,chat_view=False)['revision'],1)
                self.assertNotIn('Owner edit',str(route))


class IntegratedAlert(groups.GroupFixture,unittest.TestCase):
    def test_combined_result_uses_only_explicit_original_client(self):
        self.results()
        result = self.group.check(operation=self.op(), group='pair')
        entry = SimpleNamespace(home=None)
        args = SimpleNamespace(group='group', action='check')
        with patch.object(auto, 'preference', return_value='auto'), \
                patch.object(auto, '_publish', return_value='emitted') as publish:
            self.assertEqual(auto.group_result(entry, self.store, self.destination, result), 'emitted')
            self.assertIsNone(publish.call_args.args[2])
            route = publish.call_args.args[1]
            for client in (None, 'codex-app', 'codex-cli', 'claude-desktop', 'claude-cli'):
                if client:
                    args.notice_client = client
                publish.reset_mock()
                self.assertEqual(auto.after(entry, self.store, self.destination, args, result), 'emitted')
                publish.assert_called_once_with(entry, route, client)
                self.assertEqual(auto.fingerprint(route), auto.fingerprint(publish.call_args.args[1]))

    def test_only_combined(self):
        self.results()
        value=self.group.check(operation=self.op(),group='pair')
        with patch.object(auto,'preference',return_value='auto'), patch.object(auto,'_publish',return_value='emitted') as publish:
            self.assertEqual(auto._send(SimpleNamespace(home=None),self.store,self.sources[0].workspace,'ordinary','member0','review',{},None),'skipped')
            self.assertEqual(auto.group_result(SimpleNamespace(home=None),self.store,self.destination,value),'emitted')
            publish.assert_called_once()
            self.assertEqual(auto.validate(publish.call_args.args[1]).kind,'group.review')


class GroupNoticeState(groups.GroupFixture, unittest.TestCase):
    def original_alert(self):
        value = self.results()
        with patch.object(auto, 'preference', return_value='auto'), \
             patch.object(auto, '_publish', return_value='emitted') as publish:
            self.assertEqual(auto.group_result(SimpleNamespace(home=None), self.store, self.destination, value), 'emitted')
            return publish.call_args.args[1]

    def inspect_alert(self, route, expected):
        before = self.store.root().ref
        entry = SimpleNamespace(observation_git=lambda: self.git)
        detail = auto.details(None, entry, self.store, route, original_only=False, chat_view=False)
        self.assertEqual(before, self.store.root().ref)
        self.assertEqual('review', detail['original']['state'])
        self.assertEqual(expected, detail['current']['state'])
        self.assertTrue(detail['workspace_connected'])
        self.assertFalse(detail['click_accepts'])
        for language, label in [('ko', {'pending':'반영', 'completed':'수락 완료', 'dissolved':'해제', 'checks-required':'다시 확인'}),
                                ('en', {'pending':'Applying', 'completed':'Accepted', 'dissolved':'Group dissolved', 'checks-required':'Needs checks'})]:
            with patch('colvia.ui_language.ui_language', return_value=language):
                view = notice_presentation(detail['original'], detail['current'], connected=True)
                self.assertIn(label[expected], view['status'])
                if expected != 'checks-required':
                    self.assertNotIn('Ready for review', view['status'])
        return detail

    def test_group_alert_tracks_pending_then_completed_without_changing_result(self):
        route = self.original_alert()
        review_receipt = self.group.view('pair')['receipt']

        def interrupt(stage):
            if stage == 'before-completion':
                raise RuntimeError('interrupt before terminal record')

        with self.assertRaisesRegex(RuntimeError, 'before terminal record'):
            self.execute(event=interrupt)
        self.inspect_alert(route, 'pending')
        self.assertEqual(self.execute(shown={'receipt': review_receipt})['state'], 'completed')
        self.inspect_alert(route, 'completed')
        self.assertEqual((self.root/'report.md').read_bytes(), b'backend\n')
        self.assertEqual((self.root/'web/index.html').read_bytes(), b'button\n')

    def test_group_alert_tracks_dissolved_group_even_when_name_is_reused(self):
        route = self.original_alert()
        shown = self.group.view('pair')
        self.group.dissolve(operation=self.op(), group='pair', receipt=shown['dissolve_receipt'], statement='Continue work separately')
        self.inspect_alert(route, 'dissolved')
        for index, path in enumerate(('report.md', 'web/index.html')):
            original = self.root/path
            member_file = self.paths[index]/path
            if original.exists():
                member_file.write_bytes(original.read_bytes())
            else:
                member_file.unlink()
            self.sources[index].plan(operation=self.op(), work='next-member'+str(index),
                                     title='Follow-on', goal='Keep working', scope=[path], checks=['local check'])
        self.group.create(operation=self.op(), group='pair', works=['next-member0', 'next-member1'],
                          checks=self.checks, acknowledgement='Use the existing local worktrees.')
        self.inspect_alert(route, 'dissolved')

    def test_group_alert_marks_stale_review_when_member_is_revised(self):
        route = self.original_alert()
        review = self.sources[0].review('member0')
        self.sources[0].revise(operation=self.op(), work='member0', receipt=review['receipt'], statement='Change the result')
        self.inspect_alert(route, 'checks-required')

    def test_failed_integration_check_emits_blocked_alert_and_keeps_sources(self):
        import sys

        self.checks[0]['argv'] = [sys.executable, '-B', '-c', 'raise SystemExit(1)']
        checked = self.results()
        self.assertEqual('checks-required', checked['state'])
        self.assertEqual('blocked', checked['checks'][0]['status'])
        with patch.object(auto, 'preference', return_value='auto'), \
             patch.object(auto, '_publish', return_value='emitted') as publish:
            self.assertEqual(auto.group_result(SimpleNamespace(home=None), self.store, self.destination, checked), 'emitted')
            route = publish.call_args.args[1]
        self.assertEqual('blocked', route['signal'])
        self.inspect_alert(route, 'checks-required')
        self.assertEqual(0, self.accepted())


class ExtraChecks(unittest.TestCase):
    def test_managed_review(self):
        import test_managed_projection as managed
        case = managed.ManagedProjectionTests('test_repeated_accept_uses_reviewed_bytes_and_only_one_effect')
        self.addCleanup(case.doCleanups)
        case.setUp()
        service = case.managed
        service.enable("enable", service.notice()["receipt"], "Convert this project")
        plan = service.plan("plan", "quote", "quote.csv", "schema.txt", "Quote", "Check total")
        approval = service.approve("approve", "quote", plan["receipt"], "One file")
        from pathlib import Path
        (Path(approval['edit_folder']) / 'quote.csv').write_bytes(b"name,amount\nalpha,31\n")
        value = service.submit("submit", "quote", "Checked total")
        with patch.object(auto,'preference',return_value='auto'), patch.object(auto,'_publish',return_value='emitted') as publish:
            self.assertEqual(auto._send(SimpleNamespace(home=None),case.store,service.ws,'managed','quote','review',value,None),'emitted')
            self.assertEqual(auto.validate(publish.call_args.args[1]).kind,'managed.submission')

    def test_preference_and_registration(self):
        import test_foundation_manager_entry as manager
        case=manager.ManagerEntryTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.addCleanup(case.tearDown)
        from unittest.mock import MagicMock
        port=MagicMock()
        port.change.return_value={'state':'enabled'}
        with patch('colvia.notice_manager.receiver',return_value=port):
            self.assertEqual(case.call('notice-mode')['mode'],'requested')
            self.assertEqual(case.call('notice-enable')['mode'],'requested')
            self.assertEqual(case.call('notice-enable','--mode','auto')['mode'],'auto')
            self.assertEqual(case.call('notice-enable')['mode'],'auto')
            self.assertEqual(case.call('notice-mode','requested')['mode'],'requested')
            self.assertEqual(case.call('notice-enable')['mode'],'requested')
            self.assertEqual(case.call('notice-mode','auto')['mode'],'auto')
            case.call('notice-disable')
            self.assertEqual(case.call('notice-mode')['mode'],'off')
            self.assertEqual(case.call('notice-enable')['mode'],'requested')

    def test_incomplete_checks_are_not_blocking_and_bad_commands_are_quiet(self):
        with patch.object(auto, '_send') as send:
            for stale, checks in [(True,[dict(status='failed')]),(False,[])]:
                auto.group_result(None,None,None,dict(state='checks-required',stale=stale,checks=checks,work_group='pair'))
            send.assert_not_called()
        args=SimpleNamespace(group='scoped-git',work='report')
        blocked=dict(error='scoped-git-start-failed',interruption=dict(work='report',work_state='abandoned'))
        self.assertTrue(auto._blocking(args,blocked))
        self.assertFalse(auto._blocking(args,dict(blocked,error='invalid-command-input')))
        self.assertFalse(auto._blocking(args,dict(blocked,interruption={})))


class FirstConnection(unittest.TestCase):
    def setUp(self):
        from test_foundation_manager_entry import ManagerEntryTests
        from colvia import notice_defaults
        self.defaults = notice_defaults
        self.case = case = ManagerEntryTests()
        case.setUp()
        self.addCleanup(case.tearDown)
        self.home = case.home
        self.path = case.home.root / auto.MODE_FILE
        self.receiver = self.enterContext(patch('colvia.notice_manager.receiver'))
        self.port = self.receiver.return_value
        self.port.change.return_value = dict(state='enabled')
        def register(*, enable, first_connection=False):
            if first_connection and enable:
                home = self.receiver.call_args.args[0]
                with home.files.exclusion(home.root / 'management.lock'):
                    self.defaults.registered(home)
            return self.port.change.return_value
        self.port.change.side_effect = register

    def seed(self):
        self.home.files.create(self.path, self.defaults.PENDING)

    def connected(self):
        return self.defaults.on_connection(self.home, dict(state='connected'))

    def connect(self):
        case = self.case
        case.entry_binary()
        root = case.base / 'new'
        root.mkdir()
        before = self.receiver.call_count
        preview = case.call('connect-preview',str(root),'--save-plan')
        self.assertEqual(self.receiver.call_count, before)
        plan = preview['plan_path']
        return case.call('connect','--plan',str(plan),'--receipt',preview['receipt'],
                         '--statement','Connect','--operation','add')

    def test_only_new_home_publishes_pending_without_receiver(self):
        from test_foundation_initial_home import InitialHomeTests
        setup = InitialHomeTests()
        setup.setUp()
        self.addCleanup(setup.tearDown)
        home, _, _ = setup.initialize()
        self.assertEqual((home.root / auto.MODE_FILE).read_bytes(),self.defaults.PENDING)
        self.assertEqual(auto.preference(home),'auto')
        self.receiver.assert_not_called()
        self.assertEqual(self.defaults.on_connection(home, {'state':'pending'}),{'state':'pending'})
        self.assertEqual(self.defaults.on_connection(home, {'state':'connected'})['notice_setup'],'prepared')
        self.port.change.assert_called_once_with(enable=True, first_connection=True)

    def test_connect_once_and_resume(self):
        self.seed()
        with ui_scope(self.home):
            set_ui_preference('ko')
        first = self.connect()
        self.assertEqual((first['state'],first['notice_setup']),('connected','prepared'))
        self.assertIn('알림이 방해되면, 언제든 ‘Colvia 알림 꺼줘’',first['notice_hint'])
        self.assertNotIn('notice_setup',self.case.call('connect-resume','add'))
        self.assertEqual(self.connected(),{'state':'connected'})
        self.port.change.assert_called_once_with(enable=True, first_connection=True)
        self.assertEqual(auto.preference(self.home),'auto')

    def test_interruption_before_setup_then_confirmed_resume(self):
        self.seed()
        with ui_scope(self.home):
            set_ui_preference('en')
        with patch.object(self.defaults, 'on_connection', side_effect=lambda home,result:result):
            self.connect()
        self.receiver.assert_not_called()
        result = self.case.call('connect-resume','add')
        self.assertIn('Turn off Colvia notifications', result['notice_hint'])
        self.port.change.assert_called_once_with(enable=True, first_connection=True)

    def test_upgrade_with_no_file_and_existing_modes(self):
        self.assertNotIn('notice_setup',self.connect())
        self.assertFalse(self.path.exists())
        for mode in ('requested','auto','off'):
            auto.set_mode(self.home,mode)
            before = self.path.read_bytes()
            self.assertNotIn('notice_setup',self.case.call('connect-resume','add'))
            self.assertEqual(self.path.read_bytes(),before)
        self.receiver.assert_not_called()

    def test_explicit_disable_before_first_connection(self):
        self.seed()
        self.port.change.return_value = dict(state='disabled')
        self.case.call('notice-disable')
        self.assertNotIn('notice_setup', self.connect())
        self.assertEqual(auto.preference(self.home),'off')
        self.port.change.assert_called_once_with(enable=False)

    def test_rejection_keeps_connection_no_reprompt_and_can_enable_later(self):
        self.seed()
        self.port.change.side_effect = RecordError('notice-authorization-unconfirmed')
        value = self.connect()
        self.assertEqual((value['state'],value['notice_setup']),('connected','unconfirmed'))
        self.assertNotIn('notice-authorization-unconfirmed',str(value))
        self.assertNotIn('notice_setup', self.case.call('connect-resume','add'))
        self.port.change.assert_called_once_with(enable=True, first_connection=True)
        self.assertEqual(auto.preference(self.home),'requested')
        self.port.change.side_effect = None
        self.assertEqual(self.case.call('notice-enable','--mode','auto')['mode'],'auto')

    def test_interrupt_after_claim_and_invalid_file(self):
        self.seed()
        self.port.change.side_effect = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.connected()
        self.assertEqual(self.path.read_bytes(),self.defaults.CLAIMED)
        self.assertEqual(self.defaults.preference_status(self.home)['notice_setup'],'unconfirmed')
        self.assertEqual(auto.preference(self.home),'requested')
        self.assertNotIn('notice_setup', self.connected())
        self.path.write_bytes(b'{}')
        self.assertNotIn('notice_setup', self.connected())
        self.assertEqual(self.path.read_bytes(),b'{}')
        self.port.change.assert_called_once_with(enable=True, first_connection=True)

    def test_no_prompt_with_saved_receiver_choice(self):
        self.seed()
        self.home.files.create(self.home.root/'notice-choice.json',canonical_bytes(dict(version=1,enabled=False)))
        self.assertNotIn('notice_setup',self.connected())
        self.assertEqual(auto.preference(self.home),'requested')
        self.assertEqual(self.defaults.preference_status(self.home),dict(mode='requested'))
        self.assertFalse(json.loads((self.home.root/'notice-choice.json').read_text())['enabled'])
        self.receiver.assert_not_called()

    def test_explicit_choice_during_authorization_wins(self):
        self.seed()
        def change(*, enable, first_connection):
            self.assertTrue(enable)
            self.assertNotIn('notice_setup', self.connected())
            auto.set_mode(self.home,'off')
            return dict(state='enabled')
        self.port.change.side_effect = change
        self.assertNotIn('notice_setup',self.connected())
        self.port.change.assert_called_once_with(enable=True, first_connection=True)
        self.assertEqual(auto.preference(self.home),'off')

    @unittest.skipUnless(os.name == 'posix', 'Darwin receiver with a simulated prompt')
    def test_disable_while_os_prompt_open(self):
        from colvia.platforms.darwin_notices import DarwinNotices
        port = DarwinNotices(self.home)
        self.receiver.return_value = port
        self.seed()
        def allow_after_disable(*args, **kwargs):
            auto.configure(self.home,port,SimpleNamespace(command='notice-disable'))
            return SimpleNamespace(code=0)
        with patch.object(port,'command',side_effect=allow_after_disable), patch.object(port,'verified'):
            result=self.connected()
        self.assertEqual(result['state'],'connected')
        self.assertEqual(auto.preference(self.home),'off')
        self.assertFalse(port.choice())

    def test_windows_disable_before_registration_keeps_registry_untouched(self):
        from test_foundation_windows_notices import WindowsNoticeTests
        case=WindowsNoticeTests()
        case.setUp()
        self.addCleanup(case.tearDown)
        port=case.port()
        self.receiver.return_value=port
        case.home.files.create(case.home.root / auto.MODE_FILE, self.defaults.PENDING)
        auto.set_mode(case.home,'off')
        with patch.object(case.home, 'os_name', 'windows'):
            result=self.defaults.on_connection(case.home,dict(state='connected'))
        self.assertEqual(result,dict(state='connected'))
        self.assertEqual(case.registry.writes,0)
        self.assertEqual(auto.preference(case.home),'off')

    def test_fresh_windows_registration_then_manual_off(self):
        from test_foundation_windows_notices import WindowsNoticeTests
        case=WindowsNoticeTests()
        case.setUp()
        self.addCleanup(case.tearDown)
        port=case.port()
        self.receiver.return_value=port
        case.home.files.create(case.home.root / auto.MODE_FILE, self.defaults.PENDING)
        self.enterContext(patch.object(case.home, 'os_name', 'windows'))
        port.change(enable=True)
        writes = case.registry.writes
        result=self.defaults.on_connection(case.home,dict(state='connected'))
        self.assertEqual(writes,case.registry.writes)
        self.assertEqual(result['notice_setup'],'prepared')
        self.assertEqual(auto.preference(case.home),'auto')
        writes=case.registry.writes
        self.assertGreater(writes,0)
        self.assertNotIn('notice_setup',self.defaults.on_connection(case.home,dict(state='connected')))
        self.assertEqual(writes,case.registry.writes)
        auto.configure(case.home,port,SimpleNamespace(command='notice-disable'))
        self.assertEqual(auto.preference(case.home),'off')
        self.assertEqual(writes,case.registry.writes)

    @unittest.skipUnless(os.name == 'posix', 'Simulated macOS authorization')
    def test_registration_interruption_keeps_user_recovery_available(self):
        from colvia.platforms.darwin_notices import DarwinNotices
        port = DarwinNotices(self.home)
        self.receiver.return_value=port
        self.seed()
        with patch.object(port,'command',return_value=SimpleNamespace(code=0)), patch.object(port,'verified'):
            with patch.object(self.defaults,'registered',side_effect=OSError()):
                self.assertEqual(self.connected()['notice_setup'],'unconfirmed')
            self.assertTrue(port.choice())
            self.assertEqual(auto.preference(self.home),'requested')
            self.assertNotIn('notice_setup', self.connected())
            self.assertIn('notice_hint', self.case.call('notice-mode'))
            self.assertEqual(self.case.call('notice-enable','--mode','auto')['mode'],'auto')
            self.assertNotIn('notice_hint', self.case.call('notice-mode'))
