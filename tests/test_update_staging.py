"""Failed update payload ownership, disk reuse and unchanged activation receipts."""

from contextlib import contextmanager
import errno
import os
import signal
from unittest import TestCase, skipUnless
from unittest.mock import patch

from colvia.codec import canonical_bytes
from colvia.updates.installation import FirstInstall
from colvia.updates.release import ReleaseUpdate, inspect_release
from colvia.updates.space import SpaceError
from colvia.updates.staging import StagingAttempt
import test_foundation_installation as installs
import test_foundation_release_cleanup as updates
import test_foundation_trust as signatures


class StagingTests(TestCase):
    def setUp(self):
        self.case = updates.ReleaseCleanupTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.home = self.case.home
        self.trust = self.case.download(4)
        self.update = ReleaseUpdate(self.home, self.trust, channel='preview')
        self.target = self.case.fixture.config['target']
        self.before = self.home.slots.selection()[0]

    def path(self, name, *, archive=False):
        if archive:
            return self.home.root / 'operations' / name / 'release.zip'
        return self.home.slots.root / 'slots' / name

    def failing_write(self, name, *, download=False, kill=False, unverified=False):
        target = self.path(name, archive=download)
        original = self.home.files.create_stream

        @contextmanager
        def open_for_test(path, **kwargs):
            with original(path, **kwargs) as stream:
                if not (path == target if download else target in path.parents):
                    yield stream
                    return

                class FailAfterFirstByte:
                    def fileno(self):
                        return stream.fileno()

                    def write(self, data):
                        stream.write(data[:1])
                        stream.flush()
                        os.fsync(stream.fileno())
                        if unverified:
                            (target / 'unrelated-user-input').write_text('keep me')
                        if kill:
                            os.kill(os.getpid(), signal.SIGKILL)
                        raise OSError(errno.ENOSPC, 'synthetic full volume')
                yield FailAfterFirstByte()
        return patch.object(self.home.files, 'create_stream', open_for_test)

    def test_repeated_expansion_failures_keep_only_one_complete_archive_without_copy(self):
        original_inode = None
        for name in ('first-failure', 'second-failure', 'third-failure'):
            with self.failing_write(name), self.assertRaisesRegex(SpaceError, 'update-disk-full'):
                self.update.prepare(operation=name, target=self.target)
            self.assertEqual(self.before, self.home.slots.selection()[0])
            self.assertFalse(self.path(name).exists())
            candidates = sorted(self.home.root.glob('operations/*-failure/release.zip'))
            self.assertEqual([self.path(name, archive=True)], candidates)
            archive = candidates[0]
            found = archive.stat()
            self.assertEqual(self.trust.target['length'], found.st_size)
            if original_inode is None:
                original_inode = found.st_ino
            self.assertEqual(original_inode, found.st_ino)
            self.assertEqual('download-incomplete', inspect_release(self.home, name)['state'])
        result = self.case.manager(self.trust, 'update', '--operation', 'final-success')
        self.assertEqual('updated', result['state'])
        self.assertEqual(1, self.trust.downloads)
        self.assertFalse(list(self.home.root.glob('operations/*/release.zip')))
        self.assertEqual({'third', 'final-success'}, {p.name for p in self.path('x').parent.iterdir()})

    def test_download_interrupts_and_retry_does_not_accumulate_partial_archives(self):
        for name in ('one-download', 'two-download'):
            with self.failing_write(name, download=True), self.assertRaisesRegex(OSError, 'synthetic'):
                self.update.prepare(operation=name, target=self.target)
            self.assertFalse(self.path(name, archive=True).exists())
            self.assertFalse(self.path(name).exists())
            self.assertEqual(self.before, self.home.slots.selection()[0])
        answer = self.update.prepare(operation='prepared-final', target=self.target)
        self.assertEqual('prepared', answer['state'])
        self.assertEqual(self.trust.target['length'], self.path('prepared-final', archive=True).stat().st_size)
        self.assertEqual(3, self.trust.downloads)

    @skipUnless(hasattr(os, 'fork'), 'isolate forced process exit on a POSIX test host')
    def test_killed_expansion_leaves_owned_payload_for_next_process_to_recover(self):
        operation = 'killed-child'
        pid = os.fork()
        if pid == 0:
            with self.failing_write(operation, kill=True):
                self.update.prepare(operation=operation, target=self.target)
            os._exit(71)
        _, status = os.waitpid(pid, 0)
        self.assertTrue(os.WIFSIGNALED(status))
        self.assertEqual(signal.SIGKILL, os.WTERMSIG(status))
        self.assertEqual(self.before, self.home.slots.selection()[0])
        previous = self.path(operation, archive=True).stat()
        self.assertEqual(self.trust.target['length'], previous.st_size)
        self.assertEqual(1, sum(p.stat().st_size for p in self.path(operation).rglob('*') if p.is_file()))
        next_plan = self.update.prepare(operation='after-kill', target=self.target)
        self.assertEqual('prepared', next_plan['state'])
        self.assertFalse(self.path(operation).exists())
        self.assertFalse(self.path(operation, archive=True).exists())
        self.assertEqual(previous.st_ino, self.path('after-kill', archive=True).stat().st_ino)
        self.assertEqual(0, self.trust.downloads)

    def test_unknown_member_is_kept_and_space_diagnostic_has_no_private_path(self):
        operation = 'unknown'
        with self.failing_write(operation, unverified=True), self.assertRaises(SpaceError) as failed:
            self.update.prepare(operation=operation, target=self.target)
        self.assertTrue(failed.exception.diagnostic['leftovers_need_review'])
        self.assertGreater(failed.exception.diagnostic['available_bytes'], 0)
        self.assertNotIn(str(self.home.root), str(failed.exception.diagnostic))
        self.assertEqual('keep me', (self.path(operation) / 'unrelated-user-input').read_text())
        self.assertEqual(self.before, self.home.slots.selection()[0])

    def test_prepared_or_unknown_legacy_slots_are_not_reconciled(self):
        prepared = self.update.prepare(operation='pending', target=self.target)
        legacy = self.home.root / 'operations' / 'legacy'
        self.home.files.create_directory(legacy)
        self.home.files.create(legacy / 'download-intent.json', canonical_bytes({'target': self.target}))
        self.home.files.create_directory(self.path('legacy'))
        self.home.files.create(self.path('legacy') / 'unproven', b'private')
        self.home.files.create(legacy / 'release.zip', b'legacy')
        next_attempt = self.update.prepare(operation='new-operation', target=self.target)
        self.assertTrue(next_attempt['staging']['leftovers_need_review'])
        self.assertGreater(next_attempt['staging']['available_bytes'], 0)
        self.assertTrue(self.path('pending').is_dir())
        self.assertTrue(self.path('pending', archive=True).is_file())
        self.assertEqual(prepared['receipt'], inspect_release(self.home, 'pending')['receipt'])
        self.assertEqual(b'legacy', (legacy / 'release.zip').read_bytes())
        self.assertEqual(b'private', (self.path('legacy') / 'unproven').read_bytes())


