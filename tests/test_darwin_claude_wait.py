"""Approved Claude waits over real local pipes, with a synthetic provider."""
from contextlib import redirect_stderr
from io import StringIO
import json
import os
import signal
import subprocess
import sys
from threading import Thread
import time
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from colvia.codec import RecordError
from colvia.platforms.darwin_claude_installed import DarwinClaudeChannel, _observe_sigterm
from colvia.platforms.darwin_claude_startup import ClaudeJsonLines
from colvia.scoped_git_interruption import claude_diagnostics


@unittest.skipUnless(sys.platform == 'darwin', 'Darwin process and pipe behavior')
class DarwinClaudeWaitTests(unittest.TestCase):
    def open_channel(self, child, *, json_lines=None):
        process = subprocess.Popen(
            [sys.executable, '-I', '-B', '-c', child], start_new_session=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )

        def close():
            try:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)
            finally:
                for stream in (process.stdin, process.stdout, process.stderr):
                    stream.close()

        self.addCleanup(close)
        channel = DarwinClaudeChannel(process, deadline=time.monotonic() + 5,json_lines=json_lines)
        self.addCleanup(channel.close)
        return channel

    def test_silent_turn_can_finish_after_five_minutes_thirty_minutes_and_hours(self):
        channel = self.open_channel(
            'import sys; sys.stdin.buffer.readline(); print("{\\"id\\":1}", flush=True)'
        )
        observe = Mock()
        now = [time.monotonic()]
        output = StringIO()
        with (patch('colvia.platforms.darwin_claude_installed.monotonic', lambda: now[0]),
              patch('colvia.platforms.provider_wait.ui_text', side_effect=lambda _ko, en: en),
              redirect_stderr(output)):
            channel.begin_model_turn(observe=observe)
            started = now[0]
            for elapsed in (301, 1801, 4 * 3600, 8 * 3600):
                now[0] = started + elapsed
                channel.check()
                self.assertIsNone(channel.process.poll())
                self.assertEqual(channel.deadline, float('inf'))
            channel.write_tool_response(b'complete\n', channel.deadline)
            self.assertEqual(channel.read(channel.deadline), {'id': 1})
            channel.complete(time.monotonic() + 3)
        observe.assert_called()
        self.assertEqual(len(output.getvalue().splitlines()), 3)
        self.assertIn('last verified activity', output.getvalue())
        self.assertIn('keep waiting or cancel', output.getvalue())

    def test_information_frames_across_real_pipes_are_not_progress_or_terminal(self):
        session=str(uuid4())
        notice=dict(type='system',subtype='some_future_notice',session_id=session,uuid=str(uuid4()))
        status=dict(type='system',subtype='status',session_id=session,uuid=str(uuid4()),
                    status='requesting',newField=25)
        expected=['system.some_future_notice','system.status.newField']
        def child(frames):
            return 'import sys; sys.stdout.write('+repr(''.join(json.dumps(f)+'\n' for f in frames))+'); sys.stdout.flush()'
        lines=ClaudeJsonLines(rate_limit_session=session,allow_information_extensions=True)
        valid=self.open_channel(child([notice,status,{'id':1}]),json_lines=lines)
        with patch.object(valid,'record_progress',wraps=valid.record_progress) as progress:
            valid.begin_model_turn(observe=lambda:None)
            self.assertEqual(valid.read(valid.deadline),{'id':1})
            valid.complete(time.monotonic()+3)
            progress.assert_not_called()
        self.assertEqual(valid.process.poll(),0)
        self.assertEqual(claude_diagnostics({'claude_notice_names':lines.notice_names()}),
                         {'claude_notice_names':expected})
        silent=self.open_channel(child([notice]),json_lines=ClaudeJsonLines(
            rate_limit_session=session,allow_information_extensions=True))
        silent.begin_model_turn(observe=lambda:None)
        with self.assertRaisesRegex(RecordError,'protocol_eof'):
            silent.read(silent.deadline)
        unsafe=dict(notice,subtype='permission_notice')
        extra=self.open_channel(child([{'id':1},unsafe]),json_lines=ClaudeJsonLines(
            rate_limit_session=session,allow_information_extensions=True))
        extra.begin_model_turn(observe=lambda:None)
        # Pipe reads may combine the terminal and the forbidden frame.
        with self.assertRaisesRegex(RecordError, 'scoped-git-claude-startup-unproven'):
            self.assertEqual(extra.read(extra.deadline),{'id':1})
            extra.complete(time.monotonic()+3)

    def test_startup_is_still_bounded(self):
        channel = self.open_channel('import time; time.sleep(6)')
        with self.assertRaisesRegex(RecordError, 'deadline'):
            channel.read(time.monotonic() + .025)

    def test_a_closed_pipe_without_a_terminal_is_a_communication_failure(self):
        channel = self.open_channel('import os,time; os.close(1); time.sleep(6)')
        channel.begin_model_turn(observe=lambda: None)
        with self.assertRaisesRegex(RecordError, 'protocol_eof'):
            channel.read(channel.deadline)
        self.assertIsNone(channel.process.poll())

    def test_an_abnormal_provider_exit_is_distinct_from_transport_eof(self):
        channel = self.open_channel('raise SystemExit(4)')
        channel.begin_model_turn(observe=lambda: None)
        channel.process.wait(timeout=3)
        with self.assertRaisesRegex(RecordError, 'protocol_provider_exit'):
            channel.read(channel.deadline)

    def test_a_descendant_holding_the_pipe_after_root_exit_has_a_separate_budget(self):
        channel = self.open_channel(
            'import os,time; pid=os.fork(); time.sleep(.5) if pid == 0 else os._exit(0)'
        )
        now = [time.monotonic()]
        with patch('colvia.platforms.darwin_claude_installed.monotonic', lambda: now[0]):
            channel.begin_model_turn(observe=lambda: None)
            channel.process.wait(timeout=3)
            channel.check()  # The confirmed root exit starts the separate budget.
            self.assertFalse(channel.output_eof)
            now[0] += 6
            with self.assertRaisesRegex(RecordError, 'protocol_shutdown_incomplete'):
                channel.read(channel.deadline)

    def test_an_individual_reply_write_cannot_wait_forever(self):
        channel = self.open_channel('import time; time.sleep(6)')
        channel.begin_model_turn(observe=lambda: None)
        for _ in range(64):
            try:
                os.write(channel.process.stdin.fileno(), b'x' * 16384)
            except BlockingIOError:
                break
        else:
            self.fail('Fixture pipe did not fill')
        with patch('colvia.platforms.darwin_claude_installed._TOOL_RESPONSE_SECONDS', .03):
            with self.assertRaisesRegex(RecordError, 'protocol_write_timeout'):
                channel.write_tool_response(b'reply', channel.deadline)

    def test_signal_bridge_leaves_worker_threads_alone_and_restores_main_handler(self):
        prior = signal.getsignal(signal.SIGTERM)
        observed = []

        def run():
            with _observe_sigterm() as check:
                check()
                observed.append(signal.getsignal(signal.SIGTERM))

        worker = Thread(target=run)
        worker.start()
        worker.join(timeout=3)
        self.assertEqual(observed, [prior])
        with _observe_sigterm() as check:
            self.assertIsNot(signal.getsignal(signal.SIGTERM), prior)
            os.kill(os.getpid(), signal.SIGTERM)
            with self.assertRaisesRegex(RecordError, 'scoped-git-claude-cancelled'):
                check()
        self.assertIs(signal.getsignal(signal.SIGTERM), prior)

    def test_a_bad_frame_and_observation_cancel_are_still_refused(self):
        bad = self.open_channel('print("wrong-frame", flush=True)')
        bad.begin_model_turn(observe=lambda: None)
        with self.assertRaisesRegex(RecordError, 'protocol_refused'):
            bad.read(bad.deadline)
        cancelled = self.open_channel('import time; time.sleep(6)')
        cancel = Mock(side_effect=KeyboardInterrupt)
        cancelled.begin_model_turn(observe=cancel)
        with self.assertRaises(KeyboardInterrupt):
            cancelled.read(cancelled.deadline)
        cancel.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
