"""Synthetic, offline tests of the handoff; no installed account or OS registration."""
import errno
import hashlib
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from colvia.codec import RecordError, canonical_bytes
from colvia.manager_entry import parser, run
from colvia.platforms.posix import snapshot, ObservationBudget
from colvia.updates import local_removal as local
from colvia.updates.lease import RuntimeLease
from colvia.updates.slots import RuntimeSlots, verify_payload
from colvia.updates.space import SpaceError


@unittest.skipUnless(sys.platform == 'darwin', 'POSIX private account and file identity')
class LocalRemovalTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.parent = Path(work.name).resolve()
        self.root = self.parent / 'Colvia'
        self.root.mkdir(mode=0o700)
        self.slots = RuntimeSlots.create(self.root / 'runtime', os_name='macos', architecture='arm64')
        self.files = self.slots.files
        self.source = self.slots.root / 'slots' / 'one'
        self.source.mkdir(mode=0o700)
        for name in ('runtime/bin/python3.14', 'manager.py', 'product.py', 'installation.json',
                     'native/extra.exe', 'lib/colvia/updates/local_removal.py', 'trust/anchor.json'):
            file = self.source / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(name.encode())
            file.chmod(0o700 if name.startswith('runtime/') else 0o600)
        inventory = list(snapshot(self.source, ObservationBudget(100, 10000)).entries)
        raw = canonical_bytes(dict(version=1, release='one', sequence=1, os='macos', architecture='arm64',
                                   python_version='3.14.7', sqlite_version='3.54.0', python='runtime/bin/python3.14',
                                   manager='manager.py', product='product.py', read_capabilities=['foundation-v1'],
                                   write_capabilities=['foundation-v1'], features=['ordinary'], inventory=inventory))
        (self.source / 'manifest.json').write_bytes(raw)
        self.slots.initialize(dict(slot='one', manifest_sha256=hashlib.sha256(raw).hexdigest()))
        self.home = SimpleNamespace(os_name='macos', architecture='arm64', files=self.files,
                                    root=self.root, slots=self.slots)
        self.entry = SimpleNamespace(home=self.home, lease=RuntimeLease(self.slots))
        self.enterContext(patch('colvia.platforms.darwin_notices.standard_root', return_value=self.root))

    def prepare(self, action='purge', operation='demo'):
        return local.prepare(self.entry, action, operation)

    def test_manager_handoff_is_offline_scoped_and_verifiable(self):
        with patch('socket.socket.connect', side_effect=AssertionError('network')):
            for action in local.ACTIONS:
                args = parser(bound=True).parse_args(['--json', 'prepare-local-removal', '--action', action,
                                                       '--operation', 'demo'])
                result = run(args, self.entry)
                binding = result.pop('binding_sha256')
                self.assertEqual(binding, hashlib.sha256(canonical_bytes(result)).hexdigest())
                self.assertEqual((result['action'],result['operation']), (action,'demo'))
                stage = Path(result['stage'])
                self.assertEqual(stage.parent, self.parent)
                self.assertEqual([v.name for v in stage.iterdir()], ['runtime'])
                self.assertNotIn('receipt', result)
                base = stage / 'runtime'
                self.assertFalse((base / 'native').exists())
                self.assertFalse((self.root / 'uninstall.json').exists())
                local.check_handoff(self.root, base, self.files, (action, 'demo', None))
                local.check_local_source(self.home, base, result['manifest_sha256'])
                verify_payload(base, 'bootstrap', result['manifest_sha256'], os_name='macos', architecture='arm64')
                (base / 'manager.py').write_bytes(b'MANAGER.PY')
                with self.assertRaises(RecordError):
                    verify_payload(base, 'bootstrap', result['manifest_sha256'], os_name='macos', architecture='arm64')
                with self.assertRaises(RecordError):
                    local.check_local_source(self.home, base, 'f'*64)

    def test_wrong_home_unrecognized_action_invalid_operation(self):
        for action, operation in [('reinstall', 'demo'), ('purge', '../a'), ('purge', 'A'), ('purge', 'a'*65),
                                  ('uninstall', 'a'*111), ('purge-resume', 'demo')]:
            with self.assertRaises(RecordError):
                self.prepare(action, operation)
        with patch('colvia.platforms.darwin_notices.standard_root', return_value=self.parent):
            with self.assertRaises(RecordError):
                self.prepare()
        self.assertEqual(list(self.parent.iterdir()), [self.root])

    def test_late_source_change_or_alias_rolls_back_owned_copy(self):
        p = self.source / 'trust/anchor.json'
        p.write_bytes(b'X' * p.stat().st_size)
        with self.assertRaises(RecordError):
            self.prepare()
        self.assertEqual(list(self.parent.iterdir()), [self.root])
        p.unlink()
        p.symlink_to(self.source/'manager.py')
        with self.assertRaises((OSError, RecordError)):
            self.prepare()
        self.assertEqual(list(self.parent.iterdir()), [self.root])

    def test_low_space_and_failed_write_leave_no_copy(self):
        with patch('colvia.updates.space._available', return_value=0):
            with self.assertRaises(SpaceError):
                self.prepare()
        from contextlib import contextmanager
        create = self.files.create_stream
        @contextmanager
        def partial(path, **kwargs):
            with create(path, **kwargs) as stream:
                if path.name == 'manager.py':
                    def fail(raw):
                        stream.write(raw[:3])
                        raise OSError(errno.ENOSPC, 'full')
                    yield SimpleNamespace(write=fail, fileno=stream.fileno)
                else:
                    yield stream
        with patch.object(self.files, 'create_stream', partial):
            with self.assertRaises(SpaceError):
                self.prepare()
        self.assertEqual(list(self.parent.iterdir()), [self.root])

    def test_replaced_source_selection_at_release_rolls_back(self):
        with patch.object(self.entry.lease, 'check', side_effect=[None, RecordError('runtime-selection-changed')]):
            with self.assertRaisesRegex(RecordError, 'runtime-selection-changed'):
                self.prepare()
        self.assertEqual(list(self.parent.iterdir()), [self.root])

    def test_unrelated_file_preserved_on_rollback(self):
        def failed():
            path = next(self.parent.glob('Colvia-local-*')) / 'unknown.txt'
            path.write_bytes(b'keep')
            raise RecordError('runtime-selection-changed')
        with patch.object(self.entry.lease, 'check', side_effect=[None, None]) as check:
            check.side_effect = lambda: failed() if check.call_count > 1 else None
            with self.assertRaisesRegex(RecordError, 'local-removal-preparation-retained'):
                self.prepare()
        self.assertEqual(next(self.parent.glob('Colvia-local-*/unknown.txt')).read_bytes(), b'keep')

    def test_in_place_preview_matches_external_engine_without_staging(self):
        import test_complete_removal
        fixture = test_complete_removal.RemovalTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        home = fixture.home
        (home.root/'메모.txt').write_bytes(b'private')
        entry = SimpleNamespace(home=home, lease=RuntimeLease(home.slots))
        with patch('colvia.platforms.darwin_notices.standard_root', return_value=home.root), \
                patch('socket.socket.connect', side_effect=AssertionError('network')), \
                patch.object(local._Preparation, 'write', side_effect=AssertionError('unexpected staging')):
            blocked = local.preview(entry, 'purge-preview', 'test-cleanup')
            self.assertEqual(blocked, fixture.purge.preview())
            self.assertIsNone(blocked['receipt'])
            for action, expected in [('purge-preview', fixture.purge.preview(True)),
                                     ('uninstall-preview', fixture.fixture.removal.preview('test-cleanup'))]:
                args = parser(bound=True).parse_args(['--json', 'preview-local-removal', '--action', action,
                                                       '--operation', 'test-cleanup'] +
                                                      (['--exclude-unavailable'] if action == 'purge-preview' else []))
                result = run(args, entry)
                self.assertTrue(result['receipt'])
                self.assertEqual(result, expected)
                if action == 'purge-preview':
                    self.assertEqual(['메모.txt'], result['unrecorded_items'])
                else:
                    self.assertNotIn('unrecorded_items', result)
                stage = home.root.parent / ('Colvia-local-' + '0'*32)
                stage.mkdir(exist_ok=True, mode=0o700)
                if action == 'purge-preview':
                    self.assertEqual(fixture.purge.preview(True, current_preparation=stage)['receipt'],
                                     result['receipt'])
            with self.assertRaises(RecordError):
                local.preview(entry, 'purge', 'test-cleanup')
            with self.assertRaises(RecordError):
                local.preview(entry, 'uninstall-preview', 'test-cleanup', exclude=True)
            with patch('colvia.manager_entry.update_configuration',
                       return_value=dict(channel='different')):
                with self.assertRaisesRegex(RecordError, 'installation-channel-changed'):
                    local.preview(entry, 'purge-preview', 'test-cleanup')

    def test_detached_stage_requires_original_operation_and_identity(self):
        result = self.prepare()
        path = Path(result['stage']) / 'runtime'
        for action, op in [('purge', 'other'), ('uninstall', 'demo'), ('reinstall', 'demo'),
                           ('uninstall-resume', 'demo')]:
            with self.assertRaises(RecordError):
                local.check_handoff(self.root, path, self.files, (action, op, '0'*64))
        local.check_handoff(self.root, path, self.files, ('purge-resume', 'demo', '1'*64))
        self.root.rename(self.parent / 'moved')
        local.check_handoff(self.root, path, self.files, ('purge-resume', 'demo', '1'*64))
        with self.assertRaises(RecordError):
            local.check_handoff(self.root, path, self.files, ('purge', 'demo', '1'*64))
        self.root.mkdir(mode=0o700)
        with self.assertRaises(RecordError):
            local.check_handoff(self.root, path, self.files, ('purge-resume', 'demo', '1'*64))

    def test_missing_handle_identity_reports_retained_folder(self):
        with patch.object(local, '_identity', side_effect=RecordError('invalid-id')):
            with self.assertRaisesRegex(RecordError, 'local-removal-preparation-retained') as error:
                self.prepare()
        self.assertEqual(next(self.parent.glob('Colvia-local-*')).name, error.exception.preparation)
