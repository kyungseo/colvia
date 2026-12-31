"""Pure process and protocol tests. No account, network, or native provider needed."""
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia.codec import RecordError
from colvia.codex_copy_diagnostics import codex_diagnostics
from colvia.platforms import darwin_codex_copy as copy, darwin_codex_in_place as install
from colvia.platforms import darwin_codex_process as process, darwin_codex_protocol as wire
from colvia.platforms import darwin_codex_watch as watch
from test_darwin_codex_copy import callback, start
from test_pseudonym_work_reads import IDS, THREAD
from test_windows_codex_arm64_file_worker import TURN


def diagnostic(step):
    return {'codex_diagnostic':dict(last_passed_step=step,live=1,known=2,verified=2)}


class ProcessLifecycle(TestCase):
    def setUp(self):
        self.guard = g = process.Guard.__new__(process.Guard)
        g.root, g.port, g.process = 41, Mock(), Mock()
        g.verified = {41:(3,1)}
        g.known = {41:dict(kernel_birth=(3,1),pgid=41,ppid=process.os.getpid(),birth='root')}
        g.agent, g.helper = Path('/isolated/codex'), Path('/isolated/host')
        g.signatures, g.checks, g.deadline = ('a'*40,'b'*40), {}, 101
        g.seen_host, g.io_failed = False, False
        self.ready = dict(ppid=41,pgid=42,kernel_birth=(4,1))
        self.initial = self.ready | {'pgid':41}
        self.observe = g.port._observer.identity
        stack = self.enterContext(ExitStack())
        self.clock = stack.enter_context(patch.object(process,'monotonic',return_value=1))
        self.sleep = stack.enter_context(patch.object(process,'sleep'))
        self.sid = stack.enter_context(patch('os.getsid',create=True,return_value=41))
        self.image = stack.enter_context(patch.object(process,'_running_image'))
        self.policy = stack.enter_context(patch.object(process,'verify_seatbelt_paths'))

    def test_inherited_group_wait_uses_the_same_four_seconds_as_exec(self):
        self.clock.side_effect = [1,2,3]
        self.observe.side_effect = [self.initial.copy(),self.ready,self.ready]
        self.guard._verify(42,self.initial)
        self.assertEqual(self.guard.verified[42], (4,1))
        self.assertEqual(self.image.call_args.args[-1],5)
        self.assertEqual(self.initial,self.ready)
        self.assertEqual(self.sleep.call_count,2)
        self.policy.assert_called_once()

    def test_birth_parent_group_and_deadline_are_not_retried(self):
        for row,reason in ((None,'missing'), (self.ready | {'kernel_birth':(5,2)},'birth'),
                           (self.ready | {'ppid':71},'parent'), (self.ready | {'pgid':71},'group')):
            self.observe.return_value = row
            with self.subTest(reason=reason), self.assertRaisesRegex(RecordError,'helper-'+reason):
                self.guard._verify(42,self.initial.copy())
        self.clock.side_effect = [1,5]
        with self.assertRaisesRegex(RecordError,'helper-starting'):
            self.guard._verify(42,self.initial.copy())
        self.image.assert_not_called()
        self.policy.assert_not_called()
        self.assertNotIn(42,self.guard.verified)

    def test_exec_wait_checks_parent_group_and_birth_each_time(self):
        self.image.side_effect = lambda child,*args:child.poll()
        for row,reason in ((None,'missing'), (self.ready | {'kernel_birth':(5,2)},'birth'),
                           (self.ready | {'ppid':71},'parent'), (self.ready | {'pgid':41},'group')):
            self.observe.return_value = row
            with self.subTest(reason=reason), self.assertRaisesRegex(RecordError,'helper-'+reason):
                self.guard._verify(42,self.ready)
        self.policy.assert_not_called()

    def test_missing_extra_foreign_session_image_and_policy_are_distinct(self):
        g = self.guard
        for rows,code in (({},'root-exited'), (g.known,'helper-missing'),
                          (g.known|{42:{},43:{}},'helper-count')):
            g.port.observe.return_value = rows
            with self.subTest(code=code), self.assertRaisesRegex(RecordError,code):
                g.authorize_callback()
        self.sid.return_value = 71
        with self.assertRaisesRegex(RecordError,'helper-group'):
            g._verify(42,self.ready)
        self.sid.return_value = 41
        self.image.side_effect = RecordError('opaque')
        with self.assertRaisesRegex(RecordError,'helper-image'):
            g._verify(42,self.ready)
        self.image.side_effect = None
        self.policy.side_effect = RecordError('opaque')
        with self.assertRaisesRegex(RecordError,'helper-policy'):
            g._verify(42,self.ready)
        self.assertFalse(g.seen_host)

    def test_dead_parent_with_no_observed_helper_is_not_a_closure(self):
        g = self.guard
        g.port.observe.return_value = {}
        with self.assertRaisesRegex(RecordError,'helper-missing'):
            g.finish(None,None,None)
        g.port.stop.assert_called_once()
        g.port.close_io.assert_called_once()

    def test_only_the_unreaped_child_can_be_signalled(self):
        p = watch.OwnedProcesses.__new__(watch.OwnedProcesses)
        owner = Mock(pid=41,returncode=-15)
        owner.poll.side_effect = [None,-15,-15]
        p._pipes = {id(owner):(owner,())}
        p._observer = Mock()
        p._observer.identity.return_value = None
        known = {41:dict(birth='root'),42:dict(birth='owned')}
        with patch.object(watch,'group_absent',return_value=True), \
                patch.object(watch,'sleep'),patch.object(watch,'session_absent',side_effect=[False,True]) as absent, \
                patch('os.kill') as kill,patch('os.killpg',create=True) as killpg:
            result = p.stop(owner,known)
        self.assertEqual(absent.call_count,2)
        self.assertTrue(result['group_absent'])
        owner.terminate.assert_called_once()
        owner.kill.assert_not_called()
        kill.assert_not_called()
        killpg.assert_not_called()

    def test_orphan_session_rejects_even_after_parent_group_vanishes(self):
        with patch.object(watch,'_user_pids',return_value=[10,42,88]):
            self.sid.side_effect = [350,41]
            self.assertFalse(watch.session_absent(41))
            self.sid.side_effect = [350,ProcessLookupError(),77]
            self.assertTrue(watch.session_absent(41))
            self.sid.side_effect = PermissionError()
            with self.assertRaises(PermissionError):
                watch.session_absent(41)

    def test_late_pipe_close_error_does_not_invalidate_observed_absence(self):
        g = self.guard
        g.process.poll.return_value = -15
        g.port.observe.return_value = g.known.copy()
        g.port.stop.return_value = dict(group_absent=True,returncode=-15,children=[])
        g.port.close_io.side_effect = OSError()
        self.observe.return_value = None
        with patch.object(process,'group_absent',return_value=True), \
                patch.object(process,'session_absent',return_value=True):
            proof = g.finish(Mock(**{'digest.return_value':'a'*64}),('a','-p','policy'),'b'*64)
        self.assertTrue(g.io_failed)
        self.assertTrue(proof['final_scan_confirmed'])


