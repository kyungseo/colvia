from pathlib import PureWindowsPath
import unittest

from colvia.codec import RecordError
from colvia.platforms.windows_pseudonym_work import _MILESTONES
from colvia.platforms.windows_scoped_path_budget import path_budget, prepared, units
from colvia.storage.windows import WindowsFiles, local_path


class RecordingWindowsFiles(WindowsFiles):
    def __init__(self):
        self.paths = []

    def _publish_new(self, path, temporary, raw):
        self.paths.append((local_path(path), local_path(temporary), raw))


class WindowsPseudonymOutputPaths(unittest.TestCase):
    def test_standard_profile_with_twenty_character_folder_keeps_mask_milestones(self):
        project = PureWindowsPath(r'C:\Projects\Notes')
        authority = (PureWindowsPath(r'C:\Users') / ('s' * 20) / 'AppData' / 'Local'
                     / 'Colvia' / 'authorities' / '00000000-0000-0000-0000-000000000000')
        self.assertEqual(path_budget(project, authority, project/'.git'/'index',
                                     {'questions.md':'modify'}, ['check.cjs'], batch=True), ())
        directory = authority / 'pseudonym-work' / ('0' * 64)
        target = directory / 'state-mask-not-needed.json'
        self.assertEqual(units(prepared(target)), 248)
        with self.assertRaisesRegex(RecordError, 'windows-local-path-required'):
            local_path(prepared(target))

        files = RecordingWindowsFiles()
        for leaf in ('restored.md', *('state-'+event+'.json' for event in _MILESTONES)):
            path = directory / leaf
            files.create_private_output(path, b'fixture')
            final, scratch, content = files.paths[-1]
            self.assertEqual(final, str(path))
            temporary = PureWindowsPath(scratch)
            self.assertEqual(temporary.parent, directory)
            self.assertRegex(temporary.name, r'^\.prepared-[a-f0-9]{32}$')
            self.assertEqual(content, b'fixture')
        self.assertEqual(len({row[1] for row in files.paths}), len(files.paths))

    def test_native_worker_outputs_fit_the_existing_standard_account_path_limit(self):
        authority = (PureWindowsPath(r'C:\Users') / ('s' * 16) / 'AppData' / 'Local'
                     / 'cvp070-seal-r2' / 'upgrade' / 'authorities' / ('0' * 36))
        requests = authority / ('scope-' + '1' * 32) / 'edit-worker-requests'
        files = RecordingWindowsFiles()
        for suffix in ('.outside', '.json', '.audit.log', '.evidence.json'):
            target = requests / ('2' * 32 + suffix)
            with self.assertRaisesRegex(RecordError, 'windows-local-path-required'):
                files.create(target, b'fixture')
            files.create_private_output(target, b'fixture')
            final, temporary, _ = files.paths[-1]
            self.assertEqual(final, str(target))
            self.assertEqual(PureWindowsPath(temporary).parent, requests)
            self.assertLessEqual(units(temporary),247)

    def test_long_final_path_and_reserved_filename_are_still_refused(self):
        files = RecordingWindowsFiles()
        for path in (PureWindowsPath('C:/') / ('x' * 250), PureWindowsPath('C:/reserved/NUL')):
            with self.subTest(path=path), self.assertRaises(RecordError):
                files.create_private_output(path, b'fixture')


if __name__ == '__main__':
    unittest.main()

