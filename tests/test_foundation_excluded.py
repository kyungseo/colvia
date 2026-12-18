"""Independent ordinary submissions preserve outside changes without adopting them."""
from dataclasses import replace
from unittest.mock import patch
import stat
import sys
import unittest
from colvia.codec import RecordError, decode_envelope
from colvia.records import link, record
from colvia.observe import _same_inventory
from colvia.platforms.posix import NativeStamp
from colvia.work import WorkService
from colvia.presentation import human
from test_foundation_work import WorkFixture
from test_foundation_git_integration import IntegrationFixture, AUTHOR


class OutsideTests(WorkFixture, unittest.TestCase):
    def accept(self, review, **kwargs):
        return self.service.accept(operation='accept',work='report',receipt=review['receipt'],
                                   statement='검토한 파일만 수락',confirm_excluded=True,**kwargs)

    def test_legacy_english_exclusions_and_protected_path_diagnostic(self):
        from legacy_work_plans import legacy_plan
        legacy_plan(self)
        from colvia.presentation import failure, _diagnostic_item
        with patch('colvia.ui_language.ui_language', return_value='en'), \
                patch('colvia.presentation.ui_language', return_value='en'):
            self.start()
            (self.root/'report.md').write_text('new')
            config = self.root/'.idea'
            config.mkdir()
            (config/'workspace.xml').write_text('tool')
            with self.assertRaisesRegex(RecordError,'outside-scope-change') as caught:
                self.submit()
            msg = failure(caught.exception.code)
            self.assertIn('outside the approved scope', msg)
            info = caught.exception.details
            self.assertNotRegex(info['reason'] + info['next_action'] + _diagnostic_item(info['items'][0]), '[가-힣]')
            (config/'workspace.xml').unlink()
            (self.root/'~$test.xlsx').write_text('other')
            view = self.submit()
            view.update(title='Report',summary='Updated')
            shown = human(view)
            self.assertIn('Added', shown)
            self.assertIn('Accept only', shown)
            self.assertNotRegex(shown,'[가-힣]')

    def test_side_files_open_close_edit_and_restore(self):
        lock = self.root / '~$자료.xlsx'
        lock.write_text('old')
        self.start()
        lock.unlink()
        (self.root / 'source.csv').write_text('manual edit')
        (self.root / 'memo.txt').write_text('outside text')
        (self.root / 'report.md').write_text('inside')
        view = self.submit()
        self.assertEqual(view['excluded_changes']['count'], 3)
        self.assertEqual(view['files'], ['report.md'])
        self.assertIn('memo.txt',human(view))
        self.assertNotIn('outside text',str(view))
        self.assertEqual(self.service.review('report'),view)
        self.assertEqual(view['excluded_changes'],self.service.view('report')['excluded_changes'])
        result = self.result()
        self.service._validate_result(self.service._object(link(result,'plan')),result,self.store.load)
        (self.root/'memo.txt').unlink()
        final = self.accept(view)
        self.assertEqual(final['state'],'completed')
        self.assertEqual(final['excluded_changes'],view['excluded_changes'])
        self.assertEqual((self.root/'source.csv').read_text(),'manual edit')
        self.assertFalse(lock.exists())

    def test_stale_and_tamper(self):
        self.start()
        (self.root/'report.md').write_text('inside')
        (self.root/'~$file').write_text('temp')
        v = self.submit()
        result = self.result()
        from colvia.codec import encode_envelope
        forged = decode_envelope(*encode_envelope(result.ref.kind,3,
            dict(result.payload, outside_count=2),result.edges))
        with self.assertRaisesRegex(RecordError,'excluded-changes-mismatch'):
            self.service._validate_result(self.service._object(link(result,'plan')),forged,self.store.load)
        (self.root/'report.md').write_text('different')
        with self.assertRaisesRegex(RecordError,'reviewed-files-changed'):
            self.accept(v)
        self.service.revise(operation='revise',work='report',receipt=v['receipt'],statement='수정')
        current = self.submit(operation='again')
        with self.assertRaisesRegex(RecordError,'stale-result-receipt'):
            self.accept(v)
        self.assertEqual(self.accept(current)['revision'],2)

    def test_legacy_unrelated_only_target_move_and_sensitive_paths(self):
        from legacy_work_plans import legacy_plan
        legacy_plan(self)
        self.start()
        (self.root/'typo.md').write_text('misplaced')
        with self.assertRaisesRegex(RecordError,'outside-scope-change'):
            self.submit()
        (self.root/'typo.md').rename(self.root/'report.md')
        for name in ('.env','AGENTS.md','CLAUDE.md','.gitignore','.config','private.key','colvia','x.pfx'):
            with self.subTest(name=name):
                path = self.root/name
                path.write_text('never eligible')
                with self.assertRaisesRegex(RecordError,'outside-scope-change'):
                    self.submit()
                path.unlink()

    def test_moved_into_target(self):
        self.start()
        (self.root/'source.csv').rename(self.root/'report.md')
        with self.assertRaisesRegex(RecordError,'outside-scope-change'):
            self.submit()

    def test_moved_existing_target(self):
        self.start(scope=['source.csv'])
        (self.root/'source.csv').rename(self.root/'moved.csv')
        with self.assertRaisesRegex(RecordError,'outside-scope-change'):
            self.submit()

    def test_retry_initial_read_and_never_publication(self):
        read = self.workspace.observe
        with patch.object(self.workspace,'observe',side_effect=[FileNotFoundError(),FileNotFoundError()]) as calls:
            with self.assertRaisesRegex(RecordError,'observation-file-missing'):
                self.plan()
            self.assertEqual(calls.call_count,2)
        self.start()
        (self.root/'report.md').write_text('inside')
        with patch.object(self.workspace,'observe',side_effect=[read(protected={'report.md'}),
                RecordError('directory-observation-changed')]) as calls:
            with self.assertRaisesRegex(RecordError,'directory-observation-changed'):
                self.submit()
            self.assertEqual(calls.call_count,2)
        self.assertEqual(self.service.view('report')['state'],'active')

    def test_no_exclusions_after_revision(self):
        self.start()
        (self.root/'report.md').write_text('inside')
        side=self.root/'side.txt'
        side.write_text('side')
        v=self.submit()
        self.service.revise(operation='r',work='report',receipt=v['receipt'],statement='more')
        (self.root/'report.md').write_text('more')
        self.assertEqual(self.service.view('report')['rework']['submission_check']['status'],'scope-checked')
        side.unlink()
        final=self.submit(operation='s2')
        self.assertNotIn('excluded_changes',final)
        self.assertEqual(self.result().ref.version,1)

    def test_peer_and_case_alias(self):
        self.start()
        self.start('other',['other.txt'])
        (self.root/'report.md').write_text('inside')
        (self.root/'other.txt').write_text('peer')
        review = self.submit()
        self.assertEqual(review['files'], ['report.md'])
        self.assertEqual([x['path'] for x in review['excluded_changes']['items']], ['other.txt'])
        self.assertEqual(self.service.view('other')['state'], 'active')
        from colvia.outside_review import partition
        before,after=self.service._baseline(self.service._object(link(self.service._head('report')[1],'plan')))
        alias=dict(after[0],path='REPORT.MD')
        with self.assertRaisesRegex(RecordError,'outside-scope-change'):
            partition([alias], [dict(alias,path='report.md')], {'report.md'})

    def test_backup_graph_retains_exact_exclusion_record(self):
        from io import BytesIO
        from pathlib import Path
        from colvia.graph import GraphAudit, AuditBudget
        from colvia.backup import ImportedSnapshot, supported_requirements, ExportBudget, write_export
        source = self.root/'.vscode'/'settings.json'
        source.parent.mkdir()
        source.write_text('{"plugin.opaque":"internal-setting-value","editor.fontSize":14}')
        self.start()
        self.assertEqual(link(self.service._head('report')[1],'plan').version,4)
        source.write_text('{"plugin.opaque":"internal-setting-value","editor.fontSize":16}')
        (self.root/'report.md').write_text('report')
        (self.root/'side.txt').write_text('excluded-content-only')
        self.accept(self.submit())
        budget=AuditBudget(50000,100000,64*1024**2)
        audit=GraphAudit(Path(self.tmp.name)/'audit',budget)
        self.addCleanup(audit.close)
        reg=self.service.registry
        audit.run(self.store.root().ref,self.store.load,reg,require_known=True)
        stream=BytesIO()
        write_export(stream,project=self.store.project,audit=audit,load=self.store.load)
        self.assertNotIn(b'excluded-content-only',stream.getvalue())
        self.assertNotIn(b'internal-setting-value',stream.getvalue())
        stream.seek(0)
        restored=ImportedSnapshot(Path(self.tmp.name)/'restored',stream,budget=ExportBudget(50000,64*1024**2),
                                  graph_budget=budget,registry=reg,capabilities=supported_requirements(reg))
        self.addCleanup(restored.close)
        self.assertEqual(restored.load(self.result().ref),self.store.load(self.result().ref))

    def test_settings_are_not_results(self):
        self.start()
        (self.root/'report.md').write_text('approved')
        files = {'.idea/workspace.xml':'<project><component name="ProjectViewState"/></project>',
                 '.vscode/settings.json':'{"editor.tabSize": 4}',
                 '.DS_Store':'metadata', '._notes.txt':'local-only'}
        for path, data in files.items():
            target = self.root/path
            target.parent.mkdir(exist_ok=True)
            target.write_text(data)
        view = self.submit()
        self.assertEqual(view['files'], ['report.md'])
        self.assertEqual({i['path'] for i in view['excluded_changes']['items']}, set(files))
        self.assertNotIn('local-only',str(view))
        self.assertNotIn('editor.tabSize',str(view))
        with self.assertRaisesRegex(RecordError,'confirm-excluded-changes'):
            self.service.accept(operation='skip',work='report',receipt=view['receipt'],statement='no')
        (self.root/'.vscode/settings.json').write_text('{"editor.tabSize": 2}')
        self.assertEqual(view, self.service.review('report'))
        self.assertEqual(self.accept(view)['state'], 'completed')

    def test_unknown_private_data_is_excluded_not_trusted(self):
        from colvia.rework import eligible_path
        self.start()
        (self.root/'report.md').write_text('approved')
        paths = ['.unknown-' + str(i) + '/state.dat' for i in range(37)]
        for path in paths:
            self.assertFalse(eligible_path(path))
            p = self.root/path
            p.parent.mkdir()
            p.write_text('untrusted-value')
        view = self.submit()
        self.assertEqual(view['files'], ['report.md'])
        items = view['excluded_changes']['items']
        self.assertEqual({i['path'] for i in items if i['unclassified']}, set(paths))
        self.assertNotIn('untrusted-value', str(view))
        self.assertIn('용도 미확인', human(view))
        with self.assertRaisesRegex(RecordError, 'confirm-excluded-changes'):
            self.service.accept(operation='skip',work='report',receipt=view['receipt'],statement='skip')
        self.assertEqual(self.accept(view)['state'], 'completed')
        self.assertEqual((self.root/paths[0]).read_text(), 'untrusted-value')

    def test_future_preferences_and_control_are_separate(self):
        from colvia.outside_review import _preferences, _outside_role
        self.assertFalse(_preferences('.vscode/settings.json', b'{"editor.futureDisplayOption":true}'))
        self.assertFalse(_preferences('.idea/workspace.xml', b'<project><component name="FutureView"/></project>'))
        for key in ('editor.runCommand', 'files.permissions', 'editor.trust', 'files.launchTask', 'editor.formatOnSave'):
            self.assertFalse(_preferences('.vscode/settings.json', ('{"'+key+'":true}').encode()))
        for name in ('.private/.envrc','.private/.npmrc','.husky/hook','.PRIVATE/AGENTS.md',
                     '.new/settings.json','.new/agent.key','.new/test.ps1','.new/.ssh/id',
                     '.unknown/CLaude.local.md','.new/ａｇｅｎｔｓ.md','.mcp.json','.codex/state.dat'):
            self.assertEqual(_outside_role(name), 'protected', name)

    def test_editor_state_with_paths_and_providers(self):
        from colvia.outside_review import _preferences
        path = '.idea/workspace.xml'
        self.assertTrue(_preferences(path, b"""
        <project version="4">
          <component name="ChangeListManager"><change beforePath="a" afterPath="b"/></component>
          <component name="ProjectView"><path><item name="scripts" type="ExternalLibrariesNode"/>
            <item name="build" type="Directory"/></path></component>
          <component name="WindowStateProjectService"><state key="Run" x="1" y="2"/></component>
          <component name="PropertiesComponent"><![CDATA[{"selected":"scripts"}]]></component>
          <component name="FileEditorManager"><provider selected="true"/></component>
        </project>"""))
        for element in ('<option name="shellPath"/>', '<path command="run"/>',
                        '<entry key="shellCommand" value="x"/>',
                        '<configuration/>', '<provider type="RunManager"/>'):
            xml = '<project><component name="FileEditorManager">'+element+'</component></project>'
            self.assertFalse(_preferences(path, xml.encode()))

    def test_unclassified_does_not_bypass_live_control_or_mode(self):
        from colvia.outside_review import check_live_exclusions
        for path,mode in (('.new/rules/read.md','100644'),('.customrules/a','100644'),
                          ('.customhook/test','100644'), ('.new/rules-code/x','100644'), ('.new/guidelines.md','100644'),
                          ('.new/config.yaml','100644'), ('bin/build','100755')):
            with self.subTest(path=path), self.assertRaisesRegex(RecordError, 'outside-scope-change'):
                check_live_exclusions(self.root, [], [dict(path=path,mode=mode)], [dict(path=path)])

    def test_private_file_cannot_change_after_capture(self):
        self.start()
        (self.root/'report.md').write_text('ok')
        p = self.root/'.private'/'layout.dat'
        p.parent.mkdir()
        p.write_text('first')
        capture = self.workspace.capture
        def changed(*args, **kwargs):
            result = capture(*args, **kwargs)
            import os
            stamp = p.stat()
            p.write_text('other')
            os.utime(p, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            return result
        with patch.object(self.workspace, 'capture', side_effect=changed), self.assertRaisesRegex(
                RecordError, 'workspace-observation-changed'):
            self.submit()
        self.assertEqual(self.service.view('report')['state'], 'active')

    def test_recheck_compares_bytes_even_with_equal_metadata(self):
        from types import SimpleNamespace
        from hashlib import sha256
        def observed(body):
            item = dict(path='report.md', mode='100644', size=4, kind='regular',
                        sha256=sha256(body).hexdigest())
            return SimpleNamespace(snapshot=SimpleNamespace(entries=[item]), topology='same',
                                   policy=None, opaque=(), structural=SimpleNamespace(containers=()))
        with patch.object(self.service, '_observe_full', return_value=(None, observed(b'next'))):
            with self.assertRaisesRegex(RecordError, 'workspace-observation-changed'):
                self.service._recheck_observation(observed(b'last'), require_full=True)

    def test_read_only_retry_requires_native_lock_evidence(self):
        from unittest.mock import Mock
        for number in (32, 33, 5, None):
            exc = PermissionError(13, 'denied')
            exc.winerror = number
            read = Mock(side_effect=[exc, 'ok'])
            with patch('time.sleep'):
                if number in (32, 33):
                    self.assertEqual(WorkService._initial_read(read), 'ok')
                    self.assertEqual(read.call_count, 2)
                    busy = Mock(side_effect=exc)
                    with self.assertRaises(PermissionError):
                        WorkService._initial_read(busy)
                    self.assertEqual(busy.call_count, 2)
                else:
                    with self.assertRaises(PermissionError):
                        WorkService._initial_read(read)
                    self.assertEqual(read.call_count, 1)

    def test_legacy_settings_must_not_grant_execution(self):
        from legacy_work_plans import legacy_plan
        legacy_plan(self)
        self.start()
        (self.root/'report.md').write_text('approved')
        for name, value in (
            ('.idea/workspace.xml','<project><component name="RunManager"/></project>'),
            ('.idea/workspace.xml','<!DOCTYPE project><project/>'),
            ('.vscode/settings.json','{"terminal.integrated.env.osx": {}}'),
            ('.vscode/settings.json','{"editor.tabSize":2,"editor.tabSize":3}'),
            ('.vscode/tasks.json','{}'), ('.vscode/launch.json','{}'),
            ('.agents/config.json','{}'), ('.env','secret'), ('AGENTS.md','local'),
            ('._.env','secret'), ('secrets/.DS_Store','do not use')):
            with self.subTest(path=name):
                p=self.root/name
                p.parent.mkdir(exist_ok=True)
                p.write_text(value)
                with self.assertRaisesRegex(RecordError,'outside-scope-change'):
                    self.submit()
                p.unlink()

    def test_rehash_only_regular_same_identity(self):
        from colvia.platforms.windows_directory import WindowsStamp
        s=WindowsStamp('memo.txt','v','id',stat.S_IFREG,4,1,1,32)
        update=replace(s,mtime_ns=2,ctime_ns=2)
        touched=set()
        self.assertTrue(_same_inventory([s],[update],{'memo.txt'},rehash=touched))
        self.assertEqual(touched,{'memo.txt'})
        for change in (dict(size=5),dict(mode=stat.S_IFREG|0o111),dict(file_id='other'),
                       dict(attributes=16),dict(mtime_ns=1)):
            self.assertFalse(_same_inventory([s],[replace(update,**change)],{'memo.txt'},rehash=set()))
        for name in ('AGENTS.md','.env','.gitignore','store.key'):
            self.assertFalse(_same_inventory([replace(s,native_path=name)],
                [replace(update,native_path=name)],{name},rehash=set()))

    def _change_during_capture(self, overwrite):
        import os
        from colvia.bodies import ingest_body
        self.start()
        path = self.root/'report.md'
        path.write_text('good')
        def change(*args, **kwargs):
            result = ingest_body(*args, **kwargs)
            stamp = path.stat().st_mtime_ns
            if overwrite:
                path.write_text('evil')
            os.utime(path, ns=(stamp,stamp+1000000000))
            return result
        with patch('colvia.bodies.ingest_body',change):
            return self.submit()

    @unittest.skipIf(sys.platform == 'win32','Windows holds a deny-write handle')
    def test_ingest_is_followed_by_independent_readback(self):
        self.assertEqual(self._change_during_capture(False)['state'],'review')

    @unittest.skipIf(sys.platform == 'win32','Windows holds a deny-write handle')
    def test_cannot_swap_bytes_during_ingest(self):
        with self.assertRaisesRegex(RecordError,'body-observation-changed'):
            self._change_during_capture(True)

    def test_legacy_settings_replaced_during_inspection(self):
        from legacy_work_plans import legacy_plan
        legacy_plan(self)
        self.start()
        (self.root/'report.md').write_text('good')
        settings = self.root/'.vscode'
        settings.mkdir()
        (settings/'settings.json').write_text('{}')
        with patch('colvia.adapters.git.read_file',side_effect=FileNotFoundError):
            with self.assertRaisesRegex(RecordError,'workspace-observation-changed'):
                self.submit()

    @unittest.skipIf(sys.platform == 'win32','POSIX leaf and ancestor replacement')
    def test_legacy_settings_replaced_by_link_or_file(self):
        from legacy_work_plans import legacy_plan
        legacy_plan(self)
        from colvia.adapters.git import read_file
        self.start()
        (self.root/'report.md').write_text('good')
        parent = self.root/'.vscode'
        settings = parent/'settings.json'
        for leaf in (True, False):
            parent.mkdir()
            settings.write_text('{}')
            def replace_path(*args, **kwargs):
                settings.unlink()
                if leaf:
                    settings.symlink_to(self.root/'report.md')
                else:
                    parent.rmdir()
                    parent.write_text('changed')
                return read_file(*args, **kwargs)
            with patch('colvia.adapters.git.read_file',side_effect=replace_path):
                with self.assertRaisesRegex(RecordError,'workspace-observation-changed'):
                    self.submit(operation='leaf' if leaf else 'parent')
            if leaf:
                settings.unlink()
                parent.rmdir()

    def test_ignored_only(self):
        s = NativeStamp('cache','v','id',stat.S_IFREG,0,1,1)
        saved = replace(s,size=2,mtime_ns=3,ctime_ns=4)
        self.assertTrue(_same_inventory([s],[saved],set()))
        self.assertFalse(_same_inventory([s],[saved],{'cache'}))
        for other in (replace(s,mode=stat.S_IFLNK),replace(s,file_id='new'),replace(s,native_path='new')):
            self.assertFalse(_same_inventory([s],[other],set()))


class GitOutsideTests(IntegrationFixture, unittest.TestCase):
    def _refresh_on_second_scan(self, change):
        from colvia import observe
        original=observe.snapshot
        calls=[]
        def snapshot(root,budget,**opts):
            if 'opaque_entries' in opts:
                calls.append(budget.read_bytes)
                if len(calls)==2:
                    path=self.root/'report.md'
                    import os
                    now=path.stat().st_mtime_ns
                    os.utime(path,ns=(now,now+1000000000))
                if len(calls)==3:
                    change()
            return original(root,budget,**opts)
        with patch.object(observe,'snapshot',snapshot):
            result=self.submit()
        self.assertLess(calls[2],calls[1])
        return result

    def test_touched_placeholder_retains_opaque_git_mode(self):
        from colvia import observe
        self.command('config','core.symlinks','false')
        (self.root/'link').write_bytes(b'outside')
        oid = self.command('hash-object','-w','link').strip().decode()
        self.command('update-index','--add','--cacheinfo','120000,'+oid+',link')
        self.start()
        (self.root/'report.md').write_text('good')
        real = observe.snapshot
        def check(root, budget, **options):
            if 'modes' in options:
                self.assertNotIn('link', options['modes'])
            return real(root, budget, **options)
        with patch.object(observe,'snapshot',check):
            self.assertEqual(self._refresh_on_second_scan(lambda:None)['state'],'review')

    def test_touch_revalidates_bytes(self):
        self.start()
        (self.root/'report.md').write_text('good')
        self.assertEqual(self._refresh_on_second_scan(lambda:None)['state'],'review')

    def test_touch_cannot_hide_same_size_overwrite(self):
        self.start()
        path=self.root/'report.md'
        path.write_text('good')
        with self.assertRaisesRegex(RecordError,'workspace-observation-changed'):
            self._refresh_on_second_scan(lambda:path.write_text('evil'))
        self.assertEqual(path.read_text(),'evil')

    def test_moved_locked_worktree(self):
        dest=self.home/'external'
        self.command('worktree','add','-q','--detach',str(dest))
        self.command('worktree','lock',str(dest))
        dest.rename(self.home/'moved')
        with self.assertRaisesRegex(RecordError,'locked-worktree-missing'):
            self.git.topology(self.root)

    def test_verified_update_between_start_and_submission(self):
        from colvia.git_registration import _RegisteredGit, _sha256, canonical_bytes
        from colvia.git_source import GitSource
        prior=dict(path=str(self.git.executable),version=self.git.version,sha256='f'*64)
        with patch.object(type(self.git),'identity',new_callable=unittest.mock.PropertyMock,
                          return_value=self.git.version+' sha256:'+'f'*64):
            self.start()
        (self.root/'report.md').write_text('inside')
        candidate=_RegisteredGit(self.git.executable,source=GitSource('apple-xcode'),
                                 receipts={},expected_sha256=self.git.sha256,expected_stamp=self.git.stamp)
        candidate.env = self.git.env.copy()
        self.service.workspace.git=candidate
        with candidate.guard_executable():
            with self.assertRaisesRegex(RecordError,'ordinary-git-history-unverified'):
                self.submit()
            def lose_receipt(*args, **kwargs):
                recheck(*args, **kwargs)
                candidate._receipts.clear()
            recheck = self.service._recheck_observation
            candidate._receipts[_sha256(canonical_bytes(prior))]='apple-xcode'
            with patch.object(self.service, '_recheck_observation', side_effect=lose_receipt):
                with self.assertRaisesRegex(RecordError, 'ordinary-git-history-unverified'):
                    self.submit()
            candidate._receipts[_sha256(canonical_bytes(prior))]='apple-xcode'
            # The interrupted import consumed its operation id. Match a fresh CLI request.
            self.assertIsNone(self.store.operation_result('submit'))
            view = self.service.submit(operation='verified-retry', work='report', summary='본문 보완',
                                       checks=[dict(name='본문 확인', status='passed', detail='확인')])
            self.assertNotIn('excluded_changes',view)
            candidate._receipts.clear()
            with self.assertRaisesRegex(RecordError,'ordinary-git-history-unverified'):
                self.service.accept(operation='accept',work='report',receipt=view['receipt'],statement='ok')
            candidate._receipts[_sha256(canonical_bytes(prior))]='apple-xcode'
            self.service.accept(operation='accept',work='report',receipt=view['receipt'],statement='ok')
            self.assertEqual(self.service.view('report')['state'],'completed')

    def test_verified_origin_survives_multiple_upgrades_and_rejects_other_source(self):
        from colvia.git_registration import _RegisteredGit
        from colvia.git_source import GitSource
        def registered(provider):
            return _RegisteredGit(self.git.executable,source=GitSource(provider),receipts={},
                                  expected_sha256=self.git.sha256, expected_stamp=self.git.stamp)
        self.service.workspace.git=registered('apple-xcode')
        with patch.object(_RegisteredGit,'identity',new_callable=unittest.mock.PropertyMock,
                          return_value=self.git.version+' sha256:'+'e'*64):
            self.start()
        (self.root/'report.md').write_text('inside')
        (self.root/'side').write_text('outside')
        self.service.workspace.git=registered('other')
        with self.assertRaisesRegex(RecordError,'managed-git-source-unverified'):
            self.submit()
        self.service.workspace.git=registered('apple-xcode')
        review=self.submit()
        self.assertEqual(review['excluded_changes']['count'],1)
        self.service.workspace.git=registered('other')
        with self.assertRaisesRegex(RecordError,'managed-git-source-unverified'):
            self.service.accept(operation='a',work='report',receipt=review['receipt'],statement='ok',confirm_excluded=True)
        self.service.workspace.git=registered('apple-xcode')
        self.service.accept(operation='a',work='report',receipt=review['receipt'],statement='ok',confirm_excluded=True)

    def test_branch_switch_with_identical_contents(self):
        self.start()
        (self.root/'report.md').write_text('inside')
        self.command('checkout','-qb','elsewhere')
        with self.assertRaisesRegex(RecordError,'ordinary-git-basis-changed'):
            self.submit()

    def test_legacy_commit_before_accept(self):
        from legacy_work_plans import legacy_plan
        legacy_plan(self)
        self.start()
        (self.root/'report.md').write_text('inside')
        view=self.submit()
        self.command('commit','--allow-empty','-m','other')
        with self.assertRaisesRegex(RecordError,'ordinary-git-basis-changed'):
            self.service.accept(operation='a',work='report',receipt=view['receipt'],statement='ok')

    def test_staged_before_submit(self):
        self.start()
        (self.root/'report.md').write_text('inside')
        self.command('add','report.md')
        with self.assertRaisesRegex(RecordError,'ordinary-git-basis-changed'):
            self.submit()

    def test_git_excludes_side_file(self):
        self.start()
        (self.root/'report.md').write_text('inside')
        (self.root/'other.txt').write_text('outside')
        view=self.submit()
        self.service.accept(operation='a',work='report',receipt=view['receipt'],statement='ok',confirm_excluded=True)
        preview=self.integration.prepare(operation='commit',works=['report'],message='Report',identity=AUTHOR)
        self.assertIn('report.md',str(preview))
        self.assertNotIn('other.txt',str(preview))
