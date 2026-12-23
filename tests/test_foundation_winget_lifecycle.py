"""WinGet lifecycle checks on isolated files with a Windows registry double."""
from contextlib import closing
from hashlib import sha256
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from colvia.codec import RecordError, canonical_bytes, decode_canonical
from colvia.updates import purge, release_cleanup, windows_package as package
from colvia.updates.purge_inventory import inventory
from colvia.updates.release import ReleaseUpdate
from colvia.updates.release_cleanup import ReleaseCleanup
from colvia.updates.removal_history import retired_slots
from colvia.work import work_key
import test_foundation_uninstall as fixture_tests
from test_foundation_release_update import DownloadDouble
import test_foundation_bundle as bundle_fixtures


class Registry:
    HKEY_CURRENT_USER = 'HKCU'
    KEY_READ = 1
    KEY_WRITE = 2
    KEY_WOW64_64KEY = 256
    REG_SZ = 1
    REG_DWORD = 4

    def __init__(self):
        self.values = None
        self.deleted = 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return None

    def OpenKey(self, hive, key, reserved, access):
        if self.values is None:
            raise FileNotFoundError(key)
        if (hive, key) != ('HKCU', package.KEY) or not access & self.KEY_WOW64_64KEY:
            raise ValueError('unexpected registry view')
        return self

    def CreateKeyEx(self, hive, key, reserved, access):
        if self.values is None:
            self.values = {}
        return self.OpenKey(hive, key, reserved, access)

    def SetValueEx(self, handle, name, reserved, kind, value):
        self.values[name] = (value, kind)

    def QueryValueEx(self, handle, name):
        try:
            return self.values[name]
        except KeyError:
            raise FileNotFoundError(name) from None

    def QueryInfoKey(self, handle):
        return 0, len(self.values), 0

    def EnumValue(self, handle, index):
        name, (value, kind) = sorted(self.values.items())[index]
        return name, value, kind

    def FlushKey(self, handle):
        pass

    def DeleteKeyEx(self, hive, key, access):
        self.OpenKey(hive, key, 0, access)
        self.values = None
        self.deleted += 1


class WinGetBundleContractTests(unittest.TestCase):
    def test_both_windows_product_manifests_declare_helper_contract(self):
        case = bundle_fixtures.BundleTests()
        case.setUp()
        self.addCleanup(case.tearDown)
        path = Path(__file__).parents[1] / 'distribution/foundation_bundle.py'
        spec = importlib.util.spec_from_file_location('combined_bundle_candidate', path)
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        for arch in ('x64', 'arm64'):
            with self.subTest(architecture=arch):
                case.kw.update(os_name='windows', architecture=arch, output=case.root/(arch+'.zip'))
                case.kw['native_entry'] = case.windows_launcher(arch)
                output = builder.assemble(**case.kw, windows_notice_entry=case.windows_receiver(arch))
                self.assertIn(package.UNINSTALL_FEATURE, case.stage_checked(output).features)
                with ZipFile(case.kw['output']) as payload:
                    self.assertIn(package.UNINSTALL_FEATURE, decode_canonical(payload.read('manifest.json'))['features'])



