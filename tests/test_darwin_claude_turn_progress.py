"""Synthetic Claude stream and SDK regressions for long pseudonym Work."""
from contextlib import closing
from inspect import GEN_CLOSED, getgeneratorstate
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import UUID

from colvia.codec import RecordError
from colvia.execution.guards import wire_bytes
from colvia.platforms.darwin_claude_pptx import HOST_TOOLS
from colvia.platforms.darwin_claude_pptx_backend import HostTools
from colvia.platforms.darwin_claude_sdk_tools import ClaudeToolChannel
from colvia.platforms.darwin_claude_startup import ClaudeJsonLines
from colvia.platforms.darwin_claude_turn import ClaudeOwnedTurn
from colvia.platforms.windows_pseudonym_work import READ_RESULT
from colvia.storage.files import PosixFiles

from test_pseudonym_work_reads import Fixture, IDS, INITIAL, LONG, RESULT, THREAD, digest


REQUEST = str(UUID(int=10))
HOST_ERROR = 'scoped-git-claude-host-tool-unproven'
TURN_ERROR = 'scoped-git-claude-terminal-unproven'


def lifecycle(phase, number):
    return dict(type='command_lifecycle', session_id=THREAD, command_uuid=REQUEST,
                state=phase, uuid=str(UUID(int=number)), written_at='2026-12-16T00:00:00.000Z')


def message(role, part, session=THREAD):
    return dict(type=role, session_id=session, message=dict(role=role, content=[part]))


def terminal(request=REQUEST):
    return dict(type='result', session_id=THREAD, user_message_uuid=request,
                subtype='success', is_error=False, permission_denials=[], result='synthetic result')


class Wire:
    def __init__(self, *, allow_information_extensions=False):
        self.lines = ClaudeJsonLines(rate_limit_session=THREAD,
                                     allow_information_extensions=allow_information_extensions)
        self.deadline = monotonic() + 60
        self.frames = iter(())
        self.reply = None
        self.writes = 0
        self.progress = 0
        self.closed = False

    def read(self, _deadline):
        if self.closed:
            raise RecordError('protocol_refused')
        while True:
            self.lines.feed(wire_bytes(next(self.frames)) + b'\n')
            value = self.lines.pop()
            if value is not None:
                return value

    def write_tool_response(self, wire, _deadline):
        self.reply = json.loads(wire)
        self.writes += 1

    def record_progress(self):
        self.progress += 1

    def close(self):
        self.closed = True


class Transcript:
    def __init__(self, handler, tools=HOST_TOOLS, *, allow_information_extensions=False):
        self.wire = Wire(allow_information_extensions=allow_information_extensions)
        self.channel = ClaudeToolChannel(self.wire, handler)
        self.turn = ClaudeOwnedTurn.__new__(ClaudeOwnedTurn)
        self.turn.channel, self.turn.observe = self.channel, lambda: None
        self.turn.bound = SimpleNamespace(launch=SimpleNamespace(session=THREAD, tools=tools))
        self.turn.state, self.turn.request, self.turn.goal_digest = 'sent', REQUEST, 'f' * 64
        self.next_id = 0

    def call(self, name, arguments, *, request_id=None, tool_id=None):
        self.next_id += 1
        ident = self.next_id
        outer = request_id or f'request-{ident}'
        tool = tool_id or f'tool-{ident}'
        yield message('assistant', dict(type='tool_use', id=tool, name='mcp__colvia__'+name, input=arguments))
        yield dict(type='control_request', request_id=outer, request=dict(
            subtype='mcp_message', server_name='colvia',
            message=dict(jsonrpc='2.0', id=ident, method='tools/call',
                         params=dict(name=name, arguments=arguments))))
        response = self.wire.reply['response']
        rpc = response['response']['mcp_response']
        if (response['subtype'], response['request_id'], rpc['id']) != ('success', outer, ident):
            raise AssertionError('Synthetic receiver got a mismatched response')
        result = rpc['result']
        yield message('user', dict(type='tool_result', tool_use_id=tool, content=result['content'],
                                  is_error=result['isError']))
        return json.loads(result['content'][0]['text'])

    def finish(self, work, *, tail=None):
        def frames():
            yield lifecycle('queued', 1)
            yield lifecycle('started', 2)
            yield from work
            yield from [terminal(), lifecycle('completed', 3)] if tail is None else tail
        with closing(frames()) as source:
            self.wire.frames = source
            return self.turn.finish()


