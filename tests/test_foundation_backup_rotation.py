"""Synthetic update homes only. Native NTFS and signed installations qualify separately."""
from contextlib import nullcontext
import ctypes
import os
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia.backup_service import backup_audit_paths, export_backup, published_backup_stamp
from colvia.codec import RecordError, canonical_bytes, decode_canonical
from colvia.updates.backup_retention import rotate, _dispose
from colvia.updates.purge import CompleteRemoval
from colvia.updates.purge_inventory import check_tree, inventory
import test_foundation_release_cleanup as fixtures
import test_foundation_same_update_backup as windows


class RotationTests(TestCase):
    def setUp(self):
        self.f = fixtures.ReleaseCleanupTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.home = self.f.home
        self.project, = self.home.projects()
        self.base = self.home.root/'backups'
        self.old = self.export('second')
        self.prev = self.export('third')
        self.receipt = self.home.authority(self.project).root/'last-export.json'

    def export(self, name):
        return self.base/(name+'-activate')/(self.project+'.colvia-export')

    def run_update(self, n=4):
        r = self.f.manager(self.f.download(n), 'update', '--operation', 'update-'+str(n))
        self.assertEqual('updated', r['state'])
        return r['backup_retention']

    def test_repeated_success_and_manual_export_preserved(self):
        manual = self.base.parent.parent/'manual.colvia-export'
        manual.write_bytes(self.prev.read_bytes())
        before = self.home.requirements()
        for n in range(4, 7):
            with self.subTest(n=n):
                result = self.run_update(n)
                self.assertEqual(1, result['removed'])
                self.assertGreater(result['logical_bytes'], 0)
                self.assertFalse(result['deferred'])
                self.assertEqual(2, len(list(self.base.glob('*/*.colvia-export'))))
                self.assertTrue(self.export('update-'+str(n)).exists())
                self.assertEqual(before, self.home.requirements())
                self.assertEqual(manual.read_bytes(), self.export('update-'+str(n)).read_bytes())
                self.assertTrue(inventory(self.home))
        self.assertTrue(self.export('update-5').exists())
        self.assertFalse(self.export('update-4').exists())
        for pattern in ('a-*.db','*-audit.sqlite3'):
            self.assertFalse(list((self.home.root/'operations').rglob(pattern)))
        with patch('colvia.updates.purge.standard_account'):
            removal = CompleteRemoval(self.home.root, self.home.files, 'macos','arm64','rotate-purge')
        preview = removal.preview(True)
        self.assertEqual('account-removed', removal.apply(preview['receipt'],exclude=True)['state'])
        self.assertTrue(manual.exists())

    def test_no_third_copy_and_no_unrecorded_loss(self):
        self.assertEqual(0, rotate(self.home,'third')['removed'])
        self.assertTrue(self.old.exists())
        self.old.unlink()
        self.assertTrue(self.run_update()['deferred'])
        with self.assertRaises((RecordError, FileNotFoundError)):
            inventory(self.home)

    def test_replaced_stale_and_changed_survivor_are_not_used(self):
        self.f.update(4, 'fourth')
        content = self.prev.read_bytes()
        self.prev.write_bytes(b'bad')
        self.assertTrue(rotate(self.home, 'fourth')['deferred'])
        self.assertTrue(self.old.exists())
        self.prev.write_bytes(content)
        self.assertTrue(rotate(self.home, 'fourth')['deferred'])
        self.assertTrue(self.old.exists())

    def test_symlink_and_hard_link_are_not_followed(self):
        self.f.update(4, 'fourth')
        self.old.unlink()
        self.old.symlink_to(self.prev)
        self.assertTrue(rotate(self.home,'fourth')['deferred'])
        self.assertTrue(self.old.is_symlink())
        self.old.unlink()
        os.link(self.prev, self.old)
        self.assertTrue(rotate(self.home,'fourth')['deferred'])
        self.assertTrue(self.old.samefile(self.prev))

    def test_last_receipt_and_incomplete_are_protected(self):
        self.f.update(4,'fourth')
        last = decode_canonical(self.receipt.read_bytes())
        self.receipt.write_bytes(canonical_bytes(dict(last,destination=str(self.old))))
        self.assertEqual(0,rotate(self.home,'fourth')['removed'])
        self.assertTrue(self.old.exists())
        self.receipt.write_bytes(canonical_bytes(last))
        (self.home.root/'operations/second-activate/completed.json').unlink()
        self.assertEqual(0,rotate(self.home,'fourth')['removed'])
        self.assertTrue(self.old.exists())

    def test_lost_identity_from_legacy_backup(self):
        path = self.home.root/'operations/second-activate/prepared.json'
        record = decode_canonical(path.read_bytes())
        record['backups'][0].pop('file_stamp_sha256')
        path.write_bytes(canonical_bytes(record))
        result = self.run_update()
        self.assertEqual(1, result['preserved'])
        self.assertTrue(self.old.exists())
        self.assertEqual(1,self.run_update(5)['removed'])
        self.assertTrue(self.old.exists())

    def test_interruptions_and_purge(self):
        self.f.update(4,'fourth')
        for phase in ('before-intent','before-retire','retired'):
            def interrupt(point):
                if phase == point:
                    raise InterruptedError(point)
            self.assertTrue(rotate(self.home,'fourth',checkpoint=interrupt)['deferred'])
            self.assertEqual(phase!='retired', self.old.exists())
            if phase == 'before-retire':
                self.assertTrue(inventory(self.home))
        self.assertFalse(rotate(self.home,'fourth')['deferred'])
        self.assertTrue(inventory(self.home))
        self.old.write_bytes(b'replacement')
        with self.assertRaises(RecordError):
            inventory(self.home)
        self.assertTrue(rotate(self.home,'fourth')['deferred'])
        self.assertEqual(b'replacement',self.old.read_bytes())

    def test_exact_intent_does_not_authorize_a_substitution(self):
        self.f.update(4,'fourth')
        def change(point):
            if point == 'before-retire':
                self.old.unlink()
                self.old.write_bytes(b'other')
        self.assertTrue(rotate(self.home,'fourth',checkpoint=change)['deferred'])
        self.assertEqual(b'other', self.old.read_bytes())

    def test_initial_legacy_upgrade_waits_for_two_proven_copies(self):
        for op in ('second', 'third'):
            path = self.home.root/'operations'/(op+'-activate')/'prepared.json'
            record = decode_canonical(path.read_bytes())
            record['backups'][0].pop('file_stamp_sha256')
            path.write_bytes(canonical_bytes(record))
        result = self.run_update()
        self.assertFalse(result['deferred'])
        self.assertEqual(0, result['removed'])
        self.assertEqual(0,self.run_update(5)['removed'])
        self.assertEqual(1,self.run_update(6)['removed'])
        self.assertTrue(self.old.exists() and self.prev.exists())
        self.assertTrue(inventory(self.home))

    def test_stale_export_does_not_block_other_eligible_exports(self):
        self.old.write_bytes(b'changed')
        self.assertTrue(self.run_update()['deferred'])
        self.assertEqual(1,self.run_update(5)['removed'])
        self.assertEqual(b'changed',self.old.read_bytes())
        self.assertFalse(self.prev.exists())

    def test_unavailable_audit_identity_keeps_export_and_audit_verifiable(self):
        with patch('colvia.platforms.owned_install_files._info',side_effect=PermissionError):
            self.f.update(4,'fourth')
        path = self.home.root/'operations/fourth-activate/prepared.json'
        self.assertTrue(decode_canonical(path.read_bytes())['backups'][0]['audit_cleanup_deferred'])
        self.run_update(5)
        self.run_update(6)
        self.assertTrue(self.export('fourth').exists())
        self.assertTrue(inventory(self.home))

    def test_interrupted_legacy_audit_blocks_a_second_backup_for_the_same_operation(self):
        from colvia.graph import AuditBudget
        from colvia.records import application_registry

        scratch=self.home.root/'legacy-backup-audit'
        self.home.files.create_directory(scratch)
        destination=self.base/'manual.colvia-export'
        compact,legacy=backup_audit_paths(scratch,'manual-save')
        self.home.files.create(legacy,b'interrupted audit')
        before=self.home.requirements()
        with self.assertRaises(FileExistsError):
            export_backup(self.home.authority(self.project),destination=destination,scratch=scratch,
                          operation='manual-save',graph_budget=AuditBudget(1000,8000,1024*1024),
                          registry=application_registry())
        self.assertEqual(b'interrupted audit',legacy.read_bytes())
        self.assertFalse(compact.exists())
        self.assertFalse(destination.exists())
        self.assertEqual(before,self.home.requirements())

    def test_inventory_recognizes_legacy_and_compact_audits_by_their_operation(self):
        for release, name in ((4,'fourth'), (5,'fifth')):
            with patch('colvia.platforms.owned_install_files._info',side_effect=PermissionError):
                self.f.update(release,name)
        first = self.home.root/'operations'/'fourth-activate'/self.project
        second = self.home.root/'operations'/'fifth-activate'/self.project
        old_compact, old_legacy = backup_audit_paths(first,'fourth-activate-'+self.project)
        new_compact, new_legacy = backup_audit_paths(second,'fifth-activate-'+self.project)
        self.assertTrue(old_compact.is_file() and new_compact.is_file())
        old_bytes = old_compact.read_bytes()
        new_bytes = new_compact.read_bytes()
        old_compact.rename(old_legacy)
        expected = inventory(self.home)
        for audit in (old_legacy,new_compact):
            self.assertIn(audit.relative_to(self.home.root).as_posix(),expected)

        new_legacy.write_bytes(new_bytes)
        try:
            with self.assertRaisesRegex(RecordError,'purge-backup-audit-changed'):
                inventory(self.home)
            self.assertEqual(new_legacy.read_bytes(),new_bytes)
        finally:
            new_legacy.unlink()
        unknown=second/'a-foreign.db'
        unknown.write_bytes(new_bytes)
        try:
            with self.assertRaisesRegex(RecordError,'purge-unclaimed-account-item'):
                check_tree(self.home.root,self.home.files,inventory(self.home))
            self.assertEqual(new_compact.read_bytes(),new_bytes)
            self.assertEqual(old_legacy.read_bytes(),old_bytes)
        finally:
            unknown.unlink()

    def test_post_commit_exception_keeps_update_success(self):
        with patch('colvia.updates.backup_retention.verify_published_backup',side_effect=RuntimeError):
            self.assertTrue(self.run_update()['deferred'])
        self.assertTrue(self.old.exists())
        with patch('colvia.updates.backup_retention._collect',side_effect=RuntimeError):
            self.assertTrue(self.run_update(5)['deferred'])
        self.assertTrue(self.old.exists())

    def test_failed_cleanup_is_not_a_failed_activation(self):
        with patch('colvia.updates.backup_retention._dispose',side_effect=PermissionError):
            self.assertTrue(self.run_update()['deferred'])
        self.assertTrue(self.old.exists())
        self.assertEqual(1,rotate(self.home,'update-4')['removed'])
        self.assertTrue(inventory(self.home))

    def test_independent_projects_start_in_different_versions(self):
        from colvia.storage.authority import Authority
        other = '12345678-1234-4321-8123-123456789abc'
        Authority.create(self.home.root/'authorities'/other,project=other,
                         instance='second-instance',generation='second-generation',files=self.home.files)
        for n in (4, 5, 6):
            self.assertFalse(self.run_update(n)['deferred'])
            self.assertEqual(2,len(list(self.base.glob('*/'+self.project+'.colvia-export'))))
            self.assertEqual(min(2,n-3),len(list(self.base.glob('*/'+other+'.colvia-export'))))

    def test_recovery_slot_and_mismatched_generation(self):
        self.f.update(4,'fourth')
        _, selected = self.home.slots.selection()
        previous = decode_canonical((self.home.root/'operations/third/release.json').read_bytes())['before']
        # A different selection is not a normal rotation.
        with patch.object(self.home.slots, 'selection',return_value=(b'',dict(selected,recovery=previous['selected']))):
            self.assertTrue(rotate(self.home,'fourth')['deferred'])
        path=self.home.root/'operations/third-activate/prepared.json'
        prepared=decode_canonical(path.read_bytes())
        prepared['states'][0]['pointer']['generation']='other-generation'
        path.write_bytes(canonical_bytes(prepared))
        self.assertTrue(rotate(self.home,'fourth')['deferred'])
        self.assertTrue(self.old.exists())

    def test_survivor_changes_during_retirement(self):
        self.f.update(4,'fourth')
        def edit(point):
            if point == 'before-retire':
                self.prev.write_bytes(b'changed')
        self.assertTrue(rotate(self.home,'fourth',checkpoint=edit)['deferred'])
        self.assertTrue(self.old.exists())

    def test_changed_sequence_or_mtime_cannot_make_a_copy_eligible(self):
        self.f.update(4,'fourth')
        p=self.home.root/'operations/third-activate/completed.json'
        before=p.read_bytes()
        done=decode_canonical(before)
        done['selection']['high_sequence']=4
        p.write_bytes(canonical_bytes(done))
        self.assertTrue(rotate(self.home,'fourth')['deferred'])
        p.write_bytes(before)
        os.utime(self.prev,(1,1))
        self.assertTrue(rotate(self.home,'fourth')['deferred'])
        self.assertTrue(self.old.exists())

    def test_mac_tampered_interrupted_export_not_reused(self):
        def stop(phase):
            if phase == 'backed-up':
                raise InterruptedError()
        with self.assertRaises(InterruptedError):
            self.f.update(4,'fourth',checkpoint=stop)
        self.export('fourth').write_bytes(b'changed')
        service, receipt, _ = self.f.release['fourth']
        self.assertEqual('updated', service.resume(operation='fourth',receipt=receipt)['state'])
        self.assertEqual(b'changed',self.export('fourth').read_bytes())
        self.assertEqual(1,len(list(self.base.glob('fourth-resume-*/*.colvia-export'))))


