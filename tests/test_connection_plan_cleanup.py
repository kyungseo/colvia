"""Failure to save a private connection plan must not strand a known empty directory."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from colvia.connect_plan import save_plan
from test_foundation_project_setup import SetupFixture


class SavePlanCleanupTests(SetupFixture, unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base/'project'
        self.root.mkdir()
        self.manager_fixture(self.base)
        self.preview = self.setup.preview(self.root)
        self.area = self.manager.root/'operations'/('connect-plan-' + self.preview['receipt'][:32])
        self.denied = PermissionError(13, 'synthetic')

    def rejected(self, action):
        def fail(path, data):
            self.assertEqual(path, self.area/'plan.json')
            action()
            raise self.denied
        with self.setup.management(), patch.object(self.manager.files, 'create', side_effect=fail):
            with self.assertRaises(PermissionError) as result:
                save_plan(self.manager, self.preview)
        self.assertIs(self.denied, result.exception)
        self.assertFalse(self.manager.projects())
        self.assertFalse(list(self.root.iterdir()))

    def test_empty_private_directory_removed_and_new_review_possible(self):
        def touch():
            transient = self.area/'synthetic'
            transient.touch()
            transient.unlink()
        self.rejected(touch)
        self.assertFalse(self.area.exists())
        with self.setup.management():
            path = save_plan(self.manager, self.setup.preview(self.root))
        self.assertTrue(path.is_file())

    def test_does_not_remove_new_contents(self):
        item = self.area/'unexpected'
        self.rejected(lambda: item.write_bytes(b'keep'))
        self.assertEqual(item.read_bytes(), b'keep')

    def test_does_not_remove_replaced_empty_folder(self):
        def replace():
            self.area.rename(self.base/'held')
            self.area.mkdir(mode=0o700)
        self.rejected(replace)
        self.assertTrue(self.area.is_dir())
        self.assertTrue((self.base/'held').is_dir())

    def test_does_not_remove_preexisting_folder(self):
        self.area.mkdir(mode=0o700)
        with self.setup.management(), self.assertRaises(FileExistsError):
            save_plan(self.manager, self.preview)
        self.assertTrue(self.area.is_dir())

    def test_cleanup_refusal_preserves_original_error(self):
        with patch('colvia.platforms.owned_install_files.remove_empty', side_effect=PermissionError(1, 'cleanup')):
            self.rejected(lambda: None)
        self.assertTrue(self.area.is_dir())

    @unittest.skipUnless(sys.platform == 'darwin', 'Mac removal fixture')
    def test_denied_save_does_not_block_complete_removal_preview(self):
        from colvia.project_setup import ProjectSetup
        from test_complete_removal import RemovalTests
        fixture = RemovalTests('test_resume_requires_started_operation')
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        self.assertTrue(fixture.purge.preview(True)['receipt'])
        setup = ProjectSetup(fixture.home)
        preview = setup.preview(self.root)
        with setup.management(), patch.object(fixture.home.files, 'create', side_effect=self.denied):
            with self.assertRaises(PermissionError):
                save_plan(fixture.home, preview)
        self.assertTrue(fixture.purge.preview(True)['receipt'])
        self.assertFalse(list(self.root.iterdir()))
