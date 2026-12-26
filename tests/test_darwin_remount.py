"""Exercise new processes on the same APFS files with a different live device."""
from contextlib import ExitStack, contextmanager
import os
import sys
import unittest
from unittest.mock import patch

from colvia.codec import RecordError, canonical_bytes
from colvia.knowledge import document_stream, profile_path
from colvia.knowledge_scope import ScopeManager
from colvia.updates.initial_home import home_pin
import test_complete_removal as removal
import test_knowledge_agent_credentials as knowledge
import test_scoped_git_candidate as scoped


@contextmanager
def remount(delta=100):
    def moved(fn):
        def wrapper(*args, **kwargs):
            state = fn(*args, **kwargs)
            fields, extra = state.__reduce__()[1]
            return os.stat_result(fields[:2]+(state.st_dev+delta,)+fields[3:], extra)
        return wrapper
    with ExitStack() as stack:
        for name in ('stat','lstat','fstat'):
            stack.enter_context(patch.object(os, name, moved(getattr(os, name))))
        yield


@contextmanager
def another_volume():
    from colvia.platforms.darwin_location import persistent_identity
    from colvia.binding import DARWIN_VOLUME

    def wrong(fd, info):
        return DARWIN_VOLUME+'00000000-0000-4000-8000-000000000001', persistent_identity(fd, info)[1]
    with patch('colvia.platforms.darwin_location.persistent_identity', wrong):
        yield


class RecoveryRouteTests(unittest.TestCase):
    def test_windows_routes_never_read_darwin_state(self):
        from colvia.scoped_git import ScopedGitWork
        from unittest.mock import Mock
        port = Mock(spec=['describe_recovery_target','describe_batch_target','describe_parent_preparation_target'])
        def read(recovery, preparing=False):
            return ScopedGitWork.recovery_target(None, port, {}, 0, {'path':'file'}, {'metadata':{}},
                                                 recovery, {}, preparing=preparing)
        with patch.object(sys, 'platform', 'win32'):
            self.assertIs(read({}), port.describe_recovery_target.return_value)
            self.assertIs(read({'before':{}}), port.describe_batch_target.return_value)
            self.assertIs(read(None, True), port.describe_parent_preparation_target.return_value)
            self.assertEqual('scoped-git-reservation-invalid', read(None)['reason'])


