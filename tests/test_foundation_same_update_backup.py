"""Same Windows operation and independently verified recovery files."""
from contextlib import ExitStack, closing
from io import BytesIO
import json
import os
from random import Random
import unittest
from unittest.mock import patch

from colvia.bodies import ingest_body
from colvia.codec import canonical_bytes, decode_canonical
from colvia.platforms.owned_install_files import _info
from colvia.updates.release import inspect_release
from colvia.windows_backup import export_backup
import test_foundation_release_cleanup as fixtures
from test_foundation_windows_backup import DestinationDouble


class IdentityDestination(DestinationDouble):
    def stamp(self, name):
        stamp = super().stamp(name)
        return dict(stamp, identity=tuple(_info(self.files, self.parent/name)['identity']))


class SameUpdateBackupTests(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.ReleaseCleanupTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.home = self.case.home
        self.authority = self.case.fixture.authority
        self.exports = []

    def write_body(self, size=8192):
        raw = Random(size).randbytes(size)
        with closing(self.authority.store()) as store:
            old = store.head('test-large-body')
            store.begin_import('test-body-import','fixture')
            ref, body = ingest_body(BytesIO(raw),store,'test-body-import')
            store.commit_heads(operation='test-add-body',expected={'test-large-body':old},
                               changes={'test-large-body':ref},objects=[(ref,body)],
                               import_id='test-body-import',validate=lambda _:None)

    def windows_ports(self):
        stack = ExitStack()
        stack.enter_context(patch.object(self.home, 'os_name', 'windows'))
        stack.enter_context(patch('colvia.updates.release.NativeEntryUpdate'))
        stack.enter_context(patch('colvia.updates.release.MacNoticeFiles'))

        def native(*args, **kwargs):
            self.exports.append(kwargs['destination'])
            return export_backup(*args, port=IdentityDestination, **kwargs)

        stack.enter_context(patch('colvia.management.export_backup', side_effect=native))
        return stack

    def interrupt(self):
        # The archive is verified with a POSIX file port before activating via
        # the Windows backup protocol and synthetic native-port double.
        self.case.update(4, 'same', apply=False)
        self.release, self.receipt, self.trust = self.case.release['same']

        def stop(phase):
            if phase=='backed-up':
                raise InterruptedError(phase)

        with self.windows_ports(), self.assertRaises(InterruptedError):
            self.release.apply(operation='same', receipt=self.receipt, checkpoint=stop)
        self.original, = self.exports
        self.before = self.original.read_bytes()
        self.preparation = self.home.root/'operations/same-activate/prepared.json'
        self.receipt_path = self.authority.root/'last-export.json'
        self.old_receipt = self.receipt_path.read_bytes()
        self.old_root = self.home.requirements()[2]

    def resume(self):
        with self.windows_ports():
            result = self.release.resume(operation='same',receipt=self.receipt)
        self.assertEqual('updated', result['state'])
        self.assertEqual(1, self.trust.downloads)
        self.assertEqual('updated', inspect_release(self.home,'same')['state'])
        return result

    def test_exact_same_operation_keeps_one_independent_backup_and_original_receipt(self):
        self.write_body(12*1024**2)
        self.interrupt()
        self.resume()
        self.assertEqual([self.original], self.exports)
        self.assertEqual(self.before, self.original.read_bytes())
        self.assertEqual(self.old_receipt,self.receipt_path.read_bytes())
        self.assertEqual(self.old_root, self.home.requirements()[2])
        self.assertTrue(self.preparation.with_name('completed.json').exists())
        self.assertFalse(list(self.preparation.parent.parent.glob('same-resume-*')))
        if os.environ.get('COLVIA_SYNTHETIC_BACKUP_SIZE') == '1':
            print(json.dumps({'large_body_bytes':12*1024**2,'one_export_bytes':len(self.before),
                              'two_exact_exports_bytes':2*len(self.before),
                              'same_resume_recovered_bytes':len(self.before)}))

    def test_exact_bytes_at_a_replaced_file_identity_require_fresh_backup(self):
        self.interrupt()
        replacement = self.original.with_suffix('.replacement')
        replacement.write_bytes(self.before)
        os.replace(replacement, self.original)
        self.resume()
        self.assertEqual(2,len(self.exports))
        self.assertEqual(self.before,self.original.read_bytes())
        self.assertEqual(self.before,self.exports[-1].read_bytes())

    def test_moved_backup_requires_fresh_backup_and_preserves_the_moved_bytes(self):
        self.interrupt()
        moved = self.original.with_suffix('.moved')
        self.original.rename(moved)
        self.resume()
        self.assertEqual(2,len(self.exports))
        self.assertEqual(self.before,moved.read_bytes())
        self.assertEqual(self.before,self.exports[-1].read_bytes())

    def test_damaged_export_requires_fresh_backup_and_preserves_the_old_path(self):
        self.interrupt()
        changed = b'x'+self.before[1:]
        self.original.write_bytes(changed)
        self.resume()
        self.assertEqual(2,len(self.exports))
        self.assertEqual(changed,self.original.read_bytes())
        self.assertEqual(self.before,self.exports[-1].read_bytes())

    def test_older_preparation_without_identity_requires_fresh_backup(self):
        self.interrupt()
        initial = self.preparation.read_bytes()
        value = decode_canonical(initial)
        value['backups'][0].pop('file_stamp_sha256')
        self.home.files.replace(self.preparation, canonical_bytes(value), initial)
        self.resume()
        self.assertEqual(2,len(self.exports))
        self.assertEqual(self.before,self.exports[-1].read_bytes())

    def test_byte_identical_rewrite_requires_fresh_backup(self):
        self.interrupt()
        self.original.write_bytes(self.before)
        self.resume()
        self.assertEqual(2,len(self.exports))
        self.assertEqual(self.before,self.original.read_bytes())
        self.assertEqual(self.before,self.exports[-1].read_bytes())

    def test_a_different_update_keeps_its_own_independent_backup(self):
        self.interrupt()
        self.resume()
        self.case.update(5, 'distinct-update', apply=False)
        release, receipt, _ = self.case.release['distinct-update']
        with self.windows_ports():
            release.apply(operation='distinct-update', receipt=receipt)
        self.assertEqual(2,len(self.exports))
        self.assertNotEqual(self.original,self.exports[-1])
        self.assertEqual(self.before,self.original.read_bytes())
        self.assertEqual(self.before,self.exports[-1].read_bytes())

    def test_changed_live_root_requires_its_own_fresh_backup(self):
        self.interrupt()
        self.write_body()
        self.assertNotEqual(self.old_root,self.home.requirements()[2])
        self.resume()
        self.assertEqual(2,len(self.exports))
        self.assertEqual(self.before,self.original.read_bytes())
        self.assertNotEqual(self.before,self.exports[-1].read_bytes())
