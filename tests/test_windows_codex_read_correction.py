"""Bounded refusal replies for approved copy tools on both Windows receivers."""

from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from colvia.codec import RecordError
from colvia.platforms.windows_codex_edit_calls import FileEditCalls
from colvia.platforms.windows_codex_file_editor import EDIT_TOOL
from colvia.platforms.windows_codex_pseudonym_calls import PseudonymCalls
from test_pseudonym_work_reads import Fixture, IDS, INITIAL, SHORT
from test_windows_codex_arm64_file_worker import (
    FixtureEditor, THREAD, TURN, digest, notification, request,
)
import test_windows_codex_x64_pseudonym_runtime as x64


class ReadCorrections(TestCase):
    def begin(self, arch='x64', *, ready=True):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.wire = []
        self.channel = SimpleNamespace(thread_id=THREAD, work_turn_id=TURN,
                                      _send=self.wire.append, work_progress={})
        self.editor = FixtureEditor(self.channel, x64.TARGET)
        self.editor.launch = (x64.launch_scope() if arch == 'x64'
                              else replace(self.editor.launch, pseudonym=True))
        self.editor.current = INITIAL
        target, = self.editor.launch.writes
        self.fixture = Fixture(Path(home.name), target, lambda:self.editor.read(target), source=SHORT)
        self.edits = FileEditCalls(self.channel,THREAD,target,self.editor.read,self.editor,
                                   pseudonym_work=self.fixture.work, namespace='colvia')
        self.calls = PseudonymCalls(self.channel,THREAD,self.fixture.work,self.edits)
        self.edit = dict(file_id='approved-file', before_sha256=digest(INITIAL), new_text='Proposed text')
        self.sha = digest(self.edit['new_text'].encode())
        if ready:
            self.exchange('prepare_copy','start',IDS)
            self.exchange(EDIT_TOOL,'write',self.edit)

    def start(self, name, key, args):
        self.calls.notification('item/started',dict(notification(name,key,args),namespace='colvia'))
        frame = request(name,key,args)
        frame['params'].update(namespace='colvia', supportedResultFormat='structuredContent')
        return frame

    def send(self, frame):
        self.calls.request(frame, TURN)
        params = frame['params']
        self.assertEqual(self.wire[-1]['id'],frame['id'])
        result = self.wire[-1]['result']
        item = notification(params['tool'],params['callId'],params['arguments'],done=True,
                            result=result['contentItems'])
        if not result['success']:
            item.update(status='failed',success=False)
        return dict(item,namespace='colvia')

    def finish(self, item):
        return self.calls.notification('item/completed',item)

    def exchange(self,name,key,args,*,refusal=None):
        item = self.send(self.start(name,key,args))
        self.assertIs(self.finish(item),refusal is None)
        data = json.loads(item['contentItems'][0]['text'])
        if refusal:
            self.assertEqual(data['reason'],refusal)
            self.assertEqual(data['status'],'read_rejected')
            self.assertFalse(set(data) - {'status','reason','sha256','guidance'})
            self.assertNotIn(SHORT,str(data))
            self.assertNotIn('Proposed text',str(data))
        return data

    def test_missing_digest_and_null_part_then_valid_reread(self):
        for arch in ('x64','arm64'):
            with self.subTest(arch=arch):
                self.begin(arch)
                for index, (args,reason) in enumerate(((IDS,'invalid_digest'),
                        (dict(IDS,part=None,sha256=self.sha),'invalid_part'))):
                    reply = self.exchange('read_result',f'bad-{index}',args,refusal=reason)
                    self.assertEqual(reply['sha256'],self.sha)
                data = self.exchange('read_result','read',dict(IDS,sha256=self.sha))
                self.assertEqual(data['markdown'],'Proposed text')
                self.assertEqual(list(self.calls.postimages().values()),[self.sha])
                self.assertEqual(self.channel.work_progress['read_corrections'],['invalid_digest','invalid_part'])
                self.assertIs(self.channel.work_progress['result_read_unconfirmed'],False)

    def test_one_full_parallel_batch_can_be_corrected_but_not_a_65th_refusal(self):
        for arch in ('x64','arm64'):
            with self.subTest(arch=arch):
                self.begin(arch)
                batch = [self.start('read_result',str(n),dict(IDS,part=n+1)) for n in range(64)]
                for frame in reversed(batch):
                    refusal = self.send(frame)
                    self.assertFalse(refusal['success'])
                    self.assertFalse(self.finish(refusal))
                self.assertEqual(self.channel.work_progress['read_corrections'],['invalid_digest']*64)
                self.exchange('read_result','read',dict(IDS,sha256=self.sha))
                self.assertEqual(list(self.calls.postimages().values()),[self.sha])
                before = len(self.wire)
                with self.assertRaises(RecordError):
                    self.send(self.start('prepare_copy','limit',dict(IDS,part=None)))
                self.assertEqual(len(self.wire),before)
                self.assertEqual(self.channel.work_check,'copy-read-correction-limit')

    def test_overlapping_read_fails_without_obstructing_the_single_write(self):
        for arch in ('x64','arm64'):
            for order in ('edit-first','read-first','read-request-first','read-completed-last'):
                with self.subTest(arch=arch,order=order):
                    self.begin(arch,ready=False)
                    self.exchange('prepare_copy','start',IDS)
                    if order=='read-first':
                        read = self.start('prepare_copy','again',IDS)
                    edit = self.start(EDIT_TOOL,'write',self.edit)
                    if order=='edit-first':
                        edited = self.send(edit)
                    if order!='read-first':
                        read = self.start('prepare_copy','again',IDS)
                    if order=='read-request-first':
                        rejected = self.send(read)
                    if order!='edit-first':
                        edited = self.send(edit)
                    if order!='read-request-first':
                        rejected = self.send(read)
                    self.assertFalse(rejected['success'])
                    self.assertNotIn('markdown',rejected['contentItems'][0]['text'])
                    if order=='read-completed-last':
                        self.assertTrue(self.finish(edited))
                        self.assertFalse(self.finish(rejected))
                    else:
                        self.assertFalse(self.finish(rejected))
                        self.assertTrue(self.finish(edited))
                    self.assertEqual(self.exchange('read_result','last',dict(IDS,sha256=self.sha))
                                     ['markdown'],'Proposed text')
                    self.assertEqual(len(self.edits.receipts),1)
                    self.assertEqual(list(self.calls.postimages().values()),[self.sha])

    def test_optional_readback_is_reported_for_the_latest_edit_only(self):
        self.begin()
        old = self.start('read_result','old',dict(IDS,sha256=self.sha))
        self.exchange('read_result','bad',IDS,refusal='invalid_digest')
        self.finish(self.send(old))
        self.exchange('prepare_copy','again',IDS)
        self.assertEqual(list(self.calls.postimages().values()),[self.sha])
        self.assertIs(self.channel.work_progress['result_read_unconfirmed'],True)
        self.exchange('read_result','confirmed',dict(IDS,sha256=self.sha))
        self.exchange(EDIT_TOOL,'second',dict(self.edit,before_sha256=self.sha,new_text='Revision'))
        final = digest(b'Revision')
        self.assertEqual(list(self.calls.postimages().values()),[final])
        self.assertIs(self.channel.work_progress['result_read_unconfirmed'],True)
        self.exchange('read_result','confirmed-again',dict(IDS,sha256=final))
        self.assertEqual(list(self.calls.postimages().values()),[final])
        self.assertIs(self.channel.work_progress['result_read_unconfirmed'],False)

    def test_skipping_readback_does_not_bypass_file_verification(self):
        self.begin()
        self.exchange('read_result','bad',IDS,refusal='invalid_digest')
        self.editor.current = b'other contents'
        with self.assertRaises(RecordError):
            self.calls.postimages()

    def test_no_correction_for_an_unconfirmed_edit_without_a_pending_call(self):
        self.begin()
        self.edits.seen.add('no-receipt')
        before = len(self.wire)
        with self.assertRaises(RecordError):
            self.send(self.start('read_result','bad',IDS))
        self.assertEqual(before,len(self.wire))

    def test_external_change_after_a_refusal_cannot_be_read(self):
        self.begin()
        self.exchange('read_result','bad',IDS,refusal='invalid_digest')
        self.editor.current = b'externally replaced'
        before = len(self.wire)
        with self.assertRaises(RecordError):
            self.send(self.start('read_result','retry',dict(IDS,sha256=self.sha)))
        self.assertEqual(before,len(self.wire))

    def test_edit_must_stop_if_read_content_was_sent_but_not_confirmed(self):
        self.begin()
        self.send(self.start('read_result','reading',dict(IDS,sha256=self.sha)))
        with self.assertRaises(RecordError):
            self.start(EDIT_TOOL,'second',dict(self.edit,before_sha256=self.sha,new_text='Revision'))
        self.assertEqual(len(self.edits.receipts),1)

    def test_unbound_or_unverified_calls_never_receive_a_hint(self):
        for case in ('first-copy','changed','revoked','foreign','other-tool','unannounced',
                     'other-turn','other-thread','replayed-call','replayed-request','missing-id','wrong-type'):
            with self.subTest(case=case):
                self.begin(ready=case!='first-copy')
                count = len(self.wire)
                if case=='changed':
                    self.editor.current = b'changed outside the approved edit'
                if case=='revoked':
                    self.fixture.revoked = True
                args = dict(IDS,part=None)
                if case=='foreign':
                    args['project_id'] = 'foreign'
                if case=='missing-id':
                    del args['document_id']
                with self.assertRaises(RecordError):
                    name = 'unregistered' if case=='other-tool' else 'prepare_copy'
                    frame = self.start(name,'write' if case=='replayed-call' else 'new',args)
                    if case=='unannounced':
                        frame['params']['callId'] = 'different'
                    if case=='other-turn':
                        frame['params']['turnId'] = 'other'
                    if case=='other-thread':
                        frame['params']['threadId'] = 'other'
                    if case=='replayed-request':
                        frame['id'] = 'write-request'
                    if case=='wrong-type':
                        frame['params']['arguments'] = dict(IDS,part=False)
                    self.send(frame)
                self.assertEqual(len(self.wire), count)

    def test_denial_is_not_a_completed_read_or_an_edit_receipt(self):
        for change in ({'status':'completed','success':True},{'contentItems':[]},{'id':'other'},
                       {'arguments':dict(IDS,part=1)}):
            with self.subTest(change=change):
                self.begin()
                refused = self.send(self.start('read_result','read',dict(IDS,part=True)))
                self.assertFalse(refused['success'])
                with self.assertRaises(RecordError):
                    self.finish(dict(refused,**change))
                with self.assertRaises(RecordError):
                    self.calls.postimages()
                self.assertEqual(len(self.edits.receipts),1)