class PackageLifecycleTests(unittest.TestCase):
    def setUp(self):
        case = self.fixture = fixture_tests.UninstallTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.addCleanup(case.tearDown)
        self.home = case.home
        self.files = self.home.files
        self.folder, self.exe, self.pin = package.paths(self.home.root)
        self.files.create_directory(self.folder)
        self.files.create(self.exe, b'fixture setup')
        self.files.create(self.pin, sha256(b'fixture setup').hexdigest().encode())
        self.lock = self.home.root / package.PACKAGE_LOCK
        self.files.create(self.lock, b'')
        self.registry = Registry()
        patcher = patch.dict(sys.modules, winreg=self.registry)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(package, 'sys', SimpleNamespace(platform='win32'))
        patcher.start()
        self.addCleanup(patcher.stop)
        def confirm_fixture(home):
            self.assertEqual(home.root, self.home.root)
        patcher = patch.object(package, 'require_default_home', side_effect=confirm_fixture)
        patcher.start()
        self.addCleanup(patcher.stop)
        selected = SimpleNamespace(release='0.7.0', features={package.UNINSTALL_FEATURE})
        with patch.object(self.home.slots, 'verify', return_value=selected):
            package.synchronize(self.home, register_from=self.exe)

    def test_registered_helper_is_reused_when_next_signed_runtime_is_compatible(self):
        prior = self.exe.read_bytes()
        target = SimpleNamespace(release='0.7.1', features={package.UNINSTALL_FEATURE})
        with patch.object(self.home.slots, 'verify', return_value=target):
            package.check_activation(SimpleNamespace(root=self.home.root, files=self.files, slots=self.home.slots,
                                                    os_name='windows'), {'slot': 'candidate'})
            package.synchronize(self.home)
        self.assertEqual(self.exe.read_bytes(), prior)
        self.assertEqual(self.registry.values['DisplayVersion'], ('0.7.1', self.registry.REG_SZ))
        self.assertEqual({p.name for p in self.folder.iterdir()},
                         {'colvia-uninstall.exe', 'uninstaller.sha256', 'update.lock'})

    def test_incompatible_and_damaged_helper_refuse_activation(self):
        home = SimpleNamespace(root=self.home.root, files=self.files, slots=self.home.slots, os_name='windows')
        with patch.object(home.slots, 'verify', return_value=SimpleNamespace(features=set())), \
                self.assertRaisesRegex(RecordError, 'replacement-required'):
            package.check_activation(home, {'slot': 'candidate'})
        self.exe.write_bytes(b'foreign changed bytes')
        with self.assertRaisesRegex(RecordError, 'uninstaller-changed'):
            package.check_activation(home, {'slot': 'candidate'})
        self.assertEqual(self.exe.read_bytes(), b'foreign changed bytes')

    def test_copy_recovers_after_complete_copy_before_pin(self):
        self.files.remove(self.pin, self.pin.read_bytes())
        source = self.fixture.base / 'setup.exe'
        source.write_bytes(b'fixture setup')
        package.copy_helper(self.home, source)
        self.assertEqual(package.verify_helper(self.home), sha256(b'fixture setup').hexdigest().encode())

    def test_registration_repair_preserves_success_and_recreates_after_restore(self):
        with patch.object(package, 'synchronize', side_effect=PermissionError('unavailable')):
            status = package.synchronize_after_activation(self.home)
        self.assertEqual(status['state'], 'winget-registration-deferred')
        approved = package.registration_snapshot(self.home.root)
        package.remove_registration(self.home.root, approved)
        self.assertIsNone(self.registry.values)
        target = SimpleNamespace(release='0.7.1', features={package.UNINSTALL_FEATURE})
        with patch.object(self.home.slots, 'verify', return_value=target):
            self.assertIsNone(package.synchronize_after_activation(self.home, restore=True))
        self.assertEqual(self.registry.values['DisplayVersion'][0], '0.7.1')

    def test_registry_removal_is_exact_and_idempotent(self):
        approved = package.registration_snapshot(self.home.root)
        self.registry.values['DisplayVersion'] = ('0.7.9', self.registry.REG_SZ)
        with self.assertRaisesRegex(RecordError, 'registration-review-changed'):
            package.remove_registration(self.home.root, approved)
        self.assertEqual(self.registry.deleted, 0)
        approved = package.registration_snapshot(self.home.root)
        self.registry.values['Foreign'] = ('preserve', self.registry.REG_SZ)
        with self.assertRaisesRegex(RecordError, 'registration-is-foreign'):
            package.remove_registration(self.home.root, approved)
        self.assertIn('Foreign', self.registry.values)
        self.registry.values.pop('Foreign')
        package.remove_registration(self.home.root, approved)
        package.remove_registration(self.home.root, approved)
        self.assertIsNone(self.registry.values)
        self.assertEqual(self.registry.deleted, 1)

    def test_extra_cache_file_is_reviewed_before_registry_deletion(self):
        foreign = self.folder / 'foreign.exe'
        self.files.create(foreign, b'keep user bytes')
        cache_inventory = package.cache_inventory

        def portable_cache(home, claim):
            cache_inventory(SimpleNamespace(root=home.root, files=home.files, os_name='windows'), claim)

        with patch.object(purge, 'standard_account'), patch.object(package, 'cache_inventory', side_effect=portable_cache):
            removal = purge.CompleteRemoval(self.home.root, self.files, 'macos', 'arm64', 'purge-foreign-cache')
            preview = removal.preview(True)
            self.assertIn(foreign.relative_to(self.home.root).as_posix(), preview['unrecorded_items'])
            self.assertTrue(preview['unrecorded_warning'])
        self.assertEqual(foreign.read_bytes(), b'keep user bytes')
        self.assertEqual(self.registry.deleted, 0)

    def test_complete_purge_resumes_after_arp_deletion_and_has_no_sidecar(self):
        cache_inventory = package.cache_inventory

        def portable_cache(home, claim):
            cache_inventory(SimpleNamespace(root=home.root, files=home.files, os_name='windows'), claim)

        with patch.object(purge, 'standard_account'), patch.object(package, 'cache_inventory', side_effect=portable_cache):
            removal = purge.CompleteRemoval(self.home.root, self.files, 'macos', 'arm64', 'purge-winget')
            view = removal.preview(True)
            self.assertEqual(view['state'], 'purge-preview')
            self.assertIn(package.PACKAGE_LOCK, view['permanent_account_items'])
            self.assertIn('winget/uninstaller.sha256', view['permanent_account_items'])
            self.assertIn('winget/colvia-uninstall.exe', view['permanent_account_items'])

            def interrupt(phase):
                if phase == 'winget-registration-removed':
                    raise InterruptedError(phase)

            with self.assertRaises(InterruptedError):
                removal.apply(view['receipt'], exclude=True, checkpoint=interrupt)
            self.assertIsNone(self.registry.values)
            self.assertTrue(self.exe.is_file())
            res = removal.apply(view['receipt'], resume=True, exclude=True)
            self.assertEqual(res['state'], 'account-removed')
        self.assertFalse(self.folder.exists())
        self.assertFalse(self.home.root.exists())
        self.assertEqual(self.registry.deleted, 1)


