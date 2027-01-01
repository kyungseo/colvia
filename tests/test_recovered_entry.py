"""Inert APFS lifecycle with no launch, registration, signing, network or removal."""
from contextlib import closing
from hashlib import sha256
import plistlib
from unittest import TestCase, mock

from colvia.codec import RecordError, canonical_bytes, decode_canonical
from colvia.updates.notice_app import PARTS, PREFIX
from colvia.updates.release import ReleaseUpdate
from colvia.updates.release_targets import install_path
from colvia.updates.repair import RecoveryManager
from colvia.work import work_key
import test_foundation_uninstall as fixtures
from test_foundation_release_update import DownloadDouble


def digest(body):
    return sha256(body).hexdigest()


class RecoveredEntryTests(TestCase):
    class _Bridge(fixtures.UninstallTests):
        def archive(self):
            m = self.manifest
            if m['sequence'] == 1:
                self.config['target'] = 'colvia-macos-arm64.zip'
                self.content['installation.json'] = canonical_bytes(self.config)
                m.update(release=self.initial, python_version='3.14.10')
                for part in PARTS:
                    self.content[PREFIX+part] = b'inert ' + part.encode()
                self.content[PREFIX+'Contents/Info.plist'] = plistlib.dumps(dict(
                    CFBundleIdentifier='org.colvia.work.notice', CFBundleExecutable='ColviaWork',
                    CFBundlePackageType='APPL', CFBundleVersion='1'))
            m['inventory'] = [dict(path=p, kind='regular', size=len(b), sha256=digest(b),
                                   mode='100755' if p.startswith('bin/') or p.endswith('/MacOS/ColviaWork') else '100644')
                              for p, b in sorted(self.content.items()) if p != 'manifest.json']
            archive, target = super().archive()
            target['custom']['colvia'].update(release=m['release'], sequence=m['sequence'])
            return archive, target

    def prepare(self, upgrade):
        case = self.fixture = self._Bridge()
        case.initial = '0.7.1' if upgrade else '0.7.2'
        case.setUp()
        self.addCleanup(case.tearDown)
        self.addCleanup(case.doCleanups)
        self.h = case.home
        self.root = self.h.root
        self.ops = self.root/'operations'
        self.removal = case.removal
        if upgrade:
            case.manifest.update(sequence=2, release='0.7.2')
            self.update('bridge')
        self.before = self.h.slots.selection()[1]['selected']
        self.preview()

    def update(self, name):
        case = self.fixture
        archive, target = case.archive()
        target['versions'] = case.versions
        updater = ReleaseUpdate(self.h, DownloadDouble(archive, target), channel='preview')
        path = install_path(case.config['target'], case.manifest['release'])
        ready = updater.prepare(operation=name, target=path)
        updater.apply(operation=name, receipt=ready['receipt'])

    def recover(self, *, change=True, notice=False, upgrade=False):
        self.prepare(upgrade)
        case = self.fixture
        m = case.manifest
        if change:
            case.content[case.config['native_entry']] = b'inert higher launcher'
        if notice:
            case.content[PREFIX+'Contents/Resources/Colvia.icns'] = b'changed receiver'
        case.content['bin/python'] = b'inert newer interpreter'
        m['features'].append('qualified-python-v1:macos:arm64:3.14.11:' + digest(case.content['bin/python']))
        m.update(release='0.7.3', sequence=3 if upgrade else 2, python_version='3.14.11')
        self.update('higher')
        previous = self.h.slots.verify(self.before)
        with mock.patch('colvia.updates.repair.process_runtime',
                        return_value=(previous.python, '3.14.10', m['sqlite_version'])):
            recovery = RecoveryManager(self.root, pointer=self.before)
            recovery.apply(operation='recover', receipt=recovery.preview()['receipt'])
        state = self.h.slots.selection()[1]
        self.assertEqual((state['selected'], state['high_sequence'], state['recovery']), (self.before, m['sequence'], None))

    def preview(self):
        result = self.removal.preview('probe')
        self.assertEqual(result['state'], 'uninstall-preview')
        self.assertFalse((self.ops/'probe').exists())
        self.assertFalse((self.root/'uninstall.json').exists())
        return result['receipt']

    def rejected(self):
        with self.assertRaises((RecordError, FileNotFoundError)):
            self.preview()
        self.assertFalse((self.ops/'probe').exists())
        self.assertFalse((self.root/'uninstall.json').exists())

    def test_two_aliases_with_same_receiver_and_complete_history(self):
        self.recover()
        selected = self.h.slots.selection()[0]
        receipt = self.preview()
        self.assertEqual(receipt, self.preview())
        self.assertEqual(selected, self.h.slots.selection()[0])
        with closing(self.fixture.authority.store(readonly=True)) as store:
            self.assertEqual(store.head(work_key('report')), self.fixture.work_before)
            self.assertEqual(store.root().ref, self.fixture.root_before)
        higher = self.h.slots.root/'slots/higher'
        self.assertTrue(higher.is_dir())
        self.assertNotIn('runtime/slots/higher', self.removal.preview('probe')['remove'])

    def test_resume_after_aliases_rechecks_evidence_and_preserves_undo(self):
        self.recover(upgrade=True)
        receipt = self.preview()
        def stop(phase):
            if phase == 'uninstall-after-move' and not (self.root/'entry.json').exists():
                raise InterruptedError('descriptor held')
        with self.assertRaisesRegex(InterruptedError, 'descriptor held'):
            self.removal.apply('probe', receipt, checkpoint=stop)
        area = self.ops/'probe'
        held = set((area/'retired').iterdir())
        self.assertTrue(held)
        for name in ('higher/release.json', 'higher-activate/completed.json', 'recover/completed.json',
                     'higher-entry/completed.json', 'higher-entry/prepared.json',
                     'higher-entry/effects/higher/000000.original'):
            path = self.ops/name
            raw = path.read_bytes()
            try:
                path.write_bytes(raw + b'x')
                with self.assertRaises(RecordError, msg=name):
                    self.removal.apply('probe', receipt, resume=True)
                self.assertEqual(held, set((area/'retired').iterdir()))
                self.assertFalse((area/'uninstall-complete.json').exists())
            finally:
                path.write_bytes(raw)
        path = self.ops/'recover/completed.json'
        path.write_bytes(path.read_bytes() + b'x')
        self.assertEqual(self.removal.restore('probe', receipt)['state'], 'removal-restored')
        self.assertEqual(self.h.slots.selection()[1]['selected'], self.before)
        self.assertEqual((self.root/'bin/colvia').read_bytes(), self.fixture.content['bin/colvia'])

    def test_initial_completion_high_sequence_must_match_at_preview_apply_and_resume(self):
        self.recover()
        receipt = self.preview()
        file = self.ops/'first/completed.json'
        original = file.read_bytes()
        value = decode_canonical(original)
        self.assertEqual(value['selection']['high_sequence'], 1)
        value['selection']['high_sequence'] = 2
        changed = canonical_bytes(value)
        file.write_bytes(changed)
        self.rejected()
        with self.assertRaises(RecordError):
            self.removal.apply('probe', receipt)
        area = self.ops/'probe'
        self.assertFalse(area.exists())
        self.assertFalse((self.root/'uninstall.json').exists())

        def pause(phase):
            if phase == 'uninstall-intent':
                raise InterruptedError('intent saved')

        file.write_bytes(original)
        with self.assertRaisesRegex(InterruptedError, 'intent saved'):
            self.removal.apply('probe', receipt, checkpoint=pause)
        file.write_bytes(changed)
        with self.assertRaises(RecordError):
            self.removal.apply('probe', receipt, resume=True)
        self.assertFalse(any((area/'retired').iterdir()))
        self.assertFalse((area/'uninstall-complete.json').exists())
        self.assertEqual(self.removal.restore('probe', receipt)['state'], 'removal-restored')
        self.assertEqual(self.h.slots.selection()[1]['selected'], self.before)

    def test_evidence_drift_stops_moves_and_completion_but_allows_exact_restore(self):
        self.recover(upgrade=True)
        phases = [('uninstall-intent', 0), ('uninstall-before-move', 0),
                  ('uninstall-after-move', 1), ('uninstall-after-move', -1)]
        names = ('higher-entry/completed.json', 'higher-entry/effects/higher/000000.original',
                 'recover/completed.json')
        for i, (phase, moved) in enumerate(phases):
            for j, name in enumerate(names):
                with self.subTest(phase=phase, moved=moved, name=name):
                    self.check_interruption(f'proof-{i}-{j}', phase, moved, self.ops/name)

    def check_interruption(self, operation, phase, moved, evidence):
        preview = self.removal.preview(operation)
        receipt = preview['receipt']
        paths = [self.root/name for name in preview['remove']]
        expected = len(paths) if moved == -1 else moved
        area = self.ops/operation
        retired = area/'retired'
        original = evidence.read_bytes()

        def identities():
            return [(p.stat().st_ino, digest(p.read_bytes()) if p.is_file() else None) for p in paths]

        before = identities()
        changed = False

        def corrupt(point):
            nonlocal changed
            if not changed and point == phase and len(list(retired.iterdir())) == expected:
                evidence.write_bytes(original + b'x')
                changed = True

        try:
            with self.assertRaises(RecordError):
                self.removal.apply(operation, receipt, checkpoint=corrupt)
            self.assertTrue(changed)
            held = {retired/str(index) for index in range(expected)}
            self.assertEqual(set(retired.iterdir()), held)
            self.assertFalse((area/'uninstall-complete.json').exists())
            with self.assertRaises(RecordError):
                self.removal.apply(operation, receipt, resume=True)
            self.assertEqual(set(retired.iterdir()), held)
            self.assertFalse((area/'uninstall-complete.json').exists())
            self.assertEqual(self.removal.restore(operation, receipt)['state'], 'removal-restored')
            self.assertEqual(identities(), before)
            self.assertEqual(self.h.slots.selection()[1]['selected'], self.before)
            self.assertFalse((self.root/'uninstall.json').exists())
            self.assertFalse(any(retired.iterdir()))
        finally:
            evidence.write_bytes(original)

    def test_apply_bounds_full_higher_slot_verification(self):
        self.recover()
        receipt = self.preview()
        slots = self.h.slots
        with mock.patch.object(slots, 'verify', wraps=slots.verify) as verify:
            self.assertEqual(self.removal.apply('probe', receipt)['state'], 'removed')
        higher = [call for call in verify.call_args_list if call.args[0]['slot'] == 'higher']
        self.assertGreater(len(list((self.ops/'probe/retired').iterdir())), 3)
        self.assertGreaterEqual(len(higher), 1)
        self.assertLessEqual(len(higher), 3)

    def test_same_launcher_needs_no_extra_history(self):
        with mock.patch('colvia.updates.recovered_entry.recovered_entry', side_effect=AssertionError):
            self.recover(change=False)
            self.preview()

    def test_changed_receiver_is_not_an_entry_update(self):
        self.recover(notice=True)
        self.rejected()

    def test_same_bytes_recreated_alias_is_not_the_published_file(self):
        self.recover()
        live = self.root/'bin/colvia'
        saved = live.rename(self.fixture.base/'saved')
        live.write_bytes(saved.read_bytes())
        live.chmod(saved.stat().st_mode & 0o777)
        self.rejected()

    def test_missing_or_changed_ownership_evidence(self):
        self.recover()
        receipt = self.preview()
        effect = self.ops/'higher-entry'
        files = [self.ops/name/leaf for name in ('higher-activate', 'recover')
                 for leaf in ('intent.json', 'prepared.json', 'completed.json')]
        files.extend([self.ops/'first/completed.json', self.ops/'higher/release.json', self.ops/'higher/download-intent.json',
                      effect/'prepared.json', effect/'completed.json',
                      effect/'effects/higher/000000.original', effect/'effects/higher/000001.original',
                      next(self.h.slots.root.glob('repair-*.json')), self.h.slots.root/'slots/higher/bin/python',
                      self.h.slots.root/'slots/higher/manifest.json', self.h.slots.root/'slots/higher/bin/colvia',
                      self.root/'bin/colvia', self.root/'bin/colvia-manage', self.root/'entry.json',
                      self.root/'receiver.json', self.root/'bin/ColviaWork.app/Contents/Resources/Colvia.icns'])
        for path in files:
            with self.subTest(path=path.name):
                raw = path.read_bytes()
                try:
                    path.write_bytes(raw+b'x')
                    self.rejected()
                finally:
                    path.write_bytes(raw)
                saved = path.rename(self.fixture.base/'saved')
                try:
                    self.rejected()
                finally:
                    saved.rename(path)
        self.assertEqual(receipt, self.preview())

    def test_preparation_names_and_evidence_are_exact(self):
        self.recover()
        file = self.ops/'higher-entry/prepared.json'
        raw = file.read_bytes()
        for key, invalid in [('evacuated_name', '../000000.original'), ('post_name', 'unrelated'),
                            ('path', 'colvia-manage'), ('pre_native', {}), ('post_native', {})]:
            with self.subTest(key=key):
                value = decode_canonical(raw)
                value['effects']['items'][0][key] = invalid
                try:
                    file.write_bytes(canonical_bytes(value))
                    self.rejected()
                finally:
                    file.write_bytes(raw)
        self.preview()

    def test_wrong_high_and_duplicate_receipts(self):
        self.recover()
        path = self.h.slots.root/'runtime.json'
        raw = path.read_bytes()
        for seq in [1, 3]:
            try:
                path.write_bytes(canonical_bytes(dict(decode_canonical(raw), high_sequence=seq)))
                self.rejected()
            finally:
                path.write_bytes(raw)
        duplicate = self.ops/'higher-entry-00000000000000000000000000000000'
        duplicate.mkdir(mode=0o700)
        self.rejected()

    def test_forged_current_aliases_and_description(self):
        self.recover()
        body = b'different inert launcher'
        for name in ('colvia', 'colvia-manage'):
            (self.root/'bin'/name).write_bytes(body)
        path = self.root/'entry.json'
        path.write_bytes(canonical_bytes(dict(decode_canonical(path.read_bytes()), sha256=digest(body))))
        self.rejected()

    def test_first_upgrade_from_previous_release_then_recovery(self):
        self.recover(upgrade=True)
        self.assertEqual(self.before['slot'], 'bridge')
        self.preview()

    def test_reinstall_still_needs_a_different_staging_slot(self):
        from dataclasses import replace
        from colvia.updates.recovered_reinstall import require_recovered_download
        self.recover()
        plan = decode_canonical((self.ops/'higher/release.json').read_bytes())
        state = self.h.slots.selection()[1]
        high = self.h.slots.verify(plan['target'])
        with self.assertRaisesRegex(RecordError, 'uninstall-reinstall-target-changed'):
            require_recovered_download(self.h, state, plan['download'], high)
        require_recovered_download(self.h, state, plan['download'], replace(high, slot='independent'))
        changed = dict(plan['download'], sha256='a' * 64)
        with self.assertRaisesRegex(RecordError, 'uninstall-reinstall-target-changed'):
            require_recovered_download(self.h, state, changed, replace(high, slot='independent'))

    def test_duplicate_repair_receipt(self):
        self.recover()
        original = next(self.h.slots.root.glob('repair-*.json'))
        self.h.files.create(self.h.slots.root/('repair-' + 64 * 'a' + '.json'), original.read_bytes())
        self.rejected()

    def test_duplicate_entry_completion(self):
        self.recover()
        duplicate = self.ops/'another-entry'
        self.h.files.create_directory(duplicate)
        self.h.files.create(duplicate/'completed.json', (self.ops/'higher-entry/completed.json').read_bytes())
        self.rejected()
