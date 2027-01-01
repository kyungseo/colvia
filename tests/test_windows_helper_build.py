"""Exercise removal-only packaging and exact update names without running a PE."""
import importlib.util
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
import runpy
import sys
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from colvia.codec import RecordError, canonical_bytes, decode_canonical
from colvia.updates import windows_package as package
import test_foundation_bundle as fixtures
from test_windows_helper_transition import HelperFixture


ROOT = Path(__file__).resolve().parents[1]
WINGET = ROOT / 'scripts/winget'


def builder():
    spec = importlib.util.spec_from_file_location('removal_builder', WINGET / 'build.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def inputs(case, arch):
    (case.runtime / 'python').rename(case.runtime / 'python.exe')
    return dict(case.kw, os_name='windows', architecture=arch, python_entry='python.exe',
                native_entry=case.windows_launcher(arch), windows_notice_entry=case.windows_receiver(arch),
                configuration=dict(channel='preview', target=f'colvia-windows-{arch}.zip',
                                   metadata_url='https://colvia.github.io/downloads/metadata/',
                                   target_url='https://colvia.github.io/downloads/targets/'))


class RemovalBuildTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sys, 'path', sys.path.copy()))
        self.builder = builder()
        case = fixtures.BundleTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.addCleanup(case.tearDown)
        self.base = case.root
        import struct
        from test_winget_manifests import PE_HEADER, linked_pe
        config = self.config = dict(inputs(case, 'x64'), release='0.7.2')
        fixtures.bundle.assemble(**config)

        def compile_double(stage, arch, name, row, toolchain):
            exe = stage / name
            image = linked_pe(self.builder.manifest_object(arch), arch)
            struct.pack_into('<H', image, PE_HEADER + 24 + 68, 3)  # Console subsystem
            exe.write_bytes(image + (stage / 'seed.zip').read_bytes())
            exe.chmod(0o700)
            row.update(exe=name, exe_bytes=exe.stat().st_size,
                       exe_sha256=sha256(exe.read_bytes()).hexdigest())
            return exe

        with (patch.object(self.builder, '_toolchain'), patch.object(self.builder, '_compile', compile_double),
              patch.object(self.builder, 'check_entry_import')):
            self.record = self.builder.build_removal(ROOT, config['output'], case.root / 'helper')
        self.helper = case.root / 'helper/colvia-uninstall.exe'
        self.final = dict(config, output=case.root/'final.zip', windows_uninstall_entry=self.helper,
                          windows_uninstall_record=self.record)

    def test_final_inventory_and_removal_only_seed(self):
        fixtures.bundle.assemble(**self.final)
        with ZipFile(self.final['output']) as archive:
            manifest = decode_canonical(archive.read('manifest.json'))
            self.assertIn('winget-uninstall-v1', manifest['features'])
            self.assertIn('winget-uninstall-v2', manifest['features'])
            self.assertEqual(archive.read('native/colvia-uninstall.exe'), self.helper.read_bytes())
        with ZipFile(self.helper) as seed:
            self.assertNotIn('winget_target.json', seed.namelist())
            self.assertFalse(any(path.startswith('payload/native/') for path in seed.namelist()))
            scope = dict(__file__=str(WINGET / 'entry.py'), __name__='helper')
            exec(compile(seed.read('winget_entry.py'), 'winget_entry.py', 'exec'), scope)
            with self.assertRaisesRegex(RecordError, 'removal-only'):
                scope['main'](self.base, self.helper)
            scope['current_platform'] = lambda: ('windows', 'arm64')
            with self.assertRaisesRegex(RecordError, 'architecture-mismatch'):
                scope['main'](self.base, self.helper, True)
            scope.update(current_platform=lambda: ('windows', 'x64'), remove=Mock(return_value=0))
            self.assertEqual(scope['main'](self.base, self.helper, True), 0)
            scope['remove'].assert_called_once_with(self.base, {'architecture': 'x64'})

    def test_public_setup_rejects_intermediate_package(self):
        path = self.config['output']
        before = fixtures.inspect_bundle(path)
        with self.assertRaisesRegex(ValueError, 'final Windows package'):
            self.builder._payload(path, before, removal=False)
        fixtures.bundle.assemble(**self.final)
        path = self.final['output']
        after = fixtures.inspect_bundle(path)
        manifest, data, config = self.builder._payload(path, after, removal=False)
        self.assertEqual(config['target'], 'colvia-windows-x64.zip')
        self.assertIn('winget-uninstall-v2', manifest['features'])
        self.assertNotIn('native/colvia-uninstall.exe', data)
        with self.assertRaisesRegex(ValueError, 'without the helper'):
            self.builder._payload(path, after, removal=True)

    def test_mismatched_seed_and_unpinned_executable_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'uninstaller-mismatch'):
            fixtures.bundle.assemble(**dict(self.final, sequence=2))
        with self.assertRaisesRegex(RecordError, 'uninstaller-record-required'):
            fixtures.bundle.assemble(**dict(self.final, windows_uninstall_record=None))
        self.helper.write_bytes(self.helper.read_bytes() + b'changed')
        with self.assertRaisesRegex(RecordError, 'uninstaller-identity'):
            fixtures.bundle.assemble(**self.final)
        self.assertFalse(self.final['output'].exists())


