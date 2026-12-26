"""Exercise WinGet's embedded release pin through the real, offline TUF client."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256, sha512
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from securesystemslib.signer import CryptoSigner
from tuf.api import metadata
from tuf.api.exceptions import DownloadHTTPError, LengthOrHashMismatchError
from tuf.ngclient.fetcher import FetcherInterface

from colvia.codec import RecordError
from colvia.management import ManagerHome
from colvia.updates import reauthentication
from colvia.updates.trust import Trust


META = 'https://updates.example.invalid/metadata/'
TARGETS = 'https://updates.example.invalid/targets/'
ENTRY = Path(__file__).resolve().parents[1] / 'scripts/winget/entry.py'


class Repository(FetcherInterface):
    """One ephemeral root. The two retained releases share storage with ordinary targets."""
    def __init__(self, arch, *, consistent=True):
        self.name = f'colvia-windows-{arch}.zip'
        self.alias = 'winget-0.7.1-' + self.name
        self.downloads = []
        self.signer = CryptoSigner.generate_ed25519()
        self.expires = datetime.now(timezone.utc) + timedelta(days=1)
        root = metadata.Root(consistent_snapshot=consistent, expires=self.expires)
        for role in ('root', 'targets', 'snapshot', 'timestamp'):
            root.add_key(self.signer.public_key, role)
        self.anchor = self.sign(root)
        self.consistent = consistent
        self.targets = {}
        self.content = {}
        for sequence in (1, 2, 3):
            release = f'0.7.{sequence}'
            data = f'{arch} {release}'.encode()
            digest = sha256(data).hexdigest()
            descriptor = dict(version=1, channel='preview', os='windows', architecture=arch,
                              release=release, sequence=sequence, manifest_sha256=sha256(b'manifest' + data).hexdigest())
            name = self.name if sequence == 3 else f'winget-{release}-{self.name}'
            info = metadata.TargetFile.from_data(name, data, ['sha256'])
            info.unrecognized_fields['custom'] = {'colvia': descriptor}
            self.targets[name] = info
            self.content[TARGETS + digest + '.' + self.name] = data
            if sequence == 1:
                self.expected = dict(name=self.name, channel='preview', architecture=arch,
                                     length=len(data), sha256=digest, descriptor=descriptor.copy())

    def sign(self, payload):
        role = metadata.Metadata(payload)
        role.sign(self.signer)
        return role.to_bytes()

    def publish(self, version):
        args = dict(version=version, expires=self.expires)
        targets = self.sign(metadata.Targets(**args, targets=self.targets))
        snapshot = self.sign(metadata.Snapshot(**args, meta={
            'targets.json': metadata.MetaFile.from_data(version, targets, ['sha256'])}))
        timestamp = self.sign(metadata.Timestamp(
            **args, snapshot_meta=metadata.MetaFile.from_data(version, snapshot, ['sha256'])))
        prefix = str(version) + '.' if self.consistent else ''
        self.roles = {META + 'timestamp.json': timestamp, META + prefix + 'snapshot.json': snapshot,
                      META + prefix + 'targets.json': targets}

    def _fetch(self, url):
        if url.startswith(TARGETS):
            self.downloads.append(url)
        if url in self.content:
            yield self.content[url]
        elif url in self.roles:
            yield self.roles[url]
        else:
            raise DownloadHTTPError('missing fixture file', 404)

    def initialize(self, trust_type, root):
        self.publish(1)
        return trust_type.initialize(root, anchor=self.anchor, anchor_sha256=sha256(self.anchor).hexdigest(),
                                     metadata_url=META, target_url=TARGETS, fetcher=self)


class VersionedWinGetTrustTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The embedded entry adds its own payload directory to the import path.
        with patch.object(sys, 'path', sys.path.copy()):
            cls.pinned = staticmethod(runpy.run_path(str(ENTRY))['pinned_trust'])

    def renewal_inputs(self, base, arch, download):
        home = ManagerHome.create(base/'home', os_name='windows', architecture=arch)
        home.files.create_directory(home.root/'operations/install')
        return home, dict(operation='install', original='a'*64, download=download)

    def test_retained_target_survives_renewal_and_regular_updates_get_latest(self):
        for arch in ('arm64', 'x64'):
            with self.subTest(arch=arch), TemporaryDirectory() as directory:
                base = Path(directory).resolve()
                repo = Repository(arch)
                trust = repo.initialize(self.pinned(repo.expected), base/'pinned')
                download = trust.stage(repo.alias, destination=base/'old.zip')
                self.assertEqual(download['path'], repo.alias)
                self.assertEqual(download['custom'], {'colvia': repo.expected['descriptor']})
                self.assertEqual((base/'old.zip').read_bytes(), f'{arch} 0.7.1'.encode())
                trust.activation_check(download)
                home, params = self.renewal_inputs(base, arch, download)
                repo.publish(2)
                result = reauthentication.renew(home, trust, **params, renewal='next')
                renewed = reauthentication.effective(home, trust, **params, renewal=result['renewal'])
                self.assertEqual(renewed['versions']['targets'], 2)
                self.assertEqual(renewed['path'], repo.alias)
                self.assertEqual(repo.downloads, [TARGETS + repo.expected['sha256'] + '.' + repo.name])

                current = Trust(trust.root, metadata_url=META, target_url=TARGETS, fetcher=repo)
                latest = current.stage(repo.name, destination=base/'latest.zip')
                current.activation_check(latest)
                self.assertEqual(latest['custom']['colvia']['release'], '0.7.3')
                self.assertEqual((base/'latest.zip').read_bytes(), f'{arch} 0.7.3'.encode())
                self.assertEqual(repo.downloads[1:], [TARGETS + latest['sha256'] + '.' + repo.name])

    def test_activation_and_renewal_cannot_switch_to_identical_canonical_target(self):
        for arch in ('arm64', 'x64'):
            with self.subTest(arch=arch), TemporaryDirectory() as directory:
                base = Path(directory).resolve()
                repo = Repository(arch)
                # Both names are signed for exactly the same bytes and descriptor.
                repo.targets[repo.name] = repo.targets[repo.alias]
                trust = repo.initialize(self.pinned(repo.expected), base/'trust')
                download = trust.stage(repo.alias, destination=base/'target.zip')
                trust.activation_check(download)
                with self.assertRaises(RecordError):
                    trust.activation_check(dict(download, path=repo.name))
                home, params = self.renewal_inputs(base, arch, download)
                del repo.targets[repo.alias]
                repo.publish(2)
                with self.assertRaises(RecordError):
                    reauthentication.renew(home, trust, **params, renewal='next')
                self.assertEqual(repo.downloads, [TARGETS + repo.expected['sha256'] + '.' + repo.name])

    def test_wrong_signed_target_is_rejected_before_any_body_request(self):
        faults = ('missing', 'descriptor', 'length', 'digest', 'extra-hash', 'wrong-name', 'inconsistent')
        for arch in ('arm64', 'x64'):
            for fault in faults:
                with self.subTest(arch=arch, fault=fault), TemporaryDirectory() as directory:
                    base = Path(directory).resolve()
                    repo = Repository(arch, consistent=fault != 'inconsistent')
                    target = repo.alias
                    info = repo.targets[target]
                    if fault == 'missing':
                        # Even an exact match under the ordinary name cannot be a fallback.
                        repo.targets[repo.name] = repo.targets.pop(target)
                    elif fault == 'descriptor':
                        info.unrecognized_fields['custom']['colvia']['sequence'] += 1
                    elif fault == 'length':
                        info.length += 1
                    elif fault == 'extra-hash':
                        info.hashes['sha512'] = sha512(f'{arch} 0.7.1'.encode()).hexdigest()
                    elif fault == 'digest':
                        info.hashes['sha256'] = 'b'*64
                    elif fault == 'wrong-name':
                        target = 'winget-0.7.01-' + repo.name
                        repo.targets[target] = info
                    trust = repo.initialize(self.pinned(repo.expected), base/'trust')
                    with self.assertRaises(RecordError):
                        trust.stage(target, destination=base/'target.zip')
                    self.assertEqual(repo.downloads, [])
                    self.assertFalse((base/'target.zip').exists())

    def test_changed_bytes_cannot_substitute_another_release(self):
        for arch in ('arm64', 'x64'):
            with self.subTest(arch=arch), TemporaryDirectory() as directory:
                base = Path(directory).resolve()
                repo = Repository(arch)
                exact = TARGETS + repo.expected['sha256'] + '.' + repo.name
                repo.content[exact] = f'{arch} 0.7.2'.encode()
                trust = repo.initialize(self.pinned(repo.expected), base/'trust')
                with self.assertRaises(LengthOrHashMismatchError):
                    trust.stage(repo.alias, destination=base/'target.zip')
                self.assertEqual(repo.downloads, [exact])
