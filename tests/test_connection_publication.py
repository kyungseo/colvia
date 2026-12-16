"""Synthetic interruptions of approved first connections, without a real account."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from colvia.codec import RecordError, canonical_bytes, decode_canonical
from colvia.platforms import owned_install_files as publication
from colvia.project_setup import ProjectSetup, ConnectFiles
from test_foundation_git import GitFixture
from test_foundation_project_setup import SetupFixture


class ConnectionPublicationTests(SetupFixture, unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / 'project'
        self.root.mkdir()
        self.manager_fixture(self.base)
        self.area = self.manager.root / 'operations' / 'connect'
        self.journal = self.area / 'connect.json'

    def deny(self, obj, name):
        with patch.object(obj, name, side_effect=PermissionError(13, 'synthetic')):
            with self.assertRaises(PermissionError):
                self.begin()
        self.assertEqual(list(self.root.iterdir()), [])

    def check_connected(self):
        self.finish()
        self.assertEqual(self.manager.projects(), (self.preview['plan']['project'],))
        self.assertEqual(decode_canonical(self.journal.read_bytes())['version'], 1)
        self.assertFalse((self.area / 'connecting').exists())
        originals = {p: p.read_bytes() for p in self.root.iterdir()}
        self.assertEqual(self.setup.resume('connect')['state'], 'connected')
        self.assertEqual({p: p.read_bytes() for p in self.root.iterdir()}, originals)

    def test_retry_after_binding_keeps_overlap_exclusion(self):
        self.deny(ProjectSetup, '_prepare_connection')
        with self.assertRaisesRegex(RecordError, 'connect-project-overlap'):
            self.setup.preview(self.root)
        self.check_connected()

    def test_retry_before_binding_reuses_one_private_directory(self):
        self.deny(ProjectSetup, '_bind_connection')
        before = self.manager.files.directory_identity(self.area/'connecting')
        with patch.object(ProjectSetup, '_bind_connection', side_effect=PermissionError(13, 'synthetic')):
            with self.assertRaises(PermissionError):
                self.setup.resume('connect')
        self.assertEqual(self.manager.files.directory_identity(self.area/'connecting'), before)
        self.assertFalse(self.manager.projects())
        self.check_connected()

    def test_retry_after_integration(self):
        self.deny(ConnectFiles, 'begin')
        self.check_connected()

    def test_resume_on_both_sides_of_move(self):
        self.deny(publication, 'move')
        real = publication.move

        def stop(*args, **kwargs):
            real(*args, **kwargs)
            raise PermissionError(13, 'synthetic')

        with patch.object(publication, 'move', side_effect=stop):
            with self.assertRaises(PermissionError):
                self.setup.resume('connect')
        self.assertEqual(list(self.root.iterdir()), [])
        self.check_connected()

    def test_foreign_target_is_never_adopted(self):
        self.deny(publication, 'move')
        foreign = self.manager.root/'authorities'/self.preview['plan']['project']
        foreign.mkdir(mode=0o700)
        with self.assertRaisesRegex(RecordError, 'connect-authority-changed'):
            self.setup.resume('connect')
        self.assertFalse(list(foreign.iterdir()))
        self.assertFalse(list(self.root.iterdir()))

    def test_changed_entry_requires_review(self):
        self.deny(ProjectSetup, '_prepare_connection')
        (self.root/'AGENTS.md').write_bytes(b'new rules')
        with self.assertRaisesRegex(RecordError, 'connect-review-changed'):
            self.setup.resume('connect')
        self.assertEqual((self.root/'AGENTS.md').read_bytes(), b'new rules')
        self.assertFalse((self.root/'.colvia-link.json').exists())

    def test_journal_or_identity_mismatch(self):
        self.deny(publication, 'move')
        data = decode_canonical(self.journal.read_bytes())
        for change in ({'operation':'other'}, {'stage':[]}, {'extra':True}, {'receipt':'0'*64}):
            self.journal.write_bytes(canonical_bytes(dict(data, **change)))
            with self.assertRaises(RecordError):
                self.setup.resume('connect')
        self.assertFalse(self.manager.projects())
        self.assertFalse(list(self.root.iterdir()))

    def test_seal_interrupted_before_first_external_file(self):
        original = self.manager.files.replace

        def stop(path, *args, **kwargs):
            if path == self.journal:
                raise PermissionError(13, 'synthetic')
            return original(path, *args, **kwargs)

        with patch.object(self.manager.files, 'replace', side_effect=stop):
            with self.assertRaises(PermissionError):
                self.begin()
        self.assertFalse(list(self.root.iterdir()))
        self.check_connected()

    def test_sealed_legacy_record_does_not_recreate_a_lost_authority(self):
        self.begin()
        target = self.manager.root/'authorities'/self.preview['plan']['project']
        self.assertEqual(decode_canonical(self.journal.read_bytes())['version'], 1)
        target.rename(self.base/'retained')
        with self.assertRaises(RecordError):
            self.setup.resume('connect')
        self.assertFalse(target.exists())
        self.assertFalse(list(self.root.iterdir()))

    def test_staged_retry_does_not_override_later_overlap(self):
        self.deny(publication, 'move')
        child = self.root/'child'
        child.mkdir()
        other = self.setup.preview(child)
        self.setup.start(operation='second', plan=other['plan'], receipt=other['receipt'], statement='approved')
        with self.assertRaisesRegex(RecordError, 'connect-project-overlap'):
            self.setup.resume('connect')
        self.assertEqual(list(self.root.iterdir()), [child])

    def test_read_only_inspection_never_completes_publication(self):
        self.deny(publication, 'move')
        before = self.journal.read_bytes()
        with self.assertRaisesRegex(RecordError, 'connect-preparation-incomplete'):
            self.setup._resume_context('connect', readonly=True)
        self.assertEqual(before, self.journal.read_bytes())
        self.assertFalse(self.manager.projects())

    def test_ready_journal_survives_interruption_after_replace(self):
        original = self.manager.files.replace

        def stop(path, *args, **kwargs):
            original(path, *args, **kwargs)
            if path == self.journal:
                raise PermissionError(13, 'synthetic')

        with patch.object(self.manager.files, 'replace', side_effect=stop):
            with self.assertRaises(PermissionError):
                self.begin()
        self.assertEqual(decode_canonical(self.journal.read_bytes())['version'], 1)
        self.assertFalse(list(self.root.iterdir()))
        self.check_connected()


class GitConnectionPublicationTests(SetupFixture, GitFixture, unittest.TestCase):
    def setUp(self):
        GitFixture.setUp(self)
        self.manager_fixture(self.home, self.git)

    def test_existing_git_resumes_without_index_or_commit_changes(self):
        before = (self.root/'.git/index').read_bytes()
        head = self.command('rev-parse', 'HEAD')
        with patch.object(ProjectSetup, '_prepare_connection', side_effect=PermissionError(13, 'synthetic')):
            with self.assertRaises(PermissionError):
                self.begin()
        self.assertFalse((self.root/'.git/colvia/connection.json').exists())
        self.finish()
        self.assertTrue((self.root/'.git/colvia/connection.json').is_file())
        self.assertEqual((self.root/'.git/index').read_bytes(), before)
        self.assertEqual(self.command('rev-parse', 'HEAD'), head)
