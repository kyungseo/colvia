"""Exercise a falling free-space reading without filling a real volume."""
import errno
import unittest
from unittest.mock import patch

import test_foundation_release_update as fixtures
from colvia.updates import space
from colvia.updates.release import inspect_release
from colvia.manager_entry import space_message

class UpdateSpaceTests(unittest.TestCase):
    archive = fixtures.ReleaseUpdateTests.archive
    slot = fixtures.ReleaseUpdateTests.slot
    setUp = fixtures.ReleaseUpdateTests.setUp
    tearDown = fixtures.ReleaseUpdateTests.tearDown

    def test_space_drop_after_slot_check_stops_before_next_file(self):
        before = self.manager.selection()[0]
        with patch.object(space, '_WINDOWS', True), patch.object(space, '_cluster_size', return_value=4096), \
             patch.object(space.ExpansionSpace, 'batch', 1), \
             patch.object(space, '_available', side_effect=[10**9, 1]) as usage:
            with self.assertRaisesRegex(space.SpaceError, 'package-space-unavailable') as raised:
                self.updater.prepare(operation='fall',target='release.zip')
        self.assertEqual(2, usage.call_count)
        self.assertEqual(1, raised.exception.diagnostic['available_bytes'])
        self.assertEqual(before, self.manager.selection()[0])
        self.assertFalse((self.manager.root/'slots/fall/manager.py').exists())
        self.assertFalse((self.home.root/'operations/fall/release.json').exists())
        state = inspect_release(self.home, 'fall')
        self.assertEqual('download-incomplete', state['state'])
        self.assertFalse(state['automatic_retry'])
        self.assertEqual(1, self.trust.calls)
        with self.assertRaises((FileExistsError, space.RecordError)):
            self.updater.prepare(operation='fall',target='release.zip')
        self.assertEqual(1, self.trust.calls)
        preview = self.updater.prepare(operation='fresh', target='release.zip')
        self.assertEqual('prepared', preview['state'])
        self.assertEqual(before, self.manager.selection()[0])

    def test_windows_allocation_and_small_file_batch(self):
        for unit in (4096,65536):
            with patch.object(space, '_WINDOWS', True), patch.object(space, '_cluster_size', return_value=unit) as size, \
                 patch.object(space, '_available', return_value=10**9) as usage:
                budget = space.ExpansionSpace(self.base)
                for length, expected in [(0,0), (1,unit), (unit,unit), (unit+1,2*unit)]:
                    self.assertEqual(expected, budget.allocated(length))
                budget.remaining += 129*unit
                budget.check()
                for _ in range(129):
                    budget.before_file(1)
                    budget.progress(1)
                    budget.finish_file(1)
                self.assertEqual(2, usage.call_count)
                self.assertEqual(space.STAGING_ALLOWANCE, budget.remaining)
                size.assert_called_once()

    def test_large_member_floor_exact_then_one_byte_short(self):
        with patch.object(space, '_WINDOWS', True), patch.object(space, '_cluster_size', return_value=4096), \
             patch.object(space, '_available') as free:
            budget = space.ExpansionSpace(self.base)
            budget.remaining += 2*budget.interval
            after = budget.remaining-budget.interval
            free.side_effect = [budget.remaining, after-1]
            budget.check()
            budget.before_file(2*budget.interval)
            with self.assertRaisesRegex(space.SpaceError, 'package-space-unavailable') as caught:
                for _ in range(8):
                    budget.progress(1024**2)
            self.assertEqual(2, free.call_count)
            self.assertEqual(after, caught.exception.diagnostic['required_bytes'])
            self.assertEqual(after-1, caught.exception.diagnostic['available_bytes'])
            self.assertEqual('slot-expand',caught.exception.diagnostic['phase'])
            for lang, expected in [('ko','남은 압축 해제'),('en','remaining extraction')]:
                with patch('colvia.ui_language.ui_language',return_value=lang):
                    msg=space_message(caught.exception,'check')
                self.assertIn(expected,msg)
                self.assertNotIn(str(self.base),msg)

    def test_before_large_member_rechecks_after_small_files(self):
        with patch.object(space, '_WINDOWS', True), patch.object(space, '_cluster_size', return_value=4096), \
             patch.object(space, '_available', side_effect=[10**9, OSError('query error')]):
            budget = space.ExpansionSpace(self.base)
            budget.remaining += 4096 + budget.interval
            budget.check()
            budget.progress(2)
            budget.finish_file(2)
            with self.assertRaisesRegex(space.SpaceError,'update-space-query-unavailable'):
                budget.before_file(budget.interval)

    def test_unknown_geometry_does_not_start_slot(self):
        with patch.object(space, '_WINDOWS', True), patch.object(space, '_cluster_size', side_effect=OSError()):
            with self.assertRaisesRegex(space.SpaceError,'update-space-query-unavailable'):
                self.updater.prepare(operation='unknown',target='release.zip')
        self.assertFalse((self.manager.root/'slots/unknown').exists())

    def test_hard_failure_and_nonspace_errors(self):
        with patch.object(space, '_WINDOWS', True), patch.object(space, '_cluster_size', return_value=4096), \
             patch.object(space, '_available', return_value=0):
            budget = space.ExpansionSpace(self.base)
            with self.assertRaisesRegex(space.SpaceError,'update-disk-full') as caught:
                with space.write_space(self.base,'slot-expand',expansion=budget):
                    raise OSError(errno.ENOSPC,'out')
            self.assertEqual(0,caught.exception.diagnostic['available_bytes'])
            with self.assertRaises(PermissionError):
                with space.write_space(self.base,'slot-expand',expansion=budget):
                    raise PermissionError()

    def test_caller_quota_not_total_free_and_cluster_query(self):
        import ctypes
        from unittest.mock import Mock
        def quota(path, available, total, free):
            self.assertIsNone(free)
            available._obj.value = 123
            return 1
        def geometry(path, count, sector, unused, total):
            self.assertTrue(path.endswith(chr(92)))
            count._obj.value = 8
            sector._obj.value = 512
            return 1
        kernel = Mock()
        kernel.GetDiskFreeSpaceExW.side_effect = quota
        kernel.GetDiskFreeSpaceW.side_effect = geometry
        with patch.object(space, '_WINDOWS', True), patch.object(space,'_volume',return_value='Z:'), \
             patch.object(ctypes,'WinDLL',return_value=kernel,create=True):
            self.assertEqual(4096,space._cluster_size(self.base))
            self.assertEqual(123,space._available(self.base))
            with self.assertRaisesRegex(space.SpaceError,'update-space-insufficient'):
                space.require_space(self.base,124,'target-download')

    def test_recheck_inside_member_stops_stream_and_preserves_selection(self):
        before = self.manager.selection()[0]
        with patch.object(space, '_WINDOWS', True), patch.object(space, '_cluster_size', return_value=4096), \
             patch.object(space.ExpansionSpace,'interval',8), \
             patch.object(space,'_available',side_effect=[10**9,1]):
            with self.assertRaisesRegex(space.SpaceError,'package-space-unavailable'):
                self.updater.prepare(operation='changed',target='release.zip')
        self.assertEqual(before,self.manager.selection()[0])
        self.assertFalse((self.home.root/'operations/changed/release.json').exists())
        self.assertFalse((self.manager.root/'slots/changed/manager.py').exists())

    def test_localized_quota_and_shortage_keep_action_and_activation_status(self):
        from colvia.presentation import failure
        os_error = OSError('private text')
        os_error.winerror = 1295
        with self.assertRaisesRegex(space.SpaceError, 'update-disk-full') as caught:
            with space.write_space(self.base,'slot-expand'):
                raise os_error
        short = space.SpaceError('package-space-unavailable',self.base,'slot-expand',required=100,available=99)
        for lang, quota, advice, status in [('ko','한도','공간을 확보','전환하지 않았습니다'),
                                             ('en','quota','Free up space','did not activate')]:
            with patch('colvia.ui_language.ui_preference',return_value=lang):
                for error, reason in [(caught.exception,quota),(short,advice)]:
                    msg = space_message(error,failure(error.code))
                    self.assertIn(reason,msg)
                    self.assertIn(status,msg)
                    self.assertNotIn('private text',msg)
                    self.assertNotIn(str(self.base),msg)
