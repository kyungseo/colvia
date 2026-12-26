"""Real signed first-install journal and recovery, without running a Windows executable."""
from contextlib import redirect_stderr
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from tuf.api.metadata import TargetFile

from colvia.codec import RecordError, canonical_bytes, decode_canonical
from colvia.storage.files import platform_files
from colvia.updates import purge, windows_package
from colvia.updates.initial_files import InitialFiles
from colvia.updates.initial_home import initialize_home, initial_head, recovery_trust_type
from colvia.updates.initial_quarantine import InitialQuarantine
from colvia.updates.installation import FirstInstall
from colvia.updates.release import ReleaseUpdate
from colvia.updates.trust import Trust
from colvia.updates.uninstall import MARKER
from colvia.updates.winget_target import install_name, pinned_trust
from test_winget_versioned_trust import ENTRY, Repository, META, TARGETS


def bundle(repo, config):
    files = {'bin/python': b'not executable', 'bin/native': b'native placeholder',
             'manager.py': b'# manager', 'product.py': b'# product',
             'installation.json': canonical_bytes(config), 'root.json': repo.anchor}
    entries = [dict(path=p, kind='regular', mode='100755' if p.startswith('bin/') else '100644',
                    size=len(raw), sha256=sha256(raw).hexdigest()) for p, raw in sorted(files.items())]
    arch = repo.expected['architecture']
    files['manifest.json'] = canonical_bytes(dict(
        version=1, release='0.7.1', sequence=1, os='windows', architecture=arch,
        python_version='3.14.7', sqlite_version='3.54.0', python='bin/python', manager='manager.py',
        product='product.py', read_capabilities=['foundation-v1'], write_capabilities=['foundation-v1'],
        features=[], inventory=entries))
    stream = BytesIO()
    with ZipFile(stream, 'w') as out:
        for name, raw in files.items():
            out.writestr(name, raw)
    data = stream.getvalue()
    repo.expected.update(length=len(data), sha256=sha256(data).hexdigest())
    repo.expected['descriptor']['manifest_sha256'] = sha256(files['manifest.json']).hexdigest()
    info = TargetFile.from_data(repo.alias, data, ['sha256'])
    info.unrecognized_fields['custom'] = {'colvia': repo.expected['descriptor'].copy()}
    repo.targets[repo.alias] = info
    repo.content[TARGETS + repo.expected['sha256'] + '.' + repo.name] = data
    repo.publish(1)


