"""Scripted App Server compatibility cases. Importing these tests never starts a CLI.

An isolated, opt-in runner can pass the dynamic tool declaration to thread/start,
stream each script as a functions.exec response and feed the real dynamic events
to the same handlers used here. No account, transport or binary is configured here.
"""

from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from colvia.codec import RecordError
from colvia.platforms.windows_codex_edit_calls import FileEditCalls
from colvia.platforms.windows_codex_file_editor import EDIT_TOOL, edit_tool_spec
from colvia.platforms.windows_codex_pseudonym_calls import PseudonymCalls, pseudonym_tool_spec
from test_pseudonym_work_reads import Fixture, FixtureEditor, IDS, INITIAL, SHORT, digest

TEXT = '# Verified result\n'
BEFORE = digest(INITIAL)
AFTER = digest(TEXT.encode())
EDIT = dict(file_id='approved-file', before_sha256=BEFORE, new_text=TEXT)
READ = dict(IDS, sha256=AFTER)
# Three distinguishable sections, split by the result reader into three parts.
PARTS_TEXT = ''.join(f'# Section {c}\n' + c * 5700 + '\n' for c in 'ABC')
PARTS_SHA = digest(PARTS_TEXT.encode())


def declaration(grant):
    namespace = pseudonym_tool_spec(grant)
    namespace['tools'].insert(0, edit_tool_spec(pseudonym=True))
    return namespace


def fixture(root, send):
    channel = SimpleNamespace(_send=send, work_progress={}, work_check='')
    editor = FixtureEditor(channel, r'C:\Work\editing\notes.md')
    editor.launch = replace(editor.launch, pseudonym=True)
    editor.current = INITIAL
    target, = editor.launch.writes
    work = Fixture(root, target, lambda: editor.read(target), source=SHORT).work
    return channel, editor, work


def handlers(channel, editor, work, thread):
    channel.thread_id = thread
    target, = editor.launch.writes
    edits = FileEditCalls(channel, thread, target, editor.read, editor,
                          pseudonym_work=work, arm64=True, namespace='colvia')
    return PseudonymCalls(channel, thread, work, edits)


def scripts():
    ids = json.dumps(IDS)
    prepare = f'tools.colvia__prepare_copy({ids})'
    edit = f'tools.colvia__{EDIT_TOOL}({json.dumps(EDIT)})'
    read = 'tools.colvia__read_result'
    start = f'text(await {prepare})'
    apply = f'const e=await {edit};text(e);'
    correct = f'text(await {read}({json.dumps(READ)}))'
    parts_edit = json.dumps(dict(EDIT, new_text=PARTS_TEXT))
    parallel = (f'const e=await tools.colvia__{EDIT_TOOL}({parts_edit});text(e);'
                f'text(await Promise.all([1,2,3].map(part=>{read}({{...{ids},part,sha256:e.sha256}}))))')
    reread = (f'for (const part of [1,2,3]) {{const r=JSON.parse(await {read}('
              f'{{...{ids},part,sha256:"{PARTS_SHA}"}}));'
              'text({part:r.part,parts:r.parts,sha256:r.sha256,length:r.markdown.length})}')
    return {
        'serial': [start, apply, correct],
        'receipt': [start, apply + f'text(await {read}({{...{ids},sha256:JSON.parse(e).after_sha256}}))'],
        'missing': [start, apply + f'text(await {read}({{...{ids},sha256:e.sha256}}))', correct],
        'null': [start, apply, f'text(await {read}({json.dumps(dict(READ, part=None))}))', correct],
        'stale': [start, apply, f'text(await {read}({json.dumps(dict(READ, sha256=BEFORE))}))', correct],
        'overlap': [start, f'text(await Promise.all([{edit},{prepare}]))', correct],
        'foreign': [start, apply, f'text(await {read}({json.dumps(dict(READ, copy_id="other"))}))'],
        'repeat': [start, apply, *[f'text(await {read}({ids}))'] * 3, correct],
        'parts': [start, parallel, reread],
        'unread': [start, apply, f'text(await {read}({ids}))'],
    }


