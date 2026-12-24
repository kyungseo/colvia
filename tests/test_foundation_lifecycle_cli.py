"""Source entry only: no installed launcher, permissions, notifications or models."""
import unittest
from pathlib import Path
from test_foundation_cli import CLITests

class LifecycleCLITests(unittest.TestCase):
    setUp=CLITests.setUp
    tearDown=CLITests.tearDown
    call=CLITests.call
    def test_feature_selection_has_exact_confirmation_and_short_human_output(self):
        self.assertEqual([],self.call('configuration','show')['enabled'])
        preview=self.call('configuration','preview','--enable','official-execution')
        reply=self.call('configuration','apply','--enable','official-execution','--receipt',preview['receipt'],
                        '--statement','문서 실행 기능을 켜줘',machine=False)
        self.assertIn('문서 작업 실행',reply)
        self.assertNotIn('receipt',reply);self.assertNotIn('sha256',reply)
        self.assertEqual(['official-execution'],self.call('configuration','show')['enabled'])
    def test_export_and_scratch_stay_outside_projects_and_managed_data(self):
        other = self.home/'worktree'
        other.mkdir()
        (other/'.git').write_text('gitdir: example')
        alias = self.home/'alias'
        alias.symlink_to(self.root, target_is_directory=True)
        for folder in (other, self.root, self.authority, alias):
            for output, scratch in ((folder,self.home),(self.home,folder)):
                with self.subTest(output=output, scratch=scratch):
                    result = self.call('backup','export','--destination',str(output/'private.colvia'),
                                       '--scratch',str(scratch),code=2)
                    self.assertEqual('backup-outside-project',result['error'])
                    self.assertFalse((output/'private.colvia').exists())
        self.assertFalse(self.call('backup','status')['verified_export_recorded'])

    def test_backup_excludes_other_projects_and_account_backups(self):
        from types import SimpleNamespace
        from colvia.backup_service import check_user_export
        from colvia.codec import RecordError
        home = self.home/'managed'
        root = home/'authorities'/'first'
        root.mkdir(parents=True)
        for folder in (home/'backups', root.parent/'other', home/'operations'):
            folder.mkdir()
            for authority in (SimpleNamespace(root=root), SimpleNamespace(root=root,management_root=home)):
                with self.assertRaisesRegex(RecordError,'backup-outside-project'):
                    check_user_export(authority,SimpleNamespace(root=self.root),folder/'saved',self.home)

    def test_backup_budget_matches_restore_including_framing(self):
        from colvia.graph import BACKUP_GRAPH
        from colvia.backup_service import check_export_size
        from colvia.codec import RecordError
        from colvia.restore_manager import GRAPH, LIMIT
        self.assertIs(GRAPH, BACKUP_GRAPH)
        self.assertEqual((2_000_000, 8_000_000, 64 * 1024**3), (GRAPH.objects, GRAPH.edges, LIMIT))
        check_export_size(LIMIT)
        with self.assertRaisesRegex(RecordError,'backup-archive-limit'):
            check_export_size(LIMIT+1)

    def test_logical_backup_preserves_source_and_reports_local_receipt(self):
        destination=self.home/'backup.colvia';scratch=self.home/'backup-scratch';scratch.mkdir(mode=0o700)
        first=self.call('backup','status');self.assertFalse(first['verified_export_recorded'])
        result=self.call('backup','export','--destination',str(destination),'--scratch',str(scratch))
        self.assertTrue(result['published']);self.assertTrue(destination.is_file())
        self.assertEqual([],list(scratch.iterdir()))
        status=self.call('backup','status');self.assertTrue(status['verified_export_recorded']);self.assertFalse(status['different_root'])
        refused=self.call('backup','export','--destination',str(destination),'--scratch',str(scratch),code=2)
        self.assertEqual('backup-destination-exists',refused['error'])
