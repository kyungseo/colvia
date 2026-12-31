"""A changing signed tool can only add denials. It cannot grant new tools or certify exit."""
import json
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from colvia.codec import RecordError
from colvia.platforms.claude_extensions import catalog, disabled_plugins, LIMIT
from colvia.platforms.windows_claude_events import verify_init


class ExtensionTests(unittest.TestCase):
    def test_version_independent_catalog(self):
        result=SimpleNamespace(code=0,stdout=json.dumps([
            dict(id='new-tool@builtin',scope='user',enabled=True)]).encode())
        self.assertEqual(catalog(result),('new-tool@builtin',))
        repeated=SimpleNamespace(code=0,stdout=json.dumps([
            dict(id='new-tool@builtin',scope='user',enabled=True),
            dict(id='new-tool@builtin',enabled=False)]).encode())
        with self.assertRaisesRegex(RecordError,'catalog-duplicate'):
            catalog(repeated)
        self.assertEqual(catalog(repeated,init_before_goal=True),('new-tool@builtin',))
        self.assertEqual(disabled_plugins(catalog(result)),dict(disabled_plugins(),**{'new-tool@builtin':False}))
        self.assertFalse(any(disabled_plugins().values()))
        self.assertNotIn('new-tool@builtin',disabled_plugins())
        for entry in ('my-project@outside','../../x@builtin','*@builtin'):
            with self.assertRaises(RecordError):
                catalog(SimpleNamespace(code=0,stdout=json.dumps([dict(id=entry)]).encode()))

    def test_bounded_untrusted_inventory(self):
        for code,raw in [(1,b'[]'),(0,b'{'),(0,b'[null]'),(0,b'{}'),(0,b'[{"id":1}]'),
                         (0,b' '*LIMIT+b'[]'),(0,json.dumps([{'id':'x@builtin'}]*129).encode())]:
            with self.assertRaises(RecordError):
                catalog(SimpleNamespace(code=code,stdout=raw))
        with self.assertRaises(RecordError):
            disabled_plugins(('*@builtin',))

    def test_no_goal_until_inventory_is_proven(self):
        def decode(code,raw,early):
            return catalog(SimpleNamespace(code=code,stdout=raw),init_before_goal=early)
        wrapped=b'{"plugins":[{"id":"next@builtin"}]}'
        self.assertEqual(decode(0,wrapped,True),('next@builtin',))
        for code in (1,2):
            self.assertEqual(disabled_plugins(decode(code,b' ',True)),disabled_plugins())
        for code,raw in [(1,b''),(2,b' '),(0,wrapped)]:
            with self.assertRaises(RecordError):
                decode(code,raw,False)
        for code,raw in [(-9,b''),(124,b''),(True,b''),(1,b'[]'),(1,b' '*(LIMIT+1)),(0,b''),
                         (0,b'{"plugins":[]}'),(0,b'{"plugins":1}'),(0,b'{"plugins":[{}]}'),
                         (0,b'{"plugins":[{"id":"other@external"}]}'),
                         (0,b'{"plugins":[{"id":"a@builtin"}],"more":[]}'),
                         (0,b'{"plugins":[{"id":"a@builtin"},{"id":"a@builtin"}]}'),
                         (0,b'[{"id":"external","id":"a@builtin"}]')]:
            for early in (False,True):
                with self.subTest(code=code,early=early), self.assertRaises(RecordError):
                    decode(code,raw,early)

    def test_parallel_control_order_and_replay(self):
        from colvia.platforms.windows_claude_worker import Conversation, TOOLS
        def control(key,**body):
            return dict(type='control_response',response=dict(subtype='success',request_id=key,response=body))
        startup=control('startup',current_permission_mode='manual')
        ready=control('mcp',mcpServers=[])
        init=dict(type='system',subtype='init',session_id='s',cwd=os.getcwd(),permissionMode='manual',
                  plugins=[],skills=[],tools=list(TOOLS),mcp_servers=[])
        def worker():
            return Conversation(os.getcwd(),[],'s','synthetic')
        for prefix,bad in [((),ready),((),init), ((),{}), ((startup,),startup),
                           ((startup,ready),startup), ((startup,ready),ready), ((startup,ready),control(None))]:
            w=worker()
            for event in prefix:
                w.receive(event)
            with self.assertRaises(RecordError):
                w.receive(bad if bad else dict(type='control_response'))
        w=worker()
        self.assertEqual(w.receive(startup)['request_id'],'mcp')
        self.assertEqual(w.receive(ready)['type'],'user')
        w.prompt_sent=True
        w.receive(init)
        for replay in (init,startup,ready):
            with self.assertRaises(RecordError):
                w.receive(replay)

    def test_parallel_inventory_refusal_never_starts_job(self):
        from colvia.platforms.windows_claude_worker import run
        from threading import Event
        with (patch('colvia.platforms.claude_extensions.windows_inventory',side_effect=RecordError('inventory')),
              patch('colvia.platforms.windows_job.JobAPI') as job, self.assertRaises(RecordError)):
            run('cli',os.getcwd(),[],'s',{'TEMP':os.getcwd()},'synthetic',cancelled=Event(),startup_seconds=1)
        job.assert_not_called()

    def test_windows_protected_and_parallel_inventory(self):
        for permission in ('dontAsk','manual'):
            def check(row):
                verify_init(row,cwd_matches=True,tools={'Read'},permissions=(permission,),error='invalid')
            good=dict(tools=['Read'],plugins=[],skills=[],mcp_servers=[],permissionMode=permission)
            check(dict(good,future_notice=True))
            for key in ('plugins','skills','mcp_servers','tools','permissionMode'):
                missing=dict(good)
                del missing[key]
                with self.assertRaises(RecordError):
                    check(missing)
                for value in (None,{},'off',False,['Read','Read'],[dict(name='cc-plugin-flag',source='builtin')]):
                    with self.assertRaises(RecordError):
                        check(dict(good,**{key:value}))

    @unittest.skipUnless(sys.platform=='darwin','native Darwin classes')
    def test_mac_inventory_and_settings_are_bound(self):
        from colvia.platforms import darwin_scoped_git as mac
        from pathlib import Path
        scratch=Path('/test/scratch')
        ids=('future@builtin',)
        configs=mac._claude_configs(scratch.parent,(),(),scratch,('mcp__colvia__prepare_copy',),(),(),ids)
        launch=mac.Launch('claude-code','session',scratch,scratch.parent/'editing',scratch,(),(),(),
                          configs,b'','a'*64,b'',b'',('mcp__colvia__prepare_copy',),(),(),True,'b'*64,ids)
        data=dict(type='system',subtype='init',session_id='session',cwd=str(scratch),permissionMode='dontAsk',
                  plugins=[],skills=[],sandbox_enabled=True,tools=['Read',*launch.tools],
                  mcp_servers=[dict(name='colvia',source='sdk',status='connected')])
        def check(event,req=launch):
            return mac._matches_provider(req,event,'session',image_sha256='b'*64,seatbelt_memory_sha256='c'*64)
        self.assertTrue(check(data))
        from colvia.platforms import darwin_claude_startup as start
        from unittest.mock import Mock
        from time import monotonic
        base=mac.replace(launch,builtin_ids=(),files=mac._claude_configs(
            scratch.parent,(),(),scratch,('mcp__colvia__prepare_copy',),(),(),()))
        self.assertTrue(check(data,base))
        applied=SimpleNamespace(policy=SimpleNamespace(image_sha256='b'*64),seatbelt_memory_sha256='c'*64)
        for event in (dict(data,plugins=['future']),dict(data,skills=['future']),
                      {k:v for k,v in data.items() if k!='skills'},dict(type='other')):
            channel=Mock()
            channel.read.return_value=event
            with (patch.object(start,'_read_calls',return_value=({},{})),patch.object(start,'send_claude_user') as send,
                  patch.object(start.ClaudeLifecycle,'read'),patch.object(start,'ReadTurn') as read,
                  self.assertRaisesRegex(RecordError,'claude-startup-unproven')):
                start.begin_claude(base,channel,applied,(),lambda:None,monotonic()+10)
            send.assert_called_once()
            self.assertEqual(send.call_args.args[2],start.STARTUP_PROMPT+'\n[]\n')
            read.assert_not_called()
        self.assertFalse(check(data,mac.replace(launch,builtin_ids=())))
        for field in ('plugins','skills','mcp_servers','sandbox_enabled','session_id','tools'):
            missing=dict(data)
            del missing[field]
            self.assertFalse(check(missing))
            for bad in (None,1,'true',{},['Read','Read'],[dict(name='cc-plugin-flag',source='builtin')]):
                self.assertFalse(check(dict(data,**{field:bad})))


