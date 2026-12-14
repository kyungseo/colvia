"""Offline signed test repository for the prepared-archive boundary."""
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from securesystemslib.signer import CryptoSigner
from tuf.api import metadata
from tuf.api.exceptions import DownloadHTTPError, RepositoryError
from tuf.ngclient.fetcher import FetcherInterface

from colvia.codec import RecordError
from colvia.storage.files import platform_files
from colvia.updates.purge_stage import clean_macos
from colvia.updates.trust import BootstrapArchive, Trust

META = 'https://updates.example.invalid/metadata/'
TARGETS = 'https://updates.example.invalid/targets/'
TARGET = 'release.zip'
IDENTITY = dict(version=1, channel='preview', os='macos', architecture='arm64',
                release='0.7.0', sequence=2, manifest_sha256='a'*64)


class SignedRepository(FetcherInterface):
    """Ephemeral test keys. It never loads an operational signing key."""
    def __init__(self, archive, identity, *, target=TARGET, metadata_url=META,
                 target_url=TARGETS, expired=False):
        self.archive = archive
        self.metadata_url = metadata_url
        self.target_url = target_url
        self.target = target
        self.calls = []
        self.target_bytes = 0
        self.corrupt_role = None
        signer = CryptoSigner.generate_ed25519()
        now = datetime.now(timezone.utc)
        expires = now + timedelta(days=1)
        root = metadata.Root(consistent_snapshot=False, expires=expires)
        for role in ('root', 'timestamp', 'snapshot', 'targets'):
            root.add_key(signer.public_key, role)

        def signed(payload):
            value = metadata.Metadata(payload)
            value.sign(signer)
            return value.to_bytes()

        self.anchor = signed(root)
        descriptor = metadata.TargetFile.from_file(target, str(archive), ['sha256'])
        descriptor.unrecognized_fields['custom'] = {'colvia': identity}
        targets = signed(metadata.Targets(expires=expires, targets={target: descriptor}))
        snapshot = signed(metadata.Snapshot(expires=expires, meta={
            'targets.json': metadata.MetaFile.from_data(1, targets, ['sha256'])}))
        timestamp = signed(metadata.Timestamp(
            expires=now - timedelta(days=1) if expired else expires,
            snapshot_meta=metadata.MetaFile.from_data(1, snapshot, ['sha256'])))
        self.roles = {'timestamp.json': timestamp, 'snapshot.json': snapshot, 'targets.json': targets}

    def _fetch(self, url):
        self.calls.append(url)
        if url == self.target_url + self.target:
            with self.archive.open('rb') as stream:
                while chunk := stream.read(1024*1024):
                    self.target_bytes += len(chunk)
                    yield chunk
            return
        name = url.removeprefix(self.metadata_url)
        if name not in self.roles:
            raise DownloadHTTPError('missing fixture role', 404)
        data = self.roles[name]
        if name == self.corrupt_role:
            data = data.replace(b'"signature"', b'"missing"').replace(b'"sig"', b'"wrong"')
        yield data


class BootstrapReuseTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name).resolve()
        self.stage = self.base/'bootstrap'
        platform_files().create_directory(self.stage)
        self.local = self.stage/'bundle.zip'
        self.source = self.base/'target.zip'
        self.source.write_bytes(b'pinned release body')
        self.local.write_bytes(self.source.read_bytes())
        self.bootstrap = BootstrapArchive(self.local, 'a'*64, '0.7.0', 2, 'preview', 'macos', 'arm64')
        self.dest = self.base/'destination.zip'

    def initialize(self, identity=IDENTITY, *, expired=False, corrupt=None):
        repository = SignedRepository(self.source, identity, expired=expired)
        repository.corrupt_role = corrupt
        trust = Trust.initialize(self.base/'trust', anchor=repository.anchor,
            anchor_sha256=hashlib.sha256(repository.anchor).hexdigest(),
            metadata_url=META, target_url=TARGETS, fetcher=repository)
        return trust, repository

    def test_exact_signed_asset_uses_local_bytes_after_metadata_refresh(self):
        trust, repository = self.initialize()
        result = trust.stage(TARGET, destination=self.dest, bootstrap=self.bootstrap)
        trust.activation_check(result)
        self.assertEqual(0, repository.target_bytes)
        self.assertIn(META+'targets.json', repository.calls)
        self.assertEqual(self.source.read_bytes(), self.dest.read_bytes())
        self.assertEqual(self.source.read_bytes(), self.local.read_bytes())

    def test_different_signed_manifest_downloads_normally(self):
        trust, repository = self.initialize(dict(IDENTITY, sequence=3, manifest_sha256='b'*64))
        trust.stage(TARGET, destination=self.dest, bootstrap=self.bootstrap)
        self.assertEqual(self.source.stat().st_size, repository.target_bytes)

    def test_same_length_different_hash_never_adopted(self):
        trust, repository = self.initialize()
        self.local.write_bytes(b'?' * self.source.stat().st_size)
        trust.stage(TARGET, destination=self.dest, bootstrap=self.bootstrap)
        self.assertEqual(self.source.stat().st_size, repository.target_bytes)
        self.assertEqual(self.source.read_bytes(), self.dest.read_bytes())

    def test_incomplete_archive_falls_back_to_authentic_target(self):
        trust, repository = self.initialize()
        self.local.write_bytes(b'partial')
        trust.stage(TARGET, destination=self.dest, bootstrap=self.bootstrap)
        self.assertEqual(self.source.stat().st_size, repository.target_bytes)

    def test_inconsistent_sequence_for_same_manifest_refuses_before_copy(self):
        trust, repository = self.initialize(dict(IDENTITY, sequence=3))
        with self.assertRaisesRegex(RecordError, 'package-release-mismatch'):
            trust.stage(TARGET, destination=self.dest, bootstrap=self.bootstrap)
        self.assertFalse(self.dest.exists())
        self.assertEqual(0, repository.target_bytes)

    def test_wrong_channel_cannot_download_or_copy(self):
        trust, repository = self.initialize(dict(IDENTITY, channel='wrong'))
        with self.assertRaisesRegex(RecordError, 'release-descriptor-mismatch'):
            trust.stage(TARGET, destination=self.dest, bootstrap=self.bootstrap)
        self.assertEqual(0, repository.target_bytes)
        self.assertFalse(self.dest.exists())

    def test_same_logic_matches_each_signed_platform_descriptor(self):
        for architecture in ('arm64', 'x64'):
            with self.subTest(architecture=architecture), tempfile.TemporaryDirectory(dir=self.base) as case:
                signed_identity = dict(IDENTITY, os='windows', architecture=architecture)
                repository = SignedRepository(self.source, signed_identity)
                root = Path(case)
                trust = Trust.initialize(root/'trust', anchor=repository.anchor,
                    anchor_sha256=hashlib.sha256(repository.anchor).hexdigest(), metadata_url=META,
                    target_url=TARGETS, fetcher=repository)
                with self.assertRaisesRegex(RecordError, 'release-descriptor-mismatch'):
                    trust.stage(TARGET, destination=root/'wrong.zip', bootstrap=self.bootstrap)
                scoped = replace(self.bootstrap, os_name='windows', architecture=architecture)
                trust.stage(TARGET, destination=root/'signed.zip', bootstrap=scoped)
                self.assertEqual(0, repository.target_bytes)

    def test_missing_signed_target_never_falls_back_to_local(self):
        trust, repository = self.initialize()
        with self.assertRaisesRegex(RecordError, 'target-unavailable'):
            trust.stage('other.zip', destination=self.dest, bootstrap=self.bootstrap)
        self.assertEqual(0, repository.target_bytes)
        self.assertFalse(self.dest.exists())

    def test_expired_signed_metadata_never_falls_back_to_local(self):
        trust, repository = self.initialize(expired=True)
        with self.assertRaises(RepositoryError):
            trust.stage(TARGET, destination=self.dest, bootstrap=self.bootstrap)
        self.assertEqual(0, repository.target_bytes)
        self.assertFalse(self.dest.exists())

    def test_invalid_signature_never_falls_back_to_local(self):
        trust, repository = self.initialize(corrupt='timestamp.json')
        with self.assertRaises(RepositoryError):
            trust.stage(TARGET, destination=self.dest, bootstrap=self.bootstrap)
        self.assertEqual(0, repository.target_bytes)
        self.assertFalse(self.dest.exists())

    def test_replacement_during_copy_refuses_even_if_held_bytes_match(self):
        trust, repository = self.initialize()
        make_stream = trust.files.create_stream

        @contextmanager
        def swap_after_open(path, **kwargs):
            with make_stream(path, **kwargs) as stream:
                replacement = self.stage/'replacement'
                replacement.write_bytes(self.local.read_bytes())
                replacement.replace(self.local)
                yield stream

        trust.files.create_stream = swap_after_open
        if os.name == 'nt':
            refused = self.assertRaises(OSError)
        else:
            refused = self.assertRaisesRegex(RecordError, 'lifecycle-file-changed')
        with refused:
            trust.stage(TARGET, destination=self.dest, bootstrap=self.bootstrap)
        self.assertEqual(0, repository.target_bytes)

    @unittest.skipIf(os.name == 'nt', 'POSIX FIFO check')
    def test_nonregular_bootstrap_never_blocks_or_copies(self):
        trust, repository = self.initialize()
        self.local.unlink()
        os.mkfifo(self.local)
        with self.assertRaisesRegex(RecordError, 'invalid-lifecycle-file'):
            trust.stage(TARGET, destination=self.dest, bootstrap=self.bootstrap)
        self.assertFalse(self.dest.exists())
        self.assertEqual(0, repository.target_bytes)

    def test_cancelled_copy_never_requests_replacement_download(self):
        trust, repository = self.initialize()
        checks = iter((False, False, True))
        with self.assertRaisesRegex(RecordError, 'update-cancelled'):
            trust.stage(TARGET, destination=self.dest, bootstrap=self.bootstrap,
                        cancelled=lambda: next(checks))
        self.assertEqual(0, repository.target_bytes)