class WindowsProtocolTests(TestCase):
    def test_windows_backup_protocol_and_rotation(self):
        f = windows.SameUpdateBackupTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.interrupt()
        f.resume()
        # The fixture contains Mac package descriptors and synthetic Windows
        # exports. Reuse the descriptor checks with its original platform.
        self.assertEqual(1, rotate(f.home,'same')['removed'])
        self.assertEqual(2, len(list((f.home.root/'backups').glob('*/*.colvia-export'))))
        self.assertTrue(inventory(f.home))

    def test_native_disposition_is_bound_to_the_exclusive_handle(self):
        api = Mock()
        api.W.BOOL = ctypes.c_int
        api.ancestors.return_value = nullcontext()
        api.opened.return_value = nullcontext(7)
        state = dict(identity=(1,'aa',2),links=1,size=25,write=11,change=15,directory=False)
        api.state.return_value = state
        files = Mock(api=api)
        stamp = published_backup_stamp(((1,'aa',2),1,25,11,15))
        from pathlib import Path
        path = Path('test.colvia-export')
        for key, value in [('change',16),('identity',(1,'ab',2)),('links',2),('directory',True)]:
            with self.subTest(key=key), self.assertRaises(RecordError):
                api.state.return_value = dict(state,**{key:value})
                _dispose(files,path,stamp)
        api.SetFileInformationByHandle.assert_not_called()
        api.state.return_value = state
        _dispose(files,path,stamp)
        api.opened.assert_called_with(path,access=0x80030000,share=0)
        self.assertEqual((7,4),api.SetFileInformationByHandle.call_args.args[:2])
