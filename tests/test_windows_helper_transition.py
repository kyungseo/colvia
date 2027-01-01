"""Offline helper rollover. No Windows API, PE execution or signed downloads."""
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from colvia.codec import RecordError, canonical_bytes
from colvia.platforms.posix import ObservationBudget, snapshot
from colvia.updates import windows_package as package
from colvia.management import ManagerHome
from colvia.updates.release import ReleaseUpdate
from test_foundation_release_update import DownloadDouble
from test_foundation_winget_lifecycle import Registry


def image(machine=0x8664, payload=b'new'):
    return (b'MZ' + bytes(58) + (64).to_bytes(4, 'little') + b'PE\0\0' +
            machine.to_bytes(2, 'little') + bytes(18) + b'\x0b\x02' + payload)


class HelperFixture:
    def prepare_home(self, previous='0.7.1'):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = ManagerHome.create(Path(tmp.name) / 'home', os_name='windows', architecture='x64')
        self.root, self.slots, self.files = self.home.root, self.home.slots, self.home.files
        self.registry = Registry()
        self.enterContext(patch.dict(sys.modules, winreg=self.registry))
        self.enterContext(patch.object(package, 'sys', SimpleNamespace(platform='win32')))
        self.enterContext(patch.object(package, 'require_default_home',
                                       side_effect=lambda home: self.assertIs(home, self.home)))
        self.first = self.slot(1, release=previous)
        self.slots.initialize(self.first)
        self.folder, self.exe, self.pin = package.paths(self.root)
        self.files.create_directory(self.folder)
        self.files.create(self.exe, b'old')
        self.files.create(self.pin, sha256(b'old').hexdigest().encode())
        self.pending = self.root / 'winget/uninstaller-update.json'
        self.source = self.root / 'unrelated.exe'
        self.source.write_bytes(b'untrusted')
        package.synchronize(self.home, register_from=self.exe)
        self.prior = self.registry.values.copy()
        self.next = self.slot(2, image(), v2=True)
        self.download = dict(path='release-colvia-windows-x64.zip')

    def slot(self, sequence, raw=None, *, v2=False, executable=True, release=None):
        name = 'slot-' + str(sequence)
        path = self.slots.root / 'slots' / name
        path.mkdir()
        for filename in ('python', 'manager.py', 'product.py'):
            (path / filename).write_bytes(filename.encode())
        (path / 'python').chmod(0o700)
        features = ['winget-uninstall-v1']
        if v2:
            features.append('winget-uninstall-v2')
        if raw is not None:
            (path / 'native').mkdir()
            helper = path / 'native/colvia-uninstall.exe'
            helper.write_bytes(raw)
            helper.chmod(0o700 if executable else 0o600)
        inventory = list(snapshot(path, ObservationBudget(100, 10000)).entries)
        manifest = canonical_bytes(dict(version=1, release=release or f'0.7.{sequence}', sequence=sequence,
            os='windows', architecture=self.home.architecture, python_version='3.14.7',
            sqlite_version='3.54.0', python='python', manager='manager.py', product='product.py',
            read_capabilities=[], write_capabilities=[], features=features, inventory=inventory))
        (path / 'manifest.json').write_bytes(manifest)
        return dict(slot=name, manifest_sha256=sha256(manifest).hexdigest())

    def activate(self, target=None, *, recovery=False):
        target = target or self.next
        package.check_activation(self.home, target)
        self.slots.activate(target, expected_selection=self.slots.selection()[0], read_requirements=[],
                            recovery=recovery)

    def assert_finished(self, release='0.7.2', raw=None):
        raw = raw or image()
        self.assertEqual(self.exe.read_bytes(), raw)
        self.assertEqual(package.verify_helper(self.home), sha256(raw).hexdigest().encode())
        self.assertEqual(self.registry.values, dict(self.prior, DisplayVersion=(release, self.registry.REG_SZ)))
        self.assertFalse(self.pending.exists())


