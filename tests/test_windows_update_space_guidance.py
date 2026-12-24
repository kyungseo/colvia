"""Windows lifecycle decisions with a POSIX file port and injected write failures."""
from contextlib import redirect_stdout
import errno
from io import StringIO
from pathlib import Path, PureWindowsPath
import sqlite3
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from colvia.manager_entry import main, _manager_command
from colvia.updates.release import inspect_release
from colvia.updates.space import SpaceError, write_space
import test_foundation_release_cleanup as fixture


class WindowsUpdateGuidanceTests(unittest.TestCase):
    def setUp(self):
        self.case = fixture.ReleaseCleanupTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.home = self.case.home

    def test_backup_disk_full_and_completion_write_preserve_same_preparation(self):
        for index, phase in enumerate(('project-backup', 'runtime-activation', 'activation-record'), 4):
            with self.subTest(phase=phase):
                op = f'space-{index}'
                self.case.update(index, op, apply=False)
                release, receipt, download = self.case.release[op]
                before = self.home.slots.selection()[1]
                state = self.home.requirements()[2]
                archive = self.home.root/'operations'/op/'release.zip'
                error = sqlite3.OperationalError('synthetic disk full')
                error.sqlite_errorcode = sqlite3.SQLITE_FULL
                method = 'replace' if phase == 'runtime-activation' else 'create'
                original = getattr(self.home.files, method)

                def write(path, *args, **kwargs):
                    if ((phase == 'runtime-activation' and path.name == 'runtime.json') or
                            (phase == 'activation-record' and path.name == 'completed.json')):
                        raise OSError(errno.ENOSPC, 'synthetic disk full')
                    return original(path, *args, **kwargs)

                with (patch.object(self.home, 'os_name', 'windows'),
                      patch('colvia.updates.release.NativeEntryUpdate'),
                      patch('colvia.updates.release.MacNoticeFiles'),
                      patch.object(self.home.files, method, side_effect=write)):
                    if phase == 'project-backup':
                        failure = patch('colvia.management.export_backup', side_effect=error)
                    else:
                        from contextlib import nullcontext
                        failure = nullcontext()
                    with failure, self.assertRaises(SpaceError) as caught:
                        release.apply(operation=op, receipt=receipt)
                    self.assertEqual('update-disk-full', caught.exception.code)
                    self.assertEqual(phase, caught.exception.diagnostic['phase'])
                    self.assertEqual(state, self.home.requirements()[2])
                    selected = self.home.slots.selection()[1]
                    if phase == 'activation-record':
                        self.assertEqual(op, selected['selected']['slot'])
                        self.assertEqual(before['selected'], selected['recovery'])
                    else:
                        self.assertEqual(before, selected)
                    self.assertTrue(archive.is_file())
                    self.assertFalse((archive.parent.parent/(op+'-activate')/'completed.json').exists())
                    self.assertEqual(receipt, inspect_release(self.home, op)['receipt'])
                result = self.case.manager(download, 'update-resume', op, '--receipt', receipt)
                self.assertEqual('updated', result['state'])
                self.assertFalse(archive.exists())
                self.assertEqual(1, download.calls)
                self.assertEqual(state, self.home.requirements()[2])

    def test_cleanup_and_prepared_resume_use_bilingual_copyable_windows_commands(self):
        entry = SimpleNamespace(home=self.home)
        cleanup = dict(state='release-cleanup-preview', archives=['release'], slots=['old'],
                       logical_bytes=1024, receipt='2'*64)
        status = dict(state='prepared', prepared=True, receipt='1'*64)
        for language in ('ko', 'en'):
            for arguments, result, label, command in (
                (['update-cleanup-preview'], cleanup, '정리 대상 크기' if language == 'ko' else 'Cleanup size',
                 ("update-cleanup", "--receipt", cleanup['receipt'])),
                (['update-status', 'same-op'], status, '준비' if language == 'ko' else 'prepared',
                 ("update-resume", "same-op", "--receipt", status['receipt'])),
            ):
                with (self.subTest(language=language, arguments=arguments), StringIO() as output,
                      redirect_stdout(output), patch.object(self.home, 'os_name', 'windows'),
                      patch('colvia.manager_entry.run', return_value=result),
                      patch('colvia.manager_entry.ui_text', side_effect=lambda ko, en: ko if language == 'ko' else en)):
                    self.assertEqual(0, main(arguments, entry=entry))
                    self.assertIn(label.lower(), output.getvalue().lower())
                    self.assertIn('colvia-manage.exe', output.getvalue())
                    self.assertIn("'--management-root' '" + str(self.home.root) + "'", output.getvalue())
                    self.assertIn(' '.join("'" + arg + "'" for arg in command), output.getvalue())

    def test_same_windows_release_recovers_only_the_active_completed_archive(self):
        release, _, trust = self.case.release['third']
        plan = release.prepare(operation='current-windows', target=self.case.fixture.config['target'])
        self.assertEqual('current', plan['state'])
        areas = self.home.root/'operations'
        active = areas/'third'/'release.zip'
        old = areas/'second'/'release.zip'
        self.assertTrue(active.exists() and old.exists())
        before = self.home.slots.selection()[1]
        old_root = self.home.requirements()[2]
        original = fixture.ReleaseCleanup.after_install

        def cleanup(service, operation):
            # Preserve the archive fixture's genuine descriptor whilst
            # exercising the Windows current-version dispatch.
            with patch.object(self.home, 'os_name', 'macos'):
                return original(service, operation)

        with (patch.object(self.home, 'os_name', 'windows'),
              patch('colvia.updates.release.NativeEntryUpdate'),
              patch('colvia.updates.release.MacNoticeFiles'),
              patch.object(fixture.ReleaseCleanup, 'after_install', autospec=True, side_effect=cleanup)):
            result = release.apply(operation='current-windows', receipt=plan['receipt'])
        self.assertEqual('current', result['state'])
        self.assertEqual(['third'], result['cleanup']['archives'])
        self.assertFalse(active.exists())
        self.assertTrue(old.exists())
        self.assertEqual(before, self.home.slots.selection()[1])
        self.assertEqual(old_root, self.home.requirements()[2])
        self.assertEqual(2, trust.calls)
        self.assertEqual(1, trust.downloads)

    def test_unknown_windows_write_outcome_identifies_space_without_inventing_completion(self):
        from colvia.codec import RecordError

        with self.assertRaises(SpaceError) as caught:
            with write_space(self.home.root, 'activation-record'):
                try:
                    raise OSError(errno.ENOSPC, 'synthetic flush failure')
                except OSError as error:
                    raise RecordError('lifecycle-create-outcome-unknown') from error
        self.assertEqual('activation-record', caught.exception.diagnostic['phase'])
        home = SimpleNamespace(root=PureWindowsPath(r"C:\Users\한 글 O'Brien\Colvia"), os_name='windows')
        self.assertIn("O''Brien", _manager_command(home, 'update-status', 'same-op'))
        self.assertTrue(_manager_command(home, 'update-status', 'same-op').endswith("'update-status' 'same-op'"))

    def test_space_diagnostic_for_retry_does_not_expose_path_in_json(self):
        operation = 'original-space-op'
        error = SpaceError('update-disk-full', Path("/synthetic/isn't public"), 'activation-record')
        error.operation = operation
        entry = SimpleNamespace(home=self.home)
        with (StringIO() as output, redirect_stdout(output), patch.object(self.home, 'os_name', 'windows'),
              patch('colvia.manager_entry.run', side_effect=error),
              patch('colvia.manager_entry.ui_text', side_effect=lambda ko, en: en)):
            self.assertEqual(2, main(['--json', 'update', '--operation', 'retry'], entry=entry))
            import json
            result = json.loads(output.getvalue())
        self.assertEqual(operation, result['operation'])
        self.assertEqual('update-disk-full', result['error'])
        self.assertEqual('activation-record', result['diagnostic']['phase'])
        self.assertNotIn('synthetic', result['message'])
