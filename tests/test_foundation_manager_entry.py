import contextlib,hashlib,io,json,unittest
from pathlib import Path
from unittest.mock import patch
from colvia.codec import canonical_bytes,RecordError
from colvia.manager_entry import main,parser,run,finish,update_configuration
import test_foundation_managed_entry as managed_fixture

class ManagementOutputLanguageTests(unittest.TestCase):
    def test_reinstall_does_not_request_a_second_connection(self):
        root = Path.cwd()
        args = ['bootstrap-install-or-update', '--management-root', str(root),
                '--bootstrap-stage', str(root / 'stage'), '--bootstrap-manifest-sha256', '1' * 64]
        for language, first, resumed in (('ko', '연결해 주세요', '기존 폴더'),
                                         ('en', 'Connect the project', 'Resume work')):
            for state in ('installed', 'updated', 'unknown'):
                with (self.subTest(language=language, state=state),
                      patch('colvia.ui_language.ui_language', return_value=language),
                      patch('colvia.updates.installation.bootstrap', return_value={'state': state}),
                      contextlib.redirect_stdout(io.StringIO()) as output):
                    self.assertEqual(main(args), 0)
                    self.assertEqual(first in output.getvalue(), state == 'installed')
                    self.assertEqual(resumed in output.getvalue(), state == 'updated')
                    no_repeat = '다시 연결할 필요가 없습니다' if language == 'ko' else 'do not need to reconnect'
                    self.assertEqual(no_repeat in output.getvalue(), state == 'updated')

    def test_mac_reinstall_keeps_connected_projects_out_of_first_install_setup(self):
        args = ['bootstrap-install-or-update', '--management-root', 'home',
                '--bootstrap-stage', 'stage', '--bootstrap-manifest-sha256', '1' * 64,
                '--offer-agent-skills']
        with (patch('colvia.manager_entry.sys.platform', 'darwin'),
              patch('colvia.ui_language.ui_language', return_value='en'),
              patch('colvia.updates.installation.bootstrap',
                    return_value=dict(state='updated', records_preserved=True, settings_preserved=True)),
              patch('colvia.updates.bootstrap.offer_macos_agent_skills') as offer,
              contextlib.redirect_stdout(io.StringIO()) as output):
            self.assertEqual(main(args), 0)
            offer.assert_not_called()
            self.assertIn('do not need to reconnect', output.getvalue())
            self.assertNotIn('Connect the project', output.getvalue())


    def test_windows_bootstrap_terminal_proof_is_printed_only_on_return(self):
        from contextlib import redirect_stderr, redirect_stdout
        from io import StringIO
        from unittest.mock import patch
        from colvia.codec import RecordError
        from colvia.manager_entry import main

        token = '2' * 32
        root = Path.cwd()
        args = ['bootstrap-install-or-update', '--management-root', str(root),
                '--bootstrap-stage', str(root / 'stage'),
                '--bootstrap-manifest-sha256', '1' * 64, '--windows-result-token', token]
        proof = 'colvia-bootstrap-result:' + token
        with (patch('colvia.manager_entry.sys.platform', 'win32'),
              patch('colvia.ui_language.ui_language', return_value='en'),
              patch('colvia.presentation.ui_language', return_value='en')):
            for value, expected in (({'state': 'installed'}, 0), (RecordError('installation-cancelled'), 2)):
                with self.subTest(value=value), redirect_stdout(StringIO()) as out:
                    with patch('colvia.updates.installation.bootstrap', side_effect=[value]):
                        self.assertEqual(expected, main(args))
                    self.assertEqual(expected == 0, proof in out.getvalue().splitlines())
            def interrupted_after_output(*_, **__):
                print('Preparing the verified package')
                raise KeyboardInterrupt

            with redirect_stdout(StringIO()) as out, patch('colvia.updates.installation.bootstrap',
                                                           side_effect=interrupted_after_output):
                with self.assertRaises(KeyboardInterrupt):
                    main(args)
                self.assertEqual(['Preparing the verified package'], out.getvalue().splitlines())
                self.assertNotIn(proof, out.getvalue())
        with patch('colvia.manager_entry.sys.platform', 'darwin'), redirect_stderr(StringIO()):
            with self.assertRaises(SystemExit):
                main(args)

    def test_windows_maintenance_completion(self):
        token = 'c' * 32
        proof = 'colvia-bootstrap-result:' + token
        args = ['bootstrap-uninstall-restore', '--operation', 'op', '--receipt', 'a' * 64,
                '--management-root', 'home', '--bootstrap-stage', 'stage',
                '--bootstrap-manifest-sha256', 'b' * 64]
        option = ['--windows-result-token', token]
        reply = dict(state='removal-restored', operation='op', records_preserved=True)
        with (patch('colvia.manager_entry.sys.platform', 'win32'),
              patch('colvia.updates.installation.bootstrap') as run,
              patch('colvia.ui_language.ui_language', return_value='en'),
              patch('colvia.presentation.ui_language', return_value='en'),
              contextlib.redirect_stderr(io.StringIO())):
            for extra in (option + option, ['--windows-result-token', token.upper()]):
                with self.assertRaises(SystemExit):
                    main(args + extra)
            with patch('colvia.manager_entry.sys.platform', 'darwin'), self.assertRaises(SystemExit):
                main(args + option)
            run.assert_not_called()
            for extra in ([], option):
                run.return_value = reply
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(main(args + extra), 0)
                lines = out.getvalue().splitlines()
                self.assertEqual(json.loads(lines[0]), reply)
                self.assertEqual(lines[1:], [proof] if extra else [])
            with contextlib.redirect_stdout(io.StringIO()) as out:
                run.side_effect = RecordError('uninstall-transition-pending')
                self.assertEqual(main(args + option), 2)
                run.side_effect = KeyboardInterrupt()
                with self.assertRaises(KeyboardInterrupt):
                    main(args + option)
            self.assertNotIn(proof, out.getvalue())

    def test_windows_maintenance_tokens_cover_all_online_actions(self):
        token = 'd' * 32
        proof = 'colvia-bootstrap-result:' + token
        base = ['--management-root', 'home', '--bootstrap-stage', 'stage',
                '--bootstrap-manifest-sha256', 'e' * 64, '--windows-result-token', token]
        approved = ['--operation', 'trial', '--receipt', 'a' * 64]
        preview = approved[:2]
        removed = dict(state='removed', operation='trial', records_preserved=True)
        purged = dict(state='account-removed', excluded=[])
        cases = (
            ('uninstall-preview', preview, dict(state='uninstall-preview', operation='trial', receipt='a'*64)),
            ('uninstall', approved, removed),
            ('uninstall-resume', approved, removed),
            ('uninstall-restore', approved, dict(removed, state='removal-restored')),
            ('reinstall-resume', [], dict(state='updated', records_preserved=True)),
            ('purge-preview', preview, dict(state='purge-resume-required', receipt=None)),
            ('purge', approved, purged),
            ('purge-resume', approved, purged),
        )
        with (patch('colvia.manager_entry.sys.platform', 'win32'),
              patch('colvia.ui_language.ui_language', return_value='en'),
              patch('colvia.presentation.ui_language', return_value='en'),
              patch('colvia.updates.installation.bootstrap') as engine):
            for action, args, payload in cases:
                argv = ['bootstrap-' + action, *args, *base]
                with self.subTest(action=action), contextlib.redirect_stdout(io.StringIO()) as out:
                    engine.side_effect = [payload, RecordError('installation-unavailable'), KeyboardInterrupt()]
                    self.assertEqual(main(argv), 0)
                    self.assertEqual(engine.call_args.kwargs['maintenance'],
                                     (action, 'trial' if args else None, 'a' * 64 if args == approved else None))
                    self.assertEqual(out.getvalue().splitlines(), [json.dumps(payload, sort_keys=True), proof])
                    self.assertEqual(main(argv), 2)
                    with self.assertRaises(KeyboardInterrupt):
                        main(argv)
                    self.assertEqual(out.getvalue().splitlines().count(proof), 1)

    def render(self, argv, payload, language):
        from pathlib import PureWindowsPath
        from types import SimpleNamespace

        entry = SimpleNamespace(home=SimpleNamespace(os_name='windows', root=PureWindowsPath("C:/O'Brien/Colvia")))
        with (contextlib.redirect_stdout(io.StringIO()) as output,
              patch('colvia.ui_language.ui_language', return_value=language),
              patch('colvia.manager_entry.ui_scope', return_value=contextlib.nullcontext()),
              patch('colvia.manager_entry.run', return_value=payload,
                    side_effect=payload if isinstance(payload, Exception) else None)):
            code = main(argv, entry=entry)
        return code, output.getvalue()

    def test_cleanup_reports_in_both_languages_without_changing_json(self):
        payload = dict(state='release-cleanup-preview', archives=['old'], slots=['slot-1'],
                       logical_bytes=1024, receipt='example')
        for language, visible in [('en', 'Cleanup size: 1,024 bytes'), ('ko', '정리 대상 크기 1,024바이트')]:
            code, output = self.render(['update-cleanup-preview'], payload, language)
            self.assertEqual(code, 0)
            self.assertIn(visible, output)
            self.assertIn(r"& 'C:\O''Brien\Colvia\bin\colvia-manage.exe' '--management-root' 'C:\O''Brien\Colvia' 'update-cleanup' '--receipt' 'example'", output)
            if language == 'en':
                self.assertNotRegex(output, '[가-힣]')
            self.assertEqual(json.loads(self.render(['--json','update-cleanup-preview'], payload, language)[1]), payload)

    def test_resume_and_automatic_cleanup_use_the_installed_path(self):
        payload = dict(state='activated-unrecorded', receipt='receipt-id')
        _, output = self.render(['update-status','same-id'], payload, 'en')
        self.assertIn(r"& 'C:\O''Brien\Colvia\bin\colvia-manage.exe' '--management-root' 'C:\O''Brien\Colvia' 'update-resume' 'same-id' '--receipt' 'receipt-id'", output)
        error = RecordError('release-update-recovery-required')
        error.operation = 'previous-id'
        code, output = self.render(['update'], error, 'en')
        self.assertEqual(code, 2)
        self.assertIn("'--json' 'update-status' 'previous-id'", output)
        _, output = self.render(['update'], dict(state='current', cleanup=dict(
            state='release-cleanup-complete', logical_bytes=1024)), 'en')
        self.assertIn('1,024 bytes', output)
        self.assertNotRegex(output, '[가-힣]')

    def test_git_resume_preserves_actual_file_names(self):
        payload = dict(state='review', root=r'C:\project', receipt='proof', question='Resume this transition?',
                       changes_since_first_review=dict(working_files=True, examples=['사용자.md'],
                           git_fields=['index'], staged_count=1, staged_examples=['내용.md']))
        _, output = self.render(['git-transition-resume-preview','git-id'], payload, 'en')
        self.assertIn('Work files changed since first review: Yes', output)
        self.assertIn('Changed Git fields: index', output)
        self.assertIn('Currently staged paths: 1', output)
        self.assertIn('사용자.md', output)
        self.assertIn('내용.md', output)


