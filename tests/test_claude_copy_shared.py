"""The SDK and copy handlers can load without either platform's launch implementation."""
from pathlib import Path
import subprocess
import sys
import unittest


class SharedClaudeCopyTests(unittest.TestCase):
    def test_import_without_platform_runners(self):
        # Use a fresh interpreter so an earlier Mac test cannot mask a dependency.
        program = """
import sys
sys.path.insert(0, sys.argv[1])
for name in ('posix', 'darwin_scoped_git', 'darwin_claude_pptx_backend', 'windows_scoped_git'):
    sys.modules['colvia.platforms.' + name] = None
from colvia.platforms.claude_copy_tools import CLAUDE_SDK_SERVER, HostTools
from colvia.platforms.darwin_claude_sdk_tools import ClaudeToolChannel
print(CLAUDE_SDK_SERVER, HostTools.__name__, ClaudeToolChannel.__name__)
"""
        root = Path(__file__).resolve().parents[1] / 'src'
        done = subprocess.run([sys.executable, '-IBS', '-c', program, str(root)],
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip(), 'colvia HostTools ClaudeToolChannel')


@unittest.skipUnless(sys.platform != 'win32', 'Synthetic owner fixtures require POSIX file identity')
class EditRetryTests(unittest.TestCase):
    def windows(self):
        from test_windows_claude_copy_sdk import WindowsCopySdkTests

        trial = WindowsCopySdkTests()
        self.addCleanup(trial.doCleanups)
        trial.setUp()
        return trial

    def mac(self):
        from test_darwin_claude_previous_review import MacPreviousReviewTests
        from test_darwin_claude_turn_progress import Transcript

        trial = MacPreviousReviewTests()
        self.addCleanup(trial.doCleanups)
        fixture, host, path = trial.fixture(prior=b'Current text.\n')
        return trial, fixture, host, path, Transcript(host, allow_information_extensions=True)

    def denial(self, value, left):
        self.assertEqual(set(value), {'status', 'message', 'retries_left'})
        self.assertEqual((value['status'], value['retries_left']), ('denied', left))
        for text in ('FORBIDDEN FIXTURE', 'absent', 'Current text', 'Private fixture name'):
            self.assertNotIn(text, value['message'])

    def test_windows_both_refusals_can_be_corrected_after_fresh_permissions(self):
        from test_windows_claude_copy_sdk import INITIAL, RESULT, call, digest, payload, startup, terminal

        trial = self.windows()
        wrong = call(6, 'edit_copy', old_text='absent', markdown='new', before_sha256=digest(INITIAL))
        unsafe = call(7, 'edit_copy', markdown='FORBIDDEN FIXTURE')
        receipt = trial.drive(startup()+trial.prepare+wrong+unsafe+trial.edit+trial.read+[terminal()])
        first, second = (payload(trial.wire.output[i]) for i in (8, 10))
        self.denial(first, 2)
        self.denial(second, 1)
        self.assertEqual(first['message'], second['message'])
        self.assertEqual(receipt['edit_sha256'], digest(RESULT.encode()))
        self.assertEqual(trial.path.read_text(), RESULT)

    def test_previous_success_cannot_finish_windows_after_a_denial_and_reread(self):
        from colvia.codec import RecordError
        from test_windows_claude_copy_sdk import RESULT, call, digest, startup, terminal

        trial = self.windows()
        current = digest(RESULT.encode())
        wrong = call(6, 'edit_copy', old_text='absent', markdown='new', before_sha256=current)
        reread = call(7, 'read_result', sha256=current)
        with self.assertRaises(RecordError):
            trial.drive(startup()+trial.prepare+trial.edit+trial.read+wrong+reread+[terminal()])
        self.assertEqual(trial.path.read_text(), RESULT)

    def test_windows_failed_anchors_do_not_authorize_replayed_edits(self):
        from colvia.codec import RecordError
        from test_windows_claude_copy_sdk import INITIAL, call, digest, startup, terminal

        trial = self.windows()
        wrong = call(6, 'edit_copy', old_text='absent', markdown='new', before_sha256=digest(INITIAL))
        with self.assertRaises(RecordError):
            trial.drive(startup()+trial.prepare+wrong+trial.edit[1:]+trial.read+[terminal()])
        self.assertEqual(trial.path.read_bytes(), INITIAL)

    def test_mac_denials_do_not_advance_progress_and_can_be_corrected(self):
        from test_pseudonym_work_reads import IDS

        trial, fixture, host, path, stream = self.mac()

        def sequence():
            ready = yield from stream.call('prepare_copy', IDS)
            current = ready['before_sha256']
            before = stream.wire.progress
            for left, old, new in ((2, 'absent', 'new'), (1, 'Current', 'FORBIDDEN FIXTURE')):
                denied = yield from stream.call('edit_copy', dict(
                    IDS, old_text=old, markdown=new, before_sha256=current))
                self.denial(denied, left)
                self.assertTrue(host.retry_pending)
                self.assertEqual(stream.wire.progress, before)
                self.assertEqual(path.read_bytes(), b'Current text.\n')
            result = yield from stream.call('edit_copy', dict(
                IDS, old_text='Current', markdown='Updated', before_sha256=current))
            self.assertFalse(host.retry_pending)
            yield from stream.call('read_result', dict(IDS, sha256=result['after_sha256']))

        outcome = stream.finish(sequence())
        receipt, _ = trial.effects(fixture, host, outcome)
        self.assertEqual(receipt['edit_sha256'], host.edited)
        self.assertEqual(path.read_bytes(), b'Updated text.\n')

    def test_mac_must_correct_the_failed_edit_before_finishing(self):
        from colvia.codec import RecordError
        from test_pseudonym_work_reads import IDS

        trial, fixture, host, path, stream = self.mac()

        def sequence():
            yield from stream.call('prepare_copy', IDS)
            result = yield from stream.call('edit_copy', dict(IDS, markdown='Draft'))
            first = result['after_sha256']
            denied = yield from stream.call('edit_copy', dict(
                IDS, old_text='Draft', markdown='FORBIDDEN FIXTURE', before_sha256=first))
            self.denial(denied, 2)
            yield from stream.call('read_result', dict(IDS, sha256=first))

        outcome = stream.finish(sequence())
        with self.assertRaises(RecordError):
            trial.effects(fixture, host, outcome)
        self.assertEqual(path.read_bytes(), b'Draft')

    def test_neither_target_drift_nor_revocation_can_retry(self):
        from colvia.codec import RecordError
        from test_pseudonym_work_reads import IDS

        for case in ('target', 'revoked', 'source'):
            with self.subTest(case=case):
                trial, fixture, host, path, _ = self.mac()
                trial.ready(host)
                self.denial(host.invoke('edit_copy', dict(IDS, markdown='FORBIDDEN FIXTURE')), 2)
                if case == 'target':
                    other = path.with_suffix('.other')
                    fixture.files.create(other, path.read_bytes())
                    other.replace(path)
                elif case == 'source':
                    fixture.document.write_bytes(b'Different source.\n')
                else:
                    fixture.revoked = True
                with self.assertRaises(RecordError):
                    host.invoke('edit_copy', dict(IDS, markdown='Safe'))
                self.assertEqual(path.read_bytes(), b'Current text.\n')

    def test_unknown_safety_and_errors_at_write_time_remain_terminal(self):
        from unittest.mock import Mock, patch
        from colvia.codec import RecordError
        from colvia.platforms.windows_pseudonym_work import ERROR
        from test_pseudonym_work_reads import IDS

        trial, fixture, host, path, _ = self.mac()
        trial.ready(host)
        for check in (Mock(return_value=None), Mock(side_effect=RecordError(ERROR))):
            with patch.object(fixture.driver, 'safe_for_result', check), self.assertRaises(RecordError):
                host.invoke('edit_copy', dict(IDS, markdown='Safe'))
        with patch.object(host.files, 'replace', side_effect=RecordError('scoped-git-pseudonym-anchor')):
            with self.assertRaises(RecordError):
                host.invoke('edit_copy', dict(IDS, markdown='Safe'))
        self.assertEqual(host.edit_retries, 0)
        self.assertFalse(host.retry_pending)
        self.assertEqual(path.read_bytes(), b'Current text.\n')