class ReleaseGuidanceTests(unittest.TestCase):
    def test_setup_download_and_verification_failures_on_install_and_upgrade(self):
        from contextlib import redirect_stderr
        from io import StringIO
        import ssl
        from colvia.presentation import failure
        from tuf.api.exceptions import DownloadError, DownloadHTTPError, UnsignedMetadataError

        with patch.object(sys, 'path', list(sys.path)):
            status = runpy.run_path(str(WINGET / 'entry.py'))['setup_status']
        root = Path('synthetic-home')
        for fresh in (True, False):
            for language in ('ko', 'en'):
                for error, code in (
                        (DownloadError('all addresses failed'), 'update-download-failed'),
                        (DownloadError('untrusted certificate'), 'update-download-failed'),
                        (DownloadHTTPError('private address', 503), 'update-download-failed'),
                        (UnsignedMetadataError('bad signature'), 'update-trust-verification-failed'),
                        (RuntimeError('unexpected'), None)):
                    with self.subTest(fresh=fresh, language=language, reason=str(error)):
                        if str(error) == 'untrusted certificate':
                            error.__cause__ = ssl.SSLCertVerificationError('private detail')
                        if not fresh:
                            error.operation = 'resume-001'
                        call = Mock(side_effect=error)
                        changes = dict(current_platform=lambda: ('windows', 'x64'),
                                       present=lambda p: not fresh and p == root,
                                       platform_files=Mock(), pinned_trust=Mock(), registered=Mock())
                        changes['bootstrap' if fresh else 'existing'] = call
                        with (patch.dict(status.__globals__, changes),
                              patch.object(Path, 'read_text', return_value='{"architecture":"x64"}'),
                              patch('colvia.ui_language.language_status', return_value={'language': language}),
                              redirect_stderr(StringIO()) as stream):
                            if code is None:
                                with self.assertRaisesRegex(RuntimeError, 'unexpected'):
                                    status([str(root), 'setup'])
                                self.assertEqual('', stream.getvalue())
                            else:
                                self.assertEqual(1603, status([str(root), 'setup']))
                                lines = [failure(code)]
                                if not fresh:
                                    lines.append('Recovery operation / 복구 실행 resume-001')
                                self.assertEqual(lines, stream.getvalue().splitlines())
                                self.assertEqual(language == 'ko', any('가' <= c <= '힣' for c in lines[0]))
                            call.assert_called_once()
                            changes['registered'].assert_not_called()

    def test_installer_and_manager_use_the_same_localized_guidance(self):
        from contextlib import redirect_stderr
        from io import StringIO
        from colvia.presentation import failure, known_failure

        with patch.object(sys, 'path', list(sys.path)):
            status = runpy.run_path(str(WINGET / 'entry.py'))['setup_status']
        messages = {
            'update-fetch-origin': ('서버 주소', 'server address'),
            'update-fetch-redirect': ('다음 주소', 'redirect'),
            'invalid-update-delivery': ('다운로드 주소', 'download address'),
            'update-channel-inconsistent': ('배포 정보', 'release details'),
            'installation-target-not-published': ('배포 목록', 'not listed'),
        }
        for code, phrases in messages.items():
            self.assertTrue(known_failure(code))
            for language, phrase in zip(('ko', 'en'), phrases):
                with (self.subTest(code=code, language=language),
                      patch('colvia.ui_language.language_status', return_value={'language': language}),
                      patch.dict(status.__globals__, main=Mock(side_effect=RecordError(code))),
                      redirect_stderr(StringIO()) as stream):
                    self.assertEqual(1603, status(['root', 'setup']))
                    self.assertEqual(failure(code), stream.getvalue().strip())
                    self.assertIn(phrase, stream.getvalue())
                    self.assertNotRegex(stream.getvalue(), r'PowerShell|--|https?://')


class SetupTransitionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(sys, 'path', sys.path.copy()))
        entry = runpy.run_path(str(WINGET / 'entry.py'))
        self.existing = entry['existing']
        self.enterContext(patch.object(package, 'registration_snapshot', return_value=None))
        self.selection = {'selected': {'slot': 'old'}, 'high_sequence': 3}
        self.slots = Mock()
        self.slots.selection.return_value = (b'selected', self.selection)
        self.home = SimpleNamespace(slots=self.slots)
        self.run = Mock(return_value=SimpleNamespace(stdout='{}', returncode=0))
        self.bridge = Mock(return_value={})
        self.enterContext(patch.dict(sys.modules, {'colvia.updates.bridge':
                                                 SimpleNamespace(upgrade_existing=self.bridge)}))
        self.enterContext(patch.dict(self.existing.__globals__,
                    ManagerHome=lambda *a, **kw: self.home, present=Mock(return_value=False),
                    require_initial_completion=Mock(), require_release_completion=Mock(),
                    existing_manager=lambda *a, **kw: ['manager', 'update'],
                    subprocess=SimpleNamespace(run=self.run)))
        self.pin = dict(architecture='x64', name='colvia-windows-x64.zip', channel='preview',
                        length=128, sha256='a'*64, descriptor=dict(sequence=4, manifest_sha256='b'*64))

    def apply(self, installed, packaged):
        self.pin['descriptor']['release'] = packaged
        self.slots.verify.side_effect = [SimpleNamespace(release=installed),
                                         SimpleNamespace(manifest_sha256='b'*64)]
        return self.existing(Path('unused'), self.pin, None)

    def test_installed_manager_uses_its_own_signed_name(self):
        for old, new, prefix in (('0.7.0', '0.7.2', ''), ('0.7.1', '0.7.2', ''),
                                 ('0.7.2', '0.7.3', 'release-'), ('0.7.3', '0.7.4', 'release-')):
            with self.subTest(old=old, new=new):
                self.run.reset_mock()
                self.assertEqual(self.apply(old, new), 0)
                download = dict(path=prefix+self.pin['name'], length=128, sha256='a'*64,
                                custom={'colvia': self.pin['descriptor']})
                expected = sha256(canonical_bytes(dict(before=self.selection, target=download))).hexdigest()
                self.run.assert_called_once()
                self.assertEqual(self.run.call_args[0][0], ['manager', '--json', 'update', '--expected', expected])
        self.bridge.assert_not_called()

    def test_legacy_successor_goes_through_verified_bridge_including_after_recovery(self):
        for old in ('0.7.0', '0.7.1'):
            with self.subTest(old=old):
                self.bridge.reset_mock()
                self.assertEqual(self.apply(old, '0.7.3'), 0)
                self.bridge.assert_called_once_with(self.home, self.pin)
        self.run.assert_not_called()

    def test_no_downgrade_or_fallback_after_refusal(self):
        self.assertEqual(self.apply('0.7.3', '0.7.2'), 1638)
        self.bridge.assert_not_called()
        self.bridge.side_effect = RecordError('bridge-refusal')
        with self.assertRaisesRegex(RecordError, 'bridge-refusal'):
            self.apply('0.7.1', '0.7.3')
        self.run.assert_not_called()


class LegacySetupAdmissionTests(HelperFixture, unittest.TestCase):
    def attempt(self, old):
        self.prepare_home(old)
        with patch.object(sys, 'path', sys.path.copy()):
            self.existing = runpy.run_path(str(WINGET / 'entry.py'))['existing']
        self.expected = dict(architecture='x64', name='colvia-windows-x64.zip', channel='preview',
                             length=128, sha256='a'*64,
                             descriptor=dict(release='0.7.2', sequence=2,
                                             manifest_sha256=self.next['manifest_sha256']))

        def update(*args, **kwargs):
            # The old manager can activate without checking a missing cache.
            self.slots.activate(self.next, expected_selection=self.before[0], read_requirements=[])
            return SimpleNamespace(stdout='{}', returncode=0)

        self.before = self.slots.selection()
        self.manager = Mock(return_value=['manager', 'update'])
        self.delegate = Mock(side_effect=update)
        self.enterContext(patch.dict(self.existing.__globals__, existing_manager=self.manager,
                                     subprocess=SimpleNamespace(run=self.delegate)))

    def test_broken_registered_cache_stops_before_legacy_manager(self):
        for old in ('0.7.0', '0.7.1'):
            for damage in ('missing', 'empty', 'untrusted', 'foreign', 'pending'):
                with self.subTest(old=old, damage=damage):
                    self.attempt(old)
                    if damage == 'missing':
                        self.folder.rename(self.root / 'detached')
                    elif damage == 'empty':
                        self.folder.rename(self.root / 'detached')
                        self.files.create_directory(self.folder)
                    elif damage == 'untrusted':
                        self.exe.write_bytes(b'changed')
                    elif damage == 'foreign':
                        self.registry.values['Publisher'] = ('foreign', self.registry.REG_SZ)
                    else:
                        self.pending.write_bytes(b'pending')
                    registration = self.registry.values.copy()
                    with self.assertRaises((OSError, RecordError)):
                        self.existing(self.root, self.expected, self.files)
                    self.manager.assert_not_called()
                    self.delegate.assert_not_called()
                    self.assertEqual(self.slots.selection(), self.before)
                    self.assertEqual(self.registry.values, registration)
                    if damage == 'missing':
                        self.assertFalse(self.folder.exists())

    def test_registered_and_plain_upgrades_still_delegate_once(self):
        for old in ('0.7.0', '0.7.1'):
            for registered in (True, False):
                with self.subTest(old=old, registered=registered):
                    self.attempt(old)
                    if not registered:
                        package.remove_registration(self.root, package.registration_snapshot(self.root))
                        self.folder.rename(self.root / 'detached')
                    self.assertEqual(self.existing(self.root, self.expected, self.files), 0)
                    self.manager.assert_called_once()
                    self.delegate.assert_called_once()
                    self.assertEqual(self.slots.selection()[1]['selected'], self.next)
                    self.assertEqual(self.registry.values, self.prior if registered else None)