@unittest.skipUnless(sys.platform=='darwin','Darwin process group')
class ClosureTests(unittest.TestCase):
    def subject(self):
        from colvia.platforms.darwin_scoped_process import DarwinScopedProcess,ProcessPolicy
        fake=SimpleNamespace(pid=88,poll=lambda:0)
        control=SimpleNamespace(close_io=lambda proc:None)
        gate=DarwinScopedProcess(control,fake,ProcessPolicy(*(['a'*64]*4),1))
        gate._owned=gate._bound=True
        gate._known[88]=dict(pgid=88,birth='root')
        return gate,control

    def test_transient_mismatch_during_stop_is_not_forgotten(self):
        gate,control=self.subject()
        def stop(proc,known,seconds):
            for group in (88,91,88):
                known[91]=dict(pgid=group,birth='child')
            return dict(group_absent=True,final_scan_confirmed=True,returncode=0,
                        children=[dict(pid=91,birth='child',absent=True)])
        control.stop=stop
        with self.assertRaisesRegex(RecordError,'process-group-mismatch') as failure:
            gate.finish()
        self.assertIs(failure.exception._colvia_registered_reaped, True)

    def test_bad_receipt_cannot_report_cleanup_as_observed(self):
        for field, value in (('group_absent',False), ('final_scan_confirmed',False),
                             ('returncode',1), ('children',[])):
            with self.subTest(field=field):
                gate,control=self.subject()
                def stop(proc,known,seconds):
                    known[91]=dict(pgid=91,birth='child')
                    receipt=dict(group_absent=True,final_scan_confirmed=True,returncode=0,
                                 children=[dict(pid=91,birth='child',absent=True)])
                    receipt[field]=value
                    return receipt
                control.stop=stop
                with self.assertRaisesRegex(RecordError,'session-closure-unproven') as failure:
                    gate.finish()
                self.assertFalse(hasattr(failure.exception,'_colvia_registered_reaped'))

    def test_unproved_process_row_stays_unproved(self):
        gate,_=self.subject()
        gate._known.update({91:dict(birth='child')})
        gate._known[91]=dict(pgid=88,birth='child')
        with self.assertRaisesRegex(RecordError,'process-group-mismatch'):
            gate._check_group()

    def test_cleanup_does_not_replace_first_refusal(self):
        from colvia.scoped_git_interruption import note_native_failure, note_native_cleanup
        gate,control=self.subject()
        def fail(*a,**kw):
            raise RecordError('scoped-git-process-group-mismatch')
        control.stop=fail
        control.abort_owned=lambda *a,**kw: (_ for _ in ()).throw(OSError())
        first=note_native_failure(RecordError('scoped-git-claude-startup-unproven'),'darwin-active')
        with self.assertRaisesRegex(RecordError,'process-group-mismatch') as caught:
            gate.finish()
        note_native_cleanup(caught.exception,first)
        self.assertEqual(caught.exception._colvia_native_failure,first)
        self.assertEqual(caught.exception._colvia_native_cleanup,'scoped-git-process-group-mismatch')

    def test_real_exit_and_reparented_group_are_distinct(self):
        from colvia.platforms.darwin_scoped_process import DarwinScopedProcess,ProcessPolicy,AppliedPolicy
        from colvia.platforms.darwin_work_processes import DarwinCommandlessProcesses
        import select
        for detached in (False,True):
            with self.subTest(detached=detached):
                procs=DarwinCommandlessProcesses()
                script=('import sys,os,time; sys.stdin.readline(); '
                        'leader=os.getpid(); pid=os.fork(); '
                        'pid==0 and '+str(detached)+' and os.setpgrp(); '
                        'pid==0 and print("ready",flush=True); '
                        'time.sleep(15) if pid else [time.sleep(.02) for i in range(750) if os.getppid()==leader]')
                argv=[sys.executable,'-IBu','-c',script]
                procs.checker_launch=tuple(argv)
                proc=procs.launch(argv,cwd='/',env={'PATH':'/usr/bin:/bin'})
                policy=ProcessPolicy(*(['b'*64]*4),os.getpid())
                owner=DarwinScopedProcess(procs,proc,policy)
                try:
                    owner.attach(AppliedPolicy(policy,proc.pid,procs.identity(proc)['birth']))
                    proc.stdin.write(b'go\n')
                    self.assertTrue(select.select([proc.stdout],[],[],4)[0])
                    self.assertEqual(proc.stdout.readline(),b'ready\n')
                    if detached:
                        with self.assertRaisesRegex(RecordError,'process-group-mismatch'):
                            owner.observe()
                        with self.assertRaises(RecordError):
                            owner.finish()
                    else:
                        owner.observe()
                        proof=owner.finish()
                        self.assertTrue(proof['group_absent'] and proof['final_scan_confirmed'])
                    self.assertIsNotNone(proc.poll())
                finally:
                    if procs.owns(proc):
                        procs.discard_owned(proc)
