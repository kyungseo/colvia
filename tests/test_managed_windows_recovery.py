"""Model the recorded evidence distinguishing a missing name from an external deletion."""
import unittest

from colvia.codec import RecordError
from colvia.platforms.windows_managed import ManagedWindowsEffects


class GapEvidence:
    recoverable_gap = ManagedWindowsEffects.recoverable_gap

    def __init__(self, copies, markers):
        self.copies = copies
        self.markers = markers
        self.files = self
        self.verified = []

    def copy_path(self, manifest, original):
        return 'backup' if original else 'candidate'

    def inspect(self, path, logical):
        return (object(), 1) if path in self.copies else (None, None)

    def verify_copy(self, manifest, recovery, original):
        path = self.copy_path(manifest, original)
        if self.copies[path] != 'intact':
            raise RecordError('managed-private-copy-changed')
        self.verified.append(path)

    def removal_marker(self, manifest, reverse):
        return 'reverse' if reverse else 'forward'

    def read(self, path):
        if path not in self.markers:
            raise FileNotFoundError(path)
        return self.markers[path]

    def allows_restore(self, restoring):
        return self.recoverable_gap({'items': [{'path': 'approved.txt'}]}, {}, restoring)


class ManagedRemovalEvidenceTests(unittest.TestCase):
    def test_forward_gap_requires_intent_and_both_private_images(self):
        copies = {'backup': 'intact', 'candidate': 'intact'}
        self.assertFalse(GapEvidence(copies, {}).allows_restore(False))
        state = GapEvidence(copies, {'forward': b'1'})
        self.assertTrue(state.allows_restore(False))
        self.assertEqual(state.verified, ['backup', 'candidate'])

    def test_deleted_after_publication_has_no_restore_offer(self):
        state = GapEvidence({'backup': 'intact'}, {'forward': b'1'})
        self.assertFalse(state.allows_restore(False))
        self.assertFalse(state.allows_restore(True))

    def test_reverse_gap_requires_its_own_removal_intent(self):
        state = GapEvidence({'backup': 'intact'}, {'forward': b'1', 'reverse': b'1'})
        self.assertTrue(state.allows_restore(True))
        self.assertFalse(state.allows_restore(False))

    def test_deleted_after_restoration_preserves_vacancy(self):
        state = GapEvidence({}, {'forward': b'1', 'reverse': b'1'})
        self.assertFalse(state.allows_restore(True))

    def test_changed_record_or_copy_gives_no_permission_to_restore(self):
        state = GapEvidence({'backup': 'intact', 'candidate': 'intact'}, {'forward': b'?'})
        with self.assertRaises(RecordError):
            state.allows_restore(False)
        state.copies['backup'] = 'different'
        with self.assertRaises(RecordError):
            state.allows_restore(True)

class PermissionIntentTests(unittest.TestCase):
    """A failed or interrupted permission call cannot authorize a second grant."""

    def test_permission_attempt_is_durable_before_setter_and_is_never_replayed(self):
        from pathlib import Path
        from unittest.mock import Mock
        source = Path('stage') / 'reviewed'
        effects = ManagedWindowsEffects.__new__(ManagedWindowsEffects)
        effects.files = Mock()
        effects.api = Mock()
        effects.copy_path = Mock(return_value=source)
        prepared = effects.permission_marker(source, 'prepared')
        attempted = effects.permission_marker(source, 'attempt')
        markers = {prepared: b'private-descriptor-fingerprint'}
        def create(path, value):
            self.assertNotIn(path, markers)
            markers[path] = value
        effects.files.create.side_effect = create
        effects.files.exists.side_effect = markers.__contains__
        effects.files.read.side_effect = markers.__getitem__
        def interrupt(*args):
            self.assertEqual(markers[attempted], b'1')
            raise InterruptedError()
        effects.apply_descriptor = Mock(side_effect=interrupt)
        recovery = {'descriptor': 'original', 'backup': [1, 'backup', 2]}
        expected = {'security': 'original-fingerprint'}
        with self.assertRaises(InterruptedError):
            effects.finish_permissions(12, source, recovery, expected)
        manifest = {'items': [{'path': 'approved.txt', 'post': {}, 'post_native': [1, 'post', 2]}]}
        with self.assertRaisesRegex(RecordError, 'managed-permission-outcome-unknown'):
            effects.resume_permissions(manifest, recovery, expected, False)
        self.assertEqual(effects.apply_descriptor.call_count, 1)
