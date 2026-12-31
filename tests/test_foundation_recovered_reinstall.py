"""Recovery and exact reinstall across the real lifecycle, with synthetic packages."""
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from colvia.codec import RecordError, canonical_bytes, decode_canonical
from colvia.updates.initial_files import InitialFiles
from colvia.updates.release import ReleaseUpdate
from colvia.updates.release_cleanup import ReleaseCleanup
from colvia.updates.uninstall import Uninstall
from colvia.work import work_key
import test_foundation_uninstall as fixtures
from test_foundation_release_update import DownloadDouble


def update_and_recover(case, home, trust, target, *, before_recovery=None):
    first = home.slots.selection()[1]
    update = ReleaseUpdate(home, trust, channel='preview')
    ready = update.prepare(operation='higher', target=target)
    update.apply(operation='higher', receipt=ready['receipt'])
    raw, higher = home.slots.selection()
    case.assertEqual(higher['recovery'], first['selected'])
    case.assertEqual(home.slots.verify(higher['selected']).sequence, 2)
    if before_recovery is not None:
        before_recovery()
    home.update(operation='recover', target=first['selected'], recovery=True, expected_selection=raw)
    case.assertEqual(home.slots.selection()[1], dict(first, high_sequence=2))
    return higher['selected']


def prepare(case, removal, trust, target, *, retry=False):
    binding, run, prepared = removal.prepare_reinstall(resume=retry)
    case.assertFalse(prepared)
    service = ReleaseUpdate(removal.home, trust, channel='preview', replacement=True,
                            reinstall=(removal, binding))
    review = service.prepare(operation=run, target=target)
    return service, dict(operation=run, receipt=review['receipt'])


class ReinstallFixture(TestCase):
    def setUp(self):
        # Includes an accepted Work and the first installed macOS runtime.
        f = self.fixture = fixtures.UninstallTests()
        f.setUp()
        self.addCleanup(f.tearDown)
        self.addCleanup(f.doCleanups)
        self.home, self.removal = f.home, f.removal
        self.ops = f.home.root/'operations'
        self.target = f.config['target']
        self.lower = DownloadDouble(self.ops/'first/release.zip', f.trust.target)
        self.trust = self.offer('release-two')

    def offer(self, release):
        f = self.fixture
        f.manifest.update(sequence=2, release=release)
        archive, info = f.archive()
        info['custom']['colvia'].update(sequence=2, release=release)
        info.update(path=self.target, versions=f.versions)
        return DownloadDouble(archive.rename(f.base/(release+'.zip')), info)

    def remove(self, name='remove'):
        action = self.removal
        receipt = action.preview(name)['receipt']
        self.assertEqual(action.apply(name, receipt)['state'], 'removed')
        self.before = self.home.slots.selection()[0]

    def start(self, trust=None):
        retry = (self.ops/'remove/reinstall-intent.json').exists()
        return prepare(self, self.removal, trust or self.trust, self.target, retry=retry)

    def check_success(self, run):
        state = self.home.slots.selection()[1]
        self.assertEqual(state['selected'], dict(self.higher, slot=run))
        self.assertEqual(state['high_sequence'], 2)
        self.assertFalse(self.removal.marker.exists())
        with closing(self.home.store(self.fixture.authority.project, readonly=True)) as store:
            self.assertEqual(store.root().ref, self.fixture.root_before)
            self.assertEqual(store.head(work_key('report')), self.fixture.work_before)

    def rejected(self, trust=None):
        with self.assertRaises(RecordError):
            self.start(trust)
        self.assertTrue(self.removal.marker.is_file())
        self.assertFalse((self.home.root/'bin').exists())
        self.assertEqual(self.home.slots.selection()[0], self.before)