def fake_handler():
    def run(name, args):
        if name == 'edit_copy':
            return dict(status='edited', after_sha256=digest(str(args['revision']).encode()))
        return dict(status='section', part=args.get('part', 1))
    return SimpleNamespace(invoke=Mock(side_effect=run), tools=lambda: [], response_sent=Mock())


class DarwinClaudeTurnProgress(unittest.TestCase):
    def test_synthetic_frames_close_on_completion_and_refusal(self):
        successful = Transcript(fake_handler())
        self.assertEqual(successful.finish(successful.call('prepare_copy', {})).subtype, 'success')
        self.assertEqual(getgeneratorstate(successful.wire.frames), GEN_CLOSED)

        refused = Transcript(fake_handler())
        work = refused.call('edit_copy', {'revision':1})
        refused.wire.write_tool_response = Mock(side_effect=RecordError('protocol_write_timeout'))
        with self.assertRaisesRegex(RecordError, 'protocol_write_timeout'):
            refused.finish(work)
        self.assertEqual(getgeneratorstate(refused.wire.frames), GEN_CLOSED)
        self.assertEqual(getgeneratorstate(work), GEN_CLOSED)

    def test_information_extensions_do_not_count_as_turn_progress(self):
        baseline = Transcript(fake_handler())
        self.assertEqual(baseline.finish(baseline.call('prepare_copy', {})).subtype,'success')
        stream = Transcript(fake_handler(),allow_information_extensions=True)
        def info(subtype,number,**fields):
            return dict(type='system',subtype=subtype,session_id=THREAD,
                        uuid=str(UUID(int=number)),**fields)
        def work():
            yield info('status',101,status='requesting',newField=1)
            yield info('some_future_notice',102)
            yield from stream.call('prepare_copy',{})
            yield info('api_retry',103,attempt=1,max_retries=2,retry_delay_ms=5,
                       error='overloaded',error_status=529,newField=1)
        self.assertEqual(stream.finish(work()).subtype,'success')
        self.assertEqual(stream.wire.progress,baseline.wire.progress)
        self.assertEqual(stream.wire.writes,baseline.wire.writes)
        self.assertEqual(stream.wire.lines.notice_names(),
            ['system.api_retry.newField','system.some_future_notice','system.status.newField'])

    def test_unknown_control_and_effect_frames_stay_closed(self):
        for row in (
            dict(type='system',subtype='permission_notice',session_id=THREAD,uuid=str(UUID(int=101))),
            dict(type='system',subtype='fatal_notice',session_id=THREAD,uuid=str(UUID(int=104))),
            dict(type='system',subtype='some_future_notice',session_id=THREAD,uuid=str(UUID(int=102)),
                 level='info',command='write'),
            dict(type='future_event',session_id=THREAD),
            dict(type='control_request',request_id='request-x',request={'subtype':'permission'}),
            dict(type='assistant',session_id=THREAD,message={'role':'assistant','content':[{'type':'new_tool'}]}),
        ):
            with self.subTest(kind=row['type'],subtype=row.get('subtype')):
                handler=fake_handler()
                stream=Transcript(handler,allow_information_extensions=True)
                with self.assertRaises(RecordError):
                    stream.finish(iter([row]))
                handler.invoke.assert_not_called()
                self.assertTrue(stream.wire.closed)

    def test_read_only_crosses_511_and_512_pairs(self):
        for number in (511, 512, 650):
            with self.subTest(number=number):
                stream = Transcript(fake_handler())
                def calls():
                    for _ in range(number):
                        yield from stream.call('prepare_copy', {})
                self.assertEqual(stream.finish(calls()).subtype, 'success')
                self.assertEqual(stream.wire.writes, number)

    def test_edit_count_crosses_both_independent_256_caps(self):
        for number in (256, 257, 310):
            with self.subTest(number=number):
                stream = Transcript(fake_handler())
                def calls():
                    for revision in range(number):
                        yield from stream.call('edit_copy', {'revision':revision})
                self.assertEqual(stream.finish(calls()).subtype, 'success')
                self.assertEqual(stream.wire.writes, number)

    def test_long_approved_copy_and_latest_result_share_the_actual_host(self):
        if os.name != 'posix':
            self.skipTest('Mac host uses the POSIX file adapter')
        with TemporaryDirectory() as base:
            root = Path(base).resolve()
            target = root/'notes.md'
            files = PosixFiles()
            files.create(target, INITIAL)
            fixture = Fixture(root, target, lambda: files.read(target))
            host = HostTools(fixture.work, files, target, THREAD)
            host.begin_turn(THREAD, REQUEST)
            stream = Transcript(host)
            def calls():
                first = yield from stream.call('prepare_copy', IDS)
                for _ in range(540 // first['parts'] + 1):
                    chunks = []
                    for part in range(1, first['parts'] + 1):
                        page = yield from stream.call('prepare_copy', dict(IDS, part=part))
                        chunks.append(page['markdown'])
                    self.assertEqual(''.join(chunks), LONG)
                text = RESULT+' anchor-0.'
                receipt = yield from stream.call('edit_copy', dict(IDS, markdown=text))
                for index in range(300):
                    old, new = f' anchor-{index}.', f' anchor-{index+1}.'
                    receipt = yield from stream.call('edit_copy', dict(
                        IDS, old_text=old, markdown=new, before_sha256=receipt['after_sha256']))
                final = receipt['after_sha256']
                page = yield from stream.call(READ_RESULT, dict(IDS, sha256=final))
                chunks = []
                for part in reversed(range(1, page['parts']+1)):
                    row = yield from stream.call(READ_RESULT, dict(IDS, sha256=final, part=part))
                    chunks.append(row['markdown'])
                self.assertEqual(''.join(reversed(chunks)), RESULT+' anchor-300.')
                self.assertEqual(fixture.work.finish(final)['edit_sha256'], final)
            self.assertEqual(stream.finish(calls()).subtype, 'success')
            self.assertGreater(stream.wire.writes, 840)
            self.assertEqual(fixture.document.read_bytes(), b'Synthetic original cannot leave the host.')

    def test_repeated_text_and_old_sections_exhaust_only_the_no_progress_window(self):
        for kind in ('read', 'edit', 'text', 'pending'):
            with self.subTest(kind=kind):
                handler = fake_handler()
                if kind == 'pending':
                    handler.invoke.side_effect = None
                    handler.invoke.return_value = {'status':'pending_review'}
                stream = Transcript(handler)
                def calls():
                    for step in range(10):
                        if kind == 'text':
                            yield message('assistant', dict(type='thinking', thinking=f'new text {step}'))
                        elif kind == 'edit':
                            yield from stream.call('edit_copy', {'revision':step % 2})
                        else:
                            yield from stream.call('prepare_copy', {})
                with patch('colvia.platforms.darwin_claude_sdk_tools._NO_PROGRESS_LIMIT', 9):
                    with self.assertRaisesRegex(RecordError, HOST_ERROR):
                        stream.finish(calls())
                self.assertEqual(stream.turn.state, 'failed')
                self.assertTrue(stream.wire.closed)
                self.assertLessEqual(stream.wire.progress, 3)

    def test_boundary_terminal_is_valid_and_incomplete_work_still_fails(self):
        with patch('colvia.platforms.darwin_claude_sdk_tools._NO_PROGRESS_LIMIT', 2):
            stream = Transcript(fake_handler())
            text = message('assistant', dict(type='text', text='no host activity'))
            self.assertEqual(stream.finish([text, text]).subtype, 'success')
            stream = Transcript(fake_handler())
            with self.assertRaisesRegex(RecordError, HOST_ERROR):
                stream.finish([text, text, text])
            stream = Transcript(fake_handler())
            unpaired = message('assistant', dict(type='tool_use', id='unpaired', name=HOST_TOOLS[0], input={}))
            with self.assertRaisesRegex(RecordError, TURN_ERROR):
                stream.finish([unpaired])

    def test_novel_delivery_renews_window_but_late_terminal_cannot_clear_failure(self):
        text = message('assistant', dict(type='text', text='unverified activity'))
        for novel in (True, False):
            with self.subTest(novel=novel):
                stream = Transcript(fake_handler())
                def calls():
                    yield from stream.call('prepare_copy', {'part':1})
                    yield text
                    yield from stream.call('prepare_copy', {'part':2 if novel else 1})
                    yield text
                    yield text
                with patch('colvia.platforms.darwin_claude_sdk_tools._NO_PROGRESS_LIMIT', 4):
                    if novel:
                        self.assertEqual(stream.finish(calls()).subtype, 'success')
                    else:
                        with self.assertRaisesRegex(RecordError, HOST_ERROR):
                            stream.finish(calls())
                        with self.assertRaisesRegex(RecordError, 'protocol_refused'):
                            stream.channel.read(stream.wire.deadline)

    def test_mismatched_session_terminal_and_duplicate_requests_or_responses(self):
        variants = ('session', 'terminal', 'request', 'response', 'tool')
        for kind in variants:
            with self.subTest(kind=kind):
                stream = Transcript(fake_handler())
                def calls():
                    yield from stream.call('prepare_copy', {}, request_id='first')
                    if kind == 'session':
                        yield message('assistant', dict(type='text', text='bad'), session='other')
                    elif kind == 'request':
                        yield from stream.call('prepare_copy', {}, request_id='first')
                    elif kind == 'response':
                        yield message('user', dict(type='tool_result', tool_use_id='tool-1', content='duplicate'))
                    elif kind == 'tool':
                        yield message('assistant', dict(type='tool_use', id='another', name='Bash', input={}))
                tail = [terminal(str(UUID(int=11)))] if kind == 'terminal' else None
                error = HOST_ERROR if kind == 'request' else TURN_ERROR
                with self.assertRaisesRegex(RecordError, error):
                    stream.finish(calls(), tail=tail)
                self.assertEqual(stream.wire.writes, 1)
                self.assertTrue(stream.wire.closed)

    def test_failed_write_and_cancel_do_not_record_delivery(self):
        for code in ('protocol_write_timeout', 'scoped-git-claude-request-cancelled'):
            with self.subTest(code=code):
                handler = fake_handler()
                stream = Transcript(handler)
                stream.wire.write_tool_response = Mock(side_effect=RecordError(code))
                with self.assertRaisesRegex(RecordError, code):
                    stream.finish(stream.call('edit_copy', {'revision':1}))
                self.assertEqual(stream.wire.progress, 1)  # Queued/started only.
                self.assertTrue(stream.wire.closed)
                handler.response_sent.assert_not_called()

    def test_sdk_only_edit_replies_cross_256(self):
        handler = fake_handler()
        stream = Transcript(handler)
        stream.channel.begin_pseudonym_turn()
        stream.wire.frames = iter([
            *[dict(type='control_request', request_id=f'edit-{i}', request=dict(
                subtype='mcp_message', server_name='colvia',
                message=dict(jsonrpc='2.0', id=i, method='tools/call',
                             params=dict(name='edit_copy', arguments={'revision':i}))))
              for i in range(257)],
            terminal(),
        ])
        self.assertEqual(stream.channel.read(stream.wire.deadline), terminal())
        self.assertEqual(stream.wire.writes, 257)

    def test_non_pseudonym_and_unknown_controls_keep_existing_limits(self):
        stream = Transcript(fake_handler(), tools=())
        text = message('assistant', dict(type='text', text='unchanged generic path'))
        with self.assertRaisesRegex(RecordError, TURN_ERROR):
            stream.finish([text]*1024)
        stream = Transcript(fake_handler())
        controls = (dict(type='control_request', request_id=f'admin-{i}', request=dict(
            subtype='mcp_message', server_name='colvia',
            message=dict(jsonrpc='2.0', id=i, method='tools/list'))) for i in range(257))
        with self.assertRaisesRegex(RecordError, HOST_ERROR):
            stream.finish(controls)
        self.assertEqual(stream.wire.writes, 256)
