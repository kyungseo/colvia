"""Only a verified, unchanged pseudonym target permits a corrected edit."""
from dataclasses import replace
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from colvia.codec import RecordError
from colvia.platforms.windows_codex_edit_calls import FileEditCalls
from colvia.platforms.windows_codex_file_editor import EDIT_ANCHOR_BYTES, EDIT_BYTES, EDIT_TOOL, FileEditReceipt, edit_tool_spec
from colvia.platforms.windows_pseudonym_work import PSEUDONYM_EDIT_LIMIT, PSEUDONYM_RESULT_LIMIT

from test_windows_codex_arm64_file_worker import CHILD, TOKEN, FixtureEditor, THREAD, TURN, digest, notification, request
import test_windows_codex_x64_pseudonym_runtime as x64


class PseudonymEditCorrection(TestCase):
    def start(self, initial=b'initial', *, architecture='x64', pseudonym=True):
        self.wire = []
        self.channel = SimpleNamespace(thread_id=THREAD, work_turn_id=TURN, _send=self.wire.append,
                                       work_progress={})
        self.editor = FixtureEditor(self.channel, x64.TARGET)
        if architecture == 'x64' and pseudonym:
            self.editor.launch = x64.launch_scope()
        else:
            self.editor.launch = replace(self.editor.launch, pseudonym=pseudonym)
        self.editor.current = initial
        self.target, = self.editor.launch.writes
        self.work = SimpleNamespace(initial=digest(initial), commitment='c'*64, verify_delivery=Mock(),
                                    authorize_edit=Mock(), check_text=Mock())
        self.calls = FileEditCalls(self.channel, THREAD, self.target, self.editor.read, self.editor,
                                   pseudonym_work=self.work if pseudonym else None, namespace='colvia')

    def announce(self, ident='call', **overrides):
        args = dict(file_id='approved-file', before_sha256=digest(self.editor.current), new_text='updated')
        args.update(overrides)
        item = dict(notification(EDIT_TOOL, ident, args), namespace='colvia')
        frame = request(EDIT_TOOL, ident, args)
        frame['params'].update(namespace='colvia', supportedResultFormat='structuredContent')
        self.calls.notification('item/started', item)
        return item, frame

    def exchange(self, ident, reason=None, **args):
        before = self.editor.current
        receipts = list(self.calls.receipts)
        item, frame = self.announce(ident, **args)
        returned = self.calls.request(frame, TURN)
        result = self.wire[-1]['result']
        self.assertEqual(self.wire[-1]['id'], frame['id'])
        self.assertIs(result['success'], reason is None)
        items = result['contentItems']
        body = json.loads(items[0]['text'])
        done = dict(item, status='completed' if reason is None else 'failed', **result)
        self.assertFalse(self.calls.settled)
        self.assertIs(self.calls.notification('item/completed', done), reason is None)
        self.assertTrue(self.calls.settled)
        if reason is None:
            self.assertIsNone(returned)
            self.assertEqual(body['after_sha256'], digest(self.editor.current))
            self.assertEqual(body['status'], 'applied')
            self.assertIn('read_result', body['guidance'])
        else:
            self.assertIs(returned, False)
            self.assertEqual(set(body), {'status','reason','before_sha256','guidance'})
            self.assertEqual(body['status'], 'edit_rejected')
            self.assertEqual(body['reason'], reason)
            self.assertEqual(body['before_sha256'], digest(before))
            self.assertEqual(self.calls.receipts, receipts)
            self.assertEqual(len(self.editor.children), len(receipts))
            self.assertEqual(self.editor.current, before)
            with self.assertRaises(RecordError):
                self.calls.closed_digest(self.editor.children)
        return body

    def test_only_real_edits_count_and_an_earlier_success_cannot_close(self):
        for architecture in ('x64','arm64'):
            with self.subTest(architecture=architecture):
                self.start(architecture=architecture)
                first = self.exchange('first', new_text='secret fixture xyxyx')
                self.exchange('stale', 'stale_before', before_sha256=self.work.initial,
                              new_text='rejected synthetic proposal')
                latest = self.exchange('overlap', 'old_text_mismatch', old_text='xyx', new_text='other')
                self.assertEqual(latest['before_sha256'], first['after_sha256'])
                self.assertEqual(self.channel.work_progress,
                                 {'stage':'approved-edit-completed',
                                  'edit_corrections':['stale_before','old_text_mismatch']})
                for value in ('secret fixture', 'rejected synthetic proposal', 'xyx', self.work.initial):
                    self.assertNotIn(value, str(self.wire))
                self.work.verify_delivery.assert_called_with(THREAD, TURN)
                self.work.authorize_edit.assert_called_with(THREAD, TURN, self.target)
                final = self.exchange('corrected', before_sha256=latest['before_sha256'],
                                      old_text='xyxyx', new_text='complete')
                self.assertEqual(self.editor.current, b'secret fixture complete')
                self.assertEqual(self.calls.postimages(), {str(self.target):final['after_sha256']})
                self.assertEqual([ident for ident,_ in self.calls.receipts], ['first','corrected'])
                self.assertEqual(len(self.calls.closed_digest(self.editor.children)), 64)

    def test_each_corrective_edit_revalidates_delivery_once(self):
        for arch in ('x64','arm64'):
            with self.subTest(architecture=arch):
                self.start(architecture=arch)
                for n in (1,2):
                    self.exchange(str(n), 'stale_before', before_sha256='0'*64)
                    self.assertEqual(self.work.verify_delivery.call_count,n)
                    self.assertNotIn('stage',self.channel.work_progress)
                self.exchange('fixed')
                self.assertEqual(self.work.verify_delivery.call_count,3)
                self.assertEqual(self.channel.work_progress['stage'],'approved-edit-completed')

    def test_third_correction_stops_even_across_successful_edits(self):
        self.start()
        self.exchange('mistyped', 'stale_before', before_sha256='0'*64)
        self.exchange('corrected')
        self.exchange('absent', 'old_text_mismatch', old_text='missing')
        self.exchange('second', new_text='second')
        _,frame = self.announce('third', new_text='가'*7000)
        with self.assertRaises(RecordError):
            self.calls.request(frame, TURN)
        self.assertEqual(self.channel.work_check, 'edit-correction-limit')
        self.assertEqual(len(self.wire), 4)
        self.assertEqual(self.editor.current, b'second')
        with self.assertRaises(RecordError):
            self.calls.postimages()

    def test_byte_limits_cover_anchor_request_and_final_result(self):
        for initial, args, reason in (
            (b'', dict(old_text='', new_text='가'*7000), 'edit_too_large'),
            (b'x', dict(old_text='가'*(EDIT_ANCHOR_BYTES//3+1)), 'edit_too_large'),
            (b'x', dict(old_text='x', new_text='y'*PSEUDONYM_EDIT_LIMIT), 'edit_too_large'),
            (b'x'+b'y'*(PSEUDONYM_RESULT_LIMIT-1), dict(old_text='x', new_text='xx'), 'result_too_large'),
        ):
            with self.subTest(size=len(initial), reason=reason):
                self.start(initial)
                self.exchange('size', reason, **args)
                self.exchange('corrected', new_text='z'*PSEUDONYM_EDIT_LIMIT)
                self.assertEqual(len(self.editor.current), PSEUDONYM_EDIT_LIMIT)

    def test_foreign_or_revoked_requests_cannot_get_a_correction(self):
        for case in ('thread','turn','channel','tool','namespace','arguments','delivery','target'):
            with self.subTest(case=case):
                self.start()
                _,frame = self.announce(old_text='absent')
                if case == 'thread':
                    frame['params']['threadId'] = 'other'
                elif case == 'turn':
                    frame['params']['turnId'] = 'other'
                elif case == 'channel':
                    self.channel.work_turn_id = 'other'
                elif case in ('tool','namespace'):
                    frame['params'][case] = 'other'
                elif case == 'arguments':
                    frame['params']['arguments'] = dict(frame['params']['arguments'], old_text='different')
                elif case == 'delivery':
                    self.work.verify_delivery.side_effect = RecordError('revoked')
                else:
                    self.work.authorize_edit.side_effect = RecordError('wrong-target')
                with self.assertRaises(RecordError):
                    self.calls.request(frame, TURN)
                self.assertEqual((self.wire,self.editor.children,self.channel.work_progress), ([],[],{}))

    def test_unexpected_file_bytes_never_supply_a_new_digest(self):
        for case in ('stale','matching-unapproved','during-approval','after-edit'):
            with self.subTest(case=case):
                self.start()
                if case == 'after-edit':
                    self.exchange('first')
                if case == 'during-approval':
                    self.work.verify_delivery.side_effect = lambda *_: setattr(self.editor, 'current', b'unknown')
                else:
                    self.editor.current = b'unknown'
                before = digest(self.editor.current) if case == 'matching-unapproved' else self.work.initial
                _,frame = self.announce('changed', old_text='absent', before_sha256=before)
                with self.assertRaises(RecordError):
                    self.calls.request(frame, TURN)
                self.assertEqual(len(self.wire), int(case=='after-edit'))
                self.assertEqual(self.channel.work_progress,
                                 {'stage':'approved-edit-completed'} if case=='after-edit' else {})
                self.assertEqual(self.editor.current, b'unknown')

    def test_failed_reply_requires_exact_completion_and_fresh_ids(self):
        self.start()
        item,frame = self.announce('rejected', old_text='absent')
        self.calls.request(frame, TURN)
        done = dict(item, status='failed', **self.wire[-1]['result'])
        for alteration in (dict(success=True), dict(status='completed'), dict(contentItems=[]),
                           dict(arguments=dict(item['arguments'], old_text='different')), dict(id='other')):
            with self.subTest(alteration=alteration), self.assertRaises(RecordError):
                self.calls.notification('item/completed', dict(done, **alteration))
        with self.assertRaises(RecordError):
            self.calls.request(dict(frame, id='alternate'), TURN)
        self.assertIs(self.calls.notification('item/completed', done), False)
        with self.assertRaises(RecordError):
            self.announce('rejected')
        _,retry = self.announce('fresh')
        with self.assertRaises(RecordError):
            self.calls.request(dict(retry, id=frame['id']), TURN)
        self.assertEqual(len(self.wire), 1)
        self.assertEqual(self.editor.children, [])

    def test_invalid_input_unsafe_text_and_uncertain_write_remain_terminal(self):
        self.start()
        for overrides in (dict(before_sha256='bad'), dict(new_text=''), dict(new_text='x\0'),
                          dict(old_text=None), dict(file_id='other'), dict(extra='field')):
            with self.subTest(overrides=overrides), self.assertRaises(RecordError):
                self.announce(**overrides)
        for case in ('unchanged','delete-all','unsafe','worker','receipt','send'):
            with self.subTest(case=case):
                self.start()
                args = {'new_text':'initial'} if case == 'unchanged' else {}
                if case == 'delete-all':
                    args.update(old_text='initial', new_text='')
                if case == 'unsafe':
                    self.work.check_text.side_effect = RecordError('unsafe')
                elif case == 'worker':
                    self.editor.apply = Mock(side_effect=OSError('unknown'))
                elif case == 'receipt':
                    self.editor.apply = Mock(return_value=None)
                elif case == 'send':
                    self.channel._send = Mock(side_effect=OSError('unknown'))
                _,frame = self.announce(**args)
                with self.assertRaises((RecordError,OSError)):
                    self.calls.request(frame, TURN)
                with self.assertRaises(RecordError):
                    self.calls.request(dict(frame, id='alternate'), TURN)
                self.assertEqual(self.wire, [])
                self.assertEqual(self.channel.work_progress,
                                 {'stage':'approved-edit-completed'} if case=='send' else {})
                self.assertFalse(self.calls.settled)

    def test_ordinary_file_edits_retain_strict_limits_and_reply(self):
        self.start(pseudonym=False)
        with self.assertRaises(RecordError):
            self.announce(new_text='x'*(EDIT_BYTES+1))
        _,frame = self.announce(before_sha256='0'*64)
        with self.assertRaises(RecordError):
            self.calls.request(frame, TURN)
        self.assertEqual(self.wire, [])
        self.assertNotIn('after_sha256', edit_tool_spec()['description'])
        self.assertIn('after_sha256', edit_tool_spec(pseudonym=True)['description'])
        self.start(pseudonym=False)
        def apply(before, replacement):
            self.editor.current = replacement
            return FileEditReceipt(before, digest(replacement), 'e'*64, CHILD, TOKEN)
        self.editor.apply = apply
        item,frame = self.announce()
        self.calls.request(frame, TURN)
        self.assertEqual(self.wire[-1]['result'], {'success':True, 'contentItems':[
            {'type':'inputText','text':'Edit applied to approved copy. SHA-256 '+digest(b'updated')}]})
        self.assertTrue(self.calls.notification('item/completed',dict(item, status='completed',success=True)))
