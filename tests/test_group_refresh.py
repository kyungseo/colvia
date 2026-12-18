"""Synthetic, closed-project grouped integration and crash recovery."""
import sys
import unittest
from unittest.mock import patch
from colvia import group_checks
from colvia.codec import RecordError
from colvia.records import link
from colvia.platforms.exclusive import available
import test_grouped_acceptance as fixture


@unittest.skipUnless(sys.platform=='darwin' and available(),'macOS native effects required')
class RefreshTests(fixture.GroupFixture, unittest.TestCase):
    reopen = fixture.GroupTests.reopen

    def setUp(self):
        super().setUp()
        self.memo = self.root/'memo.md'
        self.checks[0]['argv'][-1] += "; assert not Path('memo.md').exists() or Path('memo.md').read_text()!='bad'"

    def stop(self, shown, stage):
        def interrupt(step):
            if step == stage:
                raise RuntimeError('simulated stop')
        with self.assertRaisesRegex(RuntimeError, 'simulated stop'):
            self.execute(shown, event=interrupt)
        self.assertEqual(self.accepted(), 0)

    def test_refresh_requires_new_receipt(self):
        original = self.results()
        self.memo.write_text('independent')
        saved = self.store.root().ref
        stale = self.group.view('pair')
        self.assertNotIn('receipt', stale)
        self.assertTrue(stale['recheck_required'])
        self.assertEqual(self.store.root().ref, saved)
        new = self.execute(original)
        self.assertTrue(new['rechecked'])
        self.assertEqual(new['state'], 'review')
        self.assertNotEqual(original['receipt'], new['receipt'])
        self.assertEqual(original['members'], new['members'])
        self.assertEqual((self.root/'report.md').read_text(),'synthetic report\n')
        self.assertEqual(self.accepted(), 0)
        with self.assertRaisesRegex(RecordError,'group-stale-receipt'):
            self.execute(original)
        self.assertEqual(self.execute(new)['accepted'], 2)
        self.assertEqual(self.memo.read_text(),'independent')

    def recovery(self, stage):
        original = self.results()
        self.stop(original, stage)
        self.memo.write_text('independent')
        self.reopen()
        current = self.group.view('pair')
        self.assertEqual(len(current['paths']), 2)
        self.assertTrue(current['recheck_required'])
        first = (self.root/'report.md').stat().st_ino if stage not in ('reserved','after-evacuate') else None
        self.stop(original, 'recheck-published')
        self.reopen()
        pending = self.group._selected('pair')
        self.assertEqual(link(pending,'manifest').kind,'group.recheck')
        self.assertNotEqual(self.group.view('pair')['checks'][0]['evidence'],original['checks'][0]['evidence'])
        with patch.object(group_checks, 'run_checks', side_effect=AssertionError('redundant check')):
            self.assertEqual(self.execute(original)['accepted'], 2)
            commit = self.store.root().ref
            self.assertEqual(self.execute(original)['accepted'], 2)
            self.assertEqual(commit,self.store.root().ref)
        if first:
            self.assertEqual((self.root/'report.md').stat().st_ino, first)
        self.assertEqual(self.memo.read_text(),'independent')
        self.assertEqual((self.root/'web/index.html').read_bytes(),b'button\n')
        self.assertEqual((self.root/'report.md').read_bytes(),b'backend\n')

    def test_reserved(self): self.recovery('reserved')
    def test_evacuated(self): self.recovery('after-evacuate')
    def test_unpublished(self): self.recovery('after-install')
    def test_partial(self): self.recovery('progress-published')
    def test_before_completion(self): self.recovery('before-completion')

    def test_partial_failure_then_corrected_input(self):
        original=self.results()
        self.stop(original, 'progress-published')
        saved=self.store.root().ref
        self.memo.write_text('bad')
        with self.assertRaisesRegex(RecordError,'group-required-check-not-passed'):
            self.execute(original)
        self.assertEqual(saved,self.store.root().ref)
        self.assertFalse((self.root/'web/index.html').exists())
        self.assertEqual(self.accepted(),0)
        self.memo.write_text('ok')
        self.assertEqual(self.execute(original)['accepted'],2)

    def test_unrelated_change_cannot_hide_target_or_instructions(self):
        original=self.results()
        self.memo.write_text('benign')
        target=self.root/'report.md'
        body=target.read_bytes()
        target.write_text('external')
        with patch.object(group_checks,'run_checks',side_effect=AssertionError('unsafe')):
            with self.assertRaisesRegex(RecordError,'group-destination-baseline-changed'):
                self.execute(original)
            target.write_bytes(body)
            for name in ('AGENTS.md','check.py','.env','package.json','settings.json','note.mdx','pic.svg','tool.instructions.md','CLAUDE.md'):
                path=self.root/name
                self.assertFalse(path.exists())
                path.write_text('external')
                with self.assertRaises(RecordError): self.execute(original)
                path.unlink()
        self.assertEqual(self.accepted(),0)

    def test_change_between_check_and_publish(self):
        self.results()
        run=group_checks.run_checks
        def race(*args,**kwargs):
            result=run(*args,**kwargs)
            self.memo.write_text('once')
            return result
        with patch.object(group_checks,'run_checks',side_effect=race) as mock:
            value=self.group.check(operation=self.op(),group='pair')
        self.assertEqual(mock.call_count,2)
        self.assertEqual(list((self.authority.root/'group-checks').iterdir()),[])
        self.assertFalse(self.store.has_active_imports())
        self.assertEqual(value['state'],'review')
        def repeated(*args,**kwargs):
            result=run(*args,**kwargs)
            self.memo.write_text(self.memo.read_text()+'x')
            return result
        saved=self.store.root().ref
        with patch.object(group_checks,'run_checks',side_effect=repeated) as mock:
            with self.assertRaisesRegex(RecordError,'group-inputs-moving'):
                self.group.check(operation=self.op(),group='pair')
        self.assertEqual(mock.call_count,2)
        self.assertEqual(list((self.authority.root/'group-checks').iterdir()),[])
        self.assertFalse(self.store.has_active_imports())
        self.assertEqual(saved,self.store.root().ref)
        self.assertEqual(self.accepted(),0)


    def test_edit_during_apply_rechecks_once_with_original_identity(self):
        original=self.results()
        events=[]
        def drift(stage):
            if stage=='after-install' and stage not in events:
                self.memo.write_text('new data')
            events.append(stage)
        self.assertEqual(self.execute(original, event=drift)['accepted'],2)
        self.assertEqual(events.count('recheck-published'),1)
        self.assertEqual(events.count('after-install'),2)
        self.assertEqual(self.memo.read_text(),'new data')
        self.backup()

    def test_mixed_settings_and_index(self):
        for folder in [self.root,*self.paths]:
            path=folder/'.vscode/settings.json'
            path.parent.mkdir()
            path.write_text('{"editor.fontSize":12,"terminal.integrated.env.windows":{"MODE":"a"}}')
        original=self.results()
        path=self.root/'.vscode/settings.json'
        path.write_text(path.read_text().replace('12','16'))
        fresh=self.execute(original)
        self.assertEqual(fresh['state'],'review')
        path.write_text(path.read_text().replace('"a"','"b"'))
        with self.assertRaisesRegex(RecordError,'group-refresh-unsafe'):
            self.execute(fresh)
        self.memo.write_text('staged')
        self.command('add','memo.md')
        with self.assertRaisesRegex(RecordError,'group-refresh-unsafe'):
            self.execute(fresh)
        path.write_text(path.read_text().replace('"b"','"a"'))
        again = self.execute(fresh)
        self.assertTrue(again['rechecked'])
        self.assertEqual(self.command('show',':memo.md'),b'staged')
        (self.root/'report.md').write_text('changed')
        self.command('add','report.md')
        with self.assertRaisesRegex(RecordError,'ordinary-git-basis-changed'):
            self.execute(again)
        self.assertEqual(self.accepted(),0)

    def test_console_resume_and_no_implicit_replay(self):
        from colvia import group_owner_console as ui
        from unittest.mock import Mock
        original=self.results()
        self.stop(original,'after-install')
        self.memo.write_text('safe')
        with (patch.object(ui,'confirmed',side_effect=[False,True]) as prompt,
              patch.object(ui,'journal_location',return_value=self.home/'journal'),
              patch.object(ui,'Dispatch')):
            self.assertEqual(ui.inspect_or_run(Mock(),self.group,'pair',Mock())['accepted'],0)
            self.assertEqual(ui.inspect_or_run(Mock(),self.group,'pair',Mock())['accepted'],2)
        self.assertEqual([c.args[1] for c in prompt.call_args_list],['RESUME','RESUME'])

    def windows_records(self,architecture):
        from types import SimpleNamespace
        from colvia.group_windows_candidate import entries
        from colvia.presentation import human
        port=self.group._port()
        self.group.windows_runner=object()
        self.checks=[dict(name='files',script='print(1)',cwd='.',timeout_seconds=5,output_bytes=1024)]
        runtime=dict(manifest='d'*64,runner='e'*64,harness='f'*64)
        def check(service,locked,parts,definition):
            self.assertIs(locked,port)
            files,_=entries(parts)
            self.assertEqual('memo.md' in files,self.memo.exists())
            self.assertEqual(sorted(parts[7]),['report.md','web/index.html'])
            return dict(outcome='exited',exit_code=0,elapsed_ns=1,runtime=runtime),b'',b'',True
        with (patch.object(self.group,'_port',return_value=port),
              patch('colvia.platforms.windows_architecture.require_group_architecture',return_value=architecture),
              patch('colvia.group.sys',SimpleNamespace(platform='win32')),
              patch.object(group_checks,'_windows_check',side_effect=check) as runner):
            original=self.results()
            self.assertIn('print(1)',human(original))
            self.memo.write_text('fresh data')
            fresh=self.execute(original)
            self.assertEqual(fresh['state'],'review')
            self.stop(fresh,'progress-published')
            self.memo.write_text('edited data')
            self.assertEqual(self.execute(fresh)['accepted'],2)
            self.assertEqual(runner.call_count,3)
            self.assertEqual(self.memo.read_text(),'edited data')

    def test_windows_x64_record_path(self): self.windows_records('x64')
    def test_windows_arm64_record_path(self): self.windows_records('arm64')


    def test_retained_original_must_still_match_on_real_group_port(self):
        original=self.results()
        self.stop(original,'progress-published')
        saved=self.authority.root/'effects/group-pair/000000.original'
        raw=saved.read_bytes()
        saved.write_bytes(b'x'*len(raw))
        self.memo.write_text('edited')
        current=self.group.view('pair')
        self.assertEqual(current['paths'][0]['state'],'unknown')
        self.assertEqual(len(current['paths']),2)
        with patch.object(group_checks,'run_checks',side_effect=AssertionError('unsafe')):
            with self.assertRaisesRegex(RecordError,'effect-evacuated-file-changed'):
                self.execute(original)
        self.assertEqual(self.accepted(),0)
        saved.write_bytes(raw)
        self.assertEqual(self.execute(original)['accepted'],2)

    def test_review_failure_instead_of_reusing_pass(self):
        original=self.results()
        self.memo.write_text('bad')
        failed=self.execute(original)
        self.assertEqual(failed['state'],'checks-required')
        self.assertNotIn('receipt',failed)
        self.assertEqual(failed['checks'][0]['status'],'blocked')
        self.assertIsNone(self.store.head(fixture.PENDING))
        self.assertEqual(self.accepted(),0)
        self.memo.unlink()
        retry=self.group.check(operation=self.op(),group='pair')
        self.assertEqual(self.execute(retry)['accepted'],2)

    def test_staging_race_needs_new_confirmation_and_new_ids(self):
        original=self.results()
        def drift(stage):
            if stage=='staging-prepared':
                self.memo.write_text('new data')
        latest=self.execute(original,event=drift)
        self.assertTrue(latest['fresh_application_required'])
        self.assertEqual(latest['state'],'review')
        self.assertEqual(self.accepted(),0)
        self.assertIsNone(self.store.head(fixture.PENDING))
        result=self.group.execute(operation=self.op(),group='pair',application='group-new',
            request='new',receipt=latest['receipt'],statement='Confirm new evidence')
        self.assertEqual(result['accepted'],2)

    def test_tampered_proof_does_not_resume(self):
        from colvia.records import record
        from colvia.graph import validate_closure
        original=self.results()
        self.stop(original,'progress-published')
        self.memo.write_text('changed')
        self.stop(original,'recheck-published')
        selected=self.group._selected('pair')
        proof=self.group._object(link(selected,'manifest'))
        auth=self.group._object(link(selected,'authorization'))
        def alter(obj,key,replacement):
            payload={k:v for k,v in obj.payload.items() if k!='links'}
            mapping={k:(obj.edges[v[0]].role if v else 'decision',
                        replacement if k==key else link(obj,k)) for k,v in obj.payload['links'].items()}
            return record(obj.ref.kind,payload,mapping,version=obj.ref.version)
        fake=alter(auth,'review',link(proof,'review'))
        fakeproof=alter(proof,'authorization',fake[0])
        bad=alter(selected,'manifest',fakeproof[0])
        objects=dict([fake,fakeproof,bad])
        def load(ref):
            return objects[ref] if ref in objects else self.store.load(ref)
        with self.assertRaisesRegex(RecordError,'group-request-mismatch'):
            validate_closure([bad[0]],load,self.group.work.registry,self.group.work.closure)
        self.assertEqual(self.accepted(),0)

    def test_repeated_changes_after_proof_preserve_pending_until_stable(self):
        from colvia.storage.sqlite import GenerationStore,runtime_capabilities
        original=self.results()
        self.stop(original,'progress-published')
        self.memo.write_text('first')
        def again(step):
            if step=='recheck-published':
                self.memo.write_text('second')
        with self.assertRaisesRegex(RecordError,'group-inputs-moving'):
            self.execute(original,event=again)
        self.assertEqual(self.accepted(),0)
        saved=self.store.root().ref
        caps={c for c in runtime_capabilities() if not c.startswith('schema:group.recheck:')}
        with self.assertRaisesRegex(RecordError,'store-reader-capability-unavailable'):
            GenerationStore(self.store.path,project=fixture.P,instance=fixture.I,generation='g',
                active_check=lambda:None,reader_capabilities=caps,writer_capabilities=caps,readonly=True)
        self.assertEqual(saved,self.store.root().ref)
        self.reopen()
        self.assertEqual(self.execute(original)['accepted'],2)
        self.assertEqual(self.memo.read_text(),'second')

    def test_check_copy_excludes_ignored_data_and_refuses_new_links(self):
        for base in (self.root,*self.paths):
            (base/'.gitignore').write_text('ignored.txt\n')
        self.checks[0]['argv'][-1]+="; assert not Path('ignored.txt').exists()"
        original=self.results()
        (self.root/'ignored.txt').write_text('not a check input')
        self.memo.write_text('observed data')
        new=self.execute(original)
        self.assertEqual(new['state'],'review')
        self.assertIn('ignored',new['checks'][0]['environment_inputs'])
        (self.root/'alias.md').symlink_to('memo.md')
        with patch.object(group_checks,'run_checks',side_effect=AssertionError('unsafe')):
            with self.assertRaises(RecordError):
                self.execute(new)
        self.assertEqual(self.accepted(),0)
