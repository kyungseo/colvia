"""Portable refusal checks; no native Windows qualification is claimed here."""
from contextlib import contextmanager, nullcontext
import ctypes
from pathlib import Path
import sys,unittest
from unittest.mock import Mock, patch
from colvia.codec import RecordError
from colvia.storage.windows import API, WindowsFiles, local_path

class WindowsStorageContractTests(unittest.TestCase):
    def test_pinned_read_rejects_a_replacement_before_reading_any_bytes(self):
        api = Mock()
        api.ancestors.return_value = nullcontext()
        api.opened.return_value = nullcontext(1)
        api.state.return_value = {'directory': False, 'links': 1, 'size': 7, 'identity': (4, 9)}
        files = WindowsFiles(api=api)
        with self.assertRaisesRegex(RecordError, 'lifecycle-file-changed'):
            files.read(Path('approved-copy'), 32, expected_identity=(4, 8))
        api.ReadFile.assert_not_called()

    def test_portable_path_rejects_remote_devices_ads_aliases_and_normalization(self):
        for path in ('C:relative',r'\\server\share\record',r'\\?\C:\record',r'C:\record:stream',r'C:\NUL.txt',
                     'C:\\trailing.\\record',r'C:\a\..\b',r'C:\a\.\b',r'C:\a\\b','C:\\'+'x'*248):
            with self.subTest(path=path),self.assertRaises(RecordError):local_path(path)
        self.assertEqual(r'C:\Users\Example\Colvia\state.sqlite3',local_path(r'C:\Users\Example\Colvia\state.sqlite3'))
    def test_reserved_device_stems_preserve_path_admission(self):
        reserved = ['CON', 'PRN', 'AUX', 'NUL',
                    *(f'COM{i}' for i in range(1, 10)),
                    *(f'LPT{i}' for i in range(1, 10))]
        for stem in reserved:
            for suffix in ('', '.txt', '.tar.gz'):
                with self.subTest(stem=stem, suffix=suffix):
                    with self.assertRaisesRegex(RecordError, 'windows-path-alias'):
                        local_path('C:\\report\\' + stem.lower() + suffix)
        for ordinary in ('com0.txt', 'com10.txt', 'report.nul.txt', 'lpt0'):
            path = 'C:\\report\\' + ordinary
            self.assertEqual(path, local_path(path))

        # The component error still wins over the later separator check.
        with self.assertRaisesRegex(RecordError, 'windows-path-alias'):
            local_path(r'C:\report\\NuL.txt')

    def test_observation_reuses_only_successful_exact_spellings(self):
        from colvia.storage import windows

        class ChangingPath:
            value = r'C:\work\A'

            def __fspath__(self):
                return self.value

        source = ChangingPath()
        spelling = windows.API.observation_spellings()
        with patch.object(windows, '_admitted_path', wraps=windows._admitted_path) as admit:
            self.assertEqual(spelling(source), source.value)
            self.assertEqual(spelling(source), source.value)
            self.assertEqual(admit.call_count, 1)
            source.value = r'C:\work\a'
            self.assertEqual(spelling(source), source.value)
            self.assertEqual(admit.call_count, 2)
            source.value = r'C:\work\NUL'
            for _ in range(2):
                with self.assertRaisesRegex(RecordError, 'windows-path-alias'):
                    spelling(source)
            self.assertEqual(admit.call_count, 4)
            spelling.clear()
            spelling(r'C:\work\a')
            self.assertEqual(admit.call_count, 5)

    def test_observation_spelling_after_capacity_still_validates(self):
        from colvia.storage import windows

        for prefix in ('a', 'a' * 225):
            with self.subTest(prefix_length=len(prefix)):
                spelling = windows.API.observation_spellings()
                for index in range(4100):
                    path = 'C:\\' + prefix + str(index)
                    self.assertEqual(spelling(path), path)
                # Long paths hit the nominal byte budget before the entry cap.
                self.assertLessEqual(len(spelling._known), 4096)
                self.assertLessEqual(spelling._utf16_bytes, 2 * 1024 * 1024)
                first = 'C:' + chr(92) + prefix + '0'
                self.assertNotIn(first, spelling._known)
                self.assertEqual(spelling._utf16_bytes, sum(
                    len(key.encode('utf-16-le')) + len(value.encode('utf-16-le'))
                    for key, value in spelling._known.items()))
                late = 'C:' + chr(92) + prefix + 'late-entry'
                with patch.object(windows, '_admitted_path', wraps=windows._admitted_path) as admit:
                    for _ in range(2):
                        self.assertEqual(spelling(late), late)
                    self.assertEqual(admit.call_count, 1)
                    self.assertEqual(spelling(first), first)
                    self.assertEqual(admit.call_count, 2)
                    for _ in range(2):
                        with self.assertRaisesRegex(RecordError, 'windows-path-alias'):
                            spelling(r'C:\NUL')
                    self.assertEqual(admit.call_count, 4)

    def test_native_unicode_spelling_is_preserved_not_renamed(self):
        native='C:\\e\u0301\\record'
        self.assertEqual(native,local_path(native))
        self.assertNotEqual('C:\\é\\record',local_path(native))

    def test_visible_wsl_marker_refuses_before_loading_windows_authority(self):
        import os
        from colvia.managed_entry import current_platform
        with patch('colvia.managed_entry.sys.platform','win32'),patch.dict(os.environ,{'WSL_INTEROP':'synthetic'}):
            with self.assertRaisesRegex(RecordError,'wsl-native-interop-unqualified'):current_platform()

    def test_non_windows_never_loads_native_dll_or_uses_posix_fallback(self):
        with patch('colvia.storage.windows.sys.platform','darwin'):
            with self.assertRaisesRegex(RecordError,'windows-native-unavailable'):API()
    def test_windows_platform_selection_cannot_fall_back_to_posix(self):
        with patch('colvia.storage.files.sys.platform','win32'),patch('colvia.storage.windows.WindowsFiles',side_effect=RecordError('unavailable')):
            from colvia.storage.files import platform_files
            with self.assertRaisesRegex(RecordError,'unavailable'):platform_files()

    def test_final_path_uses_small_buffer_and_preserves_refusal_on_retry(self):
        path = r'C:\project\report'
        expected = '\\\\?\\' + path
        api = object.__new__(API)

        def reply(value):
            def query(handle, buffer, size, flags):
                self.assertEqual((1, 0), (handle, flags))
                buffer.value = value
                return len(value.encode("utf-16-le")) // 2

            return query

        api.GetFinalPathNameByHandleW = Mock(side_effect=reply(expected))
        api.check_final_path(1, path)
        self.assertEqual([260], [call.args[2] for call in api.GetFinalPathNameByHandleW.call_args_list])

        boundary = expected.ljust(259, 'x')
        api.GetFinalPathNameByHandleW = Mock(side_effect=reply(boundary))
        with self.assertRaisesRegex(RecordError, 'windows-final-path-mismatch'):
            api.check_final_path(1, path)
        self.assertEqual([260], [call.args[2] for call in api.GetFinalPathNameByHandleW.call_args_list])

        api.GetFinalPathNameByHandleW = Mock(
            side_effect=lambda h, b, n, f: 260 if n == 260 else reply(boundary)(h, b, n, f))
        with self.assertRaisesRegex(RecordError, 'windows-final-path-mismatch'):
            api.check_final_path(1, path)
        self.assertEqual([260, 32768], [call.args[2] for call in api.GetFinalPathNameByHandleW.call_args_list])

        wrong_path = expected + 'x' * 300
        api.GetFinalPathNameByHandleW = Mock(
            side_effect=lambda h, b, n, f: len(wrong_path) + 1 if n == 260 else reply(wrong_path)(h, b, n, f))
        with self.assertRaisesRegex(RecordError, 'windows-final-path-mismatch'):
            api.check_final_path(1, path)
        self.assertEqual([260, 32768], [call.args[2] for call in api.GetFinalPathNameByHandleW.call_args_list])

        api.GetFinalPathNameByHandleW = Mock(return_value=0)
        with self.assertRaisesRegex(RecordError, 'windows-final-path-query-unavailable'):
            api.check_final_path(1, path)
        api.GetFinalPathNameByHandleW.assert_called_once()

        api.GetFinalPathNameByHandleW = Mock(side_effect=[260, 0])
        with self.assertRaisesRegex(RecordError, 'windows-final-path-query-unavailable'):
            api.check_final_path(1, path)
        self.assertEqual([260, 32768], [call.args[2] for call in api.GetFinalPathNameByHandleW.call_args_list])

        api.GetFinalPathNameByHandleW = Mock(side_effect=[260, 32768])
        with self.assertRaisesRegex(RecordError, 'windows-final-path-response-invalid'):
            api.check_final_path(1, path)
        self.assertEqual([260, 32768], [call.args[2] for call in api.GetFinalPathNameByHandleW.call_args_list])

    def test_final_path_distinguishes_invalid_response_from_normalized_mismatch(self):
        path = r'C:\project\report'
        expected = '\\\\?\\' + path
        api = object.__new__(API)

        def query(value, count=None):
            def reply(handle, buffer, size, flags):
                self.assertEqual((17, 260, 0), (handle, size, flags))
                buffer.value = value
                return len(value.encode('utf-16-le')) // 2 if count is None else count
            return reply

        for value, count in ((path, None), ('\\\\?\\', None), (expected, len(expected) + 1),
                             (expected, len(expected) - 1), (expected + chr(0xD800), len(expected) + 1), ('', 1)):
            with self.subTest(value=value, count=count):
                api.GetFinalPathNameByHandleW = Mock(side_effect=query(value, count))
                with self.assertRaisesRegex(RecordError, 'windows-final-path-response-invalid'):
                    api.check_final_path(17, path)
                api.GetFinalPathNameByHandleW.assert_called_once()

        alternate = '\\\\?\\' + r'D:\project\report'
        api.GetFinalPathNameByHandleW = Mock(side_effect=query(alternate))
        with self.assertRaisesRegex(RecordError, 'windows-final-path-mismatch'):
            api.check_final_path(17, path)
        api.GetFinalPathNameByHandleW.assert_called_once()

        non_bmp = r'C:\project\report-' + chr(0x1F600)
        api.GetFinalPathNameByHandleW = Mock(side_effect=query('\\\\?\\' + non_bmp))
        api.check_final_path(17, non_bmp)
        api.GetFinalPathNameByHandleW.assert_called_once()

        lower_drive = '\\\\?\\' + r'c:\project\report'
        api.GetFinalPathNameByHandleW = Mock(side_effect=query(lower_drive))
        api.check_final_path(17, path, exact=True)
        api.GetFinalPathNameByHandleW.assert_called_once()

        different_case = '\\\\?\\' + r'C:\Project\report'
        api.GetFinalPathNameByHandleW = Mock(side_effect=query(different_case))
        api.check_final_path(17, path)
        with self.assertRaisesRegex(RecordError, 'windows-final-path-mismatch'):
            api.check_final_path(17, path, exact=True)
        self.assertEqual(2, api.GetFinalPathNameByHandleW.call_count)

    def test_reopening_empty_lock_uses_the_same_final_file(self):
        path = Path('authority') / 'detach.lock'
        contents = {}
        api = Mock()
        api.ancestors.return_value = nullcontext()
        api.security.return_value = nullcontext(object())
        api.Overlapped = ctypes.c_uint32

        @contextmanager
        def opened(target, *, disposition=3, **kwargs):
            self.assertEqual(path, target)
            if disposition == 1:
                if target in contents:
                    raise FileExistsError(target)
                contents[target] = b''
            yield target

        api.opened = opened
        api.state.side_effect = lambda handle, target: dict(directory=False, links=1, size=len(contents[target]))
        files = WindowsFiles(api=api)
        with patch.object(files, 'private_directory'), patch.object(files, 'sync_directory') as sync:
            for _ in range(3):
                with files.empty_lock(path):
                    self.assertEqual({path: b''}, contents)
            sync.assert_called_once_with(path.parent)
            contents[path] = b'user data'
            with self.assertRaisesRegex(RecordError, 'detach-lock-invalid'), files.empty_lock(path):
                self.fail('nonempty lock admitted')
            self.assertEqual(b'user data', contents[path])
        self.assertEqual(3, api.LockFileEx.call_count)
        self.assertEqual(3, api.UnlockFileEx.call_count)
        api.MoveFileExW.assert_not_called()