class CopyProtocol(TestCase):
    def test_turn_failure_order_and_notice_do_not_expose_their_payload(self):
        started = dict(method='turn/started',params=dict(threadId=THREAD,turn=dict(id=TURN,status='inProgress')))
        failed = dict(method='turn/completed',params=dict(threadId=THREAD,
                      turn=dict(id=TURN,status='failed',error={'message':'sensitive'})))
        for frame,code in ((started,'event-order'),(failed,'turn-failed'),
                           ({'method':'sensitive','params':{}},'unexpected-notice')):
            rpc = wire.Protocol(Mock(),Mock(),1000)
            rpc.thread = THREAD
            rpc.call = Mock(return_value={'turn':dict(id=TURN,status='inProgress')})
            rpc.channel.read.side_effect = [started,frame]
            with self.subTest(code=code), self.assertRaisesRegex(RecordError,'codex-'+code) as error:
                rpc.run(Mock(),SimpleNamespace(text='synthetic'),Mock())
            self.assertNotIn('sensitive',str(error.exception))
            self.assertEqual(rpc.last_passed_step,'turn-started')

    def test_overlap_and_stale_final_read(self):
        host = Mock(edited='a'*64,retry_pending=False)
        calls = wire.Calls(host,THREAD,TURN)
        calls.readback = 'b'*64
        with self.assertRaisesRegex(RecordError,'final-read-required'):
            calls.complete()
        calls.item('item/started',start('prepare_copy','c1',IDS))
        with self.assertRaisesRegex(RecordError,'parallel-call'):
            calls.item('item/started',start('read_result','c2',IDS))
        host.invoke.assert_not_called()

    def test_premature_turn_event_is_not_an_unrecognized_notice(self):
        rpc = wire.Protocol(Mock(),Mock(),1000)
        rpc.send = Mock()
        rpc.channel.read.return_value = {'method':'turn/started','params':{}}
        with self.assertRaisesRegex(RecordError,'event-order'):
            rpc.call('turn/start',{})

    def test_denied_read_never_sends_success_or_indexes_missing_hash(self):
        host = Mock(edited='a'*64)
        args = IDS | {'sha256':'a'*64}
        for response in ({'status':'denied'}, {'status':'result'},
                         {'status':'result','sha256':'b'*64}, {'status':'denied','sha256':'a'*64}):
            calls = wire.Calls(host,THREAD,TURN)
            host.invoke.return_value = response
            send = Mock()
            calls.item('item/started',start('read_result','c1',args))
            with self.subTest(response=response), self.assertRaisesRegex(RecordError,'result-unverified'):
                calls.request(callback('read_result','c1',args),send,Mock())
            send.assert_not_called()
            self.assertIsNone(calls.readback)

    def test_no_diagnostics_can_smuggle_extra_data_or_arbitrary_counts(self):
        good = diagnostic('turn-started')
        self.assertEqual(codex_diagnostics(good),good)
        for extra in ({'pid':41},{'last_passed_step':'sensitive'},{'live':True},
                      {'known':1},{'verified':-1},{'known':999999}):
            bad = {'codex_diagnostic':good['codex_diagnostic'] | extra}
            self.assertEqual(codex_diagnostics(bad),{})
            self.assertFalse(hasattr(wire.closure_failure('unknown',bad),'_colvia_codex_diagnostics'))


