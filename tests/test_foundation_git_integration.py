import unittest,base64,subprocess
from unittest.mock import patch
from colvia.codec import RecordError
from colvia.effects import PENDING
from colvia.git_integration import GitIntegration
from colvia.git_index import parse
from colvia.platforms.darwin_git import DarwinGit
from test_foundation_work_git import GitWorkFixture
from test_foundation_git_candidate import AUTHOR

class IntegrationFixture(GitWorkFixture):
    def setUp(self):
        super().setUp();self.scratch=self.home/'integration';self.scratch.mkdir(mode=0o700)
        self.port=DarwinGit(self.root,self.scratch,self.git)
        self.integration=GitIntegration(self.store,self.service.workspace,self.port)
    def accepted(self):
        self.start();(self.root/'report.md').write_bytes(b'reviewed result\n');review=self.submit()
        self.service.accept(operation='accept',work='report',receipt=review['receipt'],statement='수락')
    def prepare(self):
        self.accepted();return self.integration.prepare(operation='integrate',works=['report'],message='Synthetic accepted result',identity=AUTHOR)

class IntegrationTests(IntegrationFixture,unittest.TestCase):
    def test_crlf_preview_and_recovery(self):
        from colvia.presentation import human
        from colvia.codec import encode_envelope
        from colvia.records import application_registry
        self.command('config','core.autocrlf','true')
        (self.root/'other').write_bytes(b'keep staged')
        self.command('add','other')
        self.start()
        path = self.root/'report.md'
        original = b'one\r\ntwo  \r\nlast'
        path.write_bytes(original)
        review = self.submit()
        self.service.accept(operation='accept',work='report',receipt=review['receipt'],statement='Accept')
        index = (self.root/'.git/index').read_bytes()
        old = self.command('rev-parse','HEAD')
        preview = self.integration.prepare(operation='integrate', works=['report'],message='Report',identity=AUTHOR)
        self.assertEqual(preview['line_endings']['report.md']['crlf_count'],2)
        self.assertIn('CRLF',human(preview))
        self.assertIn(b'+two  \n',base64.b64decode(preview['diff_base64']))
        _, _, plan = self.integration._state('integrate')
        self.assertEqual(plan.ref.version,3)
        for version in (1,2):
            legacy = plan.payload.copy()
            del legacy['acceptance_kinds']
            with self.assertRaisesRegex(RecordError,'git-manifest-invalid'):
                application_registry().inspect(*encode_envelope(plan.ref.kind,version,legacy,plan.edges),required=True)
        self.assertEqual(self.integration.preview('integrate')['receipt'],preview['receipt'])
        self.command('config','core.autocrlf','input')
        with self.assertRaisesRegex(RecordError,'context-changed'):
            self.integration.apply('integrate',receipt=preview['receipt'],statement='Approve')
        self.assertEqual(self.command('rev-parse','HEAD'), old)
        self.assertIsNone(self.store.head(PENDING))
        self.command('config','core.autocrlf','true')
        def stop(phase):
            if phase=='ref-observed':
                raise RuntimeError('interruption')
        with self.assertRaisesRegex(RuntimeError,'interruption'):
            self.integration.apply('integrate',receipt=preview['receipt'],statement='Approve',event=stop)
        self.assertEqual(index,(self.root/'.git/index').read_bytes())
        self.assertEqual(path.read_bytes(),original)
        self.assertEqual('completed',self.integration.recover('integrate',statement='Complete')['state'])
        self.assertEqual(self.command('show','HEAD:report.md'),original.replace(b'\r\n',b'\n'))
        self.assertEqual(self.command('diff','--cached','--name-only'),b'other\n')
        self.assertEqual(path.read_bytes(),original)

    def conflicting_merge(self):
        branch=self.command('branch','--show-current').strip().decode()
        file=self.root/'conflict.txt'
        file.write_bytes(b'base\n')
        self.command('add','conflict.txt')
        self.command('commit','-qm','Add merge fixture')
        self.command('switch','-qc','incoming')
        file.write_bytes(b'incoming\n')
        self.command('commit','-qm','Incoming edit','--','conflict.txt')
        self.command('switch','-q',branch)
        file.write_bytes(b'current\n')
        self.command('commit','-qm','Current edit','--','conflict.txt')
        with self.assertRaises(subprocess.CalledProcessError) as conflict:
            self.command('merge','--no-edit','incoming')
        self.assertEqual(conflict.exception.returncode,1)
        return file

    def test_committed_merge_with_v4_preserves_undo_staging_and_recovers(self):
        file=self.conflicting_merge()
        file.write_bytes(b'resolution\n')
        self.command('add','conflict.txt')
        self.command('commit','-qm','Resolved merge')
        self.command('config','feature.manyFiles','true')
        self.command('config','index.skipHash','false')
        self.command('update-index','--index-version=4')
        unrelated=self.root/'unrelated.txt'
        unrelated.write_bytes(b'keep staged')
        self.command('add','unrelated.txt')
        unrelated.write_bytes(b'keep unstaged too')
        index=self.root/'.git/index'
        config=(self.root/'.git/config').read_bytes()
        original=index.read_bytes()
        undo=self.command('ls-files','--resolve-undo','-z')
        self.assertEqual(len([row for row in undo.split(b'\0') if row]),3)
        self.assertEqual(parse(original).version,4)
        old=self.command('rev-parse','HEAD')
        preview=self.prepare()
        self.assertEqual(index.read_bytes(),original)
        self.assertEqual(self.command('rev-parse','HEAD'),old)

        def before_ref(phase):
            if phase=='locked':
                raise RuntimeError('synthetic pre-ref interruption')

        with self.assertRaisesRegex(RuntimeError,'pre-ref'):
            self.integration.apply('integrate',receipt=preview['receipt'],statement='Approved',event=before_ref)
        recovered=self.integration.recover('integrate',statement='Inspect interrupted attempt')
        self.assertEqual(recovered['state'],'not-applied')
        self.assertEqual(index.read_bytes(),original)
        self.assertEqual(self.command('ls-files','--resolve-undo','-z'),undo)
        self.assertEqual(self.command('rev-parse','HEAD'),old)

        next_preview=self.integration.prepare(operation='retry',works=['report'],message='Approved report',identity=AUTHOR)
        def after_ref(phase):
            if phase=='ref-observed':
                raise RuntimeError('synthetic post-ref interruption')

        with self.assertRaisesRegex(RuntimeError,'post-ref'):
            self.integration.apply('retry',receipt=next_preview['receipt'],statement='Approved',event=after_ref)
        self.assertEqual(index.read_bytes(),original)
        self.assertEqual(self.integration.recover('retry',statement='Complete approved commit')['state'],'completed')
        latest=parse(index.read_bytes())
        self.assertEqual(latest.resolve_undo,parse(original).resolve_undo)
        self.assertEqual(latest.version,4)
        self.assertEqual(self.command('ls-files','--resolve-undo','-z'),undo)
        self.assertEqual(self.command('diff-tree','-r','--no-commit-id','--name-only','HEAD'),b'report.md\n')
        self.assertEqual(self.command('diff','--cached','--name-only'),b'unrelated.txt\n')
        self.assertEqual(self.command('show',':unrelated.txt'),b'keep staged')
        self.assertEqual(unrelated.read_bytes(),b'keep unstaged too')
        self.assertEqual((self.root/'.git/config').read_bytes(),config)

    def test_active_merge_refuses_preparation_and_preserves_index(self):
        self._check_active_merge(replace=False)

    def test_active_merge_and_replaced_review_recheck_index_before_preparation(self):
        self._check_active_merge(replace=True)

    def _check_active_merge(self, *, replace):
        self.accepted()
        report=self.root/'report.md'
        before=report.stat()
        reviewed=report.read_bytes()
        self.conflicting_merge()
        if replace:
            fresh=self.root/'fresh.md'
            fresh.write_bytes(reviewed)
            fresh.replace(report)
        self.assertEqual(before.st_ino!=report.stat().st_ino,replace)
        index=self.root/'.git/index'
        merge=self.root/'.git/MERGE_HEAD'
        original=index.read_bytes()
        pending_merge=merge.read_bytes()
        with self.assertRaisesRegex(RecordError,'unmerged-index'):
            parse(original)
        # A newly saved file requires re-observation before candidate preparation.
        reason='unmerged-index' if replace else 'git-operation-in-progress'
        with self.assertRaisesRegex(RecordError,'^'+reason+'$'):
            self.integration.prepare(operation='integrate',works=['report'],message='No commit',identity=AUTHOR)
        self.assertEqual(index.read_bytes(),original)
        self.assertEqual(merge.read_bytes(),pending_merge)
        self.assertEqual(report.read_bytes(),reviewed)
        self.assertIsNone(self.store.head(PENDING))

    def test_missing_checksum_many_files_and_unsupported_index_refuse_read_only(self):
        self.accepted()
        index=self.root/'.git/index'
        original=index.read_bytes()
        cases=(('feature.manyFiles','true','index-checksum-missing'),
               ('index.skipHash','true','git-index-checksum-disabled'),
               ('core.splitIndex','true','git-index-split-extension'),
               ('index.sparse','true','git-index-sparse-extension'))
        for number,(key,value,code) in enumerate(cases):
            with self.subTest(key=key):
                self.command('config',key,value)
                if key=='feature.manyFiles':
                    self.command('update-index','--index-version=4','--force-write-index')
                    self.assertEqual(index.read_bytes()[-20:],b'\0'*20)
                before=index.read_bytes()
                config=(self.root/'.git/config').read_bytes()
                with self.assertRaisesRegex(RecordError,code):
                    self.integration.prepare(operation=f'refuse-{number}',works=['report'],message='No commit',identity=AUTHOR)
                self.assertEqual(before,index.read_bytes())
                self.assertEqual(config,(self.root/'.git/config').read_bytes())
                self.assertIsNone(self.store.head(PENDING))
                self.command('config','--unset',key)
        index.write_bytes(original[:-1]+bytes([original[-1]^1]))
        with self.assertRaisesRegex(RecordError,'index-checksum-mismatch'):
            self.integration.prepare(operation='refuse-corrupt',works=['report'],message='No commit',identity=AUTHOR)

    def test_dirty_filtered_file_outside_commit_never_runs_driver(self):
        data=self.root/'media.bin'
        data.write_bytes(b'staged')
        self.command('add','media.bin')
        data.write_bytes(b'changed after staging')
        (self.root/'.gitattributes').write_bytes(b'*.bin filter=custom.media\n')
        self.command('config','filter.custom.media.clean','touch invoked')
        self.command('config','filter.custom.media.required','true')
        preview=self.prepare()
        self.assertEqual(self.integration.preview('integrate')['receipt'],preview['receipt'])
        done=self.integration.apply('integrate',receipt=preview['receipt'],statement='Record this change')
        self.assertEqual('completed',done['state'])
        self.assertEqual(done,self.integration.recover('integrate',statement='Confirm'))
        self.assertEqual(b'staged',self.command('show',':media.bin'))
        self.assertEqual(b'changed after staging',data.read_bytes())
        self.assertFalse((self.root/'invoked').exists())

    def test_acceptance_is_separate_one_git_approval(self):
        old=self.command('rev-parse','HEAD');preview=self.prepare()
        self.assertEqual(old,self.command('rev-parse','HEAD'));self.assertIsNone(self.store.head(PENDING))
        self.assertIn(b'reviewed result',base64.b64decode(preview['diff_base64']))
        result=self.integration.apply('integrate',receipt=preview['receipt'],statement='이 변경만 기록')
        self.assertEqual('completed',result['state']);self.assertIsNone(self.store.head(PENDING))
        self.assertEqual('completed',self.service.view('report')['state'])
        self.assertEqual(result,self.integration.recover('integrate',statement='확인'))
    def test_before_lock_crash_has_no_foreign_effect_and_can_close_not_applied(self):
        preview=self.prepare()
        def fail(phase):
            if phase=='lock-intent':raise RuntimeError('synthetic interruption')
        with self.assertRaisesRegex(RuntimeError,'synthetic'):
            self.integration.apply('integrate',receipt=preview['receipt'],statement='기록',event=fail)
        self.assertIsNotNone(self.store.head(PENDING))
        self.assertEqual('not-applied',self.integration.recover('integrate',statement='반영 안 됨 확인')['state'])
        self.assertIsNone(self.store.head(PENDING))
    def test_ref_then_crash_recovery_preserves_index_staging(self):
        (self.root/'other').write_bytes(b'keep staged');self.command('add','other')
        preview=self.prepare();old=(self.root/'.git/index').read_bytes()
        def fail(phase):
            if phase=='ref-observed':raise RuntimeError('synthetic interruption')
        with self.assertRaisesRegex(RuntimeError,'synthetic'):
            self.integration.apply('integrate',receipt=preview['receipt'],statement='기록',event=fail)
        self.assertEqual(old,(self.root/'.git/index').read_bytes());self.assertIsNotNone(self.store.head(PENDING))
        with self.assertRaisesRegex(RecordError,'external-effect-pending'):
            self.service.plan(operation='blocked',work='blocked',title='다음',goal='추가',scope=['new'],checks=['확인'])
        self.assertEqual('completed',self.integration.recover('integrate',statement='중단한 반영 완료')['state'])
        self.assertEqual(b'other\n',self.command('diff','--cached','--name-only'))
    def test_index_completed_before_authority_can_be_recorded_once(self):
        preview=self.prepare()
        def fail(phase):
            if phase=='index-replaced':raise RuntimeError('synthetic interruption')
        with self.assertRaises(RuntimeError):self.integration.apply('integrate',receipt=preview['receipt'],statement='기록',event=fail)
        head=self.command('rev-parse','HEAD');self.assertEqual('completed',self.integration.recover('integrate',statement='반영 확인')['state'])
        self.assertEqual(head,self.command('rev-parse','HEAD'))
    def test_platform_identity_scheme_does_not_bypass_lock_ownership(self):
        preview=self.prepare()
        def fail(phase):
            if phase=='locked':raise RuntimeError('synthetic stop')
        with self.assertRaises(RuntimeError):self.integration.apply('integrate',receipt=preview['receipt'],statement='기록',event=fail)
        _,state,plan=self.integration._state('integrate');owner=dict(state.payload['owner'])
        self.assertEqual('macos-inode-v1',owner['native']['scheme'])
        owner['native']=dict(scheme='windows-file-id-v1',value=owner['native']['value'])
        with self.assertRaisesRegex(RecordError,'lock-not-owned'):self.port.owned_lock(plan.payload['manifest'],owner)
        self.assertTrue((self.root/'.git/index.lock').exists())

    def test_unowned_lock_after_creation_intent_is_never_deleted(self):
        preview=self.prepare()
        original=self.port.acquire_index
        def unrecorded(manifest):
            original(manifest)
            raise RuntimeError('synthetic interruption before ownership record')
        with patch.object(self.port,'acquire_index',side_effect=unrecorded),self.assertRaises(RuntimeError):
            self.integration.apply('integrate',receipt=preview['receipt'],statement='기록')
        lock=self.root/'.git/index.lock';inode=lock.stat().st_ino
        with self.assertRaisesRegex(RecordError,'lock-unrecorded'):self.integration.recover('integrate',statement='확인')
        self.assertEqual(inode,lock.stat().st_ino);self.assertIsNotNone(self.store.head(PENDING))
    def test_stale_receipt_or_changed_file_does_not_reserve(self):
        preview=self.prepare()
        with self.assertRaisesRegex(RecordError,'review-changed'):self.integration.apply('integrate',receipt='wrong',statement='기록')
        (self.root/'report.md').write_text('changed')
        with self.assertRaisesRegex(RecordError,'context-changed'):self.integration.apply('integrate',receipt=preview['receipt'],statement='기록')
        self.assertIsNone(self.store.head(PENDING))

if __name__=='__main__':unittest.main()
