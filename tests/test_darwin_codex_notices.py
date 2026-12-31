"""Rejected notification classification only. No account, provider or OS access."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia.codec import RecordError
from colvia.codex_copy_diagnostics import NOTICE_KINDS, UNEXPECTED_NOTICE, codex_diagnostics
from colvia.platforms import darwin_codex_copy as adapter, darwin_codex_protocol as wire


_THREAD = 'synthetic-thread'
_TURN = 'synthetic-turn'
_SECRET = 'private-untrusted-input'


def _error(info):
    return {'method':'error','params':dict(threadId=_THREAD,turnId=_TURN,willRetry=True,
            error=dict(message=_SECRET,additionalDetails=_SECRET,codexErrorInfo=info))}


def _frame(name):
    return dict(method=name,params=dict(threadId=_THREAD,turnId=_TURN,message=_SECRET))


def _diagnostic(step):
    return {'codex_diagnostic':dict(last_passed_step=step,live=1,known=1,verified=1)}


class RefusedNotifications(TestCase):
    def classify(self,frame, *, active=True, running=True):
        channel = Mock()
        rpc = wire.Protocol(channel,Mock(),1000)
        rpc.send = Mock()
        if active:
            rpc.thread, rpc.turn = _THREAD,_TURN
        self.assertTrue(active or not running)
        raised = self.assertRaisesRegex(RecordError,'^'+UNEXPECTED_NOTICE+'$')
        if running:
            rpc.call = Mock(return_value=dict(turn=dict(id=_TURN,status='inProgress')))
            channel.read.side_effect = [
                dict(method='turn/started',params=dict(threadId=_THREAD,turn=dict(id=_TURN,status='inProgress'))),
                frame, _frame('warning')]
            host,callback = Mock(),Mock()
            with raised:
                rpc.run(host,SimpleNamespace(text='synthetic'),callback)
            self.assertEqual(channel.read.call_count,2)
            rpc.call.assert_called_once()
            host.invoke.assert_not_called()
            callback.assert_not_called()
        else:
            channel.read.side_effect = [frame,_frame('warning')]
            with raised:
                rpc.call('initialize',{})
            channel.read.assert_called_once()
            rpc.send.assert_called_once()
        error = raised.exception
        self.assertNotIn(_SECRET,repr(vars(error)))
        self.assertNotIn(_THREAD,repr(vars(error)))
        self.assertNotIn(_TURN,repr(vars(error)))
        self.assertEqual(error.args,(UNEXPECTED_NOTICE,))
        return error._colvia_codex_notice

    def test_named_notices_still_stop_both_readers_at_the_first_frame(self):
        # Moderation has its own strict parser and refusal matrix.
        for name in NOTICE_KINDS - {'error',wire.MODERATION}:
            for running in (False,True):
                with self.subTest(name=name,running=running):
                    self.assertEqual(self.classify(_frame(name),running=running),dict(notice_kind=name))

    def test_unlisted_name_and_lookalikes_are_not_echoed(self):
        for name in (_SECRET, 'error/'+_SECRET, 'Model/verification', 'warning ', 35, {}, []):
            with self.subTest(name=name):
                self.assertEqual(self.classify(_frame(name)),dict(notice_kind='other'))

    def test_error_categories_do_not_copy_text_or_infer_status(self):
        for value, category in (
                ('contextWindowExceeded','context'), ('unauthorized','auth'),
                ('usageLimitExceeded','quota'), ('rateLimitExceeded','quota'),
                ('projectSpendLimitExceeded','quota'), ('badRequest','request'),
                ('modelNotFound','model'), ('serverOverloaded','capacity'),
                ('internalServerError','internal'), ('tooManyDenials','policy'),
                ('sandboxError','policy'), ('bioPolicy','policy'),
                (None,'other'), ('other','other'), (_SECRET,'other'), ('unauthorized '+_SECRET,'other')):
            for running in (False,True):
                with self.subTest(category=category,running=running):
                    self.assertEqual(self.classify(_error(value),running=running),
                                     dict(notice_kind='error',error_kind=category))

    def test_strict_transport_tags_ignore_the_status_and_retry_hint(self):
        for tag in ('httpConnectionFailed','responseStreamConnectionFailed',
                    'responseStreamDisconnected','responseTooManyFailedAttempts'):
            for detail in ({},{'httpStatusCode':None},{'httpStatusCode':401},{'httpStatusCode':429}):
                frame = _error({tag:detail})
                frame['params']['willRetry'] = False
                self.assertEqual(self.classify(frame),dict(notice_kind='error',error_kind='transport'))
        for malformed in ([], {_SECRET:{}}, {'httpConnectionFailed':_SECRET},
                {'httpConnectionFailed':{},_SECRET:True}, {'httpConnectionFailed':{'httpStatusCode':True}},
                {'httpConnectionFailed':{'httpStatusCode':65536}}, {'httpConnectionFailed':{'unknown':_SECRET}}):
            self.assertEqual(self.classify(_error(malformed)),dict(notice_kind='error',error_kind='other'))

    def test_error_requires_the_active_thread_and_turn_and_matching_shape(self):
        for change in (dict(threadId='unrelated'),dict(turnId='unrelated'),dict(willRetry=1),dict(extra=True),
                       dict(error='untrusted'),dict(error={'codexErrorInfo':'usageLimitExceeded'})):
            frame = _error('unauthorized')
            frame['params'].update(change)
            self.assertEqual(self.classify(frame),dict(notice_kind='error',error_kind='other'))
        self.assertEqual(self.classify(_error('unauthorized'),active=False,running=False),
                         dict(notice_kind='error',error_kind='other'))

    def test_rpc_request_cannot_be_misclassified_as_a_notice(self):
        rpc = wire.Protocol(Mock(),Mock(),1000)
        rpc.send = Mock()
        rpc.channel.read.return_value = _error('unauthorized') | {'id':1}
        with self.assertRaises(RecordError) as outcome:
            rpc.call('initialize',{},ident=1)
        self.assertNotEqual(outcome.exception.code,UNEXPECTED_NOTICE)
        self.assertFalse(hasattr(outcome.exception,'_colvia_codex_notice'))

    def test_only_exact_diagnostic_shapes_can_be_replayed(self):
        base = _diagnostic('turn-started')['codex_diagnostic']
        for extra in ({},{'notice_kind':'other'},{'notice_kind':'warning'},
                      {'notice_kind':'error','error_kind':'quota'}):
            value = {'codex_diagnostic':base | extra}
            self.assertEqual(codex_diagnostics(value),value)
        for extra in ({'notice_kind':_SECRET},{'notice_kind':'error'},{'error_kind':'auth'},
                      {'notice_kind':'warning','error_kind':'auth'}, {'notice_kind':[]},
                      {'notice_kind':'error','error_kind':_SECRET},
                      {'notice_kind':'error','error_kind':'auth','message':_SECRET}):
            self.assertEqual(codex_diagnostics({'codex_diagnostic':base | extra}),{})
        self.assertEqual(codex_diagnostics({'first_failure':'another',
                                            'codex_diagnostic':base|{'notice_kind':'warning'}}),{})


class NoticeTeardown(TestCase):
    def execute(self, *, failed_cleanup=False, failed_diagnostic=False):
        guard = Mock(io_failed=False)
        guard.diagnostic.side_effect = KeyError(_SECRET) if failed_diagnostic else _diagnostic
        if failed_cleanup:
            guard.finish.side_effect = OSError(_SECRET)
        else:
            guard.finish.return_value = {'verified':True}
        stream = Mock()
        stream.read.side_effect = [
            dict(id=3,result=dict(turn=dict(id=_TURN,status='inProgress'))),
            dict(method='turn/started',params=dict(threadId=_THREAD,turn=dict(id=_TURN,status='inProgress'))),
            _error('usageLimitExceeded'),_frame('warning')]
        stream.close.side_effect = OSError(_SECRET)
        bound = SimpleNamespace(launch=Mock(),goal=SimpleNamespace(text='synthetic'))

        def startup(rpc,*args):
            rpc.thread = _THREAD

        with patch.object(adapter,'Guard',return_value=guard),patch.object(adapter,'RuntimeChannel',return_value=stream), \
                patch.object(wire.Protocol,'startup',startup),patch.object(wire.Protocol,'send') as send:
            try:
                return adapter._execute(bound,Mock(),None,(),(),{},(),{'agent':{'sha256':'a'*64}},Mock())
            finally:
                self.assertEqual(stream.read.call_count,3)
                send.assert_called_once()
                stream.close.assert_called_once()
                guard.finish.assert_called_once()

    def test_closed_result_keeps_the_first_refusal_and_no_raw_data(self):
        result = self.execute()
        self.assertEqual(result['first_failure'],UNEXPECTED_NOTICE)
        self.assertTrue(result['post_goal_refused'])
        self.assertEqual(result['closure'],{'verified':True})
        self.assertEqual(result['codex_diagnostic'],dict(last_passed_step='turn-started',
                         live=1,known=1,verified=1,notice_kind='error',error_kind='quota'))
        self.assertNotIn(_SECRET,repr(result))

    def test_failed_cleanup_keeps_only_the_initial_safe_metadata(self):
        with self.assertRaisesRegex(RecordError,'closure-unproven') as caught:
            self.execute(failed_cleanup=True)
        error = caught.exception
        self.assertEqual(error._colvia_native_failure[0],UNEXPECTED_NOTICE)
        self.assertEqual(error._colvia_codex_diagnostics['codex_diagnostic']['error_kind'],'quota')
        self.assertNotIn(_SECRET,repr(vars(error)))

    def test_diagnostic_failure_cannot_block_rejection_or_cleanup(self):
        result = self.execute(failed_diagnostic=True)
        self.assertNotIn('codex_diagnostic',result)
        self.assertEqual(result['first_failure'],UNEXPECTED_NOTICE)
        self.assertEqual(result['closure'],{'verified':True})