class PostClosure(TestCase):
    def execute(self, *, channel=False, pipes=False, body=False, receipt=False, cleanup=False):
        g, rpc, stream = Mock(seen_host=True,io_failed=pipes), Mock(), Mock()
        g.diagnostic.side_effect = diagnostic
        g.finish.return_value = {'proved':True}
        rpc.issued = True
        rpc.last_passed_step = 'turn-started'
        if body:
            rpc.run.side_effect = KeyError('sensitive')
        if channel:
            stream.close.side_effect = OSError('sensitive')
        if cleanup:
            g.finish.side_effect = RecordError('scoped-git-codex-helper-group')
        complete = KeyError('sensitive') if receipt else AssertionError('no receipt allowed')
        with patch.object(copy,'Guard',return_value=g),patch.object(copy,'Protocol',return_value=rpc), \
                patch.object(copy,'RuntimeChannel',return_value=stream), \
                patch.object(copy,'_complete',side_effect=complete) as finalize:
            result = copy._execute(Mock(),Mock(),None,(),(),{},(),{'agent':{'sha256':'a'*64}},Mock())
        self.assertEqual(finalize.call_count,int(receipt))
        g.finish.assert_called_once()
        return result

    def test_closed_is_preserved_but_no_protection_for_io_or_receipt_error(self):
        for options,code in ((dict(channel=True),'channel-close-failed'),
                             (dict(pipes=True),'channel-close-failed'),
                             (dict(body=True,channel=True),'protocol-refused'),
                             (dict(receipt=True),'result-unverified')):
            with self.subTest(options=options):
                result = self.execute(**options)
                self.assertTrue(result['post_goal_refused'])
                self.assertEqual(result['closure'],{'proved':True})
                self.assertEqual(result['first_failure'],'scoped-git-codex-'+code)
                self.assertNotIn('sensitive',repr(result))

    def test_unproven_closure_keeps_only_the_preceding_safe_diagnostic(self):
        with self.assertRaisesRegex(RecordError,'closure-unproven') as caught:
            self.execute(body=True,cleanup=True)
        self.assertEqual(caught.exception._colvia_codex_diagnostics,diagnostic('turn-started'))
        self.assertEqual(caught.exception._colvia_native_failure[0],'scoped-git-codex-protocol-refused')
        self.assertNotIn('sensitive',repr(vars(caught.exception)))

    def test_cli_or_ca_change_never_discards_closure_or_accepts_the_edit(self):
        for reason in ('ca-changed','runtime-changed'):
            with self.subTest(reason=reason):
                profile = Path('/isolated/profile')
                port = copy.CopyPort.__new__(copy.CopyPort)
                port.entry = Mock()
                goal, host, scratch = Mock(), Mock(), Path('/isolated/scratch')
                port._binding = (host,profile,(),goal)
                launch = SimpleNamespace(provider='codex',tools=wire.HOST_TOOLS,cwd=scratch,
                          scratch=scratch,writes=(host.target,),session=host.session,
                          initial_frame='exact',argv=('synthetic',))
                sig = [('a','b'),('c','d') if reason=='runtime-changed' else ('a','b')]
                bundle = ['first','second' if reason=='ca-changed' else 'first']
                with patch.object(install,'codex_home',return_value=profile), \
                        patch.object(install,'verify_tools',side_effect=sig), \
                        patch.object(wire,'_ca_identity',side_effect=bundle), \
                        patch.object(copy,'thread_frame',return_value='exact'), \
                        patch.object(copy,'command',return_value=launch.argv), \
                        patch.object(copy,'BoundGoal'),patch.object(copy,'sandbox'), \
                        patch.object(copy,'_execute',return_value={'closure':{'proved':True}}):
                    result = port.start_approved(launch,goal,{'agent':{'path':'synthetic'}})
                self.assertTrue(result['post_goal_refused'])
                self.assertEqual(result['closure'],{'proved':True})
                self.assertEqual(result['first_failure'],'scoped-git-codex-'+reason)