class HelperTransitionTests(HelperFixture, unittest.TestCase):
    def setUp(self):
        self.prepare_home()

    def test_legacy_manager_selection_reconciles_on_new_setup_and_is_idempotent(self):
        self.slots.activate(self.next, expected_selection=self.slots.selection()[0], read_requirements=[])
        package.synchronize(self.home, register_from=self.source)
        self.assert_finished()
        original = self.exe.stat().st_ino
        package.synchronize(self.home)
        self.assertEqual(self.exe.stat().st_ino, original)
        self.assertEqual(self.source.read_bytes(), b'untrusted')

    def test_compatible_legacy_rollback_and_record_preserving_reinstall(self):
        self.activate()
        package.synchronize(self.home)
        self.activate(self.first, recovery=True)
        package.synchronize(self.home)
        self.assert_finished('0.7.1')
        package.remove_registration(self.root, package.registration_snapshot(self.root))
        self.assertIsNone(self.registry.values)
        self.activate(self.slot(3, image(payload=b'third'), v2=True))
        self.assertIsNone(package.synchronize_after_activation(self.home, restore=True))
        self.assert_finished('0.7.3', image(payload=b'third'))

    def test_registered_install_without_helper_directory_cannot_activate(self):
        before = self.slots.selection()
        self.folder.rename(self.root / 'detached')
        with self.assertRaisesRegex(RecordError, 'winget-uninstaller-replacement-required'):
            self.activate()
        self.assertEqual(self.slots.selection(), before)
        self.assertEqual(self.registry.values, self.prior)
        self.assertFalse(self.folder.exists())

    def test_foreign_or_unreadable_registration_without_helper_directory_blocks_recovery(self):
        self.activate()
        package.synchronize(self.home)
        before = self.slots.selection()
        self.folder.rename(self.root / 'detached')
        foreign = dict(self.registry.values, InstallLocation=('elsewhere', self.registry.REG_SZ))
        self.registry.values = foreign.copy()
        with self.assertRaisesRegex(RecordError, 'winget-registration-is-foreign'):
            self.activate(self.first, recovery=True)
        with patch.object(self.registry, 'OpenKey', side_effect=PermissionError), self.assertRaises(PermissionError):
            self.activate(self.first, recovery=True)
        self.assertEqual(self.slots.selection(), before)
        self.assertEqual(self.registry.values, foreign)
        self.assertFalse(self.folder.exists())

    def test_plain_unregistered_install_without_helper_directory_stays_unregistered(self):
        package.remove_registration(self.root, package.registration_snapshot(self.root))
        self.folder.rename(self.root / 'detached')
        self.activate()
        package.synchronize(self.home)
        self.assertEqual(self.slots.selection()[1]['selected'], self.next)
        self.assertIsNone(self.registry.values)
        self.assertFalse(self.folder.exists())

    def test_no_automatic_registration_and_no_unverified_source_copy(self):
        package.remove_registration(self.root, package.registration_snapshot(self.root))
        self.activate()
        package.synchronize(self.home)
        self.assertIsNone(self.registry.values)
        self.assertEqual(self.exe.read_bytes(), b'old')
        self.pin.unlink()
        self.exe.unlink()
        package.synchronize(self.home, register_from=self.source)
        self.assert_finished()

    def test_both_architectures_and_stable_v1_contract(self):
        self.home.architecture = self.slots.architecture = 'arm64'
        slot = self.slot(3, image(0xaa64))
        package.check_activation(self.home, slot, download=dict(path='release-colvia-windows-arm64.zip'))
        self.assertEqual(self.exe.read_bytes(), b'old')

    def test_new_download_or_required_feature_cannot_reuse_legacy_helper(self):
        legacy = self.first
        package.check_activation(self.home, legacy, download=dict(path='colvia-windows-x64.zip'))
        with self.assertRaisesRegex(RecordError, 'replacement-required'):
            package.check_activation(self.home, legacy, download=self.download)
        with self.assertRaisesRegex(RecordError, 'replacement-required'):
            package.check_activation(self.home, self.slot(4, v2=True))
        with self.assertRaisesRegex(RecordError, 'replacement-required'):
            package.check_activation(self.home, self.slot(3))
        self.assertEqual(self.exe.read_bytes(), b'old')
        self.assertEqual(self.registry.values, self.prior)

    def test_image_and_inventory_validation(self):
        for target in (self.slot(3, image(0xaa64)), self.slot(4, b'not-a-pe'),
                       self.slot(5, image(), executable=False), self.slot(6, b'')):
            with self.subTest(target=target), self.assertRaises(RecordError):
                package.check_activation(self.home, target)
        path = self.slots.root / 'slots' / self.next['slot'] / 'native/colvia-uninstall.exe'
        path.write_bytes(image(payload=b'bad'))
        with self.assertRaisesRegex(RecordError, 'slot-inventory-mismatch'):
            package.check_activation(self.home, self.next)
        self.assertEqual(self.exe.read_bytes(), b'old')

    def test_existing_damaged_pin_and_foreign_registration_are_never_overwritten(self):
        self.activate()
        for name in ('QuietUninstallString', 'DisplayIcon', 'Publisher', 'Extra'):
            self.registry.values = dict(self.prior, **{name: ('foreign', 1)})
            with self.assertRaisesRegex(RecordError, 'registration-is-foreign'):
                package.synchronize(self.home, register_from=self.source)
            self.assertEqual(self.registry.values[name], ('foreign', 1))
        self.registry.values = self.prior.copy()
        self.pin.write_bytes(b'a' * 64)
        with self.assertRaisesRegex(RecordError, 'uninstaller-changed'):
            package.synchronize(self.home)
        self.assertEqual(self.exe.read_bytes(), b'old')
        self.assertFalse(self.pending.exists())

    def interrupt(self, path, *, after):
        replace = self.files.replace

        def stop(destination, *args, **kwargs):
            if destination != path or after:
                replace(destination, *args, **kwargs)
            if destination == path:
                raise PermissionError('locked')

        self.activate()
        with patch.object(self.files, 'replace', side_effect=stop):
            status = package.synchronize_after_activation(self.home)
        self.assertEqual(status['state'], 'winget-registration-deferred')
        self.assertTrue(self.pending.exists())
        self.assertEqual(self.registry.values, self.prior)
        with self.assertRaisesRegex(RecordError, 'replacement-pending'):
            package.registration_snapshot(self.root)

    def test_locked_executable_preserves_previous_helper(self):
        self.interrupt(self.exe, after=False)
        self.assertEqual(self.exe.read_bytes(), b'old')
        self.assertEqual(self.pin.read_bytes(), sha256(b'old').hexdigest().encode())
        for target in (self.first, self.slot(3, image(), v2=True)):
            with self.assertRaisesRegex(RecordError, 'winget-uninstaller-replacement-pending'):
                package.check_activation(self.home, target)
        package.synchronize(self.home)
        self.assert_finished()

    def test_restart_between_exe_and_pin(self):
        self.interrupt(self.exe, after=True)
        self.assertEqual(self.exe.read_bytes(), image())
        package.synchronize(self.home)
        self.assert_finished()

    def test_restart_after_pin(self):
        self.interrupt(self.pin, after=True)
        package.synchronize(self.home)
        self.assert_finished()

    def test_restart_after_registry_write(self):
        self.activate()
        with patch.object(self.registry, 'FlushKey', side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                package.synchronize(self.home)
        self.assertTrue(self.pending.exists())
        package.synchronize(self.home)
        self.assert_finished()

    def test_interrupted_refresh_rejects_drift(self):
        self.interrupt(self.exe, after=True)
        original = self.pending.read_bytes()
        self.assertIn(b'"version": 1', original)
        self.pending.write_bytes(original.replace(b'"version": 1', b'"version": 2'))
        with self.assertRaises(RecordError):
            package.synchronize(self.home)
        self.pending.write_bytes(original)
        self.registry.values['DisplayVersion'] = ('0.7.9', 1)
        with self.assertRaises(RecordError):
            package.synchronize(self.home)
        self.registry.values = self.prior.copy()
        self.exe.write_bytes(image(payload=b'foreign'))
        with self.assertRaises(RecordError):
            package.synchronize(self.home)
        self.assertTrue(self.pending.exists())
        self.assertEqual(self.exe.read_bytes(), image(payload=b'foreign'))

    def test_selection_change_blocks_further_writes(self):
        self.interrupt(self.exe, after=True)
        self.slots.activate(self.slot(3, image(), v2=True),
                            expected_selection=self.slots.selection()[0], read_requirements=[])
        with self.assertRaises(RecordError):
            package.synchronize(self.home)
        self.assertTrue(self.pending.exists())
        self.assertEqual(self.pin.read_bytes(), sha256(b'old').hexdigest().encode())

    def test_no_unowned_partial_key_even_on_explicit_setup(self):
        self.activate()
        self.registry.values = {'InstallLocation': self.prior['InstallLocation']}
        with self.assertRaisesRegex(RecordError, 'registration-is-foreign'):
            package.synchronize(self.home, register_from=self.source)
        self.assertEqual(self.exe.read_bytes(), b'old')
        self.assertFalse(self.pending.exists())

    def test_new_registration_recovers_an_interrupted_prefix_only(self):
        package.remove_registration(self.root, package.registration_snapshot(self.root))
        self.activate()
        self.exe.unlink()
        self.pin.unlink()
        write = self.registry.SetValueEx

        def partial(*args):
            write(*args)
            if args[1] == 'UninstallString':
                raise PermissionError('interrupted key')

        with patch.object(self.registry, 'SetValueEx', side_effect=partial), self.assertRaises(PermissionError):
            package.synchronize(self.home, register_from=self.source)
        self.assertEqual(len(self.registry.values), 2)
        self.assertTrue(self.pending.exists())
        self.registry.values['UninstallString'] = ('foreign', 1)
        with self.assertRaisesRegex(RecordError, 'registration-is-foreign'):
            package.synchronize(self.home, register_from=self.source)
        self.registry.values['UninstallString'] = self.prior['UninstallString']
        package.synchronize(self.home, register_from=self.source)
        self.assert_finished()

    def test_registration_readback_detects_conflict_and_preserves_the_marker(self):
        self.activate()

        def change(_):
            self.registry.values['QuietUninstallString'] = ('foreign', 1)

        with patch.object(self.registry, 'FlushKey', side_effect=change), self.assertRaises(RecordError):
            package.synchronize(self.home)
        self.assertTrue(self.pending.exists())
        self.assertEqual(self.registry.values['QuietUninstallString'], ('foreign', 1))
        with self.assertRaises(RecordError):
            package.synchronize(self.home)
        self.assertEqual(self.registry.values['QuietUninstallString'], ('foreign', 1))

    def test_missing_previous_executable_is_not_a_fresh_registration(self):
        self.activate()
        self.exe.unlink()
        status = package.synchronize_after_activation(self.home)
        self.assertEqual(status['state'], 'winget-registration-deferred')
        self.assertEqual(self.registry.values, self.prior)
        self.assertFalse(self.exe.exists())

    def test_previous_slot_without_v2_retains_compatible_helper(self):
        old_bridge = self.slot(3, release='0.7.2')
        package.check_activation(self.home, old_bridge, download=dict(path='colvia-windows-x64.zip'))
        self.activate(old_bridge)
        package.synchronize(self.home)
        self.assert_finished(raw=b'old')


class RegistrationFinishTests(HelperFixture, unittest.TestCase):
    def upgrade(self, previous='0.7.1', release='0.7.2'):
        self.prepare_home(previous)
        config = dict(version=1, channel='preview', target='colvia-windows-x64.zip',
                      metadata_url='https://test.invalid/meta/', target_url='https://test.invalid/targets/')
        self.files.create(self.root / 'updates.json', canonical_bytes(config))
        payload = self.next if release == '0.7.2' else self.slot(3, image(), v2=True, release=release)
        source = self.slots.root / 'slots' / payload['slot']
        archive = self.root / 'fixture.zip'
        with ZipFile(archive, 'w') as output:
            for path in source.rglob('*'):
                if path.is_file():
                    output.writestr(path.relative_to(source).as_posix(), path.read_bytes())
        slot = self.slots.verify(payload)
        desc = dict(version=1, channel=config['channel'], os='windows', architecture='x64',
                    release=release, sequence=slot.sequence, manifest_sha256=slot.manifest_sha256)
        download = dict(length=archive.stat().st_size, sha256=sha256(archive.read_bytes()).hexdigest(),
                        custom=dict(colvia=desc))
        self.trust = DownloadDouble(archive, download)
        update = ReleaseUpdate(self.home, self.trust, channel=config['channel'])
        operation = 'bridge'
        approval = update.prepare(operation=operation, target=config['target'])
        plan, receipt = update._read(operation)
        self.assertEqual(approval['receipt'], receipt)
        # Commit the original manager's selection and completion, without running
        # the new manager's post-activation helper synchronization.
        self.home.update(operation=operation + '-activate', target=plan['target'],
                         expected_selection=canonical_bytes(plan['before']))
        self.selection = self.slots.selection()
        self.args = dict(operation=operation, receipt=receipt, selected=self.selection[1]['selected'])
        self.area = self.root / 'operations' / operation
        self.child = self.root / 'operations' / (operation + '-activate')
        (self.area / 'release.zip').unlink()

    def finish(self, **overrides):
        return package.finish_registration(self.home, **dict(self.args, **overrides))['state']

    @contextmanager
    def no_writes(self):
        with ExitStack() as guards:
            for obj, names in ((self.files, ('create', 'create_directory', 'replace', 'remove')),
                               (self.registry, ('CreateKeyEx', 'SetValueEx', 'FlushKey', 'DeleteKeyEx')),
                               (self.slots, ('activate',)), (self.trust, ('stage',))):
                for name in names:
                    guards.enter_context(patch.object(obj, name, side_effect=AssertionError(name)))
            yield

    def test_old_display_already_updated_but_helper_still_old(self):
        self.upgrade('0.7.0')
        self.registry.values['DisplayVersion'] = ('0.7.2', self.registry.REG_SZ)
        self.assertEqual(self.finish(), 'finished')
        self.assert_finished()
        with self.no_writes():
            self.assertEqual(self.finish(), 'finished')
        self.assertEqual(self.selection, self.slots.selection())
        self.assertEqual(self.trust.downloads, 1)

    def test_unregistered_plain_home_and_cache_do_not_create_registration(self):
        self.upgrade()
        package.remove_registration(self.root, package.registration_snapshot(self.root))
        with self.no_writes():
            self.assertEqual(self.finish(), 'skipped')
        self.assertEqual(self.exe.read_bytes(), b'old')
        self.folder.rename(self.root / 'without-package')
        with self.no_writes():
            self.assertEqual(self.finish(), 'skipped')
        self.assertIsNone(self.registry.values)
        self.assertFalse(self.folder.exists())

    def test_exact_operation_selection_completion_and_unmodified_receipt_required(self):
        self.upgrade()
        with self.no_writes():
            for change in (dict(operation='other'), dict(receipt='a'*64), dict(selected=self.first)):
                with self.subTest(change=change), self.assertRaises(RecordError):
                    self.finish(**change)
            for path in (self.area / 'rollback.json', self.root / 'uninstall.json',
                         self.root / 'native-update.json', self.root / 'notice-app.pending'):
                path.write_bytes(b'pending')
                with self.subTest(pending=path.name), self.assertRaises(RecordError):
                    self.finish()
                path.unlink()
            for path in (self.area / 'download-intent.json', self.child / 'intent.json',
                         self.child / 'prepared.json', self.child / 'completed.json'):
                saved = path.read_bytes()
                path.write_bytes(canonical_bytes({}))
                with self.subTest(modified=path.name), self.assertRaises(RecordError):
                    self.finish()
                path.write_bytes(saved)
        self.assertEqual(self.selection, self.slots.selection())
        self.assertEqual(self.registry.values, self.prior)

    def test_nonlegacy_origin_and_post_bridge_release_are_excluded(self):
        for old, new in (('0.7.2', '0.7.3'), ('0.7.2', '0.7.2'), ('0.7.1', '0.7.3')):
            with self.subTest(old=old, new=new):
                self.upgrade(old, new)
                with self.no_writes(), self.assertRaises(RecordError):
                    self.finish()

    def test_registered_missing_helper_folder_and_foreign_registration_stay_untouched(self):
        self.upgrade()
        with self.no_writes():
            self.registry.values['Publisher'] = ('foreign', 1)
            with self.assertRaisesRegex(RecordError, 'registration-is-foreign'):
                self.finish()
            self.registry.values = self.prior.copy()
            self.folder.rename(self.root / 'detached')
            with self.assertRaises(RecordError):
                self.finish()
        self.assertEqual(self.registry.values, self.prior)

    def test_package_management_and_runtime_lock_contention(self):
        self.upgrade()
        lock = self.files.exclusion
        for path in (self.root / package.PACKAGE_LOCK, self.root / 'management.lock',
                     self.slots.root / 'runtime.lock'):
            with self.subTest(lock=path.name), lock(path), self.no_writes(), patch.object(
                    self.files, 'exclusion', side_effect=lambda p, **kw: lock(p, timeout=0.01, **kw)):
                with self.assertRaisesRegex(RecordError, 'lifecycle-busy'):
                    self.finish()
        self.assertEqual(self.finish(), 'finished')
        self.assert_finished()

    def test_interrupted_helper_and_registration_resume_only_for_same_bytes(self):
        self.upgrade()
        replace = self.files.replace

        def stop(path, *args, **kwargs):
            if path == self.pin:
                raise PermissionError('occupied')
            replace(path, *args, **kwargs)

        with patch.object(self.files, 'replace', side_effect=stop), self.assertRaises(PermissionError):
            self.finish()
        self.assertEqual(self.exe.read_bytes(), image())
        journal = self.pending.read_bytes()
        self.pending.write_bytes(journal.replace(b'"version": 1', b'"version": 2'))
        with self.no_writes(), self.assertRaises(RecordError):
            self.finish()
        self.pending.write_bytes(journal)
        self.registry.values = None
        with self.no_writes(), self.assertRaises(RecordError):
            self.finish()
        self.registry.values = self.prior.copy()
        with patch.object(self.registry, 'FlushKey', side_effect=PermissionError), self.assertRaises(PermissionError):
            self.finish()
        self.assertEqual(self.registry.values['DisplayVersion'][0], '0.7.2')
        self.assertEqual(self.pending.read_bytes(), journal)
        self.assertEqual(self.finish(), 'finished')
        self.assert_finished()

    def test_busy_helper_and_external_bytes_preserve_the_exact_journal(self):
        self.upgrade()
        with patch.object(self.files, 'replace', side_effect=PermissionError), self.assertRaises(PermissionError):
            self.finish()
        self.assertEqual(self.exe.read_bytes(), b'old')
        journal = self.pending.read_bytes()
        self.exe.write_bytes(b'unowned')
        with self.no_writes(), self.assertRaises(RecordError):
            self.finish()
        self.assertEqual(self.exe.read_bytes(), b'unowned')
        self.assertEqual(self.pending.read_bytes(), journal)
        self.exe.write_bytes(b'old')
        self.assertEqual(self.finish(), 'finished')
        self.assert_finished()

    def test_new_key_or_selection_between_check_and_publication_is_rejected(self):
        self.upgrade()
        publish = package.synchronize

        def changed(*args, **kwargs):
            self.registry.values['DisplayVersion'] = ('0.7.9', self.registry.REG_SZ)
            publish(*args, **kwargs)

        with patch.object(package, 'synchronize', side_effect=changed), self.no_writes(), self.assertRaises(RecordError):
            self.finish()
        self.assertEqual(self.registry.values['DisplayVersion'][0], '0.7.9')
        self.registry.values = self.prior.copy()
        self.activate(self.first, recovery=True)
        with self.no_writes(), self.assertRaises(RecordError):
            self.finish()
        self.assertEqual(self.exe.read_bytes(), b'old')