class FirstInstallStagingTests(TestCase):
    def test_initial_download_failure_retries_without_extra_payload(self):
        case = installs.InstallationTests()
        case.setUp()
        self.addCleanup(case.tearDown)
        install = FirstInstall(case.home, case.trust, case.config)
        staged = case.home.root / 'operations/blocked/release.zip'
        original = case.home.files.create_stream

        @contextmanager
        def download(path, **kwargs):
            with original(path, **kwargs) as stream:
                if path != staged:
                    yield stream
                    return

                class FailImmediately:
                    def fileno(self):
                        return stream.fileno()

                    def write(self, data):
                        stream.write(data[:1])
                        raise OSError('test download interrupted')
                yield FailImmediately()
        with patch.object(case.home.files, 'create_stream', download), self.assertRaises(OSError):
            install.perform(operation='blocked')
        self.assertFalse(staged.exists())
        self.assertFalse((case.home.slots.root / 'runtime.json').exists())
        self.assertEqual('installed', install.perform(operation='retry')['state'])
        self.assertEqual(['retry'], [p.name for p in (case.home.slots.root / 'slots').iterdir()])
        self.assertEqual(2, case.trust.downloads)


class SignedReuseTests(TestCase):
    def test_same_payload_is_reused_only_after_fresh_pinned_tuf_verification(self):
        from colvia.management import ManagerHome
        from tuf.api.exceptions import RepositoryError

        verifier = signatures.TrustTests()
        verifier.setUp()
        self.addCleanup(verifier.tearDown)
        trust = verifier.initialize()
        home = ManagerHome.create(verifier.base / 'home', os_name='macos', architecture='arm64')
        prior, next_area = (home.root / 'operations' / name for name in ('old-download', 'new-attempt'))
        for area in (prior, next_area):
            home.files.create_directory(area)
            home.files.create(area / 'install-intent.json', canonical_bytes({'version':1, 'operation':area.name, 'target':'file1.txt'}))
        first, second = StagingAttempt(home, prior), StagingAttempt(home, next_area)
        original = trust.stage('file1.txt', destination=first.archive, staging=first)
        stat = first.archive.stat()
        verifier.clock[0] += 1
        verifier.fetch.bad_timestamp = True
        with self.assertRaises(RepositoryError):
            trust.stage('file1.txt', destination=second.archive, staging=second)
        self.assertTrue(first.archive.is_file())
        self.assertFalse(second.archive.exists())
        verifier.fetch.bad_timestamp = False
        verifier.fetch.calls.clear()
        fresh = trust.stage('file1.txt', destination=second.archive, staging=second)
        self.assertGreater(fresh['verified_ns'], original['verified_ns'])
        self.assertFalse(first.archive.exists())
        self.assertEqual(stat.st_ino, second.archive.stat().st_ino)
        self.assertFalse(any(url.startswith(signatures.TARGET) for url in verifier.fetch.calls))
        trust.activation_check(fresh)