@unittest.skipUnless(sys.platform=='darwin', 'APFS only')
class RemountTests(unittest.TestCase):
    def fixture(self, cls):
        value = cls()
        value.setUp()
        self.addCleanup(value.doCleanups)
        self.addCleanup(value.tearDown)
        return value

    def test_direct_document_scope_search_and_replacement(self):
        f = self.fixture(knowledge.AgentCredentialTests)
        folder = f.fixture
        path = folder.docs/'test.md'
        path.write_text('# winter audit\n')
        f.approve('--file', str(path), '--agent')
        profile = profile_path(folder.home, folder.binding[0])
        saved = profile.read_bytes()

        def status():
            return ScopeManager.file_scope(folder.entry,folder.root,'docs/test.md')['status']

        with remount():
            self.assertEqual('included',status())
            for options in ((), ('--agent',)):
                self.assertEqual(1,len(f.cli('search','winter audit',*options)['results']))
        self.assertEqual(saved, profile.read_bytes())
        path.write_text('# winter audit revised\n')
        self.assertTrue(f.cli('search','revised')['results'])
        self.assertFalse(f.cli('search','revised','--agent')['results'])
        replaced = path.with_name('copy.md')
        replaced.write_bytes(path.read_bytes())
        replaced.replace(path)
        self.assertEqual('review',status())
        self.assertFalse(f.cli('search','winter audit')['results'])

    def test_direct_document_legacy_and_live_replacement(self):
        import json
        f = self.fixture(knowledge.AgentCredentialTests)
        folder = f.fixture
        path = folder.docs/'legacy.md'
        path.write_text('# winter audit\n')
        f.approve('--file', str(path))
        profile = profile_path(folder.home, folder.binding[0])
        record = json.loads(profile.read_bytes())
        pin, = record['pins'].values()
        pin['identity'] = list(map(str,(path.stat().st_dev,path.stat().st_ino)))
        saved = canonical_bytes(record)
        profile.write_bytes(saved)
        self.assertTrue(f.cli('search','winter audit')['results'])
        with remount():
            self.assertFalse(f.cli('search','winter audit')['results'])
        path.write_text('# winter audit edited\n')
        self.assertFalse(f.cli('search','winter audit')['results'])
        self.assertEqual(saved,profile.read_bytes())
        with self.assertRaisesRegex(RecordError,'knowledge-document-changed'):
            with document_stream(path,1024) as (stream, _, _):
                stream.read()
                path.rename(path.with_name('old.md'))
                path.write_text('# winter audit edited\n')

    def test_purge_resumes_twice_and_refuses_another_volume(self):
        f = self.fixture(removal.RemovalTests)
        root = f.home.root
        files = f.home.files
        marker = dict(final_root=str(root), identity=home_pin(files,root,files.directory_identity(root)))
        files.create(root/'initial-install.json',canonical_bytes(marker))
        receipt = f.purge.preview(True)['receipt']

        def stop(phase):
            if phase in ('inventory-saved','claimed'):
                raise InterruptedError()
        with self.assertRaises(InterruptedError):
            f.purge.apply(receipt,exclude=True,checkpoint=stop)
        approved = f.purge.journal/'approved.json'
        before = approved.read_bytes()
        with another_volume(), self.assertRaises(RecordError):
            f.purge.apply(receipt,resume=True)
        self.assertEqual(before, approved.read_bytes())
        self.assertTrue(root.exists())
        with remount(), self.assertRaises(InterruptedError):
            f.purge.apply(receipt,resume=True,checkpoint=stop)
        self.assertTrue(f.purge.held.exists())
        with remount(200):
            result = f.purge.apply(receipt,resume=True)
        self.assertEqual('account-removed',result['state'])
        self.assertEqual(b'User rules.\n',f.rules.read_bytes())
        self.assertFalse(f.purge.held.exists())

    def test_effect_after_process_loss_and_remount(self):
        f = self.fixture(scoped.ScopedGitTests)
        f.add_multi_targets()
        revision = f.multi_revision()
        f.terminate_after(revision,0)
        partial = [(f.root/name).read_bytes() for name in f.names]
        self.assertEqual([f.after[f.names[0]],*(f.before[name] for name in f.names[1:])], partial)
        with another_volume():
            f.accept(revision,error='effect-port-identity-mismatch')
        self.assertEqual(partial,[(f.root/name).read_bytes() for name in f.names])
        with remount():
            preview = f.cli('recovery-preview')
            self.assertTrue(preview)
            result = f.accept(revision)
        self.assertEqual('acceptance',result['state'])
        self.assertEqual(1,f.stored_acceptances())
        for name in f.names:
            self.assertEqual(f.after[name],(f.root/name).read_bytes())
        f.original_and_index()

    def test_first_publication_survives_device_change(self):
        from colvia.updates.initial_files import InitialFiles
        from colvia.codec import decode_canonical
        f = self.fixture(removal.RemovalTests)
        publication, = (f.home.root/'operations').glob('*/publication.json')
        plan = decode_canonical(publication.read_bytes())
        service = InitialFiles(f.home, publication.parent.name, plan['target'], (f.home.root/'bin/colvia').read_bytes())
        service.verify_final()
        with remount():
            service.verify_final()

    def test_legacy_marker_requires_anchor_and_fresh_removal(self):
        from colvia.codec import decode_canonical
        from colvia.platforms.darwin_effects import DarwinEffects
        init = DarwinEffects.__init__
        def old_effect(port, *args, **options):
            init(port, *args, **dict(options,legacy=True))
        with patch.object(DarwinEffects, '__init__', old_effect):
            f = self.fixture(removal.RemovalTests)
        root = f.home.root
        old = f.home.files.directory_identity(root)
        publication, = (root/'operations').glob('*/publication.json')
        plan = decode_canonical(publication.read_bytes())
        plan['home'] = old
        plan['stage_identity'] = f.home.files.directory_identity(publication.parent/plan['stage'])
        for node in plan['nodes']:
            node['snapshot']['identity'][0] = old[0]
        publication.write_bytes(canonical_bytes(plan))
        config = decode_canonical((root/'updates.json').read_bytes())
        state = root/'trust/state.json'
        state.write_bytes(canonical_bytes(dict(decode_canonical(state.read_bytes()),anchor_sha256='e'*64)))
        marker = dict(version=1,final_root=str(root),identity=old,anchor_sha256='d'*64,config=config)
        path = root/'initial-install.json'
        f.home.files.create(path,canonical_bytes(marker))
        with remount(), self.assertRaisesRegex(RecordError,'purge-initial-home-changed'):
            f.purge.preview(True)
        marker['anchor_sha256'] = 'e'*64
        # Install A, connect later on B, then review removal on C.
        marker['identity'] = [old[0]+1,old[1]]
        plan['home'] = marker['identity']
        plan['stage_identity'][0] = old[0]+1
        for node in plan['nodes']:
            node['snapshot']['identity'][0] = old[0]+1
        publication.write_bytes(canonical_bytes(plan))
        path.write_bytes(canonical_bytes(marker))
        from colvia.updates import purge_inventory as inv
        actual = inv._effect_identity
        def different_stage(files, folder, reference):
            identity = actual(files, folder, reference)
            return dict(identity,birth_ns=identity['birth_ns']+1) if folder.parent.name == 'effects' else identity
        with remount():
            self.assertEqual('purge-preview', f.purge.preview(True)['state'])
        with remount(), patch.object(inv,'_effect_identity',different_stage), self.assertRaisesRegex(
                RecordError,'purge-managed-effect-missing'):
            f.purge.preview(True)
        with remount():
            receipt = f.purge.preview(True)['receipt']
            self.assertEqual('account-removed',f.purge.apply(receipt,exclude=True)['state'])
        self.assertEqual(b'User rules.\n',f.rules.read_bytes())

    def test_protected_submit_after_remount_retires_only_reproducible_files(self):
        f = self.fixture(scoped.ScopedGitTests)
        f.ready()
        editing, = f.authority.root.glob('scope-*/editing')
        note = editing.parent/'scratch'/'user-note'
        note.write_bytes(b'keep')
        with remount(), patch.object(f.runner,'check',return_value=dict(
                exit=0, stdout='ok', stderr='', closure_verified=True)):
            submitted = f.cli('submit')
            self.assertFalse((editing/'value.ts').exists())
            self.assertFalse((editing/'check.ts').exists())
            self.assertEqual(note.read_bytes(), b'keep')
            f.accept(submitted)
            self.assertEqual(f.target.read_bytes(), b'Owner edit; value = 42;\n')

    def test_managed_submit_reopens_store_and_git_after_remount(self):
        from pathlib import Path
        from contextlib import closing
        from test_managed_projection import ManagedProjectionTests, Git, ManagedWork
        f = self.fixture(ManagedProjectionTests)
        service = f.managed
        service.enable('enable',service.notice()['receipt'],'Convert this project')
        plan = service.plan('plan','quote','quote.csv','schema.txt','Quote','Check total')
        approval = service.approve('approve','quote',plan['receipt'],'One file')
        target = Path(approval['edit_folder'])/f.target.name
        target.write_bytes(b'name,amount\nalpha,31\n')
        f.store.close()
        with remount(), closing(f.authority.store()) as store:
            f.setup.git = Git(f.setup.git.executable, environment=dict(os.environ,GIT_CONFIG_NOSYSTEM='1'))
            reopened = ManagedWork(store, f.work(store).workspace, f.authority)
            self.assertEqual('submission', reopened.submit('submit','quote','Checked total')['state'])
            self.assertEqual(target.read_bytes(), b'name,amount\nalpha,31\n')

    def test_directory_pin_requires_volume_inode_birth_and_exact_legacy_match(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from colvia.platforms.owned_install_files import directory_pin, checked_directory
        from colvia.storage.files import PosixFiles
        files = PosixFiles()
        with TemporaryDirectory() as d:
            path = Path(d).resolve()
            legacy = files.directory_identity(path)
            pin = directory_pin(files,path,legacy,'changed')
            self.assertEqual(legacy, checked_directory(files,path,legacy,'changed'))
            with remount():
                self.assertEqual(files.directory_identity(path),checked_directory(files,path,pin,'changed'))
                with self.assertRaises(RecordError):
                    checked_directory(files,path,legacy,'changed')
            with another_volume(), self.assertRaises(RecordError):
                checked_directory(files,path,pin,'changed')
            for field in (0,1,2):
                bits = pin[1].split(':')
                bits[field] = str(int(bits[field])+1)
                with self.assertRaises(RecordError):
                    checked_directory(files,path,[pin[0],':'.join(bits)],'changed')
            with patch('colvia.platforms.darwin_location.persistent_identity',side_effect=OSError), self.assertRaises(OSError):
                checked_directory(files,path,pin,'changed')

    def test_retire_preserves_copies_on_other_volume_or_changed_after_capture(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from colvia.scoped_copy_retention import EditingCopies
        from colvia.storage.files import PosixFiles
        files = PosixFiles()
        with TemporaryDirectory() as d:
            root = Path(d).resolve()
            copies = EditingCopies(files,root,'a'*64)
            files.create_directory(copies.root)
            names = dict(first=b'keep',second=b'keep')
            for name, body in names.items():
                files.create(copies.root/name,body)
                copies.remember(copies.root/name,body)
            pin = copies.save()
            self.assertIsNotNone(pin)
            with another_volume():
                copies.retire(pin,names)
            first, second = copies.root/'first', copies.root/'second'
            self.assertTrue(first.exists() and second.exists())
            first.write_bytes(b'changed')
            files.create(copies.root/'swap',b'keep')
            (copies.root/'swap').replace(second)
            with remount():
                copies.retire(pin,names)
            self.assertEqual(first.read_bytes(),b'changed')
            self.assertEqual(second.read_bytes(),b'keep')

    def test_backup_rotation_across_repeated_device_changes(self):
        import test_foundation_backup_rotation as rotation
        f = self.fixture(rotation.RotationTests)
        for n in range(4,8):
            with remount(n*100):
                result = f.run_update(n)
                self.assertFalse(result['deferred'])
                self.assertEqual(result['removed'],1)
                self.assertEqual(len(list(f.base.glob('*/*.colvia-export'))),2)

    def test_backup_old_stamps_never_count_as_verified_after_device_change(self):
        from colvia import backup_service
        import test_foundation_backup_rotation as rotation
        original = backup_service._stamp_digest
        with patch.object(backup_service,'_stamp_digest',lambda stamp,durable: original(stamp,None)):
            f = self.fixture(rotation.RotationTests)
        with remount():
            self.assertTrue(f.run_update(4)['deferred'])
            self.assertEqual(len(list(f.base.glob('*/*.colvia-export'))),3)
            for n in (5,6):
                self.assertTrue(f.run_update(n)['deferred'])
            self.assertTrue(f.old.exists() and f.prev.exists())
            self.assertEqual(len(list(f.base.glob('*/*.colvia-export'))),4)
            self.assertTrue(f.export('update-5').exists() and f.export('update-6').exists())

    def test_backup_other_volume_cannot_retire_even_with_same_device(self):
        import test_foundation_backup_rotation as rotation
        f = self.fixture(rotation.RotationTests)
        with f.home.files.read_stream(f.old, f.old.stat().st_size, with_stamp=True) as (stream, stamp):
            pin = rotation.published_backup_stamp(stamp,fd=stream.fileno())
        with another_volume(), self.assertRaises(RecordError):
            rotation._dispose(f.home.files, f.old, pin)
        self.assertTrue(f.old.exists())

    def test_last_export_file_id_veto_after_remount(self):
        from colvia.codec import decode_canonical
        import test_foundation_backup_rotation as rotation
        f = self.fixture(rotation.RotationTests)
        f.f.update(4,'fourth')
        last = decode_canonical(f.receipt.read_bytes())
        info = f.old.stat()
        last['file_identity'] = [info.st_dev,info.st_ino]
        f.receipt.write_bytes(canonical_bytes(last))
        with remount():
            self.assertEqual(0, rotation.rotate(f.home,'fourth')['removed'])
            self.assertTrue(f.old.exists())

    # Simulate missing filesystem attributes, not a different checked_identity
    # function which another module could bind permanently on its first import.
    def test_manual_export_does_not_require_apfs_retention_metadata(self):
        from test_foundation_backup_service import BackupServiceTests
        f = self.fixture(BackupServiceTests)
        with patch('colvia.platforms.darwin_location._attributes',
                   side_effect=RecordError('persistent-location-unavailable')) as identity:
            result = f.export(retire_audit=True)
        identity.assert_not_called()
        self.assertTrue(result['published'] and result['receipt_saved'] and f.destination.is_file())

    def test_automatic_backup_requires_identity_before_publication(self):
        from test_foundation_backup_service import BackupServiceTests
        f = self.fixture(BackupServiceTests)
        with patch('colvia.platforms.darwin_location._attributes',
                   side_effect=RecordError('persistent-location-unavailable')), self.assertRaisesRegex(
                       RecordError, 'persistent-location-unavailable'):
            f.export(retire_audit=True,apfs_retention=True)
        self.assertFalse(f.destination.exists())
        self.assertFalse(list(f.base.glob('.colvia-export-*')))

    def test_reinstall_and_purge_after_completed_removal_and_two_device_changes(self):
        from test_foundation_uninstall import UninstallTests
        from colvia.updates.release import ReleaseUpdate
        from colvia.updates.purge import CompleteRemoval
        from colvia.updates.release_cleanup import ReleaseCleanup
        f = self.fixture(UninstallTests)
        receipt = f.removal.preview('remove-test')['receipt']
        f.removal.apply('remove-test', receipt)
        with another_volume(), self.assertRaisesRegex(RecordError, 'uninstall-intent-changed'):
            f.removal.prepare_reinstall()
        with remount():
            binding, op, _ = f.removal.prepare_reinstall()
            service = ReleaseUpdate(f.home, f.trust, channel='preview', replacement=True,
                                    reinstall=(f.removal, binding))
            ready = service.prepare(operation=op, target=f.config['target'])
            self.assertEqual('updated', service.apply(operation=op, receipt=ready['receipt'])['state'])
        with remount(200), patch('colvia.updates.purge.standard_account'):
            self.assertNotEqual('release-cleanup-deferred', ReleaseCleanup(f.home).after_install(op)['state'])
            purge = CompleteRemoval(f.home.root, f.home.files, 'macos', 'arm64', 'purge-test')
            view = purge.preview(True)
            self.assertEqual('account-removed', purge.apply(view['receipt'], exclude=True)['state'])
        self.assertEqual('retained body', (f.project/'report.md').read_text())

    def test_restore_after_completed_removal_checks_the_retired_files(self):
        from test_foundation_uninstall import UninstallTests
        f = self.fixture(UninstallTests)
        receipt = f.removal.preview('remove-test')['receipt']
        f.removal.apply('remove-test', receipt)
        with remount():
            self.assertEqual('removal-restored', f.removal.restore('remove-test', receipt)['state'])

    def test_legacy_uninstall_needs_the_original_live_device(self):
        from test_foundation_uninstall import UninstallTests
        from colvia.updates import uninstall
        from colvia.platforms.owned_install_files import capture
        f = self.fixture(UninstallTests)
        with (patch.object(uninstall, 'saved_capture', capture),
              patch.object(uninstall, 'saved_directory', lambda files, path, error: files.directory_identity(path))):
            receipt = f.removal.preview('remove-test')['receipt']
            f.removal.apply('remove-test', receipt)
        marker = f.removal.marker.read_bytes()
        with remount(), self.assertRaisesRegex(RecordError, 'uninstall-intent-changed'):
            f.removal.prepare_reinstall()
        self.assertEqual(marker, f.removal.marker.read_bytes())
        self.assertFalse(f.removal.prepare_reinstall()[2])

    def test_cleanup_resumes_the_same_receipt_after_updates_and_repeated_remounts(self):
        from test_foundation_release_cleanup import ReleaseCleanupTests
        from colvia.updates.release_cleanup import ReleaseCleanup
        t = self.fixture(ReleaseCleanupTests)
        apply = ReleaseCleanup.apply

        def stop(phase):
            def interrupt(at):
                if at == phase:
                    raise InterruptedError(at)
            return interrupt

        def interrupted(cleanup, receipt):
            return apply(cleanup, receipt, checkpoint=stop('claimed'))

        with patch.object(ReleaseCleanup, 'apply', interrupted):
            pending = t.manager(t.download(4), 'update', '--operation', 'fourth')['cleanup']
        self.assertEqual('release-cleanup-resume-required', pending['state'])
        receipt = pending['receipt']
        operations = t.home.root/'operations'
        plan = operations/('release-cleanup-'+receipt)/'plan.json'
        original = plan.read_bytes()
        for sequence, name in ((5, 'fifth'), (6, 'sixth')):
            with remount(sequence*100):
                result = t.manager(t.download(sequence), 'update', '--operation', name)
                self.assertEqual('updated', result['state'])
                self.assertEqual({'state': 'release-cleanup-resume-required', 'receipt': receipt},
                                 result['cleanup'])
                with self.assertRaisesRegex(RecordError, 'release-cleanup-resume-required'):
                    t.fixture.removal.preview('remove-test')
        for delta, phase in ((700, 'retired'), (800, 'removed')):
            with remount(delta), self.assertRaisesRegex(InterruptedError, phase):
                t.cleanup.apply(receipt, checkpoint=stop(phase))
            self.assertEqual(original, plan.read_bytes())
        with remount(900):
            result = t.cleanup.apply(receipt)
            self.assertEqual('release-cleanup-complete', result['state'])
            self.assertEqual(['first', 'second'], result['slots'])
            self.assertEqual('uninstall-preview', t.fixture.removal.preview('remove-test')['state'])
            review = t.cleanup.preview()
            self.assertEqual(['fifth', 'sixth'], review['archives'])
        with remount(1000):
            self.assertEqual(result, t.cleanup.apply(receipt))
            self.assertEqual(review, t.cleanup.preview())
            t.cleanup.apply(review['receipt'])
            self.assertEqual('nothing-to-clean', t.cleanup.preview()['state'])
            self.assertEqual({'fifth', 'sixth'}, {p.name for p in (t.home.slots.root/'slots').iterdir()})
            self.assertFalse(list(operations.glob('*/release.zip')))
            self.assertEqual('uninstall-preview', t.fixture.removal.preview('remove-test')['state'])
        with another_volume(), self.assertRaisesRegex(RecordError, 'release-cleanup-home-changed'):
            t.cleanup.preview()
        self.assertEqual(original, plan.read_bytes())

    def test_cleanup_cannot_stamp_a_foreign_payload_with_the_home_uuid(self):
        from test_foundation_release_cleanup import ReleaseCleanupTests
        from colvia.updates import release_cleanup
        t = self.fixture(ReleaseCleanupTests)
        fingerprint = release_cleanup._fingerprint
        archive = t.home.root/'operations/first/release.zip'
        member = t.home.slots.root/'slots/first/bin/python'

        def foreign(files, path):
            node = fingerprint(files, path)
            if path == target:
                node['identity'][0] += 1
            return node
        for target in (archive, member):
            with self.subTest(target=target.name), patch.object(release_cleanup, '_fingerprint', foreign):
                with self.assertRaisesRegex(RecordError, 'release-cleanup-unverified'):
                    t.cleanup.preview()
        self.assertFalse(list((t.home.root/'operations').glob('release-cleanup-*')))

    def test_cleanup_refuses_wrong_volume_changed_home_and_mixed_nodes(self):
        from test_foundation_release_cleanup import ReleaseCleanupTests
        from colvia.codec import decode_canonical
        from colvia.updates.release_cleanup import digest
        t = self.fixture(ReleaseCleanupTests)
        receipt = t.cleanup.preview()['receipt']

        def stop(at):
            if at == 'planned':
                raise InterruptedError(at)
        with self.assertRaises(InterruptedError):
            t.cleanup.apply(receipt, checkpoint=stop)
        area = t.home.root/'operations'/('release-cleanup-'+receipt)
        original = (area/'plan.json').read_bytes()
        with another_volume(), self.assertRaisesRegex(RecordError, 'release-cleanup-home-changed'):
            t.cleanup.apply(receipt)
        for label in ('home', 'archive', 'member'):
            with self.subTest(label=label), remount():
                plan = decode_canonical(original)
                if label == 'home':
                    plan['home'][1] += '0'
                elif label == 'archive':
                    plan['targets'][0]['archive']['identity'][0] = t.home.root.stat().st_dev
                else:
                    plan['targets'][0]['slot']['nodes']['bin/python']['identity'][0] = 'other'
                raw = canonical_bytes(plan)
                changed = digest(raw)
                forged = area.rename(area.with_name('release-cleanup-'+changed))
                (forged/'plan.json').write_bytes(raw)
                with self.assertRaisesRegex(RecordError, 'release-cleanup-(home-changed|unverified)'):
                    t.cleanup.apply(changed)
                self.assertEqual({'plan.json'}, {p.name for p in forged.iterdir()})
                forged.rename(area)
                (area/'plan.json').write_bytes(original)
        self.assertTrue((t.home.root/'operations/first/release.zip').is_file())
        self.assertTrue((t.home.slots.root/'slots/first/bin/python').is_file())

    def test_cleanup_refuses_replaced_payload_even_with_identical_bytes(self):
        from test_foundation_release_cleanup import ReleaseCleanupTests
        t = self.fixture(ReleaseCleanupTests)
        receipt = t.cleanup.preview()['receipt']

        def stop(at):
            if at == 'retired':
                raise InterruptedError(at)
        with self.assertRaises(InterruptedError):
            t.cleanup.apply(receipt, checkpoint=stop)
        area = t.home.root/'operations'/('release-cleanup-'+receipt)
        archive = next(p for p in area.glob('payload-*') if p.is_file())
        member = next(p for p in area.glob('payload-*') if p.is_dir())/'bin/python'
        for path in (archive, member):
            old = path.rename(t.home.root/'saved-item')
            path.write_bytes(old.read_bytes())
            path.chmod(old.stat().st_mode & 0o777)
            with remount(), self.assertRaisesRegex(RecordError, 'release-cleanup-unverified'):
                t.cleanup.apply(receipt)
            self.assertEqual(old.read_bytes(), path.read_bytes())
            self.assertTrue(archive.exists() and member.exists())
            old.replace(path)
        with remount(200):
            self.assertEqual('release-cleanup-complete', t.cleanup.apply(receipt)['state'])

    def test_legacy_pending_cleanup_cannot_adopt_a_new_device_number(self):
        from test_foundation_release_cleanup import ReleaseCleanupTests
        t = self.fixture(ReleaseCleanupTests)

        def stop(at):
            if at == 'claimed':
                raise InterruptedError(at)
        with patch('colvia.updates.release_cleanup.directory_pin', lambda files, path, live, error: live):
            receipt = t.cleanup.preview()['receipt']
            with self.assertRaises(InterruptedError):
                t.cleanup.apply(receipt, checkpoint=stop)
        with remount(), self.assertRaisesRegex(RecordError, 'release-cleanup-home-changed'):
            t.cleanup.apply(receipt)
        self.assertEqual('release-cleanup-complete', t.cleanup.apply(receipt)['state'])

    def test_retired_cleanup_history_across_updates(self):
        from test_foundation_winget_lifecycle import ReinstallBoundTests, ReleaseUpdate
        from test_foundation_release_update import DownloadDouble
        t = self.fixture(ReinstallBoundTests)
        op = t.reinstall('first-cycle')
        self.assertEqual('release-cleanup-complete', t.cleanup.after_install(op)['state'])
        for n in (2, 3, 4):
            with remount(100*n):
                f = t.fixture
                f.manifest['sequence'] = n
                archive, target = f.archive()
                target['custom']['colvia']['sequence'] = n
                service = ReleaseUpdate(t.home, DownloadDouble(archive, target), channel='preview')
                operation = f'up-{n}'
                ready = service.prepare(operation=operation, target=f.config['target'])
                service.apply(operation=operation, receipt=ready['receipt'])
                self.assertEqual('release-cleanup-complete', t.cleanup.after_update(operation)['state'])
        self.assertEqual(2, len(list((t.home.slots.root/'slots').iterdir())))
        self.assertFalse(list((t.home.root/'operations').glob('*/release.zip')))

    def test_skill_refresh_and_removal_check_each_file_after_remount(self):
        from test_agent_skills import AgentSkillTests, BODY
        f = self.fixture(AgentSkillTests)
        f.enable()
        raw = BODY + b'Update\n'
        with another_volume():
            self.assertEqual([], f.service.removal_plan()['entries'])
        with remount():
            f.service.reconcile(raw)
            self.assertEqual([raw, raw], [f.left.read_bytes(), f.right.read_bytes()])
            plan = f.service.removal_plan()
            self.assertEqual(2, len(plan['entries']))
        f.right.rename(f.right.with_suffix('.kept'))
        f.right.write_bytes(raw)
        f.right.chmod(0o600)
        with remount(200):
            self.assertEqual([str(f.right)], f.service.remove_reviewed(plan))
        self.assertFalse(f.left.exists())
        self.assertEqual(raw, f.right.read_bytes())

    def test_legacy_skill_and_git_receipts_require_exact_match(self):
        from test_agent_skills import AgentSkillTests
        from colvia.platforms.darwin_git import file_id
        f = self.fixture(AgentSkillTests)
        with patch('colvia.platforms.owned_install_files._saved_node', lambda files, path, node: node):
            f.enable()
        self.assertEqual(2, len(f.service.removal_plan()['entries']))
        legacy = file_id(f.left, {'scheme': 'macos-inode-v1'})
        current = file_id(f.left)
        with remount():
            self.assertEqual(current, file_id(f.left))
            self.assertNotEqual(legacy, file_id(f.left, legacy))
            self.assertEqual([], f.service.removal_plan()['entries'])
        self.assertEqual(legacy, file_id(f.left, legacy))
        with another_volume():
            self.assertNotEqual(current, file_id(f.left))

    def test_git_apply_and_recovery_reopen_the_store_and_git(self):
        from contextlib import closing
        from test_foundation_git_integration import IntegrationTests, DarwinGit, GitIntegration
        from test_foundation_work_git import P, I, W, GenerationStore, LocalWorkspace, WorkService
        from test_foundation_git import Git, EXECUTABLE
        for stop, expected in ((None, 'completed'), ('locked', 'not-applied'), ('ref-observed', 'completed')):
            with self.subTest(stop=stop):
                f = self.fixture(IntegrationTests)
                receipt = f.prepare()['receipt']
                if stop:
                    def interrupt(phase):
                        if phase == stop:
                            raise InterruptedError(phase)
                    with self.assertRaises(InterruptedError):
                        f.integration.apply('integrate', receipt=receipt, statement='Apply', event=interrupt)
                f.store.close()
                with remount(), closing(GenerationStore(f.home/'state.sqlite3', project=P, instance=I,
                                                       generation='g', active_check=lambda: None)) as store:
                    git = Git(EXECUTABLE, environment=f.env)
                    ws = LocalWorkspace(store, f.root, W, git=git, locator_reader=lambda: f.locator)
                    service = GitIntegration(store, ws, DarwinGit(f.root, f.scratch, git))
                    if stop:
                        result = service.recover('integrate', statement='Recover')
                    else:
                        result = service.apply('integrate', receipt=receipt, statement='Apply')
                    self.assertEqual(expected, result['state'])
                    self.assertFalse((f.root/'.git/index.lock').exists())
                    WorkService(store, ws).plan(operation='next', work='next', title='Next', goal='Test',
                                                scope=['new.md'], checks=['Read'])
