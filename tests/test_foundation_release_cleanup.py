"""Completed release retention using isolated APFS fixtures and a download double."""

from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import PureWindowsPath
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from colvia.codec import RecordError
from colvia.manager_entry import main, parser, run
from colvia.updates.lease import RuntimeLease
from colvia.updates.purge import CompleteRemoval
from colvia.updates.purge_inventory import inventory
from colvia.updates.release import ReleaseUpdate, inspect_release
from colvia.updates.release_cleanup import ReleaseCleanup, _short_holding, completed_release_manifest
from colvia.work import WorkService, work_key
from colvia.workspace import LocalWorkspace
from test_foundation_binding import W
from test_foundation_release_update import DownloadDouble
from test_foundation_uninstall import UninstallTests as InstalledFixture


class WindowsCleanupPathTests(TestCase):
    def test_short_holding_keeps_the_existing_ntfs_path_limit(self):
        root = PureWindowsPath('C:/Users/ColviaCodexProbe/AppData/Local/cvp070-seal-r2/upgrade')
        area = root/'operations'/('release-cleanup-'+'a'*64)
        home = SimpleNamespace(root=root,os_name='windows')
        payload = area/'payload-000001'
        work = [(root/'runtime/slots/first', {'lib/'+'x'*92+'/example.py':{}}, payload)]
        self.assertEqual(root/'runtime/retire', _short_holding(home,work))
        work[0][1]['lib/'+'x'*180+'/example.py'] = {}
        with self.assertRaisesRegex(RecordError,'windows-local-path-required'):
            _short_holding(home,work)