class FinalAdmission(TestCase):
    def launch(self, *, gate_error=None, binding_error=None, verified_error=None, prior=None,
               provider='codex', copy_only=True):
        from contextlib import contextmanager
        from colvia.platforms import darwin_scoped_git as runner
        from colvia.platforms.darwin_scoped_goal import ApprovedGoal, BoundGoal

        self.events = []
        tools = {'agent':{'sha256':'3'*64}}
        request = SimpleNamespace(edit=None,scratch=None,reads=(),projection=None,files=(),
                                  digest=lambda:'1'*64)
        scope = {'profile':wire.PROFILE}
        goal = ApprovedGoal('a'*64,'b'*64,None,'demo')
        receipt = dict(grant_sha256='2'*64,copy_sha256='3'*64,edit_sha256='4'*64)
        result = dict(approved_goal_sha256=goal.digest(),bound_launch_sha256=BoundGoal(request,goal).digest(),
                      pseudonym=receipt,**diagnostic('closure-verified'))

        @contextmanager
        def gate(*args,**kwargs):
            yield scope
            self.events.append('gate')
            if gate_error:
                raise gate_error

        @contextmanager
        def bind(*args):
            yield {},goal
            self.events.append('binding')
            if binding_error:
                raise binding_error

        def verify(*args,**kwargs):
            if verified_error:
                raise verified_error
            self.events.append('verified')
            if prior:
                return dict(closed=True,child='closed',protected=False,first_failure=prior,
                            reason='policy-unproven',**diagnostic('turn-started'))
            return dict(closed=True,child='closed',protected=True,policy_sha256='f'*64)

        port = SimpleNamespace(codex_copy_only=copy_only,bind_approved=bind,start_approved=lambda *args:result)
        service = runner.DarwinScopedRunner(entry=None,files=None,provider=provider,gate=gate,port=port,
                                            approved_scope=scope)
        with patch.object(service,'inspect_tools',return_value=tools), \
                patch.object(service,'supports_plan',return_value=True), \
                patch.object(runner,'prepare_launch',return_value=request), \
                patch.object(runner,'_projection',return_value=None), \
                patch.object(runner,'verified_result',side_effect=verify):
            return service._start(None,dict(tools=tools,pseudonym_grant='2'*64),goal=goal)

    def test_only_verified_codex_copy_drift_keeps_closed_without_claiming_success(self):
        self.assertTrue(self.launch()['protected'])
        for code in ('scoped-git-release-tools-changed','scoped-git-tool-changed',
                     'protected-tool-mac-codex-unverified'):
            with self.subTest(code=code):
                outcome = self.launch(gate_error=RecordError(code))
                self.assertEqual(self.events,['verified','binding','gate'])
                self.assertEqual(outcome,dict(closed=True,child='closed',protected=False,reason='policy-unproven',
                                 first_failure='scoped-git-codex-runtime-changed',failure_stage='edit',
                                 **diagnostic('closure-verified')))
                prior = 'scoped-git-codex-unexpected-notice'
                outcome = self.launch(gate_error=RecordError(code),prior=prior)
                self.assertFalse(outcome['protected'])
                self.assertEqual(outcome['first_failure'],prior)
                self.assertEqual(outcome['codex_diagnostic'],diagnostic('turn-started')['codex_diagnostic'])

    def test_unverified_closure_other_ports_and_non_gate_errors_still_propagate(self):
        change = 'scoped-git-release-tools-changed'
        unproven = 'scoped-git-session-closure-unproven'
        for options,code in ((dict(gate_error=RecordError(change),provider='claude-code'),change),
                             (dict(gate_error=RecordError(change),copy_only=False),change),
                             (dict(binding_error=RecordError(change)),change),
                             (dict(gate_error=RecordError('lease-lost')),'lease-lost'),
                             (dict(gate_error=RecordError(change),verified_error=RecordError(unproven)),unproven)):
            with self.subTest(code=code), self.assertRaisesRegex(RecordError,code):
                self.launch(**options)
        with self.assertRaises(OSError):
            self.launch(gate_error=OSError('unrelated'))