class RecoveredReinstallTests(ReinstallFixture):
    def setUp(self):
        super().setUp()
        self.higher = update_and_recover(self, self.home, self.trust, self.target)

    def test_two_removals_and_exact_reinstalls(self):
        for name in ('remove', 'again'):
            self.remove(name)
            service, args = prepare(self, self.removal, self.trust, self.target)
            service.apply(**args)
            self.check_success(args['operation'])

    def test_explicit_retry_reuses_archive_after_previous_refusal(self):
        self.remove()
        with patch.object(self.removal, 'verify_reinstall_download',
                          side_effect=RecordError('uninstall-reinstall-target-changed')):
            self.rejected()
        failed = decode_canonical((self.ops/'remove/reinstall-intent.json').read_bytes())['operation']
        self.assertTrue((self.ops/failed/'release.zip').is_file())
        count = self.trust.downloads
        service, args = self.start()
        self.assertNotEqual(args['operation'], failed)
        service.apply(**args)
        self.assertEqual(self.trust.downloads, count)
        self.check_success(args['operation'])

    def interrupted(self, phase, **changed):
        def stop(event):
            if event == phase:
                raise InterruptedError(phase)

        self.remove()
        service, args = self.start()
        with self.assertRaisesRegex(InterruptedError, phase):
            service.apply(**args, checkpoint=stop)
        run = args['operation']
        self.assertEqual(self.home.slots.selection()[1]['selected']['slot'] == run, phase == 'activated')
        binding, same, prepared = self.removal.prepare_reinstall(resume=True)
        self.assertEqual((same, prepared), (run, True))
        resumed = ReleaseUpdate(self.home, self.trust, channel='preview', replacement=True,
                                reinstall=(self.removal, binding))
        count = self.trust.calls
        if changed:
            pointer = self.home.slots.root/'runtime.json'
            raw, selected = self.home.slots.selection()
            edited = canonical_bytes(dict(selected, **changed))
            self.home.files.replace(pointer, edited, raw)
            done = self.ops/(run+'-activate')/'completed.json'
            with self.assertRaises(RecordError):
                result = resumed.resume(**args)
                self.fail(f"unexpected {result['state']}, completed={done.exists()}, marker={self.removal.marker.exists()}")
            self.assertFalse(done.exists())
            self.assertFalse((self.ops/'remove/reinstall-complete.json').exists())
            self.assertTrue(self.removal.marker.exists())
            self.home.files.replace(pointer, raw, edited)
        resumed.resume(**args)
        self.assertEqual(self.trust.calls, count)
        self.check_success(run)

    def test_resume_partial_publication(self):
        self.interrupted('initial-after-publish')

    def test_resume_after_selection_before_completion(self):
        self.interrupted('activated')

    def test_selected_resume_rejects_changed_high_sequence(self):
        self.interrupted('activated', high_sequence=3)

    def test_selected_resume_rejects_unexpected_recovery(self):
        self.interrupted('activated', recovery=self.higher)

    def test_apply_rechecks_selection_after_activation(self):
        def change_selection(event):
            if event == 'activated':
                raw, selected = self.home.slots.selection()
                self.home.files.replace(self.home.slots.root/'runtime.json',
                                        canonical_bytes(dict(selected, high_sequence=3)), raw)

        self.remove()
        service, args = self.start()
        with self.assertRaises(RecordError):
            result = service.apply(**args, checkpoint=change_selection)
            self.fail(f"unexpected {result['state']}, marker={self.removal.marker.exists()}")
        self.assertTrue(self.removal.marker.exists())
        self.assertFalse((self.ops/'remove/reinstall-complete.json').exists())

    def test_update_and_recovery_preparations_are_not_interchangeable(self):
        self.remove()
        update = self.ops/'higher-activate/prepared.json'
        recovery = self.ops/'recover/prepared.json'
        one, two = update.read_bytes(), recovery.read_bytes()
        self.assertEqual(decode_canonical(one)['states'], decode_canonical(two)['states'])
        self.assertNotEqual(one, two)
        update.write_bytes(two)
        recovery.write_bytes(one)
        self.rejected()

    def test_completed_cleanup_is_evidence_for_retired_slot_and_archive(self):
        cleanup = ReleaseCleanup(self.home)
        cleanup.apply(cleanup.preview()['receipt'])
        self.assertFalse((self.ops/'higher/release.zip').exists())
        self.assertFalse((self.home.slots.root/'slots/higher').exists())
        self.remove()
        service, args = self.start()
        service.apply(**args)
        self.check_success(args['operation'])

    def test_pending_cleanup_blocks_reinstall_even_when_old_files_are_optional(self):
        cleanup = ReleaseCleanup(self.home)
        receipt = cleanup.preview()['receipt']
        cleanup.apply(receipt)
        self.remove()
        (self.ops/('release-cleanup-'+receipt)/'completed.json').unlink()
        self.rejected()

    def test_reject_lower_and_different_same_sequence_packages(self):
        other = self.fixture.base/'repacked.zip'
        other.write_bytes(self.trust.archive.read_bytes())
        with ZipFile(other, 'a') as bundle:
            bundle.comment = b'same manifest but different archive'
        info = dict(self.trust.target, length=other.stat().st_size, sha256=sha256(other.read_bytes()).hexdigest())
        self.remove()
        for trust in (self.lower, DownloadDouble(other, info), self.offer('another-release')):
            with self.subTest(sha=trust.target['sha256']):
                self.rejected(trust)

    def test_incomplete_or_inconsistent_history_is_not_authority(self):
        self.remove()
        history, = self.home.slots.root.glob('repair-*.json')
        for path in (history,
                     *(self.ops/op/name for op in ('higher-activate', 'recover')
                       for name in ('intent.json', 'prepared.json', 'completed.json'))):
            with self.subTest(missing=path):
                held = path.rename(self.fixture.base/'held')
                try:
                    self.rejected()
                finally:
                    held.rename(path)
        for path, key, replacement in (
            (self.ops/'recover/intent.json', 'selection_sha256', '0'*64),
            (self.ops/'higher-activate/completed.json', 'selection', self.home.slots.selection()[1]),
        ):
            with self.subTest(changed=path):
                raw = path.read_bytes()
                path.write_bytes(canonical_bytes(dict(decode_canonical(raw), **{key: replacement})))
                try:
                    self.rejected()
                finally:
                    path.write_bytes(raw)
        service, args = self.start()
        service.apply(**args)
        self.check_success(args['operation'])

    def test_source_changed_after_preparation_blocks_publication(self):
        self.remove()
        service, args = self.start()
        path = self.ops/'higher/release.json'
        record = decode_canonical(path.read_bytes())
        record['download']['path'] = 'other.zip'
        path.write_bytes(canonical_bytes(record))
        with self.assertRaises(RecordError):
            service.apply(**args)
        self.assertFalse((self.home.root/'bin').exists())
        self.assertTrue(self.removal.marker.exists())
        self.assertEqual(self.home.slots.selection()[0], self.before)

    def test_generic_replacement_cannot_use_recovery_exception(self):
        self.remove()
        with self.assertRaises(RecordError):
            self.home.update(operation='generic', target=self.higher, expected_selection=self.before, replacement=True)
        self.assertEqual(self.home.slots.selection()[0], self.before)