class ReleaseCleanupTests(TestCase):
    def setUp(self):
        fixture = self.fixture = InstalledFixture()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.addCleanup(fixture.doCleanups)
        self.home = fixture.home
        self.cleanup = ReleaseCleanup(self.home)
        self.release = {}
        for sequence, name in ((2, 'second'), (3, 'third')):
            self.update(sequence, name)

    def download(self, sequence):
        fixture = self.fixture
        fixture.manifest['sequence'] = sequence
        archive, target = fixture.archive()
        target['custom']['colvia']['sequence'] = sequence
        return DownloadDouble(archive, target)

    def update(self, sequence, name, *, apply=True, checkpoint=lambda _: None):
        fixture = self.fixture
        trust = self.download(sequence)
        release = ReleaseUpdate(self.home, trust, channel='preview')
        preview = release.prepare(operation=name, target=fixture.config['target'])
        self.release[name] = (release, preview['receipt'], trust)
        if apply:
            release.apply(operation=name, receipt=preview['receipt'], checkpoint=checkpoint)

    def manager(self, trust, *args):
        entry = SimpleNamespace(home=self.home, lease=RuntimeLease(self.home.slots), git=lambda: None)
        with patch('colvia.manager_entry.https_fetcher') as fetcher, patch(
                'colvia.manager_entry.Trust', return_value=trust):
            result = run(parser(bound=True).parse_args(list(args)), entry)
        fetcher.return_value.close.assert_called_once_with()
        return result

    def test_update_does_not_construct_git(self):
        with patch('colvia.manager_entry.ProjectSetup', side_effect=AssertionError('unused setup')):
            result = self.manager(self.download(4), 'update', '--operation', 'fourth')
        self.assertEqual('updated', result['state'])

    def test_release_commands_never_read_git(self):
        entry = SimpleNamespace(home=self.home, lease=RuntimeLease(self.home.slots),
                                git=lambda: self.fail('release flow ran Git'))
        for argv in (['update'], ['update-resume','step','--receipt','r'],
                     ['update-refresh','step','--receipt','r','--renewal','n'],
                     ['update-rollback-preview','step','--receipt','r'],
                     ['update-rollback','step','--receipt','r','--rollback-receipt','s']):
            with self.subTest(argv=argv), patch('colvia.manager_entry.update_configuration',
                                               side_effect=InterruptedError('release dispatch')):
                with self.assertRaisesRegex(InterruptedError, 'release dispatch'):
                    run(parser(bound=True).parse_args(argv), entry)

    def test_batch_limit_never_leaves_the_new_download_behind(self):
        from colvia.codec import canonical_bytes
        def bounded(value):
            if isinstance(value, dict) and len(value.get('targets', [])) > 1:
                raise RecordError('metadata-structure-limit')
            return canonical_bytes(value)
        with patch('colvia.updates.release_cleanup.canonical_bytes', side_effect=bounded):
            result = self.manager(self.download(4), 'update', '--operation', 'z-last')
        self.assertEqual('updated', result['state'])
        self.assertEqual(['z-last'], result['cleanup']['archives'])
        self.assertFalse((self.home.root/'operations/z-last/release.zip').exists())
        self.assertEqual('release-cleanup-preview', self.cleanup.preview()['state'])

    def test_device_drift_in_completed_history_only(self):
        from colvia.codec import canonical_bytes, decode_canonical
        from colvia.updates.release_cleanup import digest

        def reseal(area, change):
            plan = decode_canonical((area/'plan.json').read_bytes())
            change(plan)
            raw = canonical_bytes(plan)
            receipt = digest(raw)
            seal = canonical_bytes(dict(version=1, receipt=receipt))
            for name, data in [('plan', raw), ('delete', seal), ('completed', seal)]:
                (area/(name+'.json')).write_bytes(data)
            return area.rename(area.with_name('release-cleanup-'+receipt))

        def legacy_plan(plan):
            # Old releases saved only device numbers, even on APFS.
            plan['home'] = self.home.files.directory_identity(self.home.root)
            plan['home'][0] += 1
            for row in plan['targets']:
                nodes = (row['slot'] or {}).get('nodes', {})
                for node in [row['archive'], *nodes.values()]:
                    if node:
                        node['identity'][0] = plan['home'][0]

        receipt = self.cleanup.preview()['receipt']
        self.cleanup.apply(receipt)
        old = self.home.root/'operations'/('release-cleanup-'+receipt)
        area = reseal(old, legacy_plan)
        released = {p.name:p.read_bytes() for p in area.iterdir()}
        self.assertEqual('nothing-to-clean', self.cleanup.preview()['state'])
        with self.assertRaisesRegex(RecordError, 'release-cleanup-unverified'):
            self.cleanup.apply(area.name.removeprefix('release-cleanup-'))
        result = self.manager(self.download(4), 'update', '--operation', 'fourth')
        self.assertEqual('release-cleanup-complete', result['cleanup']['state'])
        self.assertEqual(['fourth'], result['cleanup']['archives'])
        self.assertEqual(['second'], result['cleanup']['slots'])
        self.assertIn('backup_retention', result)
        self.assertEqual(released, {p.name:p.read_bytes() for p in area.iterdir()})
        self.assertEqual({'third','fourth'}, {p.name for p in (self.home.slots.root/'slots').iterdir()})

        for change in (
                lambda plan: plan['home'].__setitem__(1, plan['home'][1]+1),
                lambda plan: plan['home'].__setitem__(0, True),
                lambda plan: plan['targets'][0]['archive']['identity'].__setitem__(0, 0),
                lambda plan: plan['targets'][0].__setitem__('release_sha256', '0'*64)):
            area = reseal(area, change)
            with self.assertRaisesRegex(RecordError, 'release-cleanup-unverified'):
                self.cleanup.preview()
            for name, data in released.items():
                (area/name).write_bytes(data)
            area = area.rename(old.with_name('release-cleanup-'+digest(released['plan.json'])))
        (area/'completed.json').unlink()
        with self.assertRaisesRegex(RecordError, 'release-cleanup-home-changed'):
            self.cleanup.preview()

    def test_windows_cleanup_keeps_live_device_ids(self):
        with self.cleanup._locked() as (completed, protected), patch.object(
                self.home, 'os_name', 'windows'), patch(
                'colvia.updates.release_cleanup.directory_pin', side_effect=AssertionError('Darwin pin')):
            plan = self.cleanup._make_plan(completed, protected, set(), {}, archive_operation='third')
        self.assertEqual(self.home.files.directory_identity(self.home.root), plan['home'])
        archive, = plan['targets']
        self.assertEqual(plan['home'][0], archive['archive']['identity'][0])

    def test_ordinary_update_automatically_cleans_with_durable_receipt(self):
        _, before = self.home.slots.selection()
        retired_manifest = before['recovery']['manifest_sha256']
        trust = self.download(4)
        result = self.manager(trust, 'update', '--operation', 'fourth')
        self.assertEqual('updated', result['state'])
        cleanup = result['cleanup']
        self.assertEqual('release-cleanup-complete', cleanup['state'])
        self.assertEqual(['first', 'second'], cleanup['slots'])
        self.assertEqual(['first', 'fourth', 'second', 'third'], cleanup['archives'])
        self.assertGreater(cleanup['logical_bytes'], 0)
        self.assertEqual({'third', 'fourth'}, {p.name for p in (self.home.slots.root/'slots').iterdir()})
        self.assertTrue(completed_release_manifest(self.home, retired_manifest))
        self.assertFalse(completed_release_manifest(self.home, '0'*64))
        for operation in cleanup['archives']:
            self.assertFalse((self.home.root/'operations'/operation/'release.zip').exists())
        self.assertTrue(inventory(self.home))
        self.assertEqual(cleanup, self.cleanup.apply(cleanup['receipt']))
        self.assertEqual('updated', inspect_release(self.home, 'fourth')['state'])
        self.assertEqual(1, trust.calls)
        fixture = self.fixture
        with closing(self.home.store(fixture.authority.project, readonly=True)) as store:
            self.assertEqual(fixture.work_before, store.head(work_key('report')))
            self.assertEqual(fixture.root_before, store.root().ref)

    def test_ordinary_update_keeps_pending_update_payload_and_slots(self):
        self.update(4, 'pending', apply=False)
        result = self.manager(self.download(5), 'update', '--operation', 'fifth')
        cleanup = result['cleanup']
        self.assertEqual('release-cleanup-complete', cleanup['state'])
        self.assertEqual(['first'], cleanup['slots'])
        self.assertNotIn('pending', cleanup['archives'])
        self.assertTrue((self.home.root/'operations/pending/release.zip').is_file())
        self.assertEqual({'second', 'third', 'pending', 'fifth'},
                         {p.name for p in (self.home.slots.root/'slots').iterdir()})

    def test_ordinary_resume_cleans_after_a_completed_activation(self):
        def stop(phase):
            if phase == 'backed-up':
                raise InterruptedError(phase)
        with self.assertRaises(InterruptedError):
            self.update(4, 'resume-fourth', checkpoint=stop)
        self.assertTrue((self.home.root/'operations/resume-fourth/release.zip').is_file())
        self.assertFalse(list(self.home.root.glob('operations/release-cleanup-*')))
        _, receipt, trust = self.release['resume-fourth']
        result = self.manager(trust, 'update-resume', 'resume-fourth', '--receipt', receipt)
        self.assertEqual('updated', result['state'])
        cleanup = result['cleanup']
        self.assertEqual('release-cleanup-complete', cleanup['state'])
        self.assertIn('resume-fourth', cleanup['archives'])
        self.assertEqual(1, trust.calls)
        self.assertTrue(inventory(self.home))

    def test_resume_confirms_selected_activation_before_removing_its_download(self):
        def stop(phase):
            if phase == 'activated':
                raise InterruptedError(phase)
        operation = 'resume-fourth'
        with self.assertRaises(InterruptedError):
            self.update(4, operation, checkpoint=stop)
        area = self.home.root/'operations'
        release_zip = area/operation/'release.zip'
        completion = area/(operation+'-activate')/'completed.json'
        self.assertTrue(release_zip.is_file())
        self.assertFalse(completion.exists())
        self.assertEqual('activated-unrecorded', inspect_release(self.home, operation)['state'])
        _, receipt, trust = self.release[operation]
        entry = SimpleNamespace(home=self.home, lease=RuntimeLease(self.home.slots))
        for language, text in (('ko', '같은 실행을 재개'), ('en', 'Resume the same operation')):
            with self.subTest(language=language), StringIO() as output, redirect_stdout(output), patch(
                    'colvia.manager_entry.ui_text', side_effect=lambda ko, en: ko if language == 'ko' else en):
                self.assertEqual(0, main(['update-status', operation], entry=entry))
                self.assertIn(text, output.getvalue())
                from shlex import split

                command = split(output.getvalue().splitlines()[-1])
                self.assertEqual(command, [
                    str(self.home.root/'bin/colvia-manage'), '--management-root', str(self.home.root),
                    'update-resume', operation, '--receipt', receipt,
                ])
        # The selected slot must not make a fresh Windows install/update look
        # current or allow a higher release to replace the evidence.
        with patch.object(self.home, 'os_name', 'windows'), patch.object(trust, 'stage') as transfer:
            with self.assertRaisesRegex(RecordError, 'release-update-recovery-required') as error:
                ReleaseUpdate(self.home, trust, channel='preview').prepare(
                    operation='ordinary-retry', target=self.fixture.config['target'])
            self.assertEqual(operation, error.exception.operation)
            self.assertFalse((area/'ordinary-retry').exists())
            transfer.assert_not_called()
        self.assertFalse(completion.exists())
        backups = sorted((self.home.root/'backups').iterdir())
        result = self.manager(trust, 'update-resume', operation, '--receipt', receipt)
        self.assertEqual('updated', result['state'])
        self.assertEqual('release-cleanup-complete', result['cleanup']['state'])
        self.assertIn(operation, result['cleanup']['archives'])
        self.assertTrue(completion.is_file())
        self.assertFalse(release_zip.exists())
        self.assertEqual({'third', operation}, {
            self.home.slots.selection()[1][name]['slot'] for name in ('selected', 'recovery')})
        self.assertEqual('updated', inspect_release(self.home, operation)['state'])
        self.assertEqual(1, trust.calls)
        self.assertEqual(backups, sorted((self.home.root/'backups').iterdir()))
        again = self.manager(trust, 'update-resume', operation, '--receipt', receipt)
        self.assertEqual('updated', again['state'])
        self.assertEqual(1, trust.calls)
        self.assertTrue(inventory(self.home))

    def test_resume_preserves_archive_when_confirmed_record_state_is_unavailable(self):
        def stop(phase):
            if phase == 'activated':
                raise InterruptedError(phase)
        operation = 'no-completion-proof'
        with self.assertRaises(InterruptedError):
            self.update(4, operation, checkpoint=stop)
        release, receipt, trust = self.release[operation]
        area = self.home.root/'operations'
        archive = area/operation/'release.zip'
        before = archive.read_bytes()
        with patch.object(self.home, 'requirements', return_value=(set(), set(), [{'project':'changed'}])):
            with self.assertRaisesRegex(RecordError, 'manager-update-followup-required'):
                release.resume(operation=operation, receipt=receipt)
        self.assertEqual(before, archive.read_bytes())
        self.assertFalse((area/(operation+'-activate')/'completed.json').exists())
        self.assertEqual(1, trust.calls)

    def test_interrupted_automatic_cleanup_returns_the_existing_receipt(self):
        apply = ReleaseCleanup.apply
        def stop(phase):
            if phase == 'claimed':
                raise InterruptedError(phase)
        def interrupted(service, receipt):
            return apply(service, receipt, checkpoint=stop)
        with patch.object(ReleaseCleanup, 'apply', autospec=True, side_effect=interrupted):
            result = self.manager(self.download(4), 'update', '--operation', 'fourth')
        self.assertEqual('updated', result['state'])
        cleanup = result['cleanup']
        self.assertEqual('release-cleanup-resume-required', cleanup['state'])
        self.assertEqual(cleanup['receipt'], self.cleanup.preview()['receipt'])
        self.assertEqual('updated', inspect_release(self.home, 'fourth')['state'])
        self.assertEqual('release-cleanup-complete', self.cleanup.apply(cleanup['receipt'])['state'])

    def test_unknown_old_slot_does_not_accumulate_completed_downloads(self):
        unknown = self.home.slots.root/'slots/first/unknown.txt'
        unknown.write_bytes(b'keep')
        self.update(4, 'pending', apply=False)
        pending_archive = self.home.root/'operations/pending/release.zip'
        pending_bytes = pending_archive.read_bytes()
        for sequence, operation in ((5, 'fifth'), (6, 'sixth')):
            result = self.manager(self.download(sequence), 'update', '--operation', operation)
            self.assertEqual('updated', result['state'])
            self.assertEqual('release-cleanup-deferred', result['cleanup']['state'])
            archive = result['cleanup']['archive_cleanup']
            self.assertEqual([operation], archive['archives'])
            self.assertEqual([], archive['slots'])
            self.assertEqual(archive, self.cleanup.apply(archive['receipt']))
            area = self.home.root/'operations'/operation
            self.assertFalse((area/'release.zip').exists())
            self.assertTrue((area/'release.json').is_file())
            self.assertEqual(b'keep', unknown.read_bytes())
            self.assertEqual(pending_bytes, pending_archive.read_bytes())
        self.assertTrue((self.home.root/'operations/first/release.zip').is_file())
        self.assertEqual('sixth', self.home.slots.selection()[1]['selected']['slot'])
        self.assertEqual('fifth', self.home.slots.selection()[1]['recovery']['slot'])
        fixture = self.fixture
        with closing(self.home.store(fixture.authority.project, readonly=True)) as store:
            self.assertEqual(fixture.work_before, store.head(work_key('report')))
            self.assertEqual(fixture.root_before, store.root().ref)

    def test_interrupted_archive_fallback_resumes_the_scoped_receipt(self):
        (self.home.slots.root/'slots/first/unknown.txt').write_bytes(b'keep')
        apply = ReleaseCleanup.apply

        def stop(phase):
            if phase == 'claimed':
                raise InterruptedError(phase)

        def interrupted(service, receipt, **kwargs):
            return apply(service, receipt, checkpoint=stop, **kwargs)

        with patch.object(ReleaseCleanup, 'apply', autospec=True, side_effect=interrupted):
            result = self.manager(self.download(4), 'update', '--operation', 'fourth')
        self.assertEqual('updated', result['state'])
        cleanup = result['cleanup']
        self.assertEqual('release-cleanup-resume-required', cleanup['state'])
        self.assertEqual(cleanup['receipt'], self.cleanup.preview()['receipt'])
        final = self.cleanup.apply(cleanup['receipt'])
        self.assertEqual(['fourth'], final['archives'])
        self.assertEqual([], final['slots'])
        self.assertEqual(b'keep', (self.home.slots.root/'slots/first/unknown.txt').read_bytes())

    def test_already_current_does_not_trigger_automatic_cleanup(self):
        trust = self.release['third'][2]
        result = self.manager(trust, 'update', '--operation', 'current')
        self.assertEqual('current', result['state'])
        self.assertNotIn('cleanup', result)
        self.assertTrue((self.home.root/'operations/third/release.zip').is_file())

    def test_only_latest_and_recovery_remain_and_history_resumes_without_zip(self):
        review = self.cleanup.preview()
        self.assertEqual(review['archives'], ['first', 'second', 'third'])
        self.assertEqual(review['slots'], ['first'])
        self.assertGreater(review['logical_bytes'],0)
        self.assertTrue((self.home.root/'operations/third/release.zip').is_file())
        result = self.cleanup.apply(review['receipt'])
        self.assertEqual(result['state'],'release-cleanup-complete')
        self.assertEqual(self.cleanup.apply(review['receipt']), result)
        self.assertEqual(self.cleanup.preview()['state'],'nothing-to-clean')
        self.assertEqual({p.name for p in (self.home.slots.root/'slots').iterdir()}, {'second','third'})
        self.assertEqual('third', RuntimeLease(self.home.slots).verified.slot)
        self.assertTrue(self.home.slots.recovery_launch(read_requirements=())[0].endswith('/second/bin/python'))
        for name in ('first','second','third'):
            area=self.home.root/'operations'/name
            self.assertFalse((area/'release.zip').exists())
            self.assertTrue(any((area/key).is_file() for key in ('prepared.json','release.json')))
        release, receipt, trust = self.release['third']
        downloads = trust.calls
        self.assertEqual(release.resume(operation='third', receipt=receipt)['state'],'updated')
        self.assertEqual(trust.calls,downloads)
        self.assertEqual(inspect_release(self.home,'third')['state'],'updated')
        fixture = self.fixture
        with closing(self.home.store(fixture.authority.project, readonly=True)) as store:
            work = WorkService(store,LocalWorkspace(store,fixture.project,W,locator_reader=lambda:fixture.locator))
            self.assertEqual(store.head(work_key('report')), fixture.work_before)
            self.assertEqual(store.root().ref, fixture.root_before)
            self.assertEqual(work.view('report')['revision'],1)

    def test_pending_preparation_preserves_its_zip_and_both_recovery_sources(self):
        self.update(4,'fourth',apply=False)
        review=self.cleanup.preview()
        self.assertNotIn('fourth',review['archives'])
        self.assertNotIn('fourth',review['slots'])
        self.assertNotIn('third',review['slots'])
        self.assertNotIn('second',review['slots'])
        self.cleanup.apply(review['receipt'])
        self.assertTrue((self.home.root/'operations/fourth/release.zip').is_file())
        release, receipt, _ = self.release['fourth']
        self.assertEqual(release.resume(operation='fourth',receipt=receipt)['state'],'updated')

    def test_lost_rename_and_partial_deletion_resume_exact_receipt(self):
        def stop(phase):
            if phase == boundary:
                raise InterruptedError(phase)
        receipt=self.cleanup.preview()['receipt']
        for boundary in ('claimed','removed'):
            with self.assertRaisesRegex(InterruptedError,boundary):
                self.cleanup.apply(receipt,checkpoint=stop)
            self.assertEqual(self.cleanup.preview()['receipt'],receipt)
            with self.assertRaisesRegex(RecordError,'release-cleanup-resume-required'):
                inventory(self.home)
            with self.assertRaisesRegex(RecordError,'release-cleanup-resume-required'):
                self.fixture.removal.preview('test-uninstall')
        self.assertEqual('release-cleanup-complete',self.cleanup.apply(receipt)['state'])
        self.assertTrue(inventory(self.home))

    def test_short_holding_resumes_legacy_claim_and_rechecks_members_before_deletion(self):
        review = self.cleanup.preview()
        receipt = review['receipt']
        area = self.home.root/'operations'/('release-cleanup-'+receipt)
        holding = self.home.root/'runtime'/'retire'

        def stop_after_legacy_claim(phase):
            if phase == 'claimed' and (area/'payload-000001').is_dir():
                raise InterruptedError('legacy claim')

        with self.assertRaisesRegex(InterruptedError,'legacy claim'):
            self.cleanup.apply(receipt,checkpoint=stop_after_legacy_claim)
        self.assertEqual(receipt,self.cleanup.preview()['receipt'])
        path = area/'payload-000001'/'manifest.json'
        original = path.read_bytes()
        path.write_bytes(b'changed')
        with patch('colvia.updates.release_cleanup._short_holding',return_value=holding):
            with self.assertRaisesRegex(RecordError,'release-cleanup-unverified'):
                self.cleanup.apply(receipt)
            self.assertFalse((area/'delete.json').exists())
            self.assertTrue((holding/'payload-000000').is_file())
            self.assertFalse(path.exists())
            (holding/'payload-000001'/'manifest.json').write_bytes(original)
            final = self.cleanup.apply(receipt)
            self.assertFalse(holding.exists())
            self.assertEqual(final,self.cleanup.apply(receipt))
        self.assertEqual('release-cleanup-complete',final['state'])
        self.assertEqual('nothing-to-clean',self.cleanup.preview()['state'])
        self.assertEqual({'second','third'}, {p.name for p in (self.home.slots.root/'slots').iterdir()})
        self.assertTrue(inventory(self.home))

    def test_late_unknown_file_in_retired_slot_blocks_resume(self):
        def stop(phase):
            if phase == 'retired':
                raise InterruptedError(phase)
        receipt=self.cleanup.preview()['receipt']
        with self.assertRaises(InterruptedError):
            self.cleanup.apply(receipt,checkpoint=stop)
        area=self.home.root/'operations'/('release-cleanup-'+receipt)
        slot=next(path for path in area.glob('payload-*') if path.is_dir())
        unknown=slot/'unknown.txt'
        unknown.write_bytes(b'retain')
        with self.assertRaisesRegex(RecordError,'release-cleanup-unverified'):
            self.cleanup.apply(receipt)
        self.assertEqual(unknown.read_bytes(),b'retain')
        self.assertTrue((slot/'manifest.json').is_file())
        self.assertFalse((area/'completed.json').exists())
        unknown.unlink()
        self.assertEqual(self.cleanup.apply(receipt)['state'],'release-cleanup-complete')

    def test_empty_plan_directory_resumes_without_an_unbound_deletion(self):
        receipt=self.cleanup.preview()['receipt']
        incomplete=self.home.root/'operations'/('release-cleanup-'+receipt)
        self.home.files.create_directory(incomplete)
        self.assertEqual(self.cleanup.preview()['receipt'],receipt)
        self.assertTrue((self.home.root/'operations/first/release.zip').is_file())
        self.assertEqual('release-cleanup-complete',self.cleanup.apply(receipt)['state'])

    def test_slot_extra_file_and_stale_receipt_refuse_without_deleting(self):
        review=self.cleanup.preview()
        unexpected=self.home.slots.root/'slots/first/unknown.txt'
        unexpected.write_bytes(b'retain')
        with self.assertRaisesRegex(RecordError,'release-cleanup-unverified|slot-inventory-mismatch|observation-byte-limit'):
            self.cleanup.apply(review['receipt'])
        self.assertEqual(unexpected.read_bytes(),b'retain')
        self.assertTrue((self.home.root/'operations/first/release.zip').is_file())
        self.assertFalse(any(self.home.root.glob('operations/release-cleanup-*')))
        unexpected.unlink()
        self.update(4,'fourth')
        with self.assertRaisesRegex(RecordError,'release-cleanup-review-changed'):
            self.cleanup.apply(review['receipt'])

    def test_active_maintenance_prevents_cleanup_and_rollback_still_works(self):
        self.cleanup.apply(self.cleanup.preview()['receipt'])
        def stop(phase):
            if phase == 'native-entry-after-install':
                raise InterruptedError(phase)
        fixture=self.fixture
        fixture.content['bin/colvia']=b'changed native fixture'
        from hashlib import sha256
        row=next(row for row in fixture.manifest['inventory'] if row['path']=='bin/colvia')
        row.update(size=len(fixture.content['bin/colvia']),sha256=sha256(fixture.content['bin/colvia']).hexdigest())
        with self.assertRaises(InterruptedError):
            self.update(4,'fourth',checkpoint=stop)
        with self.assertRaisesRegex(RecordError,'release-cleanup-maintenance-pending'):
            self.cleanup.preview()
        release, receipt, _=self.release['fourth']
        view=release.rollback_preview(operation='fourth',receipt=receipt)
        self.assertEqual('rolled-back',release.rollback(operation='fourth',receipt=receipt,
                          rollback_receipt=view['rollback_receipt'])['state'])
        self.assertTrue((self.home.root/'operations/fourth/release.zip').exists())

    def test_next_update_can_retire_the_previous_recovery_slot(self):
        self.cleanup.apply(self.cleanup.preview()['receipt'])
        self.update(4,'fourth')
        review=self.cleanup.preview()
        self.assertEqual(review['archives'],['fourth'])
        self.assertEqual(review['slots'],['second'])
        self.cleanup.apply(review['receipt'])
        self.assertTrue(inventory(self.home))
        self.assertEqual({p.name for p in (self.home.slots.root/'slots').iterdir()}, {'third','fourth'})

    def test_complete_removal_can_verify_completed_cleanup(self):
        self.cleanup.apply(self.cleanup.preview()['receipt'])
        with patch('colvia.updates.purge.standard_account'):
            service=CompleteRemoval(self.home.root,self.home.files,'macos','arm64','test-release-cleanup')
        (self.home.root/'operations'/'.DS_Store').write_bytes(b'metadata')
        review=service.preview(True)
        self.assertIn('operations/.DS_Store', review['unrecorded_items'])
        self.assertEqual(review['state'],'purge-preview')
        self.assertEqual(service.apply(review['receipt'],exclude=True)['state'],'account-removed')
        self.assertFalse(self.home.root.exists())
