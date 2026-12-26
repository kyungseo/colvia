"""One freshly checked primary topology may supply exactly its own locator."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia import workspace as ws
from colvia.binding import Locator, Membership, Topology
from colvia.codec import RecordError, canonical_bytes
from test_foundation_binding import P, I, W


class PrimaryTopologyTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.admin = self.root / '.git'
        (self.admin / 'colvia').mkdir(parents=True)
        self.path = self.admin / 'colvia' / 'connection.json'
        self.first = Locator(P,I,1,'a'*64)
        self.path.write_bytes(canonical_bytes(self.first.payload()))
        root, admin = ws.location(self.root), ws.location(self.admin)
        self.top = Topology('git', root, admin, admin, (Membership(root,admin),))
        self.workspace = ws.LocalWorkspace(Mock(),self.root,W,git=Mock())
        setting = patch.object(ws,'sys',SimpleNamespace(platform='win32'))
        setting.start()
        self.addCleanup(setting.stop)

    def test_immediate_read_only_and_no_locator_cache(self):
        with patch.object(ws,'read_locator') as fresh:
            self.assertEqual(self.workspace._locator(self.top), self.first)
            second = Locator(P,I,2,'b'*64)
            self.path.write_bytes(canonical_bytes(second.payload()))
            self.assertEqual(self.workspace._locator(self.top),second)
            fresh.assert_not_called()
            self.workspace._locator()
            fresh.assert_called_once_with(self.root,self.workspace.git)
            self.path.write_bytes(b'not a valid marker')
            with self.assertRaises(RecordError):
                self.workspace._locator(self.top)

    def test_custom_reader_and_other_layouts_keep_explicit_discovery(self):
        with patch.object(ws,'read_locator') as fresh:
            for path in (self.root/'.colvia-link.json', self.admin/'commondir',self.admin/'worktrees'):
                with self.subTest(path=path):
                    path.touch()
                    self.workspace._locator(self.top)
                    fresh.assert_called_once()
                    fresh.reset_mock()
                    path.unlink()
            self.workspace._locator(Topology('plain',self.top.root))
            fresh.assert_called_once()
            self.workspace.locator_reader = Mock(return_value=self.first)
            self.assertEqual(self.workspace._locator(self.top),self.first)
            self.workspace.locator_reader.assert_called_once_with()

    def test_post_read_marker_and_directory_changes_are_rejected(self):
        original = ws._read_marker
        def introduce_other_marker(top):
            value = original(top)
            (self.root/'.colvia-link.json').touch()
            return value
        with patch.object(ws,'_read_marker',side_effect=introduce_other_marker):
            with self.assertRaisesRegex(RecordError,'workspace-observation-changed'):
                self.workspace._locator(self.top)
        (self.root/'.colvia-link.json').unlink()
        def replace_admin(top):
            value = original(top)
            self.admin.rename(self.root/'.old')
            self.admin.mkdir()
            return value
        with patch.object(ws,'_read_marker',side_effect=replace_admin):
            with self.assertRaisesRegex(RecordError,'workspace-observation-changed'):
                self.workspace._locator(self.top)

    def test_access_errors_never_turn_into_acceptance(self):
        with patch('colvia.platforms.owned_install_files.present',side_effect=PermissionError()):
            with self.assertRaises(PermissionError):
                self.workspace._locator(self.top)