class InitialPinTests(unittest.TestCase):
    def open_home(self, arch):
        base = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.repo = repo = Repository(arch)
        self.config = dict(version=1, channel='preview', metadata_url=META, target_url=TARGETS,
                           target=repo.name, anchor='root.json', native_entry='bin/native')
        bundle(repo, self.config)
        self.home, self.trust, self.operation = initialize_home(
            base/'fresh', os_name='windows', architecture=arch, files=platform_files(),
            config=self.config, anchor=repo.anchor, payload_digest='0'*64, fetcher=repo,
            trust_type=pinned_trust(repo.expected))
        self.area = self.home.root/'operations'/self.operation

    def recovered(self):
        kind = recovery_trust_type(self.home, self.config)
        trust = kind(self.home.root/'trust', metadata_url=META, target_url=TARGETS, fetcher=self.repo)
        return FirstInstall(self.home, trust, self.config, recovery_anchor=self.repo.anchor)

    def interrupt(self):
        # Stop after the real signed ZIP and verified slot have been journalled.
        with patch.object(InitialFiles, 'publish', side_effect=InterruptedError('before NT file moves')):
            with self.assertRaises(InterruptedError):
                FirstInstall(self.home, self.trust, self.config).perform(
                    operation=self.operation, claimed=True, anchor=self.repo.anchor)
        self.assertFalse((self.home.root/'runtime/runtime.json').exists())

    def test_newer_channel_does_not_change_first_install_or_renewal(self):
        for arch in ('x64', 'arm64'):
            with self.subTest(arch=arch):
                self.open_home(arch)
                self.interrupt()
                repo = self.repo
                read = lambda p: decode_canonical(p.read_bytes())
                self.assertEqual(read(self.home.root/'updates.json')['target'], repo.name)
                self.assertEqual(read(self.area/'install-intent.json')['target'], repo.alias)
                self.assertEqual(read(self.area/'prepared.json')['download']['path'], repo.alias)
                service = self.recovered()
                status = service.status(anchor=repo.anchor)
                self.assertEqual(status['state'], 'initial-prepared')
                repo.publish(2)
                renewal = service.refresh(operation=self.operation, receipt=status['receipt'], renewal='refresh')
                # The simulated host cannot publish NT launchers. Exercise the real
                # trust, slot, selector and completion steps on both sides of that boundary.
                with patch.object(InitialFiles, 'publish'), patch.object(InitialFiles, 'verify_final'):
                    result = self.recovered().resume(operation=self.operation, renewal=renewal['renewal'])
                self.assertEqual(result['state'], 'installed')
                active = self.home.slots.selection()[1]['selected']
                self.assertEqual(self.home.slots.verify(active).release, '0.7.1')
                self.assertEqual(repo.downloads, [TARGETS + repo.expected['sha256'] + '.' + repo.name])
                ordinary = Trust(self.home.root/'trust', metadata_url=META, target_url=TARGETS, fetcher=repo)
                self.assertEqual(ordinary.inspect(repo.name)['custom']['colvia']['release'], '0.7.3')

    def test_explicit_retry_retains_release_and_refuses_revoked_alias(self):
        self.open_home('x64')
        del self.repo.targets[self.repo.alias]
        self.repo.publish(2)
        with self.assertRaisesRegex(RecordError, 'exact-signed-target'):
            FirstInstall(self.home, self.trust, self.config).perform(
                operation=self.operation, claimed=True, anchor=self.repo.anchor)
        with self.assertRaisesRegex(RecordError, 'exact-signed-target'):
            self.recovered().perform(operation='second', retry_of=self.operation, anchor=self.repo.anchor)
        intent = self.home.root/'operations/second/install-intent.json'
        self.assertEqual(decode_canonical(intent.read_bytes())['target'], self.repo.alias)
        self.assertFalse(self.repo.downloads)

    def test_swapped_pin_or_canonical_download_cannot_resume_or_retire(self):
        self.open_home('arm64')
        self.interrupt()
        service = self.recovered()
        marker = self.home.root/'initial-install.json'
        before = marker.read_bytes()
        changed = decode_canonical(before)
        changed['winget']['sha256'] = 'a'*64
        marker.write_bytes(canonical_bytes(changed))
        with self.assertRaises(RecordError):
            initial_head(self.home, service.trust, self.config, self.repo.anchor)
        with self.assertRaises(RecordError):
            self.recovered().resume(operation=self.operation)
        marker.write_bytes(before)
        prepared = self.area/'prepared.json'
        data = decode_canonical(prepared.read_bytes())
        data['download']['path'] = self.repo.name
        prepared.write_bytes(canonical_bytes(data))
        quarantine = InitialQuarantine(self.home, service.trust, self.config, self.repo.anchor)
        for action in (lambda: service.resume(operation=self.operation),
                       lambda: quarantine.preview(operation=self.operation)):
            with self.assertRaisesRegex(RecordError, 'release-description-changed'):
                action()
        self.assertFalse((self.home.root/'runtime/runtime.json').exists())
        self.assertEqual(len(self.repo.downloads), 1)

    def test_setup_uses_versioned_target_only_for_a_clean_install(self):
        # Exercise the actual setup dispatch without a native launcher or registry.
        with patch.object(sys, 'path', sys.path.copy()):
            entry = runpy.run_path(str(ENTRY))['main']
        for arch in ('x64', 'arm64'):
            with self.subTest(arch=arch), TemporaryDirectory() as directory:
                base = Path(directory)
                root = base/'home'
                repo = Repository(arch)
                (base/'winget_target.json').write_bytes(canonical_bytes(repo.expected))
                archive = base/'setup.exe'
                start = Mock(return_value={'state': 'installed'})
                update = Mock(return_value=0)
                registration = Mock(return_value=0)
                with patch.dict(entry.__globals__, STAGE=base, current_platform=lambda: ('windows', arch),
                                bootstrap=start, existing=update, registered=registration):
                    self.assertEqual(entry(root, archive), 0)
                    args = start.call_args.kwargs
                    self.assertFalse(args['reuse_bootstrap_archive'])
                    self.assertEqual(args['trust_type'].initial_name, repo.alias)
                    self.assertEqual(args['trust_type'].initial_pin, repo.expected)
                    registration.assert_called_once_with(root, repo.expected, archive, offer=True)
                    start.reset_mock()
                    registration.reset_mock()
                    root.mkdir(mode=0o700)
                    self.assertEqual(entry(root, archive), 0)
                    update.assert_called_once()
                    start.assert_not_called()
                    registration.assert_called_once_with(root, repo.expected, archive)
                    marker = root/entry.__globals__['MARKER']
                    marker.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
                    marker.touch()
                    self.assertEqual(entry(root, archive), 0)
                    update.assert_called_once()
                    start.assert_called_once()
                    kind = start.call_args.kwargs['trust_type']
                    self.assertIsNone(kind.initial_name)
                    self.assertIsNone(kind.initial_pin)
                    # The installed channel now offers 0.7.3. A record-preserving
                    # 0.7.1 reinstall must stop before requesting either ZIP.
                    trust = repo.initialize(kind, base/'trust')
                    with self.assertRaisesRegex(RecordError, 'winget-exact-signed-target-unavailable'):
                        trust.stage(repo.name, destination=base/'reinstall.zip')
                    self.assertFalse(repo.downloads)

    def activate(self, arch):
        self.open_home(arch)
        home = self.home

        # Substitute only the native file moves. Verify the actual signed ZIP,
        # selection, completion and installed bytes in the portable fixture.
        def publish(publication, *, guard, checkpoint):
            guard()
            directories, files = publication.expected()
            for name in sorted(directories):
                home.files.create_directory(home.root / name)
            for name, (content, _) in files.items():
                home.files.create(home.root / name, content)

        with patch.object(InitialFiles, 'publish', publish), patch.object(InitialFiles, 'verify_final'):
            result = FirstInstall(home, self.trust, self.config).perform(
                operation=self.operation, claimed=True, anchor=self.repo.anchor)
        self.assertEqual(result['state'], 'installed')

    def test_complete_removal_preview_includes_v2_marker_and_verified_helper(self):
        for arch in ('x64', 'arm64'):
            with self.subTest(arch=arch):
                self.activate(arch)
                root, files = self.home.root, self.home.files
                before = (root/'initial-install.json').read_bytes()
                marker = decode_canonical(before)
                self.assertEqual(marker['version'], 2)
                self.assertEqual(marker['winget'], self.repo.expected)
                folder, helper, pin = windows_package.paths(root)
                files.create_directory(folder)
                files.create(helper, b'fixture setup')
                files.create(pin, sha256(b'fixture setup').hexdigest().encode())
                files.create(root/windows_package.PACKAGE_LOCK, b'')
                with (patch.object(purge, 'standard_account'), patch.object(purge, '_recorder', return_value=None),
                      patch.object(purge, 'registration_snapshot', return_value={'DisplayVersion': '0.7.1'})):
                    removal = purge.CompleteRemoval(root, files, 'windows', arch, 'purge-winget-v2')
                    result = removal.preview()
                    self.assertEqual(removal.preview()['receipt'], result['receipt'])
                self.assertEqual(result['state'], 'purge-preview')
                self.assertRegex(result['receipt'], r'^[0-9a-f]{64}$')
                self.assertNotIn('unrecorded_items', result)
                self.assertTrue({'initial-install.json', 'winget/colvia-uninstall.exe', 'winget/uninstaller.sha256',
                                 windows_package.PACKAGE_LOCK} <= set(result['permanent_account_items']))
                self.assertEqual((root/'initial-install.json').read_bytes(), before)
                self.assertEqual(helper.read_bytes(), b'fixture setup')

    def run_setup(self, pin, root, **overrides):
        with patch.object(sys, 'path', sys.path.copy()):
            setup = runpy.run_path(str(ENTRY))['setup_status']
        (root.parent/'winget_target.json').write_bytes(canonical_bytes(pin))
        errors = StringIO()
        with (patch.dict(setup.__globals__, STAGE=root.parent, current_platform=lambda: ('windows', pin['architecture']),
                         registered=Mock(side_effect=AssertionError('unexpected registration')), **overrides),
              redirect_stderr(errors)):
            self.assertEqual(setup([str(root), str(root.parent/'setup.exe')]), 1603)
        message = errors.getvalue()
        for part in ('PowerShell', '공식', 'https://colvia.github.io/downloads/#en', 'https://colvia.github.io/downloads/#ko'):
            self.assertIn(part, message)
        return message

    def test_upgrade_to_stale_catalog_version_guides_without_changing_selection(self):
        self.activate('x64')
        root, repo = self.home.root, self.repo
        before = self.home.slots.selection()
        installed_downloads = repo.downloads.copy()
        target = repo.targets['winget-0.7.2-' + repo.name]
        pin = dict(repo.expected, descriptor=target.unrecognized_fields['custom']['colvia'],
                   length=target.length, sha256=target.hashes['sha256'])

        def manager(command, **kwargs):
            self.assertEqual(command[-3:-1], ['update', '--expected'])
            # The installed manager sees 0.7.3 as the current signed target.
            trust = Trust(root/'trust', metadata_url=META, target_url=TARGETS, fetcher=repo)
            with self.assertRaisesRegex(RecordError, 'release-update-approval-changed') as caught:
                ReleaseUpdate(self.home, trust, channel='preview').prepare(
                    operation='upgrade-version', target=repo.name, expected=command[-1])
            return SimpleNamespace(returncode=2, stderr='', stdout=json.dumps({
                'error': caught.exception.code, 'message': 'Target changed.'}))

        message = self.run_setup(pin, root, existing_manager=Mock(return_value=['manager', 'update']),
                                 subprocess=SimpleNamespace(run=manager))
        self.assertIn('Target changed.', message)
        self.assertIn('To update Colvia', message)
        self.assertNotIn('-ResumeReinstall', message)
        self.assertEqual(self.home.slots.selection(), before)
        self.assertEqual(repo.downloads, installed_downloads)

    def test_initial_and_retained_record_failures_show_distinct_recovery_steps(self):
        for mode in ('initial', 'reinstall', 'pending'):
            with self.subTest(mode=mode), TemporaryDirectory() as folder:
                base = Path(folder).resolve()
                repo = Repository('arm64')
                root = base/'home'
                if mode == 'initial':
                    del repo.targets[repo.alias]
                else:
                    root.mkdir(mode=0o700)
                    (root/MARKER).write_bytes(b'retained')

                def prepare(*args, trust_type, **kwargs):
                    if mode == 'pending':
                        raise RecordError('uninstall-reinstall-resume-required')
                    trust = repo.initialize(trust_type, base/'trust')
                    trust.stage(trust_type.initial_name or repo.name, destination=base/'reinstall.zip')

                message = self.run_setup(repo.expected, root, bootstrap=prepare)
                self.assertEqual('-InstallStatus' in message, mode == 'initial')
                self.assertEqual('-ResumeReinstall' in message, mode != 'initial')
                self.assertEqual('may be available' in message, mode != 'pending')
                if mode != 'initial':
                    self.assertEqual((root/MARKER).read_bytes(), b'retained')
                self.assertFalse(repo.downloads)

    def test_recovery_and_disk_errors_keep_their_own_guidance(self):
        with patch.object(sys, 'path', sys.path.copy()):
            report = runpy.run_path(str(ENTRY))['report_upgrade']
        for code, expected in (('release-update-recovery-required', 1603), ('update-disk-full', 112)):
            with self.subTest(code=code), redirect_stderr(StringIO()) as errors:
                result = dict(message='Check status', error=code, operation='upgrade-1')
                done = SimpleNamespace(returncode=2, stdout=json.dumps(result), stderr='')
                self.assertEqual(report(done), (expected, result))
                self.assertIn('update-status', errors.getvalue())
                self.assertNotIn('downloads/', errors.getvalue())

    def test_initial_pin_rejects_noncanonical_or_old_version(self):
        repo = Repository('x64')
        for release in ('0.7.0', '0.07.1', '0.7.1-beta', '0.7.1/other', '0.7.1.2'):
            repo.expected['descriptor']['release'] = release
            with self.subTest(release=release), self.assertRaises(RecordError):
                install_name(repo.expected)
