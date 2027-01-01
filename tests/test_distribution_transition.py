"""Offline signed channel and application tests with isolated, ephemeral keys."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from tuf.api.metadata import TargetFile

from colvia.codec import RecordError, canonical_bytes, decode_canonical
from colvia.management import ManagerHome
from colvia.storage.files import platform_files
from colvia.updates import bridge, reauthentication
from colvia.updates.initial_files import InitialFiles
from colvia.updates.initial_home import initialize_home, recovery_trust_type, release_trust
from colvia.updates.installation import FirstInstall
from colvia.updates.release import ReleaseUpdate
from colvia.updates.release_targets import latest_name, install_path
from colvia.updates.trust import Trust
from colvia.updates.winget_target import pinned_trust
from test_winget_versioned_trust import META, TARGETS, Repository
import test_winget_initial_pin as windows


def location(name='storage'):
    host = f'https://{name}.example.invalid'
    return dict(version=1, url=host + '/packages/release.zip', origins=[host])


def release_target(repo, name, data, descriptor, policy=None):
    item = TargetFile.from_data(name, data, ['sha256'])
    item.unrecognized_fields['custom'] = {'colvia': descriptor.copy()}
    if policy is not None:
        item.unrecognized_fields['colvia_delivery'] = deepcopy(policy)
    repo.targets[name] = item
    return dict(repo.expected, length=len(data), sha256=sha256(data).hexdigest(),
                descriptor=descriptor.copy())


def offer(repo, version, *, files=None, policy=None):
    desc = dict(repo.expected['descriptor'], release=f'0.7.{version}', sequence=version)
    if files:
        manifest = decode_canonical(files['manifest.json'])
        updated = canonical_bytes(dict(manifest, release=desc['release'], sequence=version))
        raw = BytesIO()
        with ZipFile(raw, 'w') as bundle:
            for name, value in dict(files, **{'manifest.json': updated}).items():
                bundle.writestr(name, value)
        data = raw.getvalue()
        desc['manifest_sha256'] = sha256(updated).hexdigest()
    else:
        data = desc['release'].encode()
        desc['manifest_sha256'] = sha256(b'manifest/' + data).hexdigest()
    if version == 2:
        release_target(repo, repo.name, data, desc)
        repo.content[TARGETS + sha256(data).hexdigest() + '.' + repo.name] = data
    else:
        policy = policy or location()
        repo.content[policy['url']] = data
    release_target(repo, latest_name(repo.name), data, desc, policy)
    return release_target(repo, 'winget-' + desc['release'] + '-' + repo.name, data, desc, policy)


def remote(repo):
    class External(type(repo)):
        def fetch_release(self, delivery, *, length, cancelled):
            self.downloads.append(delivery['url'])
            yield self.content[delivery['url']]

        def close(self):
            pass
    repo.__class__ = External


class SignedTargets(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.repo = Repository('arm64')
        remote(self.repo)
        self.name = self.repo.name
        self.latest = latest_name(self.name)
        self.pin = offer(self.repo, 2)
        self.trust = self.repo.initialize(Trust, self.root/'trust')

    def test_shared_object_then_separate_storage_with_old_clients_and_catalog(self):
        old = self.trust.stage(self.name, destination=self.root/'first')
        new = self.trust.stage(self.latest, destination=self.root/'second')
        self.assertEqual(old['sha256'], new['sha256'])
        self.assertEqual(self.repo.downloads, 2*[TARGETS + self.pin['sha256'] + '.' + self.name])
        pin = offer(self.repo, 3)
        self.repo.publish(2)
        self.assertEqual(self.trust.inspect(self.name)['sha256'], old['sha256'])
        self.assertEqual(self.trust.inspect(self.latest)['sha256'], pin['sha256'])
        self.assertEqual(install_path(self.name, '0.7.2'), self.name)
        self.assertEqual(install_path(self.name, '0.7.3'), self.latest)
        self.assertEqual(latest_name('bundle.zip'), 'bundle.zip')
        for version, expected in [(1, self.repo.expected), (2, self.pin), (3, pin)]:
            kind = pinned_trust(expected)
            trust = kind(self.trust.root, metadata_url=META, target_url=TARGETS, fetcher=self.repo)
            staged = trust.stage(kind.initial_name, destination=self.root/f'catalog-{version}')
            self.assertEqual(staged['sha256'], expected['sha256'])
            trust.activation_check(staged)
        self.assertEqual(self.repo.downloads[-1], location()['url'])
        self.assertEqual(self.repo.downloads[-2], self.repo.downloads[0])

    def test_missing_or_mismatched_peer_has_no_fallback(self):
        snapshots = deepcopy(self.repo.targets)
        for index, field in enumerate(('absent','length','hash','sequence','release','manifest','delivery','platform')):
            with self.subTest(field=field):
                entries = self.repo.targets = deepcopy(snapshots)
                item = entries[self.latest]
                props = item.unrecognized_fields
                desc = props['custom']['colvia']
                if field == 'absent':
                    del entries[self.name]
                elif field == 'hash':
                    item.hashes['sha256'] = '0'*64
                elif field == 'length':
                    item.length += 1
                elif field == 'sequence':
                    desc['sequence'] += 1
                elif field == 'manifest':
                    desc['manifest_sha256'] = 'a'*64
                elif field == 'platform':
                    desc['architecture'] = 'x64'
                elif field == 'release':
                    desc['release'] = '0.7.3'
                else:
                    props['colvia_delivery'] = location()
                self.repo.publish(index + 2)
                with self.assertRaises(RecordError):
                    self.trust.stage(self.latest, destination=self.root/'never')
                self.assertFalse((self.root/'never').exists())
        self.assertFalse(self.repo.downloads)

    def test_consumers_recheck_new_authority_but_never_persist_transport(self):
        offer(self.repo, 3)
        self.repo.publish(2)
        staged = self.trust.stage(self.latest, destination=self.root/'one')
        self.assertNotIn(b'example.invalid', canonical_bytes(staged))
        self.trust.activation_check(staged)
        home = ManagerHome.create(self.root/'home', os_name='windows', architecture='arm64')
        home.files.create_directory(home.root/'operations/install')
        params = dict(operation='install', original='4'*64, download=staged)
        offer(self.repo, 3, policy=location('replacement'))
        self.repo.publish(3)
        renewed = reauthentication.renew(home, self.trust, **params, renewal='move')
        confirmed = reauthentication.effective(home, self.trust, **params, renewal=renewed['renewal'])
        self.assertEqual(reauthentication.target_identity(staged), reauthentication.target_identity(confirmed))
        self.assertEqual(len(self.repo.downloads), 1)
        self.trust.stage(self.latest, destination=self.root/'two')
        self.assertEqual(self.repo.downloads[-1], location('replacement')['url'])
        offer(self.repo, 4)
        self.repo.publish(4)
        with self.assertRaisesRegex(RecordError, 'renewal-target-changed'):
            reauthentication.renew(home, self.trust, **params, renewal='newbuild')
        self.assertEqual(len(self.repo.downloads), 2)

    def test_bad_delivery_blocks_preflight_without_files_or_payload_fetch(self):
        pin = offer(self.repo, 3)
        kind = pinned_trust(pin)
        config = dict(target=self.name, metadata_url=META, target_url=TARGETS, channel='preview')
        slot = SimpleNamespace(release='0.7.3', sequence=3)
        preflight = lambda: bridge.preflight_install(kind, config, slot, self.repo.anchor, self.repo, self.root)
        with self.assertRaisesRegex(RecordError, 'not-published'):
            preflight()
        self.repo.publish(2)
        preflight()
        del self.repo.targets[self.latest].unrecognized_fields['colvia_delivery']
        self.repo.publish(3)
        with self.assertRaises(RecordError):
            preflight()
        self.assertEqual(list(self.root.iterdir()), [self.root/'trust'])
        self.assertFalse(self.repo.downloads)

    def test_changed_catalog_cannot_borrow_permission_from_release(self):
        pin = offer(self.repo, 3)
        kind = pinned_trust(pin)
        self.repo.targets[kind.initial_name].unrecognized_fields['colvia_delivery'] = location('other')
        self.repo.publish(2)
        trust = kind(self.trust.root, metadata_url=META, target_url=TARGETS, fetcher=self.repo)
        with self.assertRaises(RecordError):
            trust.stage(kind.initial_name, destination=self.root/'never')
        self.assertFalse(self.repo.downloads)

class TransitionLifecycle(TestCase):
    def setUp(self):
        self.f = windows.InitialPinTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.activate('x64')
        self.home, self.repo = self.f.home, self.f.repo
        with ZipFile(self.f.area/'release.zip') as z:
            self.files = {f: z.read(f) for f in z.namelist()}
        self.trust = Trust(self.home.root/'trust', metadata_url=META, target_url=TARGETS, fetcher=self.repo)
        remote(self.repo)
        self.pin = offer(self.repo, 2, files=self.files)
        self.repo.publish(2)
        self.service = ReleaseUpdate(self.home, self.trust, channel='preview')
        self.enterContext(patch('colvia.updates.bridge.https_fetcher', return_value=self.repo))

    def install_bridge(self):
        review = self.service.prepare(operation='bridge', target=self.repo.name)
        self.service.apply(operation='bridge', receipt=review['receipt'])
        raw, higher = self.home.slots.selection()
        self.assertEqual(higher['high_sequence'], 2)
        return raw, higher

    def test_same_recovered_bridge_cannot_replay_but_newer_setup_can_upgrade(self):
        saved = (self.home.root/'updates.json').read_bytes()
        raw, higher = self.install_bridge()
        self.home.update(operation='recover', target=higher['recovery'], recovery=True, expected_selection=raw)
        before, state = self.home.slots.selection()
        self.assertEqual(state['high_sequence'], 2)
        with self.assertRaisesRegex(RecordError, 'sequence-rollback'):
            self.service.check(self.repo.name)
        pin = offer(self.repo, 3, files=self.files)
        self.repo.publish(3)
        with self.assertRaises(RecordError):
            bridge.upgrade_existing(self.home, dict(pin, sha256='0'*64))
        self.assertEqual(self.home.slots.selection()[0], before)
        self.assertEqual(bridge.upgrade_existing(self.home, pin)['state'], 'updated')
        state = self.home.slots.selection()[1]
        self.assertEqual(state['high_sequence'], 3)
        self.assertEqual(self.home.slots.verify(state['selected']).release, '0.7.3')
        self.assertEqual((self.home.root/'updates.json').read_bytes(), saved)
        self.assertEqual(self.repo.downloads[-1], location()['url'])
        with self.assertRaises(RecordError):
            bridge.upgrade_existing(self.home, pin)

    def test_manager_sees_successor_and_old_name_stays_current(self):
        self.install_bridge()
        offer(self.repo, 3, files=self.files)
        self.repo.publish(3)
        name = latest_name(self.repo.name)
        self.assertEqual(self.service.check(self.repo.name)['state'], 'current')
        approved = self.service.check(name)
        self.assertEqual(approved['candidate']['release'], '0.7.3')
        review = self.service.prepare(operation='newer', target=name, expected=approved['expected'])
        self.service.apply(operation='newer', receipt=review['receipt'])
        _, state = self.home.slots.selection()
        self.assertEqual(state['high_sequence'], 3)
        self.assertEqual(self.home.slots.verify(state['recovery']).release, '0.7.2')

    def test_later_ordinary_first_install_reopens_with_the_original_name(self):
        offer(self.repo, 3, files=self.files)
        self.repo.publish(3)
        kind = release_trust(Trust, self.repo.name)
        home, trust, op = initialize_home(
            self.home.root.parent/'ordinary', os_name='windows', architecture='x64',
            files=platform_files(), config=self.f.config, anchor=self.repo.anchor,
            payload_digest='0'*64, fetcher=self.repo, trust_type=kind)
        with patch.object(InitialFiles, 'publish'), patch.object(InitialFiles, 'verify_final'):
            result = FirstInstall(home, trust, self.f.config).perform(
                operation=op, claimed=True, anchor=self.repo.anchor)
        self.assertEqual(result['state'], 'installed')
        recovered = recovery_trust_type(home, self.f.config)
        self.assertEqual(recovered.initial_name, latest_name(self.repo.name))
        self.assertEqual(decode_canonical((home.root/'updates.json').read_bytes())['target'], self.repo.name)

    def recovered_setup(self):
        raw, higher = self.install_bridge()
        # Keep the original bridge ZIP beside its verified runtime. The new
        # release is fetched separately and never substitutes for this ZIP.
        setup = self.home.root.parent/'setup'
        setup.mkdir(mode=0o700)
        stage = setup/'runtime'
        stage.mkdir(mode=0o700)
        payload = self.repo.content[TARGETS + self.pin['sha256'] + '.' + self.repo.name]
        (setup/'bundle.zip').write_bytes(payload)
        with ZipFile(BytesIO(payload)) as bundle:
            for entry in bundle.namelist():
                dest = stage/entry
                dest.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
                dest.write_bytes(bundle.read(entry))
                dest.chmod(0o700 if entry.startswith('bin/') else 0o600)
        manifest = decode_canonical((stage/'manifest.json').read_bytes())
        self.enterContext(patch('colvia.managed_entry.current_platform', return_value=('windows','x64')))
        self.enterContext(patch('colvia.managed_entry.process_runtime', return_value=(
            str(stage/'bin/python'), manifest['python_version'], manifest['sqlite_version'])))
        self.home.update(operation='recover', target=higher['recovery'], recovery=True, expected_selection=raw)
        return self.home.root, stage, self.pin['descriptor']['manifest_sha256']

    def test_explicit_installer_after_recovery_does_not_replay_or_follow_an_unrequested_version(self):
        args = self.recovered_setup()
        base = self.home.slots.selection()
        self.repo.downloads.clear()
        with self.assertRaises(RecordError):
            bridge.after_recovery(*args, release='0.7.2')
        with self.assertRaisesRegex(RecordError, 'sequence-rollback'):
            bridge.after_recovery(*args, release='0.7.3')
        offer(self.repo, 3, files=self.files)
        self.repo.publish(3)
        for release in ('0.7.1','0.7.03','0.7.4'):
            with self.assertRaises(RecordError):
                bridge.after_recovery(*args, release=release)
        self.assertEqual(self.home.slots.selection(), base)
        self.assertEqual(self.repo.downloads, [])
        result = bridge.after_recovery(*args, release='0.7.3')
        self.assertEqual(result['state'], 'updated')
        self.assertEqual(self.home.slots.selection()[1]['high_sequence'], 3)
        self.assertEqual(self.repo.downloads, [location()['url']])
        with self.assertRaises(RecordError):
            bridge.after_recovery(*args, release='0.7.3')

    def test_second_legacy_recovery_needs_a_newer_setup_and_preserves_the_floor(self):
        args = self.recovered_setup()
        offer(self.repo, 3, files=self.files)
        self.repo.publish(3)
        bridge.after_recovery(*args, release='0.7.3')
        raw, higher = self.home.slots.selection()
        self.home.update(operation='second-recovery', target=higher['recovery'],
                         recovery=True, expected_selection=raw)
        before = self.home.slots.selection()
        self.assertEqual(before[1]['high_sequence'], 3)
        pin = offer(self.repo, 4, files=self.files, policy=location('next'))
        self.repo.publish(4)
        self.repo.downloads.clear()
        with self.assertRaisesRegex(RecordError, 'sequence-rollback'):
            bridge.after_recovery(*args, release='0.7.4')
        self.assertEqual(before, self.home.slots.selection())
        self.assertEqual(self.repo.downloads, [])
        self.assertEqual(bridge.upgrade_existing(self.home, pin)['state'], 'updated')
        state = self.home.slots.selection()[1]
        self.assertEqual(state['high_sequence'], 4)
        self.assertEqual(self.home.slots.verify(state['selected']).release, '0.7.4')
        self.assertEqual(self.repo.downloads, [location('next')['url']])

    def test_bridge_history_and_supplied_package_must_agree_before_fetch(self):
        args = self.recovered_setup()
        before = self.home.slots.selection()
        offer(self.repo, 3, files=self.files)
        self.repo.publish(3)
        downloads = list(self.repo.downloads)
        archive = args[1].parent/'bundle.zip'
        done = self.home.root/'operations'/'recover'/'completed.json'
        for path in (archive, done):
            original = path.read_bytes()
            path.write_bytes(original + b'!')
            with self.assertRaises(RecordError):
                bridge.after_recovery(*args, release='0.7.3')
            path.write_bytes(original)
        self.assertEqual(self.home.slots.selection(), before)
        self.assertEqual(self.repo.downloads, downloads)

    def test_only_exact_interrupted_successor_resumes_without_a_second_download(self):
        args = self.recovered_setup()
        offer(self.repo, 3, files=self.files)
        self.repo.publish(3)
        before = self.home.slots.selection()
        def stop(home, operation, receipt):
            if receipt:
                raise InterruptedError('after preparation')
        with self.assertRaises(InterruptedError) as stopped:
            bridge.after_recovery(*args, release='0.7.3', announce=stop)
        error = stopped.exception
        resuming = dict(resume_operation=error.operation, receipt=error.prepared_receipt)
        for options in (dict(resuming, release='0.7.4'), dict(resuming, release='0.7.3', receipt='0'*64),
                        dict(resuming, release='0.7.3', resume_operation='../op')):
            with self.assertRaises(RecordError):
                bridge.after_recovery(*args, **options)
        self.assertEqual(self.home.slots.selection(), before)
        self.repo.content.clear()
        self.repo.downloads.clear()
        result = bridge.after_recovery(*args, release='0.7.3', **resuming)
        self.assertEqual(result['state'], 'updated')
        self.assertEqual(result['receipt'], resuming['receipt'])
        self.assertEqual(self.repo.downloads, [])
        self.assertEqual(self.home.slots.selection()[1]['high_sequence'], 3)

    def test_resume_after_selection_uses_the_prepared_history(self):
        args = self.recovered_setup()
        offer(self.repo, 3, files=self.files)
        self.repo.publish(3)
        def stop(phase):
            if phase == 'activated':
                raise InterruptedError('selected')
        with self.assertRaises(InterruptedError) as stopped:
            bridge.after_recovery(*args, release='0.7.3', checkpoint=stop)
        error = stopped.exception
        self.assertEqual(self.home.slots.selection()[1]['high_sequence'], 3)
        self.repo.content.clear()
        self.repo.downloads.clear()
        result = bridge.after_recovery(*args, release='0.7.3', resume_operation=error.operation,
                                       receipt=error.prepared_receipt)
        self.assertEqual(result['state'], 'updated')
        self.assertFalse(self.repo.downloads)

    def test_bootstrap_reports_exact_confirmed_operation_only(self):
        from contextlib import redirect_stdout, redirect_stderr
        from io import StringIO
        import sys
        from colvia import manager_entry
        root, stage, digest = self.recovered_setup()
        offer(self.repo, 3, files=self.files)
        self.repo.publish(3)
        token = 'b' * 32
        cmd = ['bootstrap-update-after-recovery','--management-root',str(root),
               '--bootstrap-stage',str(stage),'--bootstrap-manifest-sha256',digest,
               '--windows-result-token',token,'--release']
        with patch.object(manager_entry, 'sys', wraps=sys) as platform:
            platform.platform = 'win32'
            with redirect_stderr(StringIO()), redirect_stdout(StringIO()) as text:
                self.assertEqual(manager_entry.main(cmd + ['0.7.4']), 2)
                self.assertNotIn(token, text.getvalue())
                with self.assertRaises(SystemExit):
                    manager_entry.main(cmd + ['0.7.3','--receipt','a'*64])
            with redirect_stdout(StringIO()) as text:
                self.assertEqual(manager_entry.main(cmd + ['0.7.3']), 0)
        lines = [s for s in text.getvalue().splitlines() if s.startswith('colvia-bootstrap-result:')]
        self.assertEqual(len(lines), 1)
        _, actual, operation, receipt = lines[0].split(':')
        verified, expected = self.service._read(operation)
        self.assertEqual((actual, receipt), (token, expected))
        self.assertEqual(verified['target'], self.home.slots.selection()[1]['selected'])