@unittest.skipIf(os.name == 'nt', 'Darwin preparation cleanup')
class PreparationCleanupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.stage = Path(self.temporary.name).resolve()/'preparation'
        self.stage.mkdir(mode=0o700)
        self.archive = self.stage/'bundle.zip'
        self.runtime = self.stage/'runtime'
        with ZipFile(self.archive, 'w') as bundle:
            bundle.writestr('a/b/test.txt', b'member')
            bundle.writestr('top.txt', b'root member')
            bundle.extractall(self.runtime)
        info = self.stage.stat()
        self.identity = f'{info.st_dev}:{info.st_ino}'
        self.sha = hashlib.sha256(self.archive.read_bytes()).hexdigest()

    def test_removes_only_owned_full_preparation(self):
        sibling = self.stage.parent/'recovery.json'
        sibling.write_bytes(b'recovery')
        clean_macos(self.stage, self.sha, self.identity)
        self.assertFalse(self.stage.exists())
        self.assertEqual(b'recovery', sibling.read_bytes())

    def test_keeps_everything_when_foreign_file_is_present(self):
        outside = self.runtime/'foreign'
        outside.write_bytes(b'keep')
        with self.assertRaisesRegex(RecordError, 'purge-stage-unknown-file'):
            clean_macos(self.stage, self.sha, self.identity)
        self.assertEqual(b'keep', outside.read_bytes())
        self.assertTrue(self.archive.exists())
        self.assertTrue((self.runtime/'top.txt').exists())

    def test_replaced_root_is_kept(self):
        with self.assertRaisesRegex(RecordError, 'purge-stage-replaced'):
            clean_macos(self.stage, self.sha, '0:0')
        self.assertTrue(self.archive.exists())

    def test_refuses_symlinked_child_without_touching_its_target(self):
        outside = self.stage.parent/'unrelated'
        outside.write_bytes(b'keep')
        leaf = self.runtime/'top.txt'
        leaf.unlink()
        leaf.symlink_to(outside)
        with self.assertRaises((OSError, RecordError)):
            clean_macos(self.stage, self.sha, self.identity)
        self.assertEqual(b'keep', outside.read_bytes())
        self.assertTrue(self.archive.exists())


    def manager_call(self, *, retry=False):
        from colvia.manager_entry import main
        renamed = self.stage.with_name('Colvia-bootstrap-' + self.sha[:16] + '-fixture')
        self.stage.rename(renamed)
        command = ['bootstrap-retry-install', '--operation', 'fixture-op'] if retry else ['bootstrap-install-or-update']
        return main(command + ['--management-root', str(renamed.parent/'Colvia'),
                    '--bootstrap-stage', str(renamed/'runtime'), '--bootstrap-manifest-sha256', 'a'*64,
                    '--cleanup-preparation', self.sha, self.identity])

    def test_manager_retains_its_outcome_when_preparation_cleanup_refuses(self):
        (self.runtime/'opaque').write_bytes(b'keep')
        with patch('colvia.updates.installation.bootstrap', return_value={'state': 'installed'}):
            self.assertEqual(0, self.manager_call())
        remaining = next(self.stage.parent.glob('Colvia-bootstrap-*'))
        self.assertEqual(b'keep', (remaining/'runtime/opaque').read_bytes())

    def test_manager_cleans_complete_preparation_on_recoverable_failure(self):
        recovery = self.stage.parent/'Colvia'
        recovery.mkdir()
        receipt = recovery/'install-intent.json'
        receipt.write_bytes(b'preserve')
        with patch('colvia.updates.installation.bootstrap', side_effect=RecordError('target-unavailable')):
            self.assertEqual(2, self.manager_call(retry=True))
        self.assertFalse(list(self.stage.parent.glob('Colvia-bootstrap-*')))
        self.assertEqual(b'preserve', receipt.read_bytes())
