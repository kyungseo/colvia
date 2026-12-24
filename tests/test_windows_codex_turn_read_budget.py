"""Exercise successful and stalled reads through the Windows Codex turn receiver."""

from dataclasses import replace
import json
from pathlib import Path
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from colvia.codec import RecordError, canonical_bytes
from colvia.platforms.windows_codex_edit_calls import FileEditCalls, PlannedFileEdits
from colvia.platforms.windows_codex_file_editor import EDIT_TOOL
from colvia.platforms.windows_codex_first_work import _turn_result
from colvia.platforms.windows_codex_pseudonym_calls import PseudonymCalls
from colvia.platforms.windows_codex_startup_channel import StartupChannel
from colvia.platforms.windows_pseudonym_work import PSEUDONYM_RESULT_LIMIT, PseudonymWork

from test_windows_codex_x64_pseudonym_runtime import TARGET as X64_PSEUDONYM_TARGET, launch_scope
from test_windows_codex_arm64_file_worker import (
    CHANGED, INITIAL, INPUT, READ, TARGET, THREAD, TURN, FixtureEditor,
    digest, notice, notification, request,
)


class RepeatedWindowsTurnReads(unittest.TestCase):
    def replay(self, architecture, pseudonym=False, *, stalled=None):
        replies = []
        channel = StartupChannel(None, None, 1, 2, 3, monotonic()+20)
        channel._send = replies.append
        channel.thread_id = THREAD
        channel.work_progress = {}
        channel.begin_work_turn()
        target = TARGET.removesuffix('.js') + '.md' if pseudonym else TARGET
        if pseudonym and architecture == 'x64':
            target = X64_PSEUDONYM_TARGET
        editor = FixtureEditor(channel,target)
        expanded = architecture == 'x64' and not pseudonym
        editor.launch = replace(editor.launch, architecture=architecture, pseudonym=pseudonym,
                                expanded_file_worker=expanded)
        if pseudonym and architecture == 'x64':
            editor.launch = launch_scope()
        work = None
        expected = CHANGED
        source = '# Synthetic pseudonym copy\n'
        if pseudonym:
            editor.current = '가'.encode() * ((PSEUDONYM_RESULT_LIMIT-2)//3) + b'ab'
            expected = editor.current[:-2] + b'cd'
            self.assertEqual(len(expected), PSEUDONYM_RESULT_LIMIT)
            ids = {'project_id':'p','document_id':'d','copy_id':'c'}
            grant = dict(ids, work='fixture', target=editor.launch.writes[0].name,
                         registration_sha256='a'*64, result_id='fixture-result',
                         source_sha256=digest(b'fixture'), names_sha256=digest(b'{}'))
            raw = canonical_bytes(grant)
            files = Mock()
            files.read.return_value = raw
            files.exists.return_value = False
            service = SimpleNamespace(authority=SimpleNamespace(root=Path('/fixture'),files=files),
                                      current_binding=lambda: (SimpleNamespace(sha256='a'*64), None))
            plan = SimpleNamespace(payload={'pseudonym_grant':digest(raw),'work':'fixture',
                                            'preimages':{grant['target']:{}}})
            driver = SimpleNamespace(prepare=lambda: None if stalled == 'pending' else source, ready=lambda:True,
                                     safe_for_agent=lambda text:text == source,
                                     safe_for_result=lambda text:text.encode() == expected)
            work = PseudonymWork(service,plan,lambda:None,lambda:editor.current,driver,digest(editor.current))
        if expanded:
            calls = PlannedFileEdits(channel,THREAD,{'approved-file':(target,digest(INITIAL))},
                                    editor.read, lambda _:editor, namespace='colvia')
        else:
            calls = FileEditCalls(channel, THREAD, editor.launch.writes[0], editor.read, editor, arm64=architecture=='arm64',
                                 pseudonym_work=work, namespace='colvia',
                                 preimage_sha256=None if pseudonym else digest(INITIAL))
        if work is not None:
            calls = PseudonymCalls(channel,THREAD,work,calls)
        if architecture == 'x64':
            # The native owned check has its own fixture. This exercise starts with
            # that admission and tests the shared receiver and real read policies.
            calls.claims = lambda: ()

        def exchange(tool, ident, args):
            start = dict(notification(tool,ident,args),namespace='colvia')
            yield notice('item/started',item=start)
            frame = request(tool,ident,args)
            frame['params']['namespace'] = 'colvia'
            yield frame
            items = replies[-1]['result']['contentItems']
            done = dict(notification(tool,ident,args,done=True,result=items),namespace='colvia')
            yield notice('item/completed',item=done)

        def peer():
            yield {'id':1,'result':{'turn':{'id':TURN,'status':'inProgress'}}}
            yield notice('turn/started',turn={'id':TURN,'status':'inProgress'})
            if pseudonym:
                yield from exchange('prepare_copy','prepare',ids)
                if stalled == 'pending':
                    for index in range(700):
                        yield from exchange('prepare_copy',f'waiting-{index}',ids)
                    self.fail('A pending review incorrectly replenished the frame allowance')
                yield from exchange(EDIT_TOOL,'edit',{**INPUT,'before_sha256':digest(editor.current),
                                                    'old_text':'ab','new_text':'cd'})
                pieces = 0
                for number in range(10):
                    received = bytearray()
                    part = 1
                    while True:
                        yield from exchange('read_result',f'result-{number}-{part}',
                                            dict(ids,sha256=digest(expected),part=part))
                        result = json.loads(replies[-1]['result']['contentItems'][0]['text'])
                        self.assertEqual((result['sha256'],result['part']),(digest(expected),part))
                        received.extend(result['markdown'].encode())
                        if part == result['parts']:
                            pieces += part
                            break
                        part += 1
                    self.assertEqual(received, expected)
                self.assertGreater(pieces*3,2048)
            else:
                yield from exchange(READ,'preimage',INPUT)
                yield from exchange(EDIT_TOOL,'edit',{**INPUT,'before_sha256':digest(INITIAL),
                                                    'new_text':CHANGED.decode()})
                for index in range(700):
                    yield from exchange(READ,f'read-{index}',INPUT)
                    items = replies[-1]['result']['contentItems']
                    self.assertEqual(items[-1]['text'],CHANGED.decode())
                if stalled == 'noise':
                    for _ in range(2048):
                        yield notice('account/rateLimits/updated')
                    self.fail('Unrelated notifications incorrectly replenished the frame allowance')
            answer = {'id':'final','type':'agentMessage','phase':'final_answer',
                      'text':'The approved edit is complete.','moderation':None}
            yield notice('item/completed',item=answer)
            yield notice('turn/completed',turn={'id':TURN,'status':'completed','error':None,
                                               'itemsView':'summary','items':[answer]})

        frames = peer()
        channel.frames = SimpleNamespace(get=lambda timeout:next(frames))
        with patch.object(PseudonymWork,'verify_selected_source'):
            if stalled:
                with self.assertRaisesRegex(RecordError,'scoped-git-codex-work-unproven'):
                    _turn_result(channel,1,THREAD,None,launch=editor.launch,read_projection=editor.read,
                                 edit_calls=calls,owned_check=architecture=='x64')
                self.assertEqual(channel.work_check,'turn-frame-limit')
                if stalled == 'pending':
                    self.assertIsNone(editor.binding)
                return
            result = _turn_result(channel,1,THREAD,None,launch=editor.launch,read_projection=editor.read,
                                  edit_calls=calls,owned_check=architecture=='x64')
        self.assertEqual(result,(TURN,(),{},{target:digest(expected)}))
        self.assertEqual(editor.current,expected)
        self.assertEqual(len(calls.closed_digest(tuple(editor.children))),64)

    def test_ordinary_edits_and_repeated_reads_on_both_architectures(self):
        for architecture in ('arm64','x64'):
            with self.subTest(architecture=architecture):
                self.replay(architecture)

    def test_pseudonym_512_kib_edit_is_read_ten_times_on_both_architectures(self):
        for architecture in ('arm64','x64'):
            with self.subTest(architecture=architecture):
                self.replay(architecture,pseudonym=True)

    def test_unrelated_notices_and_pending_review_cannot_extend_the_frame_budget(self):
        self.replay('arm64',stalled='noise')
        self.replay('arm64',pseudonym=True,stalled='pending')
