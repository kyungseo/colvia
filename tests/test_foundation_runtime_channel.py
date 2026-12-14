"""Real local pipes, synthetic process only: no model or OS sandbox qualification."""
import json,subprocess,sys,time,unittest
from unittest.mock import Mock, patch
from colvia.codec import RecordError
from colvia.platforms.darwin_claude_installed import _refusal_code
from colvia.platforms.darwin_claude_startup import (
    ClaudeJsonLines, STARTUP_ERROR, USAGE_ERROR, USAGE_LIMITED,
)
from colvia.platforms.runtime_channel import RuntimeChannel

class RuntimeChannelTests(unittest.TestCase):
    def process(self,body):
        p=subprocess.Popen([sys.executable,'-I','-B','-c',body],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        def close():
            if p.poll() is None:p.terminate()
            try:p.wait(timeout=3)
            except subprocess.TimeoutExpired:p.kill();p.wait(timeout=3)
            for s in (p.stdin,p.stdout,p.stderr):
                if not s.closed:s.close()
        self.addCleanup(close);return p
    def channel(self,body):
        p=self.process(body);c=RuntimeChannel(p,deadline=time.monotonic()+5);self.addCleanup(c.close);return c
    def test_roundtrip_preserves_split_frames_and_no_process_ownership(self):
        c=self.channel("import sys,json; r=json.loads(sys.stdin.buffer.readline()); raw=json.dumps({'id':r['id'],'result':{}}).encode()+b'\\n'; sys.stdout.buffer.write(raw[:3]);sys.stdout.buffer.flush();sys.stdout.buffer.write(raw[3:]);sys.stdout.buffer.flush()")
        raw=b'{"id":1}\n';self.assertEqual(len(raw),c.write(raw))
        self.assertEqual({'id':1,'result':{}},c.read(time.monotonic()+3));c.process.wait(timeout=3)
        self.assertEqual(0,c.process.returncode);self.assertEqual(0,c.diagnostic_bytes)
    def test_stderr_refuses_without_retaining_diagnostic_text(self):
        c=self.channel("import sys;sys.stderr.write('synthetic private diagnostic');sys.stderr.flush()")
        with self.assertRaisesRegex(RecordError,'protocol_diagnostic'):c.read(time.monotonic()+3)
        self.assertGreater(c.diagnostic_bytes,0);self.assertTrue(c.failed)
        self.assertFalse(hasattr(c,'stderr'));self.assertFalse(hasattr(c,'diagnostic_text'))
    def test_truncated_or_duplicate_json_latches(self):
        for output in ('{"id":1}', '{"id":1,"id":2}\n'):
            with self.subTest(output=output):
                c=self.channel('import sys;sys.stdout.write('+repr(output)+');sys.stdout.flush()')
                with self.assertRaises(RecordError):c.read(time.monotonic()+3)
                with self.assertRaisesRegex(RecordError,'protocol_refused'):c.write(b'{}\n')
    def test_empty_eof_is_not_a_completion(self):
        c=self.channel('pass')
        with self.assertRaisesRegex(RecordError,'protocol_eof'):c.read(time.monotonic()+3)
    def test_read_deadline_does_not_terminate_process_or_extend_grant(self):
        c=self.channel('import time;time.sleep(3)');original=c.deadline
        with self.assertRaisesRegex(RecordError,'deadline'):c.read(time.monotonic()+.03)
        self.assertIsNone(c.process.poll());self.assertEqual(original,c.deadline);self.assertTrue(c.failed)


    def test_idle_deadline_moves_only_after_validated_progress_and_cannot_restart(self):
        channel = self.channel("import time; time.sleep(3)")
        clock = Mock(return_value=time.monotonic())
        observe = Mock()
        with patch('colvia.platforms.runtime_channel.time.monotonic', clock):
            channel.begin_idle_phase(180, observe=observe)
            armed = channel.deadline
            clock.return_value += 120
            channel.check()
            observe.assert_called_once_with()
            self.assertEqual(channel.deadline, armed)
            channel.record_progress()
            self.assertEqual(channel.deadline, armed + 120)
            clock.return_value = channel.deadline
            with self.assertRaisesRegex(RecordError, 'deadline'):
                channel.record_progress()

class ClaudeUsageNoticeTests(unittest.TestCase):
    session = '00000000-0000-0000-0000-000000000001'
    event = '00000000-0000-0000-0000-000000000002'
    ready = b'{"type":"system","subtype":"init"}\n'

    def notice(self, **fields):
        info = {
            'status': 'allowed',
            'rateLimitType': 'seven_day_oauth_apps',
            'unifiedWindows': {
                'seven_day_cowork': {'utilization': 0.25, 'resetsAt': 2000000000},
                'seven_day_oauth_apps': {
                    'utilization': 0.5, 'resetsAt': 2000000000,
                    'displayLabel': 'Additional window',
                },
            },
            'display': {'label': 'Synthetic plan', 'isVisible': True},
        }
        return {
            'type': 'rate_limit_event', 'session_id': self.session, 'uuid': self.event,
            'rate_limit_info': dict(info, **fields),
        }

    @staticmethod
    def wire(notice):
        return json.dumps(notice).encode() + b'\n'

    def assert_refused(self, notice, code):
        lines = ClaudeJsonLines(rate_limit_session=self.session)
        with self.assertRaises(RecordError) as raised:
            lines.feed(self.wire(notice) + self.ready)
        self.assertEqual(code, _refusal_code(raised.exception))
        with self.assertRaisesRegex(RecordError, 'protocol_refused'):
            lines.pop()

    def test_allowed_future_windows_and_display_are_consumed_as_information(self):
        for status in ('allowed', 'allowed_warning'):
            with self.subTest(status=status):
                lines = ClaudeJsonLines(rate_limit_session=self.session)
                lines.feed(self.wire(self.notice(status=status)) + self.ready)
                self.assertEqual({'type': 'system', 'subtype': 'init'}, lines.pop())
                self.assertIsNone(lines.pop())

    def test_real_rejection_and_other_session_stay_closed(self):
        self.assert_refused(self.notice(status='rejected'), USAGE_LIMITED)
        self.assert_refused(dict(self.notice(), session_id=self.event), STARTUP_ERROR)

    def test_invalid_envelope_known_types_and_windows_stay_closed(self):
        for notice in (
            dict(self.notice(), extra=True),
            dict(self.notice(), uuid='x' * 36),
            dict(self.notice(), written_at='2026-02-30T12:00:00.000Z'),
            dict(self.notice(), rate_limit_info=[]),
            self.notice(status=None),
            self.notice(rateLimitType=4),
            self.notice(overageDisabledReason=[]),
            self.notice(isUsingOverage=1),
            self.notice(overageResetsAt=2**64),
            self.notice(unifiedWindows=[]),
            self.notice(unifiedWindows={'seven_day_cowork': {'utilization': 0.2}}),
            self.notice(unifiedWindows={'seven_day_cowork': {'utilization': True, 'resetsAt': 2}}),
            self.notice(unifiedWindows={'invalid name': {'utilization': 0.3, 'resetsAt': 2}}),
        ):
            with self.subTest(notice=notice):
                self.assert_refused(notice, USAGE_ERROR)

    def test_projected_display_still_has_number_depth_and_node_limits(self):
        deep = None
        for _ in range(17):
            deep = [deep]
        for display in (deep, [None] * 4096, {'value': 2**64}):
            self.assert_refused(self.notice(display=display), USAGE_ERROR)
