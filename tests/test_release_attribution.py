"""Synthetic release files only. Never launch a runtime or install an application."""
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from colvia.codec import RecordError, canonical_bytes, decode_canonical
from colvia.platforms.posix import ObservationBudget, snapshot
from colvia.updates import local_removal, uninstall
from colvia.updates.package import stage_archive
from colvia.updates.slots import RuntimeSlots, pointer
import test_foundation_bundle as fixtures


class AttributionTests(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.BundleTests()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.addCleanup(self.case.tearDown)

    def test_only_the_regular_source_notice_can_be_packaged(self):
        args = self.case.kw
        for key in ('licenses', 'guides'):
            supplied = dict(args[key], NOTICE=self.case.notice)
            with self.subTest(source=key), self.assertRaisesRegex(RecordError, 'bundle-path-collision'):
                fixtures.bundle.assemble(**dict(args, **{key: supplied}))
        source = self.case.root / 'incomplete'
        source.mkdir()
        notice = source / 'NOTICE'
        args = dict(args, source=source)
        with self.assertRaisesRegex(RecordError, 'bundle-notices-required'):
            fixtures.bundle.assemble(**args)
        notice.symlink_to(self.case.notice)
        with self.assertRaisesRegex(RecordError, 'bundle-input-symlink'):
            fixtures.bundle.assemble(**args)
        notice.unlink()
        notice.touch()
        with self.assertRaisesRegex(RecordError, 'bundle-notice-invalid'):
            fixtures.bundle.assemble(**args)
        notice.write_bytes(b'Executable fixture')
        notice.chmod(0o755)
        with self.assertRaisesRegex(RecordError, 'bundle-notice-invalid'):
            fixtures.bundle.assemble(**args)
        self.assertFalse(args['output'].exists())

    def test_macos_arm64(self):
        self.check_transition('macos', 'arm64')

    def test_windows_arm64(self):
        self.check_transition('windows', 'arm64')

    def test_windows_x64(self):
        self.check_transition('windows', 'x64')

    def check_transition(self, system, arch):
        case = self.case
        expected = (case.kw['source'] / 'NOTICE').read_bytes()
        self.assertTrue(expected.strip())
        platform = dict(os_name=system, architecture=arch)
        args = dict(case.kw, release='0.7.2', sequence=2, **platform)
        args['python_entry'] = 'python.exe' if system == 'windows' else 'bin/python3.14'
        runtime = case.runtime / args['python_entry']
        runtime.parent.mkdir(exist_ok=True)
        (case.runtime / 'python').rename(runtime)
        if system == 'windows':
            args.update(native_entry=case.windows_launcher(arch), windows_notice_entry=case.windows_receiver(arch))
        result = fixtures.bundle.assemble(**args)
        with ZipFile(args['output']) as archive:
            self.assertEqual(archive.namelist().count('NOTICE'), 1)
            self.assertEqual(archive.read('NOTICE'), expected)
            self.assertEqual(archive.read('LICENSE'), case.notice.read_bytes())
            self.assertIn(case.notice.read_bytes().strip(), archive.read('THIRD_PARTY_NOTICES.md'))
            doc = decode_canonical(archive.read('manifest.json'))
            entries = [row for row in doc['inventory'] if row['path'] == 'NOTICE']
            self.assertEqual(entries, [dict(kind='regular', path='NOTICE', size=len(expected),
                                            mode='100644', sha256=sha256(expected).hexdigest())])

        slots = RuntimeSlots.create(case.root / 'runtime-slots', **platform)
        target = dict(length=result['length'], sha256=result['sha256'], custom={'colvia': dict(
            version=1, channel='preview', os=system, architecture=arch, release='0.7.2',
            sequence=2, manifest_sha256=result['manifest_sha256'])})
        current = pointer(stage_archive(args['output'], root=slots.root, slot='current',
                                        target=target, channel='preview', **platform))
        directory = slots.root / 'slots' / 'current'
        notice = directory / 'NOTICE'
        self.assertEqual(notice.read_bytes(), expected)

        def neighbor(name, release, sequence):
            folder = slots.root / 'slots' / name
            folder.mkdir()
            for member in ('python', 'manager.py', 'product.py'):
                (folder / member).write_bytes(b'inert')
            (folder / 'python').chmod(0o700)
            items = list(snapshot(folder, ObservationBudget(100, 10000)).entries)
            raw = canonical_bytes(dict(doc, release=release, sequence=sequence, features=[],
                                       python='python', inventory=items))
            (folder / 'manifest.json').write_bytes(raw)
            return dict(slot=name, manifest_sha256=sha256(raw).hexdigest())

        previous = neighbor('previous', '0.7.1', 1)
        slots.initialize(previous)
        before = slots.selection()[0]
        notice.unlink()
        with self.assertRaisesRegex(RecordError, 'slot-inventory-mismatch'):
            slots.activate(current, expected_selection=before, read_requirements=[])
        self.assertEqual(slots.selection()[0], before)
        notice.write_bytes(expected)
        active = slots.activate(current, expected_selection=before, read_requirements=[])
        self.assertEqual(active['recovery'], previous)
        self.assertEqual(slots.recovery_launch(read_requirements=[])[-1], '--repair')

        # Select the transition as the recovery copy after the next update.
        later = neighbor('later', '0.7.3', 3)
        slots.activate(later, expected_selection=slots.selection()[0], read_requirements=[])
        before = slots.selection()[0]
        notice.write_bytes(b'?' * len(expected))
        with self.assertRaisesRegex(RecordError, 'slot-inventory-mismatch'):
            slots.activate(current, expected_selection=before, read_requirements=[], recovery=True)
        self.assertEqual(slots.selection()[0], before)
        notice.write_bytes(expected)
        recovered = slots.activate(current, expected_selection=before, read_requirements=[], recovery=True)
        self.assertEqual((recovered['selected'], recovered['high_sequence']), (current, 3))

        home = SimpleNamespace(root=case.root, slots=slots, files=slots.files, **platform)
        source, subset = local_removal._subset(home, current)
        self.assertEqual(source, directory)
        self.assertEqual([r for r in subset['inventory'] if r['path'] == 'NOTICE'], entries)
        with patch.object(uninstall, 'require_default_home', return_value=None):
            removal = uninstall.Uninstall(home)
        node = dict(path=directory.relative_to(case.root).as_posix(), slot=current,
                    snapshot=uninstall.saved_capture(slots.files, directory))
        area = case.root / 'operation'
        self.assertEqual(removal._position(area, node, 0), directory)
        retired = area / 'retired' / '0'
        retired.parent.mkdir(parents=True)
        directory.rename(retired)
        self.assertIsNone(removal._position(area, node, 0))
        (retired / 'NOTICE').write_bytes(b'?' * len(expected))
        with self.assertRaisesRegex(RecordError, 'slot-inventory-mismatch'):
            removal._position(area, node, 0)
