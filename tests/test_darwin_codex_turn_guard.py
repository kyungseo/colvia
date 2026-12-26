"""Synthetic clock and framed transport. Neither launches processes nor needs a login."""
from collections import deque
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia.adapters.bounded_rpc import JsonLines
from colvia.codec import RecordError, canonical_bytes
from colvia.platforms import darwin_codex_copy as copy, darwin_codex_protocol as wire, runtime_channel
from test_darwin_codex_moderation import _THREAD, _TURN, _REQ, _HINT, _TEXT, notice, event, sequence


def _line(frame):
    return json.dumps(frame).encode() + b'\n'


def _stream(frames):
    # Exercise the production line decoder, idle clock, read and complete
    # loops around a synthetic selector instead of a live process or pipe.
    stream = runtime_channel.RuntimeChannel.__new__(runtime_channel.RuntimeChannel)
    stream.lines = JsonLines()
    stream.lines.feed(b''.join(map(_line, frames)))
    stream.process = Mock()
    stream.process.stdin.closed = False
    stream.process.poll.return_value = 0
    stream.selector = Mock()
    stream.selector.select.return_value = []
    stream.selector.get_map.return_value = {}
    stream.closed = stream.failed = stream.output_eof = False
    stream._idle_seconds = stream._observe = stream.stderr_evidence = None
    stream._next_observation = 0
    stream.deadline = float('inf')
    return stream


_ACK = dict(id=3,result=dict(turn=dict(id=_TURN,status='inProgress')))


def _host():
    host = Mock(edited=None,pending_seen=True,retry_pending=False)
    host.work.delivered = None
    return host


class TurnClock(TestCase):
    def test_valid_bound_tool_round_trip_renews_the_idle_limit(self):
        answer = {'status':'pending_review'}
        content = [{'type':'inputText','text':canonical_bytes(answer).decode()}]
        tool = dict(type='dynamicToolCall',namespace='colvia',tool='prepare_copy',
                    id='c1',arguments={})
        request = dict(method='item/tool/call',id=42,params=dict(threadId=_THREAD,turnId=_TURN,
                        namespace='colvia',callId='c1',tool='prepare_copy',arguments={},
                        supportedResultFormat='structuredContent'))
        opened = event('item/started',turnId=_TURN,item=dict(tool,status='inProgress'))
        done = event('item/completed',turnId=_TURN,item=dict(tool,status='completed',success=True,
                                                              contentItems=content))
        start,*rest = sequence()
        stream = _stream([_ACK,start,opened,request,done,*rest,_REQ])
        host = _host()
        host.invoke.return_value = answer
        with patch.object(runtime_channel,'time') as fake:
            clock = deque((0,10,1790,1809,3608))
            fake.monotonic.return_value = 0
            read = stream.read
            def timed(limit):
                fake.monotonic.return_value = clock.popleft() if clock else 5407
                return read(limit)
            stream.read = timed
            stream.begin_idle_phase(1800,observe=Mock())
            rpc = wire.Protocol(stream,Mock(),float('inf'))
            rpc.thread, rpc.initial = _THREAD,None
            rpc.send = Mock()
            rpc.run(host,SimpleNamespace(text='synthetic'),Mock())
            self.assertEqual(rpc.provider_policy_status,'confirmed')
            self.assertEqual(stream.deadline,7207)
            host.invoke.assert_called_once_with('prepare_copy',{})


    def test_unvalidated_noise_never_renews_the_idle_limit(self):
        started = sequence()[0]
        for frame in (notice(_HINT.copy()),
                      event('item/agentMessage/delta',turnId=_TURN,delta=_TEXT),
                      event('item/reasoning/textDelta',turnId=_TURN,delta=_TEXT),
                      event('turn/plan/updated',turnId=_TURN),
                      event('account/rateLimits/updated',turnId=_TURN)):
            # 10s for a real start, then repeated traffic before and after
            # the 1,800s idle limit. The late event may never be consumed.
            with self.subTest(kind=frame['method']),patch.object(runtime_channel,'time') as fake:
                clock = deque((0,10,900,1809,1811))
                fake.monotonic.return_value = 0
                stream = _stream([_ACK,started,frame,frame,frame,event('warning')])
                read = stream.read
                def timed(limit):
                    fake.monotonic.return_value = clock.popleft() if clock else 1812
                    return read(limit)
                stream.read = timed
                stream.begin_idle_phase(1800,observe=Mock())
                rpc = wire.Protocol(stream,Mock(),float('inf'))
                rpc.thread = _THREAD
                rpc.send = Mock()
                with self.assertRaisesRegex(RecordError,'^deadline$'):
                    rpc.run(_host(),SimpleNamespace(text='synthetic'),Mock())
                self.assertEqual(stream.deadline,1810)
                self.assertEqual(len(stream.lines.queue),2)


class TerminalFrames(TestCase):
    def execute(self, extra, *, at_close):
        host = _host()
        guard = Mock(io_failed=False,seen_host=True)
        guard.finish.return_value = {'verified':True}
        guard.diagnostic.return_value = {}
        stream = _stream([_ACK,*sequence(),_REQ])
        if extra is not None:
            if at_close:
                stream.process.stdin.close.side_effect = lambda: stream.lines.feed(_line(extra))
            else:
                stream.lines.feed(_line(extra))
        bound = SimpleNamespace(launch=Mock(),goal=SimpleNamespace(text='synthetic'))

        def startup(rpc,*args):
            rpc.thread, rpc.initial = _THREAD,None

        with patch.object(copy,'Guard',return_value=guard),patch.object(copy,'RuntimeChannel',return_value=stream), \
                patch.object(wire.Protocol,'startup',startup), patch.object(wire.Protocol,'send'), \
                patch.object(copy,'_complete',side_effect=lambda result,*args:dict(result,ok=True)):
            result = copy._execute(bound,host,None,(),(),{},(),{'agent':{'sha256':'a'*64}},Mock())
        stream.process.stdin.close.assert_called_once()
        self.assertTrue(stream.closed)
        guard.finish.assert_called_once()
        self.assertEqual(result['closure'],{'verified':True})
        return result

    def test_terminal_drain_accepts_only_no_more_frames(self):
        self.assertTrue(self.execute(None,at_close=False)['ok'])
        for extra in (notice({'safety_block':{}}),notice({'safety_recourse':{}}),
                      event('error',turnId=_TURN,willRetry=True,error=dict(message=_TEXT))):
            for at_close in (False,True):
                with self.subTest(kind=extra['method'],at_close=at_close):
                    result = self.execute(extra,at_close=at_close)
                    self.assertTrue(result['post_goal_refused'])
                    self.assertNotIn('ok',result)
                    self.assertEqual(result['first_failure'],'scoped-git-codex-protocol-refused')
                    self.assertNotIn(_TEXT,repr(result))

