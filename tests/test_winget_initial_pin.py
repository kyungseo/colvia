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
from colvia.updates.uninstall import MARKER, Uninstall
from colvia.updates.winget_target import install_name, pinned_trust
from test_foundation_winget_lifecycle import Registry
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
        features=['managed-uninstall', 'winget-uninstall-v1'], inventory=entries))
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
    def setUp(self):
        # Never inspect or modify the user's uninstall registration.
        self.registry = Registry()
        self.enterContext(patch.dict(sys.modules, winreg=self.registry))
        self.enterContext(patch.object(windows_package, 'sys', SimpleNamespace(platform='win32')))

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

    @staticmethod
    def publish(publication, *, guard, checkpoint):
        # Substitute only native publication for the portable fixture.
        guard()
        home = publication.home
        directories, files = publication.expected()
        for name in sorted(directories):
            home.files.create_directory(home.root / name)
        for name, (content, _) in files.items():
            home.files.create(home.root / name, content)

    def activate(self, arch, *, retry=False):
        self.open_home(arch)
        previous = None
        if retry:
            self.interrupt()
            previous, self.operation = self.operation, 'retry-test'
            self.area = self.home.root/'operations'/self.operation
        with patch.object(InitialFiles, 'publish', self.publish), patch.object(InitialFiles, 'verify_final'):
            result = FirstInstall(self.home, self.trust, self.config).perform(
                operation=self.operation, claimed=not retry, retry_of=previous, anchor=self.repo.anchor)
        self.assertEqual(result['state'], 'installed')

    def test_signed_setup_keeps_the_ordinary_channel_and_allows_app_removal(self):
        for arch in ('x64', 'arm64'):
            with self.subTest(arch=arch):
                self.activate(arch)
                root = self.home.root
                (self.area/'release.zip').unlink()
                original = (root/'updates.json').read_bytes()
                journal = (self.area/'prepared.json').read_bytes()
                with patch('colvia.updates.uninstall.require_default_home'), \
                     patch('colvia.updates.uninstall._recorder', return_value=None):
                    removal = Uninstall(self.home)
                    review = removal.preview('remove-app')
                    self.assertEqual(review['state'], 'uninstall-preview')
                    self.assertEqual(removal.apply('remove-app', review['receipt'])['state'], 'removed')
                    removal.check_reinstall()
                self.assertEqual((root/'updates.json').read_bytes(), original)
                self.assertEqual((self.area/'prepared.json').read_bytes(), journal)
                self.assertEqual(decode_canonical(original)['target'], self.repo.name)
                self.assertEqual(len(self.repo.downloads), 1)

    def test_modified_setup_journals_never_authorize_removal(self):
        self.activate('x64')
        area, root = self.area, self.home.root
        selected = self.home.slots.selection()[1]['selected']
        with patch('colvia.updates.uninstall.require_default_home'):
            removal = Uninstall(self.home)
        marker = root/'initial-install.json'
        prepared = area/'prepared.json'
        wrong = '0'*64
        for path, keys, value in (
            (marker, ('winget', 'length'), 1),
            (marker, ('winget', 'sha256'), wrong),
            (marker, ('winget', 'architecture'), 'arm64'),
            (marker, ('anchor_sha256',), wrong),
            (marker, ('final_root',), 'elsewhere'),
            (marker, ('config', 'channel'), 'other'),
            (marker, ('version',), 1),
            (area/'install-intent.json', ('target',), self.repo.name),
            (area/'completed.json', ('selection', 'selected', 'slot'), 'other'),
            (prepared, ('download', 'path'), self.repo.name),
            (prepared, ('download', 'path'), 'winget-0.7.2-' + self.repo.name),
            (prepared, ('download', 'sha256'), wrong),
            (prepared, ('download', 'length'), 1),
            (prepared, ('download', 'custom', 'colvia', 'sequence'), 2),
            (prepared, ('target', 'manifest_sha256'), wrong),
        ):
            with self.subTest(path=path.name, field=keys, value=value):
                before = path.read_bytes()
                row = node = decode_canonical(before)
                for key in keys[:-1]:
                    node = node[key]
                node[keys[-1]] = value
                try:
                    path.write_bytes(canonical_bytes(row))
                    with self.assertRaises(RecordError):
                        removal._installed_target(selected)
                finally:
                    path.write_bytes(before)
        for path in (marker, area/'completed.json', area/'install-intent.json'):
            with self.subTest(missing=path.name):
                before = path.read_bytes()
                try:
                    path.unlink()
                    with self.assertRaises((RecordError, FileNotFoundError)):
                        removal._installed_target(selected)
                finally:
                    path.write_bytes(before)
        release = area/'release.json'
        release.write_bytes(prepared.read_bytes())
        with self.assertRaises(RecordError):
            removal._installed_target(selected)
        prepared.unlink()
        with self.assertRaises(RecordError):
            removal._installed_target(selected)
        self.assertFalse((root/MARKER).exists())

    def test_first_install_refuses_corrupt_native_and_mixed_update_evidence(self):
        self.activate('x64')
        area = self.area
        selected = self.home.slots.selection()[1]['selected']
        with patch('colvia.updates.uninstall.require_default_home'):
            removal = Uninstall(self.home)
        prepared = area / 'prepared.json'
        first = decode_canonical(prepared.read_bytes())
        for label, row in (
            ('schema', dict(first, version=True)),
            ('native', dict(first, native_sha256='0' * 64)),
            ('missing', {key: value for key, value in first.items() if key != 'native_sha256'}),
            ('extra', dict(first, operation=area.name)),
        ):
            with self.subTest(label=label):
                prepared.write_bytes(canonical_bytes(row))
                with self.assertRaises(RecordError):
                    removal._installed_target(selected)
        prepared.write_bytes(canonical_bytes(first))
        download = area / 'download-intent.json'
        download.write_bytes(canonical_bytes(dict(
            version=1, target=self.repo.name, channel=self.config['channel'], before=None)))
        with self.subTest(label='initial-with-download-intent'), self.assertRaises(RecordError):
            removal._installed_target(selected)
        prepared.unlink()
        release = area / 'release.json'
        release.write_bytes(canonical_bytes(dict(
            version=1, operation=area.name, target=selected, channel=self.config['channel'],
            before=None, unchanged=False, replacement=False,
            download=dict(first['download'], path=self.repo.name))))
        with self.subTest(label='both-intents'), self.assertRaises(RecordError):
            removal._installed_target(selected)
        (area / 'install-intent.json').unlink()
        with self.subTest(label='no-activation'), self.assertRaises(RecordError):
            removal._installed_target(selected)
        self.assertFalse((self.home.root / MARKER).exists())

    def test_retry_removal_uses_the_completed_attempt_and_original_selection(self):
        self.activate('arm64', retry=True)
        path = self.home.slots.root/'runtime.json'
        old = decode_canonical(path.read_bytes())
        path.write_bytes(canonical_bytes(dict(old, high_sequence=3)))
        with patch('colvia.updates.uninstall.require_default_home'):
            removal = Uninstall(self.home)
        selected = old['selected']
        self.assertEqual(removal._installed_target(selected), self.repo.expected['sha256'])
        marker = self.home.root/'initial-install.json'
        before = marker.read_bytes()
        marker.write_bytes(canonical_bytes(dict(decode_canonical(before), operation=self.operation)))
        with self.assertRaises(RecordError):
            removal._installed_target(selected)
        marker.write_bytes(before)
        (self.area/'retry-of.json').write_bytes(canonical_bytes({}))
        with self.assertRaises(RecordError):
            removal._installed_target(selected)

    def test_local_and_bootstrap_preview_match_then_registered_setup_removes(self):
        from colvia.updates import installation, local_removal
        self.activate('x64')
        home = self.home
        selection = home.slots.selection()[1]
        selected = selection['selected']
        folder, helper, pin = windows_package.paths(home.root)
        home.files.create_directory(folder)
        home.files.create(helper, b'fixture setup')
        home.files.create(pin, sha256(b'fixture setup').hexdigest().encode())
        with patch.object(windows_package, 'require_default_home',
                          side_effect=lambda h: self.assertEqual(h.root, home.root)):
            windows_package.synchronize(home, register_from=helper)
        self.assertEqual(self.registry.values['DisplayVersion'][0], '0.7.1')
        lease = SimpleNamespace(selection=selection, check=Mock())
        entry = SimpleNamespace(home=home, lease=lease)
        with (patch('colvia.updates.uninstall.require_default_home'),
              patch('colvia.updates.uninstall._recorder', return_value=None),
              patch.object(local_removal, 'standard_account'),
              patch.object(installation, 'current_platform', return_value=('windows', 'x64')),
              patch.object(sys, 'path', sys.path.copy())):
            local = local_removal.preview(entry, 'uninstall-preview', 'remove-registered')
            stage = home.slots.root/'slots'/selected['slot']
            runtime = home.slots.verify(selected)
            manifest = decode_canonical((stage/'manifest.json').read_bytes())
            with patch.object(installation, 'process_runtime', return_value=(
                    runtime.python, manifest['python_version'], manifest['sqlite_version'])):
                external = installation.bootstrap(home.root, stage, selected['manifest_sha256'],
                    maintenance=('uninstall-preview', 'remove-registered', None))
            self.assertEqual(local, external)
            remove = runpy.run_path(str(ENTRY))['remove']
            self.assertEqual(remove(home.root, self.repo.expected), 0)
            self.assertEqual(self.registry.deleted, 1)
            self.assertIsNone(self.registry.values)
            Uninstall(home).check_reinstall()

    def prepare_reinstall(self, arch):
        self.activate(arch)
        repo = self.repo
        # The two signed names refer to the same release, as on publication day.
        info = TargetFile.from_data(repo.name, (self.area/'release.zip').read_bytes(), ['sha256'])
        info.unrecognized_fields['custom'] = {'colvia': repo.expected['descriptor'].copy()}
        repo.targets[repo.name] = info
        repo.publish(2)
        with (patch('colvia.updates.uninstall.require_default_home'),
              patch('colvia.updates.uninstall._recorder', return_value=None)):
            transition = Uninstall(self.home)
            review = transition.preview('remove-before-reinstall')
            transition.apply('remove-before-reinstall', review['receipt'])
            binding, run, _ = transition.prepare_reinstall()
        trust = Trust(self.home.root/'trust', metadata_url=META, target_url=TARGETS, fetcher=repo)
        service = ReleaseUpdate(self.home, trust, channel='preview', replacement=True,
                                reinstall=(transition, binding))
        ready = service.prepare(operation=run, target=repo.name)
        return service, run, ready['receipt']

    def test_reinstall_after_setup_removal_uses_the_ordinary_target(self):
        service, run, receipt = self.prepare_reinstall('arm64')
        with (patch('colvia.updates.uninstall._recorder', return_value=None),
              patch.object(InitialFiles, 'publish', self.publish), patch.object(InitialFiles, 'verify_final')):
            result = service.apply(operation=run, receipt=receipt)
            self.assertEqual(result['state'], 'updated')
            record = self.home.root/'operations'/run/'release.json'
            self.assertEqual(decode_canonical(record.read_bytes())['download']['path'], self.repo.name)
            self.assertEqual(service.reinstall[0].preview('remove-again')['state'], 'uninstall-preview')

    def exercise_publication(self, case, rejection=None):
        from colvia.platforms import exclusive, owned_install_files as owned
        from colvia.updates import initial_files

        service, run, receipt = self.prepare_reinstall('x64')
        transition, binding = service.reinstall
        marker, removed, plan = transition.reinstall_guard(binding, run)
        index, = [i for i, node in enumerate(plan['nodes']) if node['path'] == 'entry.json']
        retired = removed/'retired'/str(index)
        old = plan['nodes'][index]['snapshot']['identity']
        root, area = self.home.root, self.home.root/'operations'/run
        live = root/'entry.json'
        selection = self.home.slots.selection()[0]
        downloads = list(self.repo.downloads)
        original_info, original_rename = owned._info, exclusive.rename
        moves = []
        staged = source = None
        moved = False

        def observe(files, path, **options):
            result = original_info(files, path, **options)
            # Win32 snapshots have no POSIX permission bits. Keep the real
            # device, inode, content reads and rename on the POSIX test host.
            if (path.parent.parent == area and path.parent.name.startswith('publication-')
                    or path in (live, root/'bin') or path.parent == root/'bin'):
                result.update(mode='100644', permissions=0)
            identity = result['identity']
            if path == source and case == 'staged-id':
                identity[1] = old[1]
            if path == source and case == 'staged-creation':
                identity[2] = old[2]
            if path == live and case != 'ordinary':
                identity[2] = old[2]
                if case == 'other-creation' or (moved and case == 'later-creation'):
                    identity[2] = max(old[2], staged[2]) + 1
                if case == 'other-id':
                    identity[1] = old[1]
                if case == 'other-volume':
                    identity[0] += 1
            return result

        def posix_move(files, source, destination, expected, *, parent_identities, **options):
            # Windows parents use three fields, POSIX rename checks dev/ino.
            if destination.parent == root/'bin':
                self.assertEqual(parent_identities[root/'bin'], owned.capture(files, root/'bin')['identity'])
                parent_identities = {p: v[:2] for p, v in parent_identities.items()}
            return owned.move(files, source, destination, expected,
                              parent_identities=parent_identities, **options)

        def rename(left, source, right, destination):
            original_rename(left, source, right, destination)
            if destination == live.name:
                moves.append(source)
                if case == 'resume':
                    raise InterruptedError('lost entry move acknowledgement')
                if case == 'live-body':
                    live.write_bytes(b'changed')

        def checkpoint(event):
            nonlocal staged, source, moved
            if event == 'initial-before-publish' and (root/'bin').exists() and not live.exists():
                publication = decode_canonical((area/'publication.json').read_bytes())
                entry, = [n for n in publication['nodes'] if n['path'] == live.name]
                source = area/publication['stage']/entry['stage']
                staged = entry['snapshot']['identity']
                self.assertNotEqual(staged[1], old[1])
                self.assertNotEqual(staged[2], old[2])
                if case == 'staged-body':
                    source.write_bytes(b'changed')
                if case == 'retired-id':
                    other = retired.with_name('another-entry')
                    self.home.files.create(other, retired.read_bytes())
                    other.replace(retired)
            if event == 'initial-after-publish' and live.exists() and not moved:
                moved = True
                if case == 'retired-body':
                    retired.write_bytes(b'changed')

        with (patch.object(owned, '_info', observe), patch.object(initial_files, 'move', posix_move),
              patch.object(exclusive, 'rename', rename)):
            args = dict(operation=run, receipt=receipt, checkpoint=checkpoint)
            if rejection:
                with self.assertRaisesRegex(RecordError, rejection):
                    service.apply(**args)
                self.assertIsNotNone(staged)
                self.assertEqual(moves, [] if case.startswith('staged-') else [source.name])
                self.assertEqual((root/MARKER).read_bytes(), marker)
                self.assertEqual(self.home.slots.selection()[0], selection)
                self.assertFalse((removed/'reinstall-complete.json').exists())
                return
            if case == 'resume':
                with self.assertRaisesRegex(InterruptedError, 'lost entry move'):
                    service.apply(**args)
                self.assertEqual(self.home.slots.selection()[0], selection)
                self.assertEqual(transition.prepare_reinstall(resume=True), (binding, run, True))
                journal = (area/'publication.json').read_bytes()
                result = service.resume(**args)
                self.assertEqual((area/'publication.json').read_bytes(), journal)
            else:
                result = service.apply(**args)
            self.assertEqual(result['state'], 'updated')
            self.assertEqual(moves, [source.name])
            self.assertEqual(self.repo.downloads, downloads)
            self.assertEqual(live.read_bytes(), retired.read_bytes())
            final = owned.capture(self.home.files, live)['identity']
            self.assertEqual(final[1:], [staged[1], staged[2] if case == 'ordinary' else old[2]])
            self.assertEqual((removed/'reinstall-complete.json').read_bytes(), marker)
            self.assertFalse((root/MARKER).exists())

    @unittest.skipIf(sys.platform == 'win32', 'POSIX stand-in for NTFS creation times')
    def test_reinstall_accepts_verified_entry_creation_time(self):
        for case in ('ordinary', 'inherited', 'resume'):
            with self.subTest(case=case):
                self.exercise_publication(case)

    @unittest.skipIf(sys.platform == 'win32', 'POSIX stand-in for NTFS creation times')
    def test_reinstall_rejects_unverified_entry_changes(self):
        for rejection, cases in (
            ('initial-node-move-unconfirmed', ('other-creation', 'other-id', 'other-volume', 'live-body')),
            ('native-entry-changed', ('staged-id', 'staged-body', 'staged-creation', 'later-creation')),
            ('uninstall-owned-file-changed', ('retired-id', 'retired-body')),
        ):
            for case in cases:
                with self.subTest(case=case):
                    self.exercise_publication(case, rejection)

    def test_complete_removal_preview_includes_v2_marker_and_verified_helper(self):
        for arch in ('x64', 'arm64'):
            with self.subTest(arch=arch):
                self.activate(arch)
                root, files = self.home.root, self.home.files
                if sys.platform != 'win32':
                    # TUF inherits Windows private ACLs. The POSIX stand-in uses
                    # the process umask, so give only its synthetic cache the same privacy.
                    (root/'trust/metadata/root_history').chmod(0o700)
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