class ManagerEntryTests(unittest.TestCase):
    slot=managed_fixture.ManagedEntryTests.slot
    setUp=managed_fixture.ManagedEntryTests.setUp
    tearDown=managed_fixture.ManagedEntryTests.tearDown
    def call(self,*args):
        prefix=['--management-root',str(self.home.root),'--runtime-slot','one','--runtime-manifest-sha256',self.one['manifest_sha256'],'--json']
        stream=io.StringIO()
        with patch('colvia.managed_entry.process_runtime',return_value=self.runtime),contextlib.redirect_stdout(stream):code=main(prefix+list(args))
        self.assertEqual(0,code,stream.getvalue());return json.loads(stream.getvalue())
    def entry_binary(self):
        (self.home.root/'bin').mkdir(mode=0o700);raw=b'synthetic entry; never executed'
        path=self.home.root/'bin/colvia';path.write_bytes(raw);path.chmod(0o700)
        (self.home.root/'entry.json').write_bytes(canonical_bytes(dict(version=1,sha256=hashlib.sha256(raw).hexdigest(),os='macos',architecture='arm64')))
    def test_status_requires_same_dedicated_runtime(self):
        result=self.call('status');self.assertEqual(1,result['projects']);self.assertEqual('ready',result['state'])
    def test_connect_and_detach_complete_distinct_steps_under_single_decision(self):
        self.entry_binary();root=self.base/'new';root.mkdir();(root/'AGENTS.md').write_bytes(b'User rules\n')
        preview=self.call('connect-preview',str(root),'--save-plan');plan=Path(preview['plan_path'])
        result=self.call('connect','--plan',str(plan),'--receipt',preview['receipt'],'--statement','적용','--operation','add')
        self.assertEqual('connected',result['state']);self.assertTrue((root/'.colvia-link.json').exists())
        from colvia.cli import read_locator
        self.assertFalse(plan.parent.exists())
        project=read_locator(root,None).project
        preview=self.call('detach-preview',project,str(root))
        result=self.call('detach',project,str(root),'--receipt',preview['receipt'],'--statement','해제','--operation','remove')
        self.assertEqual('detached',result['state']);self.assertEqual(b'User rules\n',(root/'AGENTS.md').read_bytes())
        self.assertFalse((root/'colvia').exists());self.assertFalse((root/'.colvia-link.json').exists())
        self.assertEqual('detached',self.call('detach-resume','remove')['state'])
        self.assertIn(project,self.home.projects())
    def test_bootstrap_resume_is_explicit_and_passes_only_fixed_inputs(self):
        stream=io.StringIO()
        with patch('colvia.updates.installation.bootstrap',return_value={'state':'installed'}) as resume,contextlib.redirect_stdout(stream):
            self.assertEqual(0,main(['bootstrap-resume-install','--management-root',str(self.home.root),
                '--bootstrap-stage',str(self.base/'verified-stage'),'--bootstrap-manifest-sha256','0'*64,'--operation','first']))
        resume.assert_called_once_with(self.home.root,self.base/'verified-stage','0'*64,resume_operation='first',repair_operation=None)

    def test_new_recovery_commands_pass_exact_bound_inputs(self):
        cases=[('bootstrap-quarantine-preview',['--operation','first'],{'quarantine_operation':'first','quarantine_receipt':None}),
            ('bootstrap-replace-install',['--operation','first','--receipt','c'*64],{'quarantine_operation':'first','quarantine_receipt':'c'*64}),
            ('bootstrap-install-status',[],{'inspect_initial':True}),('bootstrap-retry-install',['--operation','first'],{'retry_operation':'first'}),
            ('bootstrap-refresh-install',['--operation','first','--receipt','a'*64,'--renewal','fresh'],{'refresh_operation':'first','refresh_receipt':'a'*64,'renewal':'fresh'}),
            ('bootstrap-rollback',['--operation','update','--receipt','a'*64,'--rollback-receipt','b'*64],{'rollback_operation':'update','release_receipt':'a'*64,'rollback_receipt':'b'*64})]
        for command,extra,expected in cases:
            with patch('colvia.updates.installation.bootstrap',return_value={'state':'synthetic'}) as recovery,contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(0,main([command,'--management-root',str(self.home.root),'--bootstrap-stage',str(self.base/'stage'),
                    '--bootstrap-manifest-sha256','0'*64,*extra]))
            self.assertEqual({**expected,'resume_operation':None,'repair_operation':None},recovery.call_args.kwargs)

    def test_bootstrap_repair_resume_is_explicit(self):
        with patch('colvia.updates.installation.bootstrap',return_value={'state':'updated'}) as repair,contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(0,main(['bootstrap-resume-repair','--management-root',str(self.home.root),
                '--bootstrap-stage',str(self.base/'verified-stage'),'--bootstrap-manifest-sha256','0'*64,'--operation','repair']))
        self.assertTrue(repair.call_args.kwargs['repair_resume']);self.assertEqual('repair',repair.call_args.kwargs['repair_operation'])
    def test_failed_update_reports_operation_in_machine_output(self):
        prefix=['--management-root',str(self.home.root),'--runtime-slot','one','--runtime-manifest-sha256',self.one['manifest_sha256'],'--json']
        stream=io.StringIO()
        with patch('colvia.managed_entry.process_runtime',return_value=self.runtime),patch('colvia.manager_entry.run',side_effect=RecordError('synthetic-interruption')),contextlib.redirect_stdout(stream):
            self.assertEqual(2,main(prefix+['update']))
        result=json.loads(stream.getvalue());self.assertTrue(result['operation'].startswith('update-'));self.assertEqual('synthetic-interruption',result['error'])
    def test_bootstrap_repair_does_not_request_reconnection(self):
        stream=io.StringIO()
        with patch('colvia.updates.installation.bootstrap',return_value={'state':'updated'}) as repair,contextlib.redirect_stdout(stream):
            self.assertEqual(0,main(['bootstrap-repair-runtime','--management-root',str(self.home.root),
                '--bootstrap-stage',str(self.base/'verified-stage'),'--bootstrap-manifest-sha256','0'*64,'--operation','repair']))
        repair.assert_called_once_with(self.home.root,self.base/'verified-stage','0'*64,resume_operation=None,repair_operation='repair')
        self.assertIn('복구했습니다',stream.getvalue());self.assertNotIn('연결해',stream.getvalue())

    def test_failure_is_not_retried_by_step_loop(self):
        calls=[]
        def fail(operation):calls.append(operation);raise RecordError('synthetic-failure')
        with self.assertRaisesRegex(RecordError,'synthetic-failure'):finish(fail,'one')
        self.assertEqual(['one'],calls)
    def test_project_file_cannot_redirect_update_configuration(self):
        (self.root/'updates.json').write_text('{}')
        with self.assertRaises(FileNotFoundError):update_configuration(self.home)
        (self.home.root/'updates.json').write_bytes(canonical_bytes(dict(version=1,channel='preview',metadata_url='http://bad/',target_url='https://example.invalid/',target='release.zip')))
        with self.assertRaises(RecordError):update_configuration(self.home)

    def test_explicit_update_resume_reuses_receipt_without_preparing_download(self):
        from unittest.mock import MagicMock
        config=dict(channel='preview',metadata_url='https://example.invalid/meta/',target_url='https://example.invalid/targets/',target='release.zip')
        fetcher=MagicMock();release=MagicMock();release.resume.return_value=dict(state='updated')
        release._read.side_effect = FileNotFoundError()
        with patch('colvia.manager_entry.update_configuration',return_value=config),patch('colvia.manager_entry.https_fetcher',return_value=fetcher),patch('colvia.manager_entry.Trust'),patch('colvia.manager_entry.ReleaseUpdate',return_value=release):
            self.assertEqual('updated',self.call('update-resume','old-attempt','--receipt','exact-receipt')['state'])
        release.prepare.assert_not_called();release.resume.assert_called_once_with(operation='old-attempt',receipt='exact-receipt');fetcher.close.assert_called_once()

    def test_registration_followup_only_dispatches_for_the_current_windows_entry(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from colvia.manager_entry import parser, run

        op, receipt = 'update-' + '1'*32, 'a'*64
        args = parser(bound=True).parse_args(['--json','update-finish-registration',op,'--receipt',receipt])
        entry = SimpleNamespace(home=SimpleNamespace(os_name='windows'),
                                lease=SimpleNamespace(check=Mock(), selection={'selected': self.one}))
        with patch('colvia.updates.windows_package.finish_registration', return_value={'state':'skipped'}) as finish, \
                patch('colvia.manager_entry.https_fetcher') as fetch, patch('colvia.manager_entry.ReleaseUpdate') as updates:
            self.assertEqual(run(args,entry), {'state':'skipped'})
            entry.home.os_name = 'macos'
            with self.assertRaises(RecordError):
                run(args,entry)
            finish.assert_called_once_with(entry.home, op, receipt, self.one)
            fetch.assert_not_called()
            updates.assert_not_called()

    def test_release_cleanup_routes_without_network_and_requires_receipt(self):
        from unittest.mock import MagicMock

        service = MagicMock()
        service.preview.return_value = {'state': 'release-cleanup-preview', 'receipt': 'a'*64}
        service.apply.return_value = {'state': 'release-cleanup-complete'}
        with patch('colvia.updates.release_cleanup.ReleaseCleanup', return_value=service), \
                patch('colvia.manager_entry.https_fetcher') as fetch:
            self.assertEqual(self.call('update-cleanup-preview')['receipt'], 'a'*64)
            self.assertEqual(self.call('update-cleanup', '--receipt', 'a'*64)['state'],
                             'release-cleanup-complete')
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parser().parse_args(['update-cleanup'])
        service.preview.assert_called_once_with()
        service.apply.assert_called_once_with('a'*64)
        fetch.assert_not_called()

    def test_rollback_routing_does_not_open_trust_or_fetcher(self):
        from unittest.mock import MagicMock
        config=dict(channel='preview');release=MagicMock();release.rollback_preview.return_value=dict(state='rollback-review')
        with patch('colvia.manager_entry.update_configuration',return_value=config),patch('colvia.manager_entry.https_fetcher') as fetch,patch('colvia.manager_entry.Trust') as trust,patch('colvia.manager_entry.ReleaseUpdate',return_value=release):
            self.assertEqual('rollback-review',self.call('update-rollback-preview','operation','--receipt','receipt')['state'])
        fetch.assert_not_called();trust.assert_not_called()

    def test_receiver_source_and_explicit_registration_routing(self):
        from unittest.mock import MagicMock
        port=MagicMock();port.change.return_value=dict(state='enabled');port.identity.return_value=dict(app='synthetic.app',cls='{synthetic}')
        with patch('colvia.notice_manager.receiver',return_value=port):
            self.assertEqual('enabled',self.call('notice-enable')['state'])
            self.assertEqual('synthetic.app',self.call('--receiver-source',str(self.base/'retained.exe'),'notice-identity')['app'])
        port.change.assert_called_once_with(enable=True);port.identity.assert_called_once_with(self.base/'retained.exe')

    def test_os_failure_reports_numbers_without_private_exception_text(self):
        prefix=['--management-root',str(self.home.root),'--runtime-slot','one','--runtime-manifest-sha256',self.one['manifest_sha256'],'--json']
        error=OSError(22,'private path must not appear');error.winerror=87
        stream=io.StringIO()
        with patch('colvia.managed_entry.process_runtime',return_value=self.runtime),patch('colvia.manager_entry.run',side_effect=error),contextlib.redirect_stdout(stream):
            self.assertEqual(2,main(prefix+['status']))
        value=json.loads(stream.getvalue());self.assertEqual({'errno':22,'winerror':87},value['diagnostic'])
        self.assertNotIn('private path',stream.getvalue())

    def test_space_failure_reports_bytes_and_operation(self):
        from colvia.updates.space import SpaceError
        error=SpaceError('update-space-insufficient',self.base,'target-download',required=100,available=99)
        stream=io.StringIO()
        prefix=['--management-root',str(self.home.root),'--runtime-slot','one',
                '--runtime-manifest-sha256',self.one['manifest_sha256'],'--json']
        with patch('colvia.managed_entry.process_runtime',return_value=self.runtime), \
             patch('colvia.manager_entry.run',side_effect=error),contextlib.redirect_stdout(stream):
            self.assertEqual(2,main(prefix+['update','--operation','low-space']))
        result=json.loads(stream.getvalue())
        self.assertEqual('low-space',result['operation'])
        self.assertEqual('update-space-insufficient',result['error'])
        self.assertEqual({'phase':'target-download','volume':self.base.anchor,
                          'required_bytes':100,'available_bytes':99},result['diagnostic'])
        self.assertIn('필요 100바이트',result['message'])
        self.assertNotIn(str(self.base),stream.getvalue())

if __name__=='__main__':unittest.main()