class LoopbackCompatibility(TestCase):
    """Replay the dynamic notifications without coupling discovery to a local CLI."""

    def test_code_mode_declarations(self):
        space = declaration(IDS)
        self.assertEqual((space['type'], space['name']), ('namespace', 'colvia'))
        tools = {tool['name']: tool for tool in space['tools']}
        self.assertEqual(set(tools), {'prepare_copy', EDIT_TOOL, 'read_result'})
        self.assertEqual(len(space['tools']), len(tools))
        for name, args in (('prepare_copy', IDS), (EDIT_TOOL, EDIT), ('read_result', READ)):
            schema = tools[name]['inputSchema']
            self.assertFalse(schema['additionalProperties'])
            self.assertEqual(set(schema['required']), set(args))
            self.assertIn('tools.colvia__' + name + '(', ''.join(scripts()['receipt']))
        for name in (EDIT_TOOL, 'read_result'):
            self.assertIn('after_sha256', tools[name]['description'])
        self.assertIn('JSON.parse(e).after_sha256', scripts()['receipt'][-1])

    def replay(self, case, recorded=None):
        """Compare optional (event, payload) pairs with an independent synthetic turn."""
        trace = []
        replies = []
        with TemporaryDirectory() as root:
            channel, editor, work = fixture(Path(root), replies.append)
            channel.work_turn_id = 'synthetic-turn'
            calls = handlers(channel, editor, work, 'synthetic-thread')

            def start(tool, arguments):
                number = len(replies)
                item = dict(type='dynamicToolCall', id=f'exec-{number}', namespace='colvia',
                            tool=tool, arguments=arguments, status='inProgress',
                            contentItems=None, success=None)
                trace.append(('item/started', item))
                calls.notification('item/started', item)
                frame = dict(method='item/tool/call', id=number, params=dict(
                    threadId=channel.thread_id, turnId=channel.work_turn_id, callId=item['id'],
                    tool=tool, arguments=arguments, namespace='colvia',
                    supportedResultFormat='structuredContent'))
                trace.append(('item/tool/call', frame))
                calls.request(frame, channel.work_turn_id)
                self.assertEqual(len(replies), number + 1)
                reply = replies[-1]
                trace.append(('reply', reply))
                self.assertEqual(reply['id'], number)
                return item, reply['result']

            def finish(pair, status, reason=None):
                item, reply = pair
                success = reason is None
                self.assertIs(reply['success'], success)
                content, = reply['contentItems']
                self.assertEqual(content['type'], 'inputText')
                data = json.loads(content['text'])
                self.assertEqual(data['status'], status)
                if reason:
                    self.assertEqual(data['reason'], reason)
                    self.assertNotIn('markdown', data)
                done = dict(item, status='completed' if success else 'failed', **reply)
                trace.append(('item/completed', done))
                self.assertIs(calls.notification('item/completed', done), success)
                return data

            ready = finish(start('prepare_copy', IDS), 'ready')
            self.assertEqual(ready['before_sha256'], BEFORE)
            text = PARTS_TEXT if case == 'parts' else TEXT
            expected = digest(text.encode())
            edit = start(EDIT_TOOL, dict(EDIT, new_text=text))
            if case == 'overlap':
                # In one Promise.all the next callback arrived before the edit completion.
                pending = start('prepare_copy', IDS)
            receipt = finish(edit, 'applied')
            self.assertEqual(receipt['after_sha256'], expected)
            count = {'parts': 3, 'repeat': 3, 'unread': 1, 'limit': 64}.get(case)
            if case == 'overlap':
                refusal = finish(pending, 'read_rejected', 'edit_pending')
                self.assertNotIn('sha256', refusal)
            elif case in ('missing', 'null', 'stale'):
                args, reason = {
                    'missing': (IDS, 'invalid_digest'),
                    'null': (dict(READ, part=None), 'invalid_part'),
                    'stale': (dict(READ, sha256=BEFORE), 'stale_digest'),
                }[case]
                refusal = finish(start('read_result', args), 'read_rejected', reason)
                self.assertEqual(refusal['sha256'], AFTER)
            elif case == 'parts':
                pending = [start('read_result', dict(IDS, part=part)) for part in (1, 2, 3)]
                for pair in pending:
                    refusal = finish(pair, 'read_rejected', 'invalid_digest')
                    self.assertEqual(refusal['sha256'], expected)
            elif count:
                for _ in range(count):
                    finish(start('read_result', IDS), 'read_rejected', 'invalid_digest')
            if count:
                self.assertEqual(channel.work_progress['read_corrections'], ['invalid_digest'] * count)
            if case in ('foreign', 'limit'):
                previous = len(replies)
                with self.assertRaises(RecordError) as stopped:
                    start('read_result', IDS if case == 'limit' else dict(READ, copy_id='other'))
                self.assertEqual(stopped.exception.code, 'scoped-git-pseudonym-copy-unproven')
                self.assertEqual(len(replies), previous)
                self.assertEqual(trace[-1][0], 'item/tool/call' if case == 'limit' else 'item/started')
            else:
                if case != 'unread':
                    sections = []
                    total = 3 if case == 'parts' else 1
                    for part in range(1, total + 1):
                        args = dict(IDS, sha256=receipt['after_sha256'])
                        if total > 1:
                            args['part'] = part
                        result = finish(start('read_result', args), 'result')
                        self.assertEqual((result['part'], result['parts'], result['sha256']),
                                         (part, total, expected))
                        sections.append(result['markdown'])
                    self.assertEqual(''.join(sections), text)
                self.assertEqual(list(calls.postimages().values()), [expected])
                if case in ('unread', 'repeat', 'parts', 'missing', 'null', 'stale'):
                    self.assertIs(channel.work_progress['result_read_unconfirmed'], case == 'unread')
                self.assertEqual(len(calls.closed_digest(set(editor.children))), 64)
            self.assertEqual((len(editor.children), editor.current), (1, text.encode()))
        if recorded is not None:
            self.assertEqual(trace, recorded)

    def test_sequential_and_overlapping_callbacks(self):
        for case in ('receipt', 'missing', 'null', 'stale', 'overlap'):
            with self.subTest(case=case):
                self.replay(case)

    def test_read_corrections_and_optional_reread(self):
        for case in ('repeat', 'parts', 'unread'):
            with self.subTest(case=case):
                self.replay(case)

    def test_foreign_copy_and_65th_refusal_stop_without_a_reply(self):
        for case in ('foreign', 'limit'):
            with self.subTest(case=case):
                self.replay(case)