class ReinstallBoundTests(unittest.TestCase):
    def setUp(self):
        case = self.fixture = fixture_tests.UninstallTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.addCleanup(case.tearDown)
        self.home = case.home
        self.cleanup = ReleaseCleanup(self.home)
        patcher = patch.object(release_cleanup, '_retired_for_cleanup', side_effect=retired_slots)
        patcher.start()
        self.addCleanup(patcher.stop)

    def reinstall(self, name, trust=None):
        action = self.fixture.removal
        view = action.preview(name)
        action.apply(name, view['receipt'])
        binding, operation, _ = action.prepare_reinstall()
        service = ReleaseUpdate(self.home, trust or self.fixture.trust, channel='preview',
                                replacement=True, reinstall=(action, binding))
        ready = service.prepare(operation=operation, target=self.fixture.config['target'])
        self.assertEqual(service.apply(operation=operation, receipt=ready['receipt'])['state'], 'updated')
        return operation

    def same_product_cycles(self):
        old = self.home.slots.selection()[1]['selected']['slot']
        for i in range(3):
            current = self.reinstall('cycle-' + str(i))
            self.assertEqual(self.cleanup.after_install(current)['slots'], [old])
            old = current
        return old

    def test_repeated_exact_reinstall_keeps_one_large_slot_and_user_records(self):
        latest = self.same_product_cycles()
        self.assertEqual({p.name for p in (self.home.slots.root / 'slots').iterdir()}, {latest})
        duplicates = retired_slots(self.home)
        self.assertEqual(len(duplicates), 3)
        for history, index, _ in duplicates.values():
            self.assertFalse((self.home.root/'operations'/history.operation/'retired'/str(index)).exists())
        self.assertTrue(inventory(self.home))
        fixture = self.fixture
        with closing(self.home.store(fixture.authority.project, readonly=True)) as store:
            self.assertEqual(fixture.work_before, store.head(work_key('report')))
            self.assertEqual(fixture.root_before, store.root().ref)
        for i in range(3):
            self.assertTrue((self.home.root / 'operations' / ('cycle-' + str(i)) / 'reinstall-complete.json').exists())

    def test_complete_purge_recognizes_reinstall_receipts_after_three_cycles(self):
        self.same_product_cycles()
        with patch.object(purge, 'standard_account'):
            modern = purge.CompleteRemoval(self.home.root, self.home.files, 'macos', 'arm64', 'purge-cycles')
        (self.home.root/'operations'/'.DS_Store').write_bytes(b'metadata')
        result = modern.preview(True)
        self.assertIn('operations/.DS_Store',result['unrecorded_items'])
        self.assertEqual(result['state'], 'purge-preview')
        done = modern.apply(result['receipt'], exclude=True)
        self.assertEqual(done['state'], 'account-removed')
        self.assertFalse(self.home.root.exists())
        self.assertEqual('retained body', (self.fixture.project/'report.md').read_text())

    def test_retirement_interrupt_resumes_exact_duplicate_only(self):
        previous = self.home.slots.selection()[1]['selected']['slot']
        next_operation = self.reinstall('interrupted-retirement')
        review = self.cleanup.preview(completed_operation=next_operation, archive_only=True)

        def interrupt(phase):
            if phase == 'claimed':
                raise InterruptedError(phase)

        with self.assertRaises(InterruptedError):
            self.cleanup.apply(review['receipt'], archive_operation=next_operation, checkpoint=interrupt)
        self.assertEqual(self.cleanup.preview()['receipt'], review['receipt'])
        self.assertEqual(self.cleanup.apply(review['receipt'])['slots'], [previous])
        self.assertTrue(inventory(self.home))

    def test_forged_repair_named_by_its_hash_is_not_purge_owned(self):
        previous = self.home.slots.selection()[1]
        forged = canonical_bytes(dict(version=1, before=previous, target=previous['selected'],
                                      kind='authenticated-replacement'))
        path = self.home.root / 'runtime' / ('repair-' + sha256(forged).hexdigest() + '.json')
        self.home.files.create(path, forged)
        with self.assertRaisesRegex(RecordError, 'purge-repair-record-changed'):
            inventory(self.home)
        self.assertEqual(path.read_bytes(), forged)

    def test_distinct_retired_runtime_is_never_reclaimed_by_reinstall_cleanup(self):
        fixture = self.fixture
        old = self.home.slots.selection()[1]['selected']['slot']
        fixture.manifest['sequence'] = 2
        archive, target = fixture.archive()
        target['custom']['colvia']['sequence'] = 2
        target.update(path=fixture.config['target'], versions=fixture.versions)
        operation = self.reinstall('distinct-retirement', DownloadDouble(archive, target))
        result = self.cleanup.after_install(operation)
        self.assertEqual(result['slots'], [])
        history, index, _ = retired_slots(self.home)[old]
        self.assertTrue((self.home.root/'operations'/history.operation/'retired'/str(index)).is_dir())
        self.assertTrue(inventory(self.home))
