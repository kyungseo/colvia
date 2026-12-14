import ntpath
import os
import sys
import unittest
from contextlib import nullcontext
from pathlib import PureWindowsPath
from types import SimpleNamespace
from unittest.mock import patch

from colvia.codec import RecordError
from colvia.storage import windows


class WindowsReplacementPathTests(unittest.TestCase):
    def files(self, target, followup=None, installed=b'before'):
        retained = {target: installed}
        writes = []
        moves = []
        instance = object.__new__(windows.WindowsFiles)

        def read(path, limit=16384):
            path = PureWindowsPath(windows.local_path(path))
            data = retained[path]
            if len(data) > limit:
                raise RecordError('invalid-lifecycle-file')
            if not path == target and followup is not None:
                return followup(data)
            return data

        def write(path, data):
            path = PureWindowsPath(windows.local_path(path))
            self.assertNotIn(path, retained)
            retained[path] = data
            writes.append(path)

        def rename(source, destination, flags):
            source, destination = map(PureWindowsPath, (source, destination))
            self.assertEqual(flags, 9)
            retained[destination] = retained.pop(source)
            moves.append((source, destination))
            return 1

        instance.api = SimpleNamespace(ancestors=lambda path:nullcontext(), MoveFileExW=rename,
                                       ok=self.assertTrue)
        instance.read = read
        instance._write_new = write
        instance.sync_directory = lambda path:self.assertEqual(target.parent, path)
        return instance, retained, writes, moves

    def test_one_durable_temporary_at_old_double_suffix_limit(self):
        for label in ('ASCII Long ', '사용자 경로 ', '😀 이름 '):
            with self.subTest(label=label), patch.object(windows, 'Path', PureWindowsPath), patch.object(
                    ntpath, 'isreserved', getattr(ntpath, 'isreserved', lambda _:False), create=True):
                parent = PureWindowsPath('C:/') / (label*6).strip()
                baseline = parent / 'active.json'
                padding = 199 - len(os.fspath(baseline).encode('utf-16-le')) // 2 - 1
                target = parent / ('x'*padding) / baseline.name
                path, retained, writes, moves = self.files(target)
                self.assertLessEqual(len(os.fspath(target).encode('utf-16-le')) // 2 + 42,
                                     windows.LOCAL_PATH_LIMIT)
                self.assertGreater(len(os.fspath(target).encode('utf-16-le')) // 2 + 84,
                                   windows.LOCAL_PATH_LIMIT)
                path.replace(target, b'after', b'before')
                self.assertEqual({target:b'after'}, retained)
                self.assertEqual(1, len(writes))
                self.assertEqual([(writes[0], target)], moves)

    def test_replaced_or_incomplete_data_never_advances_pointer(self):
        target = PureWindowsPath('C:/사용자 Colvia/active.json')
        with patch.object(windows, 'Path', PureWindowsPath), patch.object(
                ntpath, 'isreserved', getattr(ntpath, 'isreserved', lambda _:False), create=True):
            files, retained, writes, moves = self.files(target, followup=lambda _:b'other')
            with self.assertRaisesRegex(RecordError, 'lifecycle-file-changed'):
                files.replace(target, b'after', b'before')
        self.assertEqual(b'before', retained[target])
        self.assertEqual(1, len(writes))
        self.assertEqual([], moves)


@unittest.skipUnless(sys.platform=='darwin', 'exercises native macOS SQLite and filesystem')
class NativeSQLiteLifecyclePathsTests(unittest.TestCase):
    def test_reinstall_keeps_its_full_ids_with_compact_backup_audits(self):
        from pathlib import Path
        import tempfile
        from colvia.graph import GraphAudit
        from test_foundation_uninstall import UninstallTests

        native = GraphAudit
        observed = []

        def audit(path, budget):
            observed.append(Path(path))
            return native(path,budget)

        with tempfile.TemporaryDirectory(prefix='colvia-audit-path-') as directory:
            root = Path(directory).resolve()
            home_suffix = '/package-12345678/home'
            name = '합성 경로 '
            padding = 240-len(os.fsencode(root))-1-len(os.fsencode(name+home_suffix))
            self.assertGreaterEqual(padding,0)
            source = root/(name+'x'*padding)
            source.mkdir()
            with patch.object(tempfile,'tempdir',str(source)),patch('colvia.backup_service.GraphAudit',side_effect=audit):
                result = UninstallTests('test_remove_then_reinstall_resumes_without_redownload_or_record_loss').run()
            self.assertTrue(result.wasSuccessful(), str(result.errors+result.failures))
        self.assertEqual(2,len(observed))
        for file in observed:
            self.assertRegex(file.name,r'^a-[a-f0-9]{32}\.db$')
            self.assertEqual(file.parents[2].name,'operations')
            self.assertEqual(len(os.fsencode(file.parents[3])),240)
        self.assertGreater(len(observed[-1].parents[1].name),50)
        self.assertLess(len(os.fsencode(observed[-1])),430)

    def test_long_localized_home_keeps_records_through_update_restore_and_recovery(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from test_foundation_release_update import ReleaseUpdateTests
        from test_foundation_restore_manager import RestoreManagerTests
        import tempfile

        with TemporaryDirectory(prefix='colvia-long-home-') as tmp:
            base=Path(tmp).resolve()
            while len(os.fsencode(base)) < 350:
                base/= '합성 한글 공간 Some Work'
            base.mkdir(parents=True)
            was=tempfile.tempdir
            tempfile.tempdir=str(base)
            try:
                names=[
                    (ReleaseUpdateTests, 'test_repair_can_resume_exact_prepared_target_after_backup_interruption'),
                    (RestoreManagerTests, 'test_restore_keeps_later_history_and_requires_project_rebind'),
                    (RestoreManagerTests, 'test_interruption_after_fence_is_reported_without_automatic_reexecution'),
                ]
                for case, method in names:
                    result=case(method).run()
                    self.assertEqual(1, result.testsRun)
                    self.assertEqual([], result.skipped)
                    self.assertTrue(result.wasSuccessful(), str(result.errors+result.failures))
            finally:
                tempfile.tempdir=was