class DamagedReleaseTests(ReinstallFixture):
    def reinstall_with_damage(self, path, *, missing=False):
        def damage():
            if missing:
                path.unlink()
            else:
                self.assertTrue(path.is_file())
                path.write_bytes(b'damaged previous release')
                self.damaged = path.stat()

        self.higher = update_and_recover(self, self.home, self.trust, self.target, before_recovery=damage)
        self.remove()
        service, args = self.start()
        service.apply(**args)
        self.check_success(args['operation'])
        self.assertEqual(self.home.slots.verify(self.home.slots.selection()[1]['selected']).sequence, 2)
        if missing:
            self.assertFalse(path.exists())
        else:
            self.assertEqual(path.read_bytes(), b'damaged previous release')
            self.assertEqual(path.stat().st_ino, self.damaged.st_ino)
            self.assertEqual(path.stat().st_mtime_ns, self.damaged.st_mtime_ns)

    def test_corrupt_product_before_recovery(self):
        self.reinstall_with_damage(self.home.slots.root/'slots/higher/product.py')

    def test_missing_python_before_recovery(self):
        self.reinstall_with_damage(self.home.slots.root/'slots/higher/bin/python', missing=True)

    def test_corrupt_archive_before_recovery(self):
        self.reinstall_with_damage(self.ops/'higher/release.zip')

    def test_missing_archive_before_recovery(self):
        self.reinstall_with_damage(self.ops/'higher/release.zip', missing=True)


class WindowsRecoveredReinstallTests(TestCase):
    def test_versioned_first_install_then_ordinary_reinstall(self):
        import test_winget_initial_pin as windows

        f = windows.InitialPinTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.activate('x64')
        repo = f.repo
        with ZipFile(f.area/'release.zip') as bundle:
            files = {name: bundle.read(name) for name in bundle.namelist()}
        manifest = decode_canonical(files['manifest.json'])
        files['manifest.json'] = canonical_bytes(dict(manifest, release='0.7.2', sequence=2))
        stream = BytesIO()
        with ZipFile(stream, 'w') as bundle:
            for name, data in files.items():
                bundle.writestr(name, data)
        body = stream.getvalue()
        info = windows.TargetFile.from_data(repo.name, body, ['sha256'])
        info.unrecognized_fields['custom'] = {'colvia': dict(repo.expected['descriptor'], sequence=2,
            release='0.7.2', manifest_sha256=sha256(files['manifest.json']).hexdigest())}
        repo.targets[repo.name] = info
        repo.content[windows.TARGETS+sha256(body).hexdigest()+'.'+repo.name] = body
        repo.publish(2)
        trust = windows.Trust(f.home.root/'trust', metadata_url=windows.META, target_url=windows.TARGETS, fetcher=repo)
        higher = update_and_recover(self, f.home, trust, repo.name)
        # Only platform-specific publication is substituted by the POSIX fixture.
        with (patch('colvia.updates.uninstall.require_default_home'),
              patch('colvia.updates.uninstall._recorder', return_value=None),
              patch.object(InitialFiles, 'publish', windows.InitialPinTests.publish), patch.object(InitialFiles, 'verify_final')):
            removal = Uninstall(f.home)
            removal.apply('remove', removal.preview('remove')['receipt'])
            service, args = prepare(self, removal, trust, repo.name)
            service.apply(**args)
            self.assertEqual(f.home.slots.selection()[1]['selected'], dict(higher, slot=args['operation']))
            self.assertFalse(removal.marker.exists())
