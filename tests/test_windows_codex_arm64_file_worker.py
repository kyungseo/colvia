"""ARM64's approved-file callback and same-turn edit binding."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from queue import Queue
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from colvia.codec import RecordError, canonical_bytes
from colvia.platforms.windows_codex_edit_calls import (
    FileEditCalls, PlannedFileEdits, approved_file_read_tool,
)
from colvia.platforms.windows_codex_file_editor import EDIT_TOOL, FileEditReceipt
from colvia.platforms.windows_codex_first_work import _turn_result
from colvia.platforms.windows_codex_job_monitor import JobMonitor
from colvia.platforms.windows_codex_pseudonym_calls import PseudonymCalls
from colvia.platforms.windows_codex_startup_channel import StartupChannel, record_channel_refusal
from colvia.platforms.windows_codex_native_inputs import PORTABLE_DIGEST
from colvia.platforms.windows_codex_scoped_startup import inspect_startup, prepare_scope
from colvia.platforms.windows_job import JobMemberIdentity, PrimaryTokenObservation
from colvia.platforms.windows_pseudonym_work import PseudonymWork

TARGET = r'C:\Work\editing\approved.js'
INITIAL = b'export const x = 1;\n'
CHANGED = b'export const x = 2;\n'
THREAD = 'thread'
TURN = 'turn'
READ = approved_file_read_tool()['name']
INPUT = {'file_id': 'approved-file'}
CHILD = JobMemberIdentity(20, 5, 'd'*64)
TOKEN = PrimaryTokenObservation(False, True, True, True, (4, 4, 4))


def digest(raw):
    return sha256(raw).hexdigest()


def notification(tool, ident, arguments, *, done=False, result=None):
    item = {'type': 'dynamicToolCall', 'tool': tool, 'id': ident, 'arguments': arguments,
            'status': 'completed' if done else 'inProgress'}
    if done:
        item['success'] = True
        if result is not None:
            item['contentItems'] = result
    return item


def request(tool, ident, arguments, *, turn=TURN):
    return {'jsonrpc':'2.0', 'id':ident + '-request', 'method':'item/tool/call',
            'params':{'tool':tool,'callId':ident,'threadId':THREAD,'turnId':turn,'arguments':arguments}}


class FixtureEditor:
    def __init__(self, channel, target=TARGET):
        self.channel = channel
        self.target = target
        self.current = INITIAL
        self.binding = None
        self.children = []
        scope = prepare_scope(work_sha256='f'*64, architecture='arm64', executable=r'C:\Tool\bin\codex.exe',
                              edit=r'C:\Work\editing', scratch=r'C:\Work\scratch', home=r'C:\Colvia\codex-home',
                              writes=[target], protected=[r'C:\Original'],
                              native_inventory_sha256=PORTABLE_DIGEST['arm64'],
                              host_environment={'SYSTEMROOT':r'C:\Windows'})
        self.launch = replace(scope, code_mode_host=True, file_worker=True)

    def read(self, path):
        if str(path) != self.target:
            raise AssertionError('unexpected projection path')
        return self.current

    def apply(self, before, replacement, *, authorize_input, binding):
        binding.verify(self.launch, self.channel, self.target, before, replacement)
        authorize_input()
        self.binding = binding
        self.current = replacement
        child = replace(CHILD, pid=CHILD.pid+len(self.children))
        self.children.append(child)
        return FileEditReceipt(before, digest(replacement), 'e'*64, child, TOKEN, binding.digest())


class LongFileEdits(unittest.TestCase):
    def test_single_and_multi_file_edits_keep_exact_digest_and_final_bytes(self):
        from colvia.execution import schema

        for architecture, file_count in (('arm64',1),('x64',1),('x64',3)):
            with self.subTest(architecture=architecture,file_count=file_count):
                replies = []
                channel = SimpleNamespace(thread_id=THREAD,work_turn_id=TURN,_send=replies.append)
                editors = {}
                for number in range(file_count):
                    target = TARGET if number==0 else TARGET.replace('approved',f'approved{number}')
                    editor = FixtureEditor(channel,target)
                    editor.launch = replace(editor.launch,architecture=architecture,
                                            expanded_file_worker=architecture=='x64')
                    editors[f'file-{number}' if architecture=='x64' else 'approved-file'] = editor
                by_target = {editor.target:editor for editor in editors.values()}
                def read(path):
                    return by_target[str(path)].current
                if architecture=='x64':
                    calls = PlannedFileEdits(channel,THREAD,{key:(editor.target,digest(INITIAL))
                            for key,editor in editors.items()},read,by_target.__getitem__)
                else:
                    editor = next(iter(editors.values()))
                    calls = FileEditCalls(channel,THREAD,editor.launch.writes[0],read,editor,arm64=True,
                                          preimage_sha256=digest(INITIAL))
                members = []
                for index in range(66):
                    key = list(editors)[index%file_count]
                    editor = editors[key]
                    # File workers use a distinct process identity per execution.
                    offset = index * 3 + 1
                    editor.children[:] = [replace(CHILD,pid=CHILD.pid+j) for j in range(offset)]
                    identifier = f'edit-{index}'
                    raw = f'// draft {index}\n'.encode()
                    read_args = {'file_id':key}
                    calls.notification('item/started',notification('colvia_read_approved_file',identifier+'-read',read_args))
                    calls.request(request('colvia_read_approved_file',identifier+'-read',read_args),TURN)
                    calls.notification('item/completed',notification('colvia_read_approved_file',identifier+'-read',
                        read_args,done=True,result=replies[-1]['result']['contentItems']))
                    args = dict(file_id=key,before_sha256=digest(editor.current),new_text=raw.decode())
                    calls.notification('item/started',notification(EDIT_TOOL,identifier,args))
                    calls.request(request(EDIT_TOOL,identifier,args),TURN)
                    calls.notification('item/completed',notification(EDIT_TOOL,identifier,args,done=True))
                    members.append(editor.children[-1])
                    if index in (62,63,64,65):
                        proof = calls.closed_digest(tuple(members))
                        if architecture=='arm64':
                            old = schema.digest([dict(call_sha256=schema.digest(ident),native=receipt.record())
                                                 for ident,receipt in calls.receipts])
                            self.assertEqual(proof,old)
                        else:
                            self.assertEqual(len(proof),64)
                with self.assertRaises(RecordError):
                    calls.closed_digest(tuple(members[:-1]))
                editor.current += b'unexpected'
                with self.assertRaises(RecordError):
                    calls.closed_digest(tuple(members))


class ExpandedOrdinaryFileWorker(unittest.TestCase):
    def setUp(self):
        self.wire = []
        self.channel = SimpleNamespace(thread_id=THREAD, work_turn_id=TURN, _send=self.wire.append)
        self.targets = [TARGET, TARGET.replace('approved', 'second'), TARGET.replace('approved', 'third')]
        self.editors = {}
        for number, (target, size) in enumerate(zip(self.targets, (20, 35, 50)), 1):
            editor = FixtureEditor(self.channel)
            editor.launch = replace(editor.launch, expanded_file_worker=True)
            editor.current = b'x'*2047 + '가'.encode() + ('\n이전 문장 %d\n' % number).encode()
            editor.current += b'z'*(size*1024-len(editor.current))
            editor.read = lambda path, editor=editor, target=target: editor.current if path == target else None

            def apply(before, replacement, *, authorize_input, binding, editor=editor,
                      target=target, number=number):
                binding.verify(editor.launch, self.channel, target, before, replacement)
                authorize_input()
                editor.current = replacement
                child = JobMemberIdentity(20+number+len(editor.children)*len(self.targets), 5, 'd'*64)
                editor.children.append(child)
                return FileEditReceipt(before, digest(replacement), 'e'*64, child, TOKEN, binding.digest())

            editor.apply = apply
            self.editors[target] = editor
        self.initial = {target: editor.current for target, editor in self.editors.items()}
        targets = {f'file-{number}':(target, digest(self.initial[target]))
                   for number, target in enumerate(self.targets, 1)}
        self.calls = PlannedFileEdits(self.channel, THREAD, targets,
                                      lambda target: self.editors[target].read(target), self.editors.__getitem__)

    def read_page(self, file_id, offset, ident):
        args = {'file_id': file_id}
        if offset is not None:
            args['offset_bytes'] = offset
        self.calls.notification('item/started', notification(READ, ident, args))
        self.calls.request(request(READ, ident, args), TURN)
        reply = self.wire[-1]['result']['contentItems']
        self.calls.notification('item/completed', notification(READ, ident, args, done=True, result=reply))
        return reply

    def test_overlapping_reads_match_each_callback_and_can_straddle_an_edit(self):
        for architecture, planned in (('arm64',False),('arm64',True),('x64',True)):
            with self.subTest(architecture=architecture, planned=planned):
                self.setUp()
                for editor in self.editors.values():
                    editor.launch = replace(editor.launch,architecture=architecture)
                if planned:
                    calls = self.calls
                    first_id, second_id = 'file-1','file-2'
                else:
                    first_id = second_id = 'approved-file'
                    target = self.targets[0]
                    editor = self.editors[target]
                    editor.current = INITIAL
                    self.initial[target] = INITIAL
                    calls = FileEditCalls(self.channel,THREAD,target,editor.read,editor,
                                          arm64=True,preimage_sha256=digest(editor.current))
                files = [first_id,first_id,second_id]
                starts = [notification(READ,f'overlap-{number}',{'file_id':file_id})
                          for number,file_id in enumerate(files)]
                edit = dict(file_id=first_id,before_sha256=digest(self.initial[self.targets[0]]),
                            new_text='approved change')
                with self.assertRaises(RecordError):
                    calls.notification('item/started',notification(EDIT_TOOL,'write-too-early',edit))
                for item in starts:
                    calls.notification('item/started',item)
                with self.assertRaises(RecordError):
                    calls.notification('item/started',starts[0])
                with self.assertRaises(RecordError):
                    calls.notification('item/completed',dict(starts[0],status='completed',success=True))
                results = {}
                for item in reversed(starts):
                    tool_request = request(READ,item['id'],item['arguments'])
                    calls.request(tool_request,TURN)
                    results[item['id']] = self.wire[-1]['result']['contentItems']
                    with self.assertRaises(RecordError):
                        calls.request(tool_request,TURN)
                for number in (1,2,0):
                    item = starts[number]
                    reply = results[item['id']]
                    done = dict(item,status='completed',success=True,contentItems=reply)
                    with self.assertRaises(RecordError):
                        calls.notification('item/completed',dict(done,id='foreign-call'))
                    with self.assertRaises(RecordError):
                        calls.notification('item/completed',dict(done,contentItems=[]))
                    if planned:
                        wrong_id = second_id if item['arguments']['file_id'] == first_id else first_id
                        with self.assertRaises(RecordError):
                            calls.notification('item/completed',dict(done,arguments={'file_id':wrong_id}))
                    calls.notification('item/completed',done)
                    with self.assertRaises(RecordError):
                        calls.notification('item/completed',done)
                calls.notification('item/started',notification(EDIT_TOOL,'write-after-reads',edit))
                read = {'file_id':first_id}
                calls.notification('item/started',notification(READ,'old-version',read))
                calls.notification('item/started',notification(READ,'new-version',read))
                calls.request(request(READ,'old-version',read),TURN)
                old_reply = self.wire[-1]['result']['contentItems']
                calls.request(request(EDIT_TOOL,'write-after-reads',edit),TURN)
                calls.request(request(READ,'new-version',read),TURN)
                new_reply = self.wire[-1]['result']['contentItems']
                self.assertIn(edit['before_sha256'],old_reply[0]['text'])
                self.assertIn(digest(b'approved change'),new_reply[0]['text'])
                self.assertEqual(new_reply[-1]['text'],'approved change')
                with self.assertRaises(RecordError):
                    calls.notification('item/completed',notification(READ,'old-version',read,
                                                                    done=True,result=new_reply))
                calls.notification('item/completed',notification(READ,'new-version',read,
                                                                done=True,result=new_reply))
                calls.notification('item/completed',notification(EDIT_TOOL,'write-after-reads',edit,done=True))
                with self.assertRaises(RecordError):
                    calls.postimages()
                calls.notification('item/completed',notification(READ,'old-version',read,
                                                                done=True,result=old_reply))
                self.assertEqual(calls.postimages()[self.targets[0]],digest(b'approved change'))
                with self.assertRaises(RecordError):
                    calls.notification('item/started',notification(EDIT_TOOL,'write-after-reads',edit))

    def test_distinct_file_edits_are_dispatched_serially_and_complete_independently(self):
        for architecture in ('arm64','x64'):
            with self.subTest(architecture=architecture):
                self.setUp()
                edits, active, returned, dispatched = {}, {}, {}, []
                for number, target in enumerate(self.targets[:2],1):
                    file_id = f'file-{number}'
                    editor = self.editors[target]
                    editor.launch = replace(editor.launch,architecture=architecture)
                    self.read_page(file_id,0,f'initial-{number}')
                    apply = editor.apply
                    def track(*args, apply=apply, file_id=file_id, **kwargs):
                        dispatched.append(file_id)
                        return apply(*args, **kwargs)
                    editor.apply = track
                    edits[file_id] = {'file_id':file_id,'before_sha256':digest(self.initial[target]),
                                      'new_text':f'edit {number}'}
                    active[file_id] = {'file_id':file_id}
                    self.calls.notification('item/started',notification(EDIT_TOOL,file_id,edits[file_id]))
                    self.calls.notification('item/started',notification(READ,f'read-{file_id}',active[file_id]))
                self.assertEqual(dispatched,[])
                with self.assertRaises(RecordError):
                    self.calls.notification('item/started',notification(EDIT_TOOL,'double-write',edits['file-1']))

                for file_id in ('file-2','file-1'):
                    self.calls.request(request(EDIT_TOOL,file_id,edits[file_id]),TURN)
                    self.calls.request(request(READ,f'read-{file_id}',active[file_id]),TURN)
                    returned[file_id] = self.wire[-1]['result']['contentItems']
                self.assertEqual(dispatched,['file-2','file-1'])
                for file_id in ('file-2','file-1'):
                    self.calls.notification('item/completed',notification(EDIT_TOOL,file_id,edits[file_id],done=True))
                    self.assertEqual(returned[file_id][-1]['text'],edits[file_id]['new_text'])
                    self.calls.notification('item/completed',notification(READ,f'read-{file_id}',active[file_id],
                                                                          done=True,result=returned[file_id]))
                expected = dict(self.initial)
                for position, row in enumerate(edits.values()):
                    expected[self.targets[position]] = row['new_text'].encode('utf-8')
                self.assertEqual(self.calls.postimages(),{path:digest(raw) for path,raw in expected.items()})
                children = [child for editor in self.editors.values() for child in editor.children]
                self.assertEqual(len(self.calls.closed_digest(children)),64)
                stale = dict(edits['file-1'],new_text='stale result')
                self.calls.notification('item/started',notification(EDIT_TOOL,'stale-edit',stale))
                with self.assertRaises(RecordError):
                    self.calls.request(request(EDIT_TOOL,'stale-edit',stale),TURN)
                self.assertEqual(dispatched,['file-2','file-1'])

    def test_read_request_cannot_replace_zero_offset_with_false(self):
        args = {'file_id':'file-1', 'offset_bytes':0}
        self.channel.work_progress = {}
        self.calls.notification('item/started', notification(READ,'first',args))
        with self.assertRaises(RecordError):
            self.calls.request(request(READ,'first',dict(args,offset_bytes=False)),TURN)
        self.assertEqual(self.channel.work_check,'approved-read-request')
        self.assertEqual(self.wire,[])

    def test_read_completion_cannot_replace_zero_offset_with_false(self):
        args = {'file_id':'file-1', 'offset_bytes':0}
        self.channel.work_progress = {}
        self.calls.notification('item/started', notification(READ,'first',args))
        self.calls.request(request(READ,'first',args),TURN)
        reply = self.wire[0]['result']['contentItems']
        self.assertEqual(reply[-1]['text'].encode(),self.initial[self.targets[0]][:2047])
        with self.assertRaises(RecordError):
            self.calls.notification('item/completed', notification(
                READ,'first',dict(args,offset_bytes=False),done=True,result=reply))
        self.assertEqual(self.channel.work_check,'approved-read-completion')
        self.assertEqual(len(self.wire),1)

    def test_page_continuation_can_overlap_first_completion_but_cannot_change_version(self):
        args = {'file_id':'file-1','offset_bytes':0}
        self.calls.notification('item/started', notification(READ,'first',args))
        self.calls.request(request(READ,'first',args),TURN)
        first = self.wire[-1]['result']['contentItems']
        tail_args = {'file_id':'file-1','offset_bytes':2047}
        self.calls.notification('item/started',notification(READ,'tail',tail_args))
        self.calls.request(request(READ,'tail',tail_args),TURN)
        tail = self.wire[-1]['result']['contentItems']
        with self.assertRaises(RecordError):
            self.calls.notification('item/completed',notification(READ,'tail',tail_args,done=True,result=first))
        self.calls.notification('item/completed',notification(READ,'tail',tail_args,done=True,result=tail))
        self.calls.notification('item/completed',notification(READ,'first',args,done=True,result=first))
        self.assertEqual(first[0],tail[0])
        self.assertTrue(tail[-1]['text'].startswith('가'))
        boundary = 2047 + len(tail[-1]['text'].encode())
        self.read_page('file-1',0,'restart-before-next')
        self.assertEqual(self.read_page('file-1',boundary,'still-current')[0],first[0])
        self.calls.notification('item/started',notification(READ,'old-ticket',tail_args))

        target = self.targets[0]
        args = dict(file_id='file-1',before_sha256=digest(self.initial[target]),
                    old_text='이전 문장 1',new_text='편집 끝')
        self.calls.notification('item/started',notification(EDIT_TOOL,'new',args))
        self.calls.request(request(EDIT_TOOL,'new',args),TURN)
        self.calls.notification('item/completed',notification(EDIT_TOOL,'new',args,done=True))
        with self.assertRaises(RecordError):
            self.calls.notification('item/started',notification(READ,'old-page',dict(
                file_id='file-1',offset_bytes=2047)))
        latest = self.read_page('file-1',0,'new-page')
        self.assertIn(digest(self.editors[target].current),latest[0]['text'])
        with self.assertRaises(RecordError):
            self.calls.request(request(READ,'old-ticket',tail_args),TURN)
        self.assertEqual(self.read_page('file-1',2047,'new-ticket')[0],latest[0])

    def test_outstanding_read_limit_is_not_a_lifetime_limit(self):
        from colvia.platforms.windows_codex_edit_calls import MAX_ACTIVE_READS

        args = {'file_id':'file-1'}
        for number in range(MAX_ACTIVE_READS):
            self.calls.notification('item/started',notification(READ,f'pending-{number}',args))
        with self.assertRaises(RecordError):
            self.calls.notification('item/started',notification(READ,'past-limit',args))
        for number in reversed(range(MAX_ACTIVE_READS)):
            ident = f'pending-{number}'
            self.calls.request(request(READ,ident,args),TURN)
            content = self.wire[-1]['result']['contentItems']
            self.calls.notification('item/completed',notification(READ,ident,args,done=True,result=content))
        self.read_page('file-1',None,'fresh-after-limit')
        self.assertFalse(self.calls.pending)

    def test_path_as_tool_id_is_refused_and_only_the_stage_is_reported(self):
        self.channel.work_progress = {}
        args = {'file_id': self.targets[0], 'before_sha256': digest(self.initial[self.targets[0]]),
                'new_text': 'synthetic replacement'}
        with self.assertRaisesRegex(RecordError, 'scoped-git-codex-file-callback-unproven') as caught:
            self.calls.notification('item/started', notification(EDIT_TOOL, 'invalid-path', args))
        record_channel_refusal(self.channel, caught.exception)
        self.assertEqual(self.channel.work_progress, {'first_refusal': {
            'stage': 'planned-file-notification-route', 'code': 'scoped-git-codex-file-callback-unproven'}})
        self.assertEqual(self.wire, [])
        self.assertEqual({target: editor.current for target, editor in self.editors.items()}, self.initial)

    def test_three_large_unicode_files_preserve_unedited_bytes_and_bind_child_receipts(self):
        expected = {}
        members = []
        for number, target in enumerate(self.targets, 1):
            file_id = f'file-{number}'
            first = self.read_page(file_id, 0, f'first-{number}')
            self.assertEqual(first[-1]['text'], 'x'*2047)
            self.assertTrue(first[1]['text'].endswith('Next byte offset: 2047'))
            following = self.read_page(file_id, 2047, f'second-{number}')
            self.assertTrue(following[-1]['text'].startswith('가'))
            self.assertEqual(first[0], following[0])
            old, new = f'이전 문장 {number}', f'승인된 수정 {number}'
            args = dict(file_id=file_id, before_sha256=digest(self.initial[target]), old_text=old, new_text=new)
            ident = f'edit-{number}'
            self.calls.notification('item/started', notification(EDIT_TOOL, ident, args))
            self.calls.request(request(EDIT_TOOL, ident, args), TURN)
            self.calls.notification('item/completed', notification(EDIT_TOOL, ident, args, done=True))
            replacement = self.initial[target].replace(old.encode(), new.encode())
            self.assertEqual(self.editors[target].current, replacement)
            expected[target] = digest(replacement)
            members.append(JobMemberIdentity(20+number, 5, 'd'*64))
        self.assertEqual(self.calls.postimages(), expected)
        self.assertEqual(len(self.calls.closed_digest(members)), 64)
        with self.assertRaises(RecordError):
            self.calls.closed_digest(members[:-1])

    def change_first_file(self):
        self.read_page('file-1', 0, 'first-read')
        args = {'file_id': 'file-1', 'before_sha256': digest(self.initial[self.targets[0]]),
                'old_text': '이전 문장 1', 'new_text': '수정한 문장 1'}
        self.calls.notification('item/started', notification(EDIT_TOOL, 'first-edit', args))
        self.calls.request(request(EDIT_TOOL, 'first-edit', args), TURN)
        self.calls.notification('item/completed', notification(EDIT_TOOL, 'first-edit', args, done=True))
        return self.editors[self.targets[0]]

    def test_verify_edited_bytes_and_seal_without_another_write(self):
        editor = self.change_first_file()
        file_id = {'file_id': 'file-1'}
        changes = self.calls.postimages()
        proof = self.calls.closed_digest(editor.children)
        for item in (
            notification(READ, 'invalid-file', {'file_id': str(self.targets[0])}),
            notification(READ, 'first-read', file_id),
            notification(READ, 'old-offset', {**file_id, 'offset_bytes': 2047}),
            notification(READ, 'outside', {'file_id': 'unapproved-file'}),
        ):
            with self.subTest(item=item['id']), self.assertRaises(RecordError):
                self.calls.notification('item/started', item)
        first = self.read_page('file-1', 0, 'verify-first')
        self.assertEqual(first[0]['text'], 'Approved copy SHA-256 '+digest(editor.current))
        following = self.read_page('file-1', 2047, 'verify-next')
        self.assertEqual(first[0], following[0])
        self.assertIn('수정한 문장 1', following[-1]['text'])
        self.assertEqual(self.read_page('file-1', 0, 'verify-again'), first)
        self.assertEqual(self.read_page('file-1', 2047, 'verify-again-next'), following)
        self.assertEqual(self.read_page('file-1', 0, 'verify-third'), first)
        with self.assertRaises(RecordError):
            self.read_page('file-1', 0, 'verify-again')
        self.assertEqual(self.calls.postimages(), changes)
        self.assertEqual(self.calls.closed_digest(editor.children), proof)
        self.assertEqual(len(editor.children), 1)

    def test_long_initial_copy_can_be_read_again_and_interleaved_between_files(self):
        first = self.read_page('file-1', None, 'a-first')
        other = self.read_page('file-2', 0, 'b-first')
        self.assertNotEqual(first[0], other[0])
        self.assertEqual(self.read_page('file-1', 0, 'a-again'), first)
        target = self.initial[self.targets[0]]
        for sweep in range(2):
            collected = bytearray()
            offset = 0
            while offset < len(target):
                items = self.read_page('file-1', offset, f'sweep-{sweep}-{offset}')
                self.assertEqual(items[0], first[0])
                part = items[-1]['text'].encode('utf-8')
                self.assertTrue(part)
                collected.extend(part)
                offset += len(part)
            self.assertEqual(bytes(collected), target)

    def test_reediting_back_to_an_earlier_hash_cannot_reuse_either_old_cursor(self):
        editor = self.change_first_file()
        original = self.initial[self.targets[0]]
        changed = editor.current
        before = self.read_page('file-1', 0, 'verify-b')
        self.assertIn(digest(changed), before[0]['text'])
        args = {'file_id': 'file-1', 'before_sha256': digest(changed),
                'old_text': '수정한 문장 1', 'new_text': '이전 문장 1'}
        self.calls.notification('item/started', notification(EDIT_TOOL, 'revert', args))
        self.calls.request(request(EDIT_TOOL, 'revert', args), TURN)
        self.calls.notification('item/completed', notification(EDIT_TOOL, 'revert', args, done=True))
        self.assertEqual(editor.current, original)
        with self.assertRaises(RecordError):
            self.read_page('file-1', 2047, 'old-cursor')
        fresh = self.read_page('file-1', 0, 'verify-a')
        self.assertIn(digest(original), fresh[0]['text'])
        self.assertIn('이전 문장 1', self.read_page('file-1', 2047, 'verify-a-next')[-1]['text'])
        self.assertEqual(self.calls.postimages()[self.targets[0]], digest(original))

    def test_new_edit_uses_latest_receipt_and_rejects_write_replays(self):
        editor = self.change_first_file()
        latest = digest(editor.current)
        change = {'file_id': 'file-1', 'before_sha256': latest,
                  'old_text': '수정한 문장 1', 'new_text': '다시 수정한 문장 1'}
        with self.assertRaises(RecordError):
            self.calls.notification('item/started', notification(EDIT_TOOL, 'first-edit', change))
        self.calls.notification('item/started', notification(EDIT_TOOL, 'second-edit', change))
        with self.assertRaises(RecordError):
            self.calls.notification('item/started', notification(EDIT_TOOL, 'concurrent-write', change))
        self.calls.request(request(EDIT_TOOL, 'second-edit', change), TURN)
        with self.assertRaises(RecordError):
            self.calls.request(request(EDIT_TOOL, 'second-edit', change), TURN)
        self.calls.notification('item/completed', notification(EDIT_TOOL, 'second-edit', change, done=True))
        self.assertEqual(len(editor.children), 2)
        self.assertIn('다시 수정한 문장 1', editor.current.decode())
        verified = self.read_page('file-1', 0, 'verify-second-edit')
        self.assertIn(digest(editor.current), verified[0]['text'])
        self.assertEqual(self.calls.postimages()[self.targets[0]], digest(editor.current))
        self.assertEqual(len(self.calls.closed_digest(editor.children)), 64)

    def test_stale_hash_cannot_start_another_write(self):
        editor = self.change_first_file()
        current = editor.current
        stale = {'file_id': 'file-1', 'before_sha256': digest(self.initial[self.targets[0]]),
                 'old_text': '수정한 문장 1', 'new_text': 'unapproved reapplication'}
        self.calls.notification('item/started', notification(EDIT_TOOL, 'stale-edit', stale))
        with self.assertRaises(RecordError):
            self.calls.request(request(EDIT_TOOL, 'stale-edit', stale), TURN)
        self.assertEqual(editor.current, current)
        self.assertEqual(len(editor.children), 1)

    def test_tampered_postimage_cannot_be_read_or_sealed(self):
        editor = self.change_first_file()
        editor.current = b'not written by the approved editor'
        args = {'file_id': 'file-1'}
        observed = len(self.wire)
        self.calls.notification('item/started', notification(READ, 'verify', args))
        with self.assertRaises(RecordError):
            self.calls.request(request(READ, 'verify', args), TURN)
        self.assertEqual(len(self.wire), observed)
        with self.assertRaises(RecordError):
            self.calls.closed_digest(editor.children)

    def test_a_partial_edit_requires_a_unique_anchor_and_an_approved_file(self):
        self.read_page('file-1', 0, 'first')
        with self.assertRaises(RecordError):
            self.read_page('file-1', 2048, 'wrong-offset')
        target = self.targets[0]
        args = dict(file_id='outside', before_sha256=digest(self.initial[target]), old_text='xxx', new_text='changed')
        with self.assertRaises(RecordError):
            self.calls.notification('item/started', notification(EDIT_TOOL, 'outside', args))
        args['file_id'] = 'file-1'
        self.calls.notification('item/started', notification(EDIT_TOOL, 'edit', args))
        with self.assertRaises(RecordError):
            self.calls.request(request(EDIT_TOOL, 'edit', args), TURN)
        self.assertEqual(self.editors[target].current, self.initial[target])


class Arm64OrdinaryFileWorker(unittest.TestCase):
    def setUp(self):
        self.wire = []
        self.channel = SimpleNamespace(thread_id=THREAD, work_turn_id=TURN, _send=self.wire.append)
        self.editor = FixtureEditor(self.channel)
        self.calls = FileEditCalls(self.channel, THREAD, TARGET, self.editor.read, self.editor, arm64=True,
                                   preimage_sha256=digest(INITIAL))
        self.edit = {'file_id':'approved-file','before_sha256':digest(INITIAL),'new_text':CHANGED.decode()}

    def read(self, call_id='read', expected=INITIAL):
        self.calls.notification('item/started', notification(READ, call_id, INPUT))
        self.calls.request(request(READ, call_id, INPUT), TURN)
        reply = self.wire[-1]['result']['contentItems']
        self.assertEqual(reply, [{'type': 'inputText', 'text': 'Approved copy SHA-256 ' + digest(expected)},
                                 {'type': 'inputText', 'text': expected.decode()}])
        self.assertNotIn(TARGET, str(self.wire))
        self.calls.notification('item/completed', notification(READ, call_id, INPUT, done=True, result=reply))

    def test_same_approved_copy_requires_read_edit_and_its_closed_child(self):
        self.read()
        self.calls.notification('item/started', notification(EDIT_TOOL, 'edit', self.edit))
        self.calls.request(request(EDIT_TOOL, 'edit', self.edit), TURN)
        self.calls.notification('item/completed', notification(EDIT_TOOL, 'edit', self.edit, done=True))
        self.assertEqual(self.calls.postimages(), {TARGET:digest(CHANGED)})
        self.assertIsNone(self.editor.binding.grant_sha256)
        self.assertEqual(self.editor.binding.turn, TURN)
        self.assertEqual(len(self.calls.closed_digest((CHILD,))), 64)
        with self.assertRaises(RecordError):
            self.calls.closed_digest(())

    def test_first_edit_can_use_a_verified_read_before_its_completion_arrives(self):
        self.calls.notification('item/started', notification(READ,'first-read',INPUT))
        self.calls.notification('item/started', notification(EDIT_TOOL,'first-edit',self.edit))
        self.calls.request(request(READ,'first-read',INPUT),TURN)
        reply = self.wire[-1]['result']['contentItems']
        self.calls.request(request(EDIT_TOOL,'first-edit',self.edit),TURN)
        self.calls.notification('item/completed', notification(EDIT_TOOL,'first-edit',self.edit,done=True))
        with self.assertRaises(RecordError):
            self.calls.postimages()
        self.calls.notification('item/completed', notification(READ,'first-read',INPUT,done=True,result=reply))
        self.assertEqual(self.calls.postimages(),{TARGET:digest(CHANGED)})

    def test_arm64_single_file_can_verify_a_confirmed_edit(self):
        self.read()
        self.read('initial-repeat')
        self.read('initial-third')
        self.calls.notification('item/started', notification(EDIT_TOOL, 'edit', self.edit))
        self.calls.request(request(EDIT_TOOL, 'edit', self.edit), TURN)
        self.read('during-edit', CHANGED)
        self.calls.notification('item/completed', notification(EDIT_TOOL, 'edit', self.edit, done=True))
        proof = self.calls.closed_digest((CHILD,))
        with self.assertRaises(RecordError):
            self.calls.notification('item/started', notification(READ, 'read', INPUT))
        self.calls.notification('item/started', notification(READ, 'verify', INPUT))
        with self.assertRaises(RecordError):
            self.calls.request(request(READ, 'verify', INPUT, turn='foreign'), TURN)
        self.calls.request(request(READ, 'verify', INPUT), TURN)
        reply = self.wire[-1]['result']['contentItems']
        self.assertEqual(reply, [{'type': 'inputText', 'text': 'Approved copy SHA-256 '+digest(CHANGED)},
                                 {'type': 'inputText', 'text': CHANGED.decode()}])
        self.calls.notification('item/completed', notification(READ, 'verify', INPUT, done=True, result=reply))
        self.read('verify-again', CHANGED)
        self.read('verify-third', CHANGED)
        with self.assertRaises(RecordError):
            self.calls.notification('item/started', notification(READ, 'verify-again', INPUT))
        self.assertEqual(self.calls.closed_digest((CHILD,)), proof)
        self.assertEqual(len(self.editor.children), 1)

    def test_arm64_single_file_first_read_matches_the_approved_preimage(self):
        self.editor.current = b'unapproved bytes before the first read'
        self.calls.notification('item/started', notification(READ, 'first', INPUT))
        with self.assertRaises(RecordError):
            self.calls.request(request(READ, 'first', INPUT), TURN)
        self.assertEqual(self.wire, [])

    def test_outside_read_wrong_turn_and_unconfirmed_read_cannot_edit(self):
        with self.assertRaises(RecordError):
            self.calls.notification('item/started', notification(EDIT_TOOL, 'edit', self.edit))
        with self.assertRaises(RecordError):
            self.calls.notification('item/started', notification(READ, 'read', {'file_id':r'C:\Original\secret.js'}))
        self.calls.notification('item/started', notification(READ, 'read', INPUT))
        with self.assertRaises(RecordError):
            self.calls.request(request(READ, 'read', INPUT, turn='foreign'), TURN)
        with self.assertRaises(RecordError):
            self.calls.request(request(READ, 'read', {**INPUT, 'path':r'C:\Original\secret.js'}), TURN)
        with self.assertRaises(RecordError):
            self.calls.notification('item/completed', notification(READ, 'read', INPUT, done=True, result=[]))
        self.calls.notification('item/started', notification(EDIT_TOOL,'edit',self.edit))
        with self.assertRaises(RecordError):
            self.calls.request(request(EDIT_TOOL,'edit',self.edit),TURN)
        self.assertEqual(self.wire, [])
        self.assertEqual(self.editor.current, INITIAL)

    def test_projection_changed_after_read_cannot_be_replaced(self):
        self.read()
        self.editor.current = b'unplanned change\n'
        changed = dict(self.edit,before_sha256=digest(self.editor.current))
        self.calls.notification('item/started', notification(EDIT_TOOL, 'edit', changed))
        with self.assertRaises(RecordError):
            self.calls.request(request(EDIT_TOOL, 'edit', changed), TURN)
        self.assertIsNone(self.editor.binding)
        self.assertEqual(len(self.wire), 1)

    def test_pseudonym_does_not_accept_the_ordinary_file_read(self):
        calls = FileEditCalls(self.channel, THREAD, TARGET, self.editor.read, self.editor,
                              pseudonym_work=object(), arm64=True)
        with self.assertRaises(RecordError):
            calls.notification('item/started', notification(READ, 'read', INPUT))
        self.assertEqual(self.wire, [])


def notice(method, **params):
    return {'method':method,'params':{'threadId':THREAD,'turnId':TURN,**params}}


class PseudonymPort:
    initial = digest(INITIAL)
    commitment = 'c'*64
    grant = {'project_id':'p','document_id':'d','copy_id':'c','result_id':'r'}
    copy = {'status':'ready','copy_id':'c','markdown':'anonymous','before_sha256':digest(INITIAL)}
    def __init__(self):
        self.delivered = False

    def copy_response(self, thread, turn, part):
        return self.copy

    def delivered_to(self, thread, turn):
        if (thread, turn) != (THREAD, TURN):
            raise AssertionError('foreign delivery')
        self.delivered = True

    def authorize_edit(self, thread, turn, _target):
        if not self.delivered or (thread, turn) != (THREAD, TURN):
            raise AssertionError('copy was not delivered for the edit')

    def check_text(self, text):
        if text != CHANGED.decode():
            raise AssertionError('unexpected edit')

    def finish(self, postimage):
        if not self.delivered or postimage != digest(CHANGED):
            raise AssertionError('copy delivery or approved edit was not verified')


class Arm64FileWorkerReceiver(unittest.TestCase):
    def test_pseudonym_ready_reply_drives_full_and_followup_edits(self):
        for stale_digest in (False, True):
            with self.subTest(stale_digest=stale_digest):
                self.replay_pseudonym_ready(stale_digest=stale_digest)

    def test_pseudonym_empty_target_accepts_explicit_empty_anchor(self):
        self.replay_pseudonym_ready(stale_digest=False, empty_target=True)

    def replay_pseudonym_ready(self, *, stale_digest, empty_target=False):
        replies = []

        def send(_handle, payload):
            replies.append(json.loads(payload))
            return len(payload)

        channel = StartupChannel(SimpleNamespace(write_pipe=send), None, 1, 2, 3, monotonic()+4)
        channel.thread_id = THREAD
        channel.work_progress = {}
        target = r'C:\Work\editing\notes.md'
        editor = FixtureEditor(channel, target)
        editor.launch = replace(editor.launch, pseudonym=True)
        initial = b'' if empty_target else INITIAL
        editor.current = initial
        approved = editor.launch.writes[0]
        markdown = '# Approved synthetic copy\n'
        replacement = '# Approved edit\nNext review\n'
        final = replacement.replace('Next review', 'Review confirmed')
        registration = SimpleNamespace(sha256='a'*64)
        grant = {
            'work':'fixture', 'target':approved.name, 'registration_sha256':registration.sha256,
            'project_id':'fixture-project', 'document_id':'fixture-document',
            'copy_id':'fixture-copy', 'result_id':'fixture-result',
            'source_sha256':digest(b'synthetic-original'), 'names_sha256':digest(b'{}'),
        }
        raw = canonical_bytes(grant)
        root = Path('/fixture') / 'pseudonym-work' / digest(raw)
        files = Mock()
        files.read.return_value = raw
        files.exists.return_value = False
        service = SimpleNamespace(authority=SimpleNamespace(root=root.parent.parent, files=files),
                                  current_binding=lambda: (registration, None))
        plan = SimpleNamespace(payload={'pseudonym_grant':digest(raw), 'work':grant['work'],
                                        'preimages':{approved.name:{}}})
        driver = SimpleNamespace(prepare=lambda: markdown, ready=lambda: True,
                                 safe_for_agent=lambda text: text == markdown,
                                 safe_for_result=lambda text: text in (replacement, final))
        work = PseudonymWork(service,plan,lambda: None,lambda: editor.current,driver,digest(initial))
        edits = FileEditCalls(channel, THREAD, approved, editor.read, editor, arm64=True,
                              pseudonym_work=work, namespace='colvia')
        calls = PseudonymCalls(channel, THREAD, work, edits)

        def exchange(tool, ident, args):
            start = dict(notification(tool, ident, args), namespace='colvia')
            yield notice('item/started', item=start)
            frame = request(tool, ident, args)
            frame['params'].update(namespace='colvia', supportedResultFormat='structuredContent')
            yield frame
            reply = replies[-1]
            self.assertEqual(reply['id'], frame['id'])
            rejected = stale_digest and ident == 'adjust'
            self.assertIs(reply['result']['success'], not rejected)
            items = reply['result']['contentItems']
            end = dict(notification(tool, ident, args, done=True, result=items), namespace='colvia')
            if rejected:
                self.assertEqual(json.loads(items[0]['text'])['before_sha256'],digest(replacement.encode()))
                self.assertEqual(editor.current, replacement.encode())
                end.update(status='failed',success=False)
            yield notice('item/completed', item=end)

        def peer():
            yield {'id':1,'result':{'turn':{'id':TURN,'status':'inProgress'}}}
            yield notice('turn/started', turn={'id':TURN,'status':'inProgress'})
            yield from exchange('prepare_copy','prepare',
                                {key:grant[key] for key in ('project_id','document_id','copy_id')})
            ready = json.loads(replies[-1]['result']['contentItems'][0]['text'])
            self.assertEqual(ready, {'status':'ready','copy_id':grant['copy_id'],
                                     'file_id':'approved-file','before_sha256':digest(initial),
                                     'markdown':markdown,'target_empty':empty_target})
            edit = {'file_id':ready['file_id'],'before_sha256':ready['before_sha256'],'new_text':replacement}
            if empty_target:
                edit['old_text'] = ''
            yield from exchange(EDIT_TOOL,'replace',edit)
            after = json.loads(replies[-1]['result']['contentItems'][0]['text'])['after_sha256']
            self.assertEqual(after, digest(replacement.encode()))
            ids = {key:grant[key] for key in ('project_id','document_id','copy_id')}
            copy = exchange('prepare_copy','reread',dict(ids,part=1))
            result = exchange('read_result','result',dict(ids,sha256=after))
            yield next(copy)
            yield next(result)
            yield next(copy)
            copy_reply = replies[-1]['result']['contentItems']
            self.assertEqual(json.loads(copy_reply[0]['text'])['markdown'],markdown)
            copy_done = next(copy)
            yield next(result)
            result_reply = replies[-1]['result']['contentItems']
            self.assertEqual(json.loads(result_reply[0]['text'])['markdown'],replacement)
            yield from result
            yield copy_done
            yield from exchange(EDIT_TOOL,'adjust',
                                {'file_id':ready['file_id'],
                                 'before_sha256':ready['before_sha256'] if stale_digest else after,
                                 'old_text':'Next review','new_text':'Review confirmed'})
            if stale_digest:
                yield from exchange('read_result','unchanged',dict(ids,sha256=after))
                self.assertEqual(json.loads(replies[-1]['result']['contentItems'][0]['text'])['markdown'],replacement)
                yield from exchange(EDIT_TOOL,'corrected',{'file_id':ready['file_id'],
                    'before_sha256':after,'old_text':'Next review','new_text':'Review confirmed'})
            yield from exchange('read_result','latest',dict(ids,sha256=digest(final.encode())))
            self.assertEqual(json.loads(replies[-1]['result']['contentItems'][0]['text'])['markdown'],final)
            answer = {'id':'final','type':'agentMessage','phase':'final_answer',
                      'text':'The approved edit is complete.','moderation':None}
            yield notice('item/completed', item=answer)
            yield notice('turn/completed', turn={'id':TURN,'status':'completed','error':None,
                                                 'itemsView':'summary','items':[answer]})

        frames = peer()
        channel.frames = SimpleNamespace(get=lambda timeout: next(frames))
        outcome = _turn_result(channel,1,THREAD,None,launch=editor.launch,read_projection=editor.read,
                               edit_calls=calls)
        self.assertEqual(outcome, (TURN, (), {}, {target:digest(final.encode())}))
        self.assertEqual(editor.current, final.encode())
        self.assertEqual(editor.binding.grant_sha256, work.commitment)
        with self.assertRaises(RecordError):
            calls.closed_digest(editor.children[:1])
        self.assertEqual(len(calls.closed_digest(editor.children)), 64)
        self.assertEqual([reply['id'] for reply in replies],
                         ['prepare-request','replace-request','reread-request','result-request','adjust-request']
                         + (['unchanged-request','corrected-request'] if stale_digest else []) + ['latest-request'])
        self.assertTrue(files.read.call_args_list)
        self.assertTrue(all(call.args == (root/'grant.json',8192) for call in files.read.call_args_list))

    def test_distinct_edit_notification_checks_do_not_record_arguments(self):
        args = {'file_id':'approved-file', 'before_sha256':digest(INITIAL),
                'new_text':'private synthetic replacement'}
        for method, overrides, expected in (
            ('item/started', {'namespace':'foreign'}, 'edit-notification-tool'),
            ('item/started', {'id':'private synthetic id'}, 'edit-notification-id'),
            ('item/started', {'arguments':{**args, 'file_id':'private synthetic path'}},
             'edit-notification-arguments-file-id'),
            ('item/started', {'arguments':{**args, 'unexpected':'private synthetic field'}},
             'edit-notification-arguments-fields'),
            ('item/started', {'arguments':{**args, 'old_text':None}},
             'edit-notification-arguments-anchor'),
            ('item/started', {'arguments':{**args, 'new_text':''}},
             'edit-notification-arguments-replacement'),
            ('item/started', {'status':'completed'}, 'edit-notification-start-binding'),
            ('item/completed', {}, 'edit-notification-completion-binding'),
        ):
            with self.subTest(check=expected):
                channel = SimpleNamespace(work_progress={})
                editor = FixtureEditor(channel)
                edits = FileEditCalls(channel, THREAD, TARGET, editor.read, editor,
                                      arm64=True, pseudonym_work=object(), namespace='colvia')
                item = dict(notification(EDIT_TOOL, 'edit', args), namespace='colvia')
                item.update(overrides)
                with self.assertRaises(RecordError) as refusal:
                    edits.notification(method, item)
                record_channel_refusal(channel, refusal.exception)
                self.assertEqual(channel.work_progress, {'first_refusal': {
                    'stage':expected, 'code':'scoped-git-codex-file-callback-unproven',
                }})
                self.assertEqual(editor.current, INITIAL)
                self.assertIsNone(editor.binding)

    def test_ordinary_and_pseudonym_edits_require_the_colvia_namespace(self):
        for pseudonym in (False, True):
            for namespace in (None, 'foreign'):
                with self.subTest(pseudonym=pseudonym, namespace=namespace):
                    self.replay(pseudonym, edit_namespace=namespace)

    def replay(self, pseudonym, *, blocked_tool=None, late_system_error=False, override_turn=None,
               edit_namespace='colvia', long_turn=False, architecture='arm64', overlap=False,
               refusal_stage=None):
        wire = []
        def send(_handle, payload):
            wire.append(json.loads(payload))
            return len(payload)

        channel = StartupChannel(SimpleNamespace(write_pipe=send), None, 1, 2, 3, monotonic()+1)
        channel.thread_id = THREAD
        channel.work_progress = {}
        editor = FixtureEditor(channel)
        work = PseudonymPort() if pseudonym else None
        editor.launch = replace(editor.launch,pseudonym=pseudonym,architecture=architecture,
                                expanded_file_worker=overlap)
        if overlap:
            calls = PlannedFileEdits(channel,THREAD,{'approved-file':(TARGET,digest(INITIAL))},
                                     editor.read,lambda _:editor,namespace='colvia')
        else:
            edits = FileEditCalls(channel,THREAD,TARGET,editor.read,editor,arm64=True,pseudonym_work=work,
                                  namespace='colvia',preimage_sha256=None if pseudonym else digest(INITIAL))
            calls = PseudonymCalls(channel,THREAD,work,edits) if pseudonym else edits

        def callback(name, ident, arguments, result=None, *, namespace=None):
            begin = notification(name, ident, arguments)
            end = notification(name, ident, arguments, done=True, result=result)
            frame = request(name, ident, arguments, turn=override_turn or TURN)
            if namespace:
                begin['namespace'] = end['namespace'] = frame['params']['namespace'] = namespace
            frame['params']['supportedResultFormat'] = 'structuredContent'
            return [notice('item/started', item=begin), frame, notice('item/completed', item=end)]

        frames = [{'id':1,'result':{'turn':{'id':TURN,'status':'inProgress'}}},
                  notice('turn/started', turn={'id':TURN,'status':'inProgress'})]
        if blocked_tool is not None:
            frames.append(notice('item/started', item={'type':blocked_tool,'id':'untrusted'}))
        if architecture == 'x64':
            channel.job_monitor = SimpleNamespace(sample=lambda **_:None,live_members=lambda:())
            check = {'id':'approved-check','type':'commandExecution','command':'read-only check',
                     'cwd':str(editor.launch.edit)}
            frames += [notice(method,item=check) for method in ('item/started','item/completed')]
        if pseudonym:
            ids = {key:value for key,value in work.grant.items() if key != 'result_id'}
            frames += callback('prepare_copy','prepare',ids,[{'type':'inputText','text':canonical_bytes(work.copy).decode()}],namespace='colvia')
        else:
            items = [{'type':'inputText','text':'Approved copy SHA-256 ' + digest(INITIAL)},
                     {'type':'inputText','text':INITIAL.decode()}]
            first_read = callback(READ,'read',INPUT,items,namespace='colvia')
            if overlap:
                other_read = callback(READ,'read-other',INPUT,items,namespace='colvia')
                frames += [first_read[0],other_read[0],other_read[1],first_read[1],other_read[2],first_read[2]]
            else:
                frames += first_read
        frames += callback(EDIT_TOOL,'edit',{'file_id':'approved-file','before_sha256':digest(INITIAL),
                                             'new_text':CHANGED.decode()},namespace=edit_namespace)
        if refusal_stage is not None:
            incomplete = callback(READ,'incomplete',INPUT,namespace='colvia')
            if refusal_stage == 'planned-file-request-id':
                incomplete[1]['id'] = first_read[1]['id']
            frames += incomplete[:2]
        answer = {'id':'final','type':'agentMessage','phase':'final_answer',
                  'text':'The approved edit is complete.','moderation':None}
        frames += [notice('item/completed',item=answer),
                   notice('turn/completed',turn={'id':TURN,'status':'completed','error':None,
                                                  'itemsView':'summary','items':[answer]})]
        if late_system_error:
            frames.append({'method':'thread/status/changed','params':{'threadId':THREAD,
                                                                         'status':{'type':'systemError'}}})
        channel.frames = Queue()
        for frame in frames:
            channel.frames.put_nowait(frame)
        if refusal_stage is not None:
            with self.assertRaises(RecordError) as caught:
                _turn_result(channel,1,THREAD,lambda *_:None,launch=editor.launch,read_projection=editor.read,
                             edit_calls=calls)
            record_channel_refusal(channel,caught.exception)
            self.assertEqual(channel.work_progress['first_refusal'],{'stage':refusal_stage,
                'code':'scoped-git-codex-file-callback-unproven'})
            self.assertTrue(calls.pending)
            self.assertEqual(editor.current,CHANGED)
            return
        if blocked_tool is not None or override_turn is not None or edit_namespace != 'colvia':
            with self.assertRaises(RecordError):
                _turn_result(channel,1,THREAD,None,launch=editor.launch,read_projection=editor.read,
                             edit_calls=calls)
            self.assertEqual(editor.current, INITIAL)
            if edit_namespace != 'colvia':
                self.assertEqual([item['id'] for item in wire],
                                 ['prepare-request' if pseudonym else 'read-request'])
            else:
                self.assertEqual(wire, [])
            return
        def finish():
            return _turn_result(channel,1,THREAD,lambda *_:None,launch=editor.launch,
                                read_projection=editor.read,edit_calls=calls)

        if long_turn:
            clock = [0]
            receive = channel.frames.get

            def delayed_frame(timeout):
                clock[0] += 14_400 if clock[0] == 82 else 41
                return receive(timeout=timeout)

            with (patch('colvia.platforms.windows_codex_startup_channel.time.monotonic',
                        side_effect=lambda: clock[0]),
                  patch.object(channel.frames, 'get', side_effect=delayed_frame)):
                channel.begin_work_turn()
                outcome = finish()
                self.assertGreater(clock[0], 14_400)
        else:
            outcome = finish()
        turn, claims, effects, postimages = outcome
        self.assertEqual((turn,effects,postimages),(TURN,{}, {TARGET:digest(CHANGED)}))
        if architecture == 'arm64':
            self.assertEqual(claims,())
            self.assertEqual(channel.work_turn_permission,'unconfirmed')
        else:
            self.assertEqual(len(claims),1)
            self.assertEqual(claims[0][0],'commandExecution')
        self.assertEqual(editor.binding.grant_sha256, work.commitment if pseudonym else None)
        self.assertEqual(len(calls.closed_digest((CHILD,))), 64)
        channel.work_turn_finished = True
        if late_system_error:
            with self.assertRaises(RecordError):
                channel.check_owned_work_tail()
        else:
            channel.check_owned_work_tail()

    def test_expanded_read_interleaving_seals_on_either_windows_architecture(self):
        for architecture in ('arm64','x64'):
            with self.subTest(architecture=architecture):
                self.replay(False,architecture=architecture,overlap=True)

    def test_reused_request_and_incomplete_turn_have_distinct_first_refusals(self):
        for architecture in ('arm64','x64'):
            for stage in ('planned-file-request-id','planned-file-turn-pending'):
                with self.subTest(architecture=architecture,stage=stage):
                    self.replay(False,architecture=architecture,overlap=True,refusal_stage=stage)

    def test_arm64_plain_and_pseudonym_turns_keep_policy_and_edit_proof(self):
        for pseudonym in (False, True):
            with self.subTest(pseudonym=pseudonym):
                self.replay(pseudonym)

    def test_arm64_plain_and_pseudonym_reach_review_inputs_after_four_hours_quiet(self):
        for pseudonym in (False, True):
            with self.subTest(pseudonym=pseudonym):
                self.replay(pseudonym, long_turn=True)

    def test_arm64_file_worker_rejects_unowned_tools_and_other_turn(self):
        for pseudonym in (False, True):
            for kind in ('commandExecution','fileChange'):
                with self.subTest(pseudonym=pseudonym,kind=kind):
                    self.replay(pseudonym,blocked_tool=kind)
            with self.subTest(pseudonym=pseudonym):
                self.replay(pseudonym,override_turn='foreign')

    def test_arm64_followup_thread_error_blocks_review(self):
        for pseudonym in (False, True):
            with self.subTest(pseudonym=pseudonym):
                self.replay(pseudonym,late_system_error=True)


class FileWorkerJobObservation(unittest.TestCase):
    def setUp(self):
        self.retained = self.member(None)
        self.retained._read_primary_token = Mock(return_value=TOKEN)
        handles = SimpleNamespace(pid=10, matches_assigned_child=lambda: True, members=lambda: (10,),
                                  snapshot=lambda: SimpleNamespace(total=1, active=1, root_exited=False),
                                  open_member=Mock(return_value=self.retained))
        self.monitor = JobMonitor(handles)
        self.addCleanup(self.monitor.close)
        self.monitor.before_turn()

    @staticmethod
    def member(token):
        return SimpleNamespace(identity=CHILD, observed_token=token, confirm_identity=lambda: CHILD,
                               _read_primary_token=Mock(side_effect=RecordError('token-already-observed')),
                               exited=lambda: False, close=Mock())

    def test_lifetime_child_count_can_exceed_the_simultaneous_count(self):
        from colvia.platforms.windows_job import JobSnapshot

        count = 1
        selected = None
        def open_member(pid, **_):
            self.assertEqual(pid,CHILD.pid)
            return selected

        handles = SimpleNamespace(pid=10,matches_assigned_child=lambda:True,members=lambda:(10,),
            snapshot=lambda:JobSnapshot(count,1,False),open_member=open_member)
        monitor = JobMonitor(handles,retain_closed_evidence=True)
        self.addCleanup(monitor.close)
        monitor.before_turn()
        members = []
        for number in range(130):
            ident = replace(CHILD,creation_filetime=CHILD.creation_filetime+number)
            exit_ready = [False]
            selected = SimpleNamespace(identity=ident,observed_token=TOKEN,observed_command_sha256=None,
                confirm_identity=lambda:ident,exited=lambda:exit_ready[0],
                exit_filetime=lambda:ident.creation_filetime+1,close=Mock())
            held = monitor.retain_edit_worker(selected)
            count += 1
            exit_ready[0] = True
            monitor.sample(force=True)
            held.close.assert_not_called()
            monitor.release_edit_worker(held)
            held.close.assert_called_once_with()
            members.append(ident)
        verified, coverage = monitor.finish(JobSnapshot(count,0,True))
        self.assertEqual(verified,tuple(sorted(members)))
        self.assertEqual(coverage['after_cleanup'].record(),dict(total=131,active=0,retained=131,unobserved=0))
        self.assertEqual(set(monitor.observed_tokens()),set(members))

    def test_retains_worker_with_matching_once_observed_audit_token(self):
        audited = self.member(TOKEN)
        self.assertIs(self.monitor.retain_edit_worker(audited), self.retained)
        audited._read_primary_token.assert_not_called()
        self.retained._read_primary_token.assert_called_once_with()

    def test_missing_or_different_audit_token_and_elevated_worker_are_refused(self):
        elevated = replace(TOKEN, elevated=True)
        for audited_token, retained_token in ((None, TOKEN), (replace(TOKEN, restricting_sids=False), TOKEN),
                                               (elevated, elevated)):
            with self.subTest(audited=audited_token, retained=retained_token):
                worker = self.member(audited_token)
                self.retained.observed_token = retained_token
                with self.assertRaises(RecordError):
                    self.monitor.retain_edit_worker(worker)
                worker._read_primary_token.assert_not_called()


class Arm64RoutingReady(unittest.TestCase):
    def test_pseudonym_start_registers_edit_and_document_tools_in_one_protocol_format(self):
        launch = replace(FixtureEditor(None).launch, pseudonym=True)
        grant = {key: f'approved-{key}' for key in ('project_id', 'document_id', 'copy_id', 'result_id')}
        responses = {
            'initialize': {'platformOs': 'windows', 'platformFamily': 'windows', 'codexHome': str(launch.home)},
            'account/read': {'account': {'type': 'chatgpt'}},
            'config/read': {}, 'experimentalFeature/list': {'data':[], 'nextCursor':None},
            'windowsSandbox/readiness': {'status': 'ready'},
            'mcpServerStatus/list': {},
        }
        captured = []

        def call(method, params):
            if method == 'thread/start':
                captured.append(params['dynamicTools'])
                raise RecordError('fixture-thread-start')
            return responses[method]

        channel = SimpleNamespace(call=call, notify=Mock(), protected_host=object())
        with (
            patch('colvia.platforms.windows_codex_scoped_startup.read_requirements'),
            patch('colvia.platforms.windows_codex_scoped_startup._config_admitted'),
            patch('colvia.platforms.windows_codex_scoped_startup._empty_mcp'),
            self.assertRaisesRegex(RecordError, 'fixture-thread-start'),
        ):
            inspect_startup(channel, launch, pseudonym_work=SimpleNamespace(grant=grant, initial=digest(INITIAL)))

        (namespace,), = captured
        self.assertEqual((namespace['type'], namespace['name']), ('namespace', 'colvia'))
        self.assertEqual([tool['name'] for tool in namespace['tools']],
                         [EDIT_TOOL, 'prepare_copy', 'read_result'])
        for tool in namespace['tools']:
            self.assertEqual(tool['type'], 'function')
            self.assertNotIn('namespace', tool)
        prepare = namespace['tools'][1]['inputSchema']
        self.assertEqual(prepare['required'], ['project_id', 'document_id', 'copy_id'])
        self.assertFalse(prepare['additionalProperties'])
        for key in prepare['required']:
            self.assertEqual(prepare['properties'][key]['enum'], [grant[key]])

    def test_arm64_file_worker_reuses_exact_routing_notice_before_reading_the_account(self):
        cases = (('workspaceRoutingReady', 'plus', True),
                 ('workspaceRoutingReady', 'new-provider-plan', True),
                 ('workspaceRoutingReady', None, True),
                 ('workspaceRoutingReady', 7, False),
                 ('unexpectedChange', 'plus', False))
        for pseudonym in (False, True):
            for reason, plan, valid in cases:
                with self.subTest(pseudonym=pseudonym, reason=reason, plan=plan):
                    launch = replace(FixtureEditor(None).launch,pseudonym=pseudonym)
                    channel = StartupChannel(None,None,None,None,None,0)
                    channel.protected_host = object()
                    channel.notify = Mock()

                    def call(method, params):
                        if method == 'initialize':
                            return dict(platformOs='windows',platformFamily='windows',codexHome=str(launch.home))
                        self.assertEqual((method,params),('account/read',{'refreshToken':False}))
                        frame = dict(jsonrpc='2.0',method='account/updated',emittedAtMs=1,
                                     params=dict(authMode='chatgpt',planType=plan,reason=reason))
                        channel._notification(frame)
                        return {'account':None}

                    channel.call = call
                    refusal = 'scoped-git-codex-login-required' if valid else 'scoped-git-codex-startup-transport-unproven'
                    with self.assertRaisesRegex(RecordError,refusal):
                        inspect_startup(channel,launch)
                    self.assertIs(channel.routing_ready_seen,valid)


if __name__ == '__main__':
    unittest.main()
