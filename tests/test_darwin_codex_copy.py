"""Mac Codex copy control traces. No installed CLI, account, or network is used."""
import errno
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from colvia.codec import RecordError
from colvia.platforms import darwin_codex_copy as adapter, darwin_codex_protocol as wire
from colvia.platforms.claude_copy_tools import HostTools
from colvia.platforms.darwin_codex_process import Guard
from colvia.platforms.darwin_scoped_git import DarwinScopedRunner, prepare_launch
from colvia.storage.files import PosixFiles
from test_pseudonym_work_reads import Fixture, IDS, SHORT, THREAD, digest
from test_windows_codex_arm64_file_worker import notification, request, TURN


def start(name, call, args):
    return dict(notification(name,call,args), namespace='colvia')


def callback(name, call, args):
    frame = request(name,call,args)
    frame['params'].update(namespace='colvia',supportedResultFormat='structuredContent')
    return frame


@skipUnless(os.name=='posix','Uses private editing file identities')
class MacCopyTools(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        files = PosixFiles()
        self.scratch = self.root/'scratch'
        self.target = self.root/'editing'/'result.md'
        files.create_directory(self.scratch)
        files.create_directory(self.target.parent)
        files.create(self.target,b'')
        self.fixture = Fixture(self.root,self.target,lambda:files.read(self.target),source=SHORT)
        self.work = self.fixture.work
        self.work.initial = digest(b'')
        self.host = HostTools(self.work,files,self.target,THREAD)
        self.host.begin_turn(THREAD,TURN)
        self.calls = wire.Calls(self.host,THREAD,TURN)
        self.scope = {'agent':'codex','os':'macos','architecture':'arm64','profile':adapter.PROFILE}
        self.plan = dict(self.work.plan.payload,inputs={},tools={'agent':{'path':'/native/codex'}})

    def send(self,name,call,args):
        args = IDS | args
        self.calls.item('item/started',start(name,call,args))
        sent = []
        self.calls.request(callback(name,call,args), sent.append, self.fixture.checkpoint)
        result = sent[0]['result']['contentItems']
        self.calls.item('item/completed',dict(notification(name,call,args,done=True,result=result),
                                              namespace='colvia'))
        return json.loads(result[0]['text'])

    def test_only_copy_plan_exposes_three_bound_tools_and_no_editing_path(self):
        launch = prepare_launch(self.fixture.files,self.root,self.plan,'codex',self.scope,
                                copy_host=self.host,tools=wire.HOST_TOOLS)
        self.assertEqual(launch.cwd,self.scratch)
        self.assertEqual(launch.writes,(self.target,))
        frame = json.loads(launch.initial_frame)
        namespace, = frame['params']['dynamicTools']
        self.assertEqual(namespace['name'],'colvia')
        self.assertEqual([t['name'] for t in namespace['tools']],list(wire.HOST_TOOLS))
        for tool in namespace['tools']:
            self.assertFalse(tool['deferLoading'])
            schema = tool['inputSchema']
            for key, value in IDS.items():
                self.assertEqual(schema['properties'][key]['enum'],[value])
        self.assertNotIn(str(self.target.parent),str(launch.argv)+str(frame))
        for plan, scope, options in (
                (self.plan,self.scope,{}),
                (self.plan,dict(self.scope,profile='other'),{'copy_host':self.host,'tools':wire.HOST_TOOLS}),
                (self.plan,self.scope,{'copy_host':self.host,'tools':('shell',)}),
                (dict(self.plan,pseudonym_grant='1'*64),self.scope,
                 {'copy_host':self.host,'tools':wire.HOST_TOOLS}),
        ):
            with self.subTest(options=options), self.assertRaises(RecordError):
                prepare_launch(self.fixture.files,self.root,plan,'codex',scope,**options)

    def test_reads_only_matching_result_and_requires_completed_read_back(self):
        self.assertEqual(self.send('prepare_copy','c1',{})['markdown'],SHORT)
        edited = self.send('edit_copy','c2',{'markdown':'new result'})
        self.assertEqual(edited['after_sha256'],digest(b'new result'))
        with self.assertRaises(RecordError):
            self.calls.complete()
        got = self.send('read_result','c3',{'sha256':edited['after_sha256']})
        self.assertEqual(got['markdown'],'new result')
        self.calls.complete()
        self.assertEqual(self.work.finish(self.host.edited)['edit_sha256'],digest(b'new result'))
        with self.assertRaises(RecordError):
            self.calls.item('item/started', start('read_result','c3',IDS))

    def test_revision_must_first_read_the_exact_approved_previous_result(self):
        self.fixture.files.replace(self.target,b'previous',b'')
        self.work.previous_result_sha256 = self.work.initial = digest(b'previous')
        self.host = HostTools(self.work,self.fixture.files,self.target,THREAD)
        self.host.begin_turn(THREAD,TURN)
        self.calls = wire.Calls(self.host,THREAD,TURN)
        reply = self.send('prepare_copy','p1',{})
        self.assertEqual(reply['previous_result_sha256'],digest(b'previous'))
        with self.assertRaises(RecordError):
            self.send('edit_copy','p2',{'markdown':'changed'})
        self.assertEqual(self.target.read_bytes(),b'previous')

    def test_mismatched_callback_and_unknown_tools_never_invoke_the_host(self):
        for name in ('shell','exec_command','apply_patch','read_file'):
            with self.subTest(name=name), self.assertRaises(RecordError):
                self.calls.item('item/started',start(name,'c1',IDS))
        self.calls.item('item/started',start('prepare_copy','c1',IDS))
        for change in ({'namespace':'other'},{'turnId':'wrong'},{'callId':'wrong'},
                       {'threadId':'other'},{'tool':'edit_copy'},{'arguments':dict(IDS,part=2)}):
            frame = callback('prepare_copy','c1',IDS)
            frame['params'].update(change)
            with self.subTest(change=change), self.assertRaises(RecordError):
                self.calls.request(frame,self.fail,self.fail)
        self.assertFalse(self.work.review_observed)
        self.assertEqual(self.target.read_bytes(),b'')

    def test_per_call_guard_refuses_revoked_approval_before_delivery(self):
        self.fixture.revoked = True
        with self.assertRaises(RecordError):
            self.send('prepare_copy','c1',{})
        self.assertIsNone(self.work.delivered)

    def test_partial_response_and_forged_completion_fail_closed(self):
        self.calls.item('item/started',start('prepare_copy','c1',IDS))
        with self.assertRaises(OSError):
            self.calls.request(callback('prepare_copy','c1',IDS),Mock(side_effect=OSError()),lambda:None)
        self.assertIsNone(self.work.delivered)
        with self.assertRaises(RecordError):
            self.calls.item('item/completed',dict(notification('prepare_copy','c1',IDS,
                done=True,result=[]),namespace='colvia'))
        with self.assertRaises(RecordError):
            self.calls.complete()

    def test_unauthorized_content_rejected_without_overwrite(self):
        self.send('prepare_copy','c1',{})
        denied = self.send('edit_copy','c2',{'markdown':'FORBIDDEN FIXTURE'})
        self.assertEqual(denied['status'],'denied')
        self.assertNotIn('FORBIDDEN FIXTURE',str(denied))
        self.assertEqual(self.target.read_bytes(),b'')
        with self.assertRaises(RecordError):
            self.calls.complete()


class MacCopyControl(TestCase):
    def test_ordinary_mac_git_does_not_get_the_copy_port(self):
        runner = DarwinScopedRunner(entry=None,files=None,provider='codex',gate=Mock(),
                                    port=SimpleNamespace(codex_copy_only=True),
                                    approved_scope={'profile':adapter.PROFILE})
        self.assertFalse(runner.supports_plan({'target':'report.md'}))
        self.assertFalse(runner.supports_plan({'preimages':{'result.md':{}}}))
        self.assertTrue(runner.supports_plan({'pseudonym_grant':'0'*64}))

    def test_permissions_readback_has_no_extra_writes_or_other_provider(self):
        home,scratch = Path('/private/profile'),Path('/private/scratch')
        config = dict(default_permissions='colvia_scoped',permissions={'colvia_scoped':wire._permissions(scratch)},
                      features=dict(wire._FLAGS),model=wire._MODEL,approval_policy='never',
                      forced_login_method='chatgpt',cli_auth_credentials_store='file',
                      mcp_servers={},web_search='disabled',project_doc_max_bytes=0,
                      include_environment_context=False,skills={'include_instructions':False})
        reply = {'config':config,'layers':[{'name':{'type':'sessionFlags'},'config':{}}]}
        self.assertEqual(wire.verify_config(reply,scratch,home),wire._FLAGS)
        for update in (
                {'model_provider':'other'},{'chatgpt_base_url':'https://invalid.example/'},
                {'features':dict(wire._FLAGS,plugins=True)},
                {'features':dict(wire._FLAGS,code_mode_host={'enabled':True})},
                {'features':dict(wire._FLAGS,shell_tool=True)}, {'mcp_servers':{'extra':{}}},
                {'cli_auth_credentials_store':'keyring'}, {'include_environment_context':True},
                {'permissions':{'colvia_scoped':dict(wire._permissions(scratch),filesystem={'/':'write'})}},
        ):
            with self.subTest(update=update), self.assertRaises(RecordError):
                wire.verify_config(dict(reply,config=config|update),scratch,home)

    def test_thread_must_be_empty_ephemeral_read_only_and_have_no_instructions(self):
        scratch = Path('/private/test')
        thread = dict(id='t',ephemeral=True,cwd=str(scratch),turns=[])
        reply = dict(thread=thread,modelProvider='openai',model=wire._MODEL,cwd=str(scratch),
                     runtimeWorkspaceRoots=[str(scratch)],instructionSources=[],approvalPolicy='never',
                     sandbox={'type':'readOnly','networkAccess':False},activePermissionProfile={'id':'colvia_scoped'})
        self.assertEqual(wire.verify_thread(reply,scratch),'t')
        for fields in ({'thread':dict(thread,ephemeral=False)}, {'thread':dict(thread,turns=[{}])},
                       {'instructionSources':['AGENTS.md']},{'approvalPolicy':'on-request'},
                       {'sandbox':{'type':'readOnly','networkAccess':True}},{'cwd':'/'}):
            with self.subTest(fields=fields), self.assertRaises(RecordError):
                wire.verify_thread(reply|fields,scratch)

    def test_untrusted_helper_parent_group_and_pid_reuse_are_refused(self):
        guard = Guard.__new__(Guard)
        guard.root, guard.verified = 2, {3:(1,2)}
        for row in (dict(ppid=2,pgid=2,kernel_birth=(1,2)),dict(ppid=1,pgid=3,kernel_birth=(1,2)),
                    dict(ppid=2,pgid=3,kernel_birth=(2,3))):
            with self.subTest(row=row), self.assertRaises(RecordError):
                guard._verify(3,row)
        guard._verify(3,dict(ppid=2,pgid=3,kernel_birth=(1,2)))

    def test_lingering_helper_group_blocks_closure(self):
        guard = Guard.__new__(Guard)
        guard.root,guard.process,guard.port = 2,Mock(),Mock()
        guard.port._observer.identity.return_value = None
        guard.port.observe.return_value = {}
        guard.verified = {2:(1,2), 3:(1,3)}
        guard.known = {pid:dict(pgid=pid,kernel_birth=birth) for pid,birth in guard.verified.items()}
        with patch('colvia.platforms.darwin_codex_process.group_absent',side_effect=lambda pid:pid!=3):
            with self.assertRaises(RecordError):
                guard.finish(None,None,None)
        guard.port.close_io.assert_called_once_with(guard.process)



class MacAccountRead(TestCase):
    def test_only_pinned_personal_subscription_values_qualify(self):
        for name in ('go','plus','pro','prolite','promax'):
            wire.verify_account({'account':{'type':'chatgpt','planType':name}})
        for name in ('proLite','pro_lite','team','business','free','unknown',None,[],42):
            with self.subTest(name=name), self.assertRaisesRegex(RecordError,'subscription-unsupported'):
                wire.verify_account({'account':{'type':'chatgpt','planType':name}})
        with self.assertRaisesRegex(RecordError,'subscription-unsupported'):
            wire.verify_account({'account':{'type':'chatgpt'}})
        for account in (None, {'type':'apiKey','planType':'pro'},
                        {'type':'other','planType':'plus'}):
            with self.subTest(account=account), self.assertRaisesRegex(RecordError,'login-required'):
                wire.verify_account({'account':account})
        for reply in ({}, {'account':'other'}):
            with self.assertRaisesRegex(RecordError,'account-unverified'):
                wire.verify_account(reply)

    def test_only_matching_account_rpc_can_classify_exact_routing_error(self):
        def refusal(reply, method='account/read'):
            protocol = wire.Protocol(Mock(),Mock(),1)
            protocol.channel.read.return_value = reply
            protocol.send = Mock()
            with self.assertRaises(RecordError) as caught:
                protocol.call(method,{'refreshToken':False})
            protocol.send.assert_called_once_with({'id':11,'method':method,'params':{'refreshToken':False}})
            return caught.exception.code

        error = {'code':-32603,'message':'workspace routing discovery failed','data':'private-note'}
        frame = {'id':11,'error':error}
        for message in (error['message'],'workspace routing discovery timed out'):
            for version in ({},{'jsonrpc':'2.0'}):
                self.assertEqual(refusal(frame|version|{'error':error|{'message':message}}),
                                 'scoped-git-codex-workspace-routing-failed')
        for change in ({'id':12},{'id':True},{'jsonrpc':'3.0'},{'result':{}},
                       {'error':error|{'code':-32600}}, {'error':error|{'code':'-32603'}},
                       {'error':error|{'message':error['message']+' private-note'}},
                       {'error':{'message':'private-note'}}, {'error':None}):
            self.assertEqual(refusal(frame|change),'scoped-git-codex-account-unverified')
        self.assertEqual(refusal(frame,'thread/start'),'scoped-git-codex-startup-unproven')

    def test_account_error_is_safe_and_reported_only_after_verified_closure(self):
        from colvia.execution import schema
        from colvia.platforms.darwin_scoped_git import verified_result

        profile = Path('/synthetic/codex-home')
        launch = SimpleNamespace(scratch=Path('/synthetic/scratch'),session='s',provider='codex',
                                 tools=wire.HOST_TOOLS,digest=lambda:'1'*64)
        bound = SimpleNamespace(launch=launch)
        proof = dict(launch_sha256='2'*64,policy_sha256='3'*64,image_sha256='4'*64,
                     boundary_sha256='5'*64,launcher_pid=12,pid=13,birth='Mon Jan  1 00:00:00 2024',
                     returncode=0,group_absent=True,final_scan_confirmed=True,children=[])
        proof['evidence_sha256'] = schema.digest(proof)

        def verify(result):
            return verified_result(launch,result,wire.PROFILE,closure_launch_sha256='2'*64,image_sha256='4'*64)

        for message, issue in (('workspace routing discovery failed','scoped-git-codex-workspace-routing-failed'),
                               ('opaque account detail','scoped-git-codex-account-unverified')):
            channel, guard = Mock(), Mock()
            guard.finish.return_value = proof
            channel.read.side_effect = [
                {'id':1,'result':dict(platformFamily='unix',platformOs='macos',codexHome=str(profile))},
                {'id':11,'error':dict(code=-32603,message=message,data='private-note')},
            ]
            with patch.object(adapter,'Guard',return_value=guard), \
                    patch.object(adapter,'RuntimeChannel',return_value=channel), \
                    patch.object(wire.Protocol,'send') as send:
                result = adapter._execute(bound,Mock(),profile,(),(),{},(),{'agent':{'sha256':'4'*64}},Mock())
            self.assertEqual([entry.args[0]['method'] for entry in send.call_args_list],
                             ['initialize','initialized','account/read'])
            guard.finish.assert_called_once()
            channel.close.assert_called_once()
            self.assertTrue(result['pre_goal_refused'])
            self.assertNotIn(message,repr(result))
            self.assertNotIn('private-note',repr(result))
            self.assertEqual(verify(result),dict(closed=True,child='closed',protected=False,
                                                  reason='policy-unproven',first_failure=issue,start_issue=issue))
            for change in ({'closure':proof|{'group_absent':False}},
                           {'closure':proof|{'evidence_sha256':'6'*64}},
                           {'post_goal_refused':True}, {'start_issue':'opaque account detail'}):
                with self.assertRaises(RecordError):
                    verify(result|change)



class MacSystemCertificates(TestCase):
    def test_only_fixed_ca_path_and_fresh_environment(self):
        path = '/private/etc/ssl/cert.pem'
        with patch.dict(os.environ,{'SSL_CERT_FILE':'other','SSL_CERT_DIR':'other',
                                    'SSLKEYLOGFILE':'other','HTTPS_PROXY':'other'}), \
                patch.object(wire,'_ca_identity',return_value='pin') as pin:
            with wire.checked_environment(Path('/work'),Path('/profile')) as env:
                self.assertEqual(env['SSL_CERT_FILE'],path)
                self.assertEqual(set(env),{'HOME','CODEX_HOME','TMPDIR','PATH','LANG','NO_COLOR','SSL_CERT_FILE'})
            self.assertEqual(pin.call_count,2)
            self.assertEqual(os.environ['SSL_CERT_FILE'],'other')

    def test_each_ancestor_and_file_rejects_links_wrong_owner_or_writable_mode(self):
        def check(bad, override):
            def inspect(p):
                is_file = p == wire._SYSTEM_CA
                data = dict(st_mode=0o100644 if is_file else 0o40755,st_uid=0,st_gid=0,
                            st_nlink=1,st_dev=1,st_ino=2,st_size=800)
                return SimpleNamespace(**(data | (override if p==bad else {})))
            with patch.object(Path,'lstat',inspect):
                return wire._ca_path_identity()
        root = wire._SYSTEM_CA
        self.assertEqual(len(check(None,{})[0]),len(root.parents))
        for item in (root,*root.parents):
            for field in ({'st_uid':501},{'st_mode':0o120755},{'st_mode':0o40775},{'st_mode':0o40757},
                          {'st_mode':0o100646},{'st_mode':0o100664}):
                with self.subTest(item=item,field=field), self.assertRaises(RecordError):
                    check(item,field)
        for field in ({'st_nlink':2},{'st_size':511},{'st_size':wire._CA_LIMIT+1},{'st_mode':0o10644}):
            with self.subTest(field=field), self.assertRaises(RecordError):
                check(root,field)

    @skipUnless(os.name=='posix' and hasattr(os,'O_NOFOLLOW'),'Uses POSIX descriptors')
    def test_malformed_pem_and_replaced_inode_are_not_trusted(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'cert.pem'
            for raw in (b'\x00'*800,b'a'*800,
                        b'-----BEGIN CERTIFICATE-----\n'+b'A'*800+b'\n-----END CERTIFICATE-----\n',
                        b'-----BEGIN PRIVATE KEY-----\n'+b'A'*800+b'\n-----END PRIVATE KEY-----\n'):
                path.write_bytes(raw)
                with patch.object(wire,'_SYSTEM_CA',path), \
                        patch.object(wire,'_ca_path_identity',return_value=((),path.stat())), \
                        self.assertRaises(RecordError):
                    wire._ca_identity()
            other=path.with_name('replacement')
            other.write_bytes(raw)
            with patch.object(wire,'_SYSTEM_CA',path), \
                    patch.object(wire,'_ca_path_identity',return_value=((),other.stat())), \
                    patch.object(wire.ssl,'SSLContext') as parser, self.assertRaises(RecordError):
                wire._ca_identity()
            parser.assert_not_called()

    def test_missing_or_changed_bundle_stops_without_system_store_fallback(self):
        with patch.object(Path,'lstat',side_effect=FileNotFoundError), self.assertRaises(RecordError):
            with wire.checked_environment(Path('/work'),Path('/profile')):
                self.fail('No launch when the CA cannot be verified')
        with patch.object(wire,'_ca_identity',side_effect=['first','changed']), self.assertRaises(RecordError):
            with wire.checked_environment(Path('/work'),Path('/profile')) as env:
                self.assertEqual(env['SSL_CERT_FILE'],'/private/etc/ssl/cert.pem')

    @skipUnless(os.uname().sysname=='Darwin' if hasattr(os,'uname') else False,'Uses the macOS public bundle')
    def test_macos_system_certificates_parse_offline(self):
        with wire.checked_environment(Path('/work'),Path('/profile')) as env:
            self.assertEqual(env['SSL_CERT_FILE'],'/private/etc/ssl/cert.pem')


class MacClosureRefusals(TestCase):
    def guard(self):
        guard = Guard.__new__(Guard)
        guard.root,guard.process,guard.port = 2,Mock(),Mock()
        guard.agent,guard.helper = Path('/synthetic/codex'),Path('/synthetic/codex-code-mode-host')
        guard.signatures = ('a'*40,'b'*40)
        guard.checks,guard.deadline,guard.seen_host = {},float('inf'),False
        guard.verified = {2:(1,2)}
        guard.known = {2:dict(ppid=os.getpid(),pgid=2,kernel_birth=(1,2),birth='Mon Jan  1 00:00:00 2024')}
        guard.port._observer.identity.return_value = None
        guard.port.observe.return_value = {}
        guard.process.poll.return_value = -15
        guard.port.stop.return_value = dict(group_absent=True,returncode=-15,children=[])
        return guard

    def test_stop_checks_late_live_host_without_approving_a_callback(self):
        guard=self.guard()
        helper=dict(ppid=2,pgid=3,kernel_birth=(1,3))
        def observe(process,known):
            known[3]=helper
            return dict(known)
        guard.port.observe.side_effect = observe
        guard.port._observer.identity.side_effect = [helper,helper,guard.known[2],None,None]
        guard.port.stop.return_value['children']=[dict(pid=3,birth='Mon Jan  1 00:00:01 2024',absent=True)]
        with patch('os.getsid',return_value=2,create=True), \
                patch('colvia.platforms.darwin_codex_process.session_absent',return_value=True), \
                patch('colvia.platforms.darwin_codex_process._running_image') as image, \
                patch('colvia.platforms.darwin_codex_process.verify_seatbelt_paths') as policy, \
                patch('colvia.platforms.darwin_codex_process.group_absent',return_value=True):
            proof=guard.finish(Mock(**{'digest.return_value':'1'*64}),('test','-p','policy'),'2'*64)
        self.assertEqual(guard.verified,{2:(1,2),3:(1,3)})
        self.assertEqual(image.call_args.args[1:3],(str(guard.helper),guard.signatures[1]))
        policy.assert_called_once()
        self.assertFalse(guard.seen_host)
        self.assertTrue(proof['group_absent'])

    def test_unverified_changed_or_too_late_child_cannot_certify_closure(self):
        for case in ('earlier','after-scan','identity','reparented','seatbelt'):
            with self.subTest(case=case):
                guard=self.guard()
                helper=dict(ppid=2,pgid=3,kernel_birth=(1,3))
                if case=='earlier':
                    guard.known[3]=helper
                if case=='reparented':
                    helper['ppid']=1
                def observe(process,known):
                    if case!='after-scan':
                        known[3]=helper
                    return dict(known)
                def stop(process,known,seconds):
                    known[3]=helper
                    return dict(group_absent=True,returncode=-15,children=[])
                guard.port.observe.side_effect,guard.port.stop.side_effect=observe,stop
                guard.port._observer.identity.side_effect=[helper|{'kernel_birth':(2,3)},guard.known[2],None,None]
                with patch('os.getsid',return_value=2,create=True), \
                        patch('colvia.platforms.darwin_codex_process._running_image'), \
                        patch('colvia.platforms.darwin_codex_process.verify_seatbelt_paths') as policy, \
                        patch('colvia.platforms.darwin_codex_process.group_absent',return_value=True):
                    if case=='seatbelt':
                        policy.side_effect=RecordError('policy-rejected')
                    with self.assertRaises(RecordError):
                        guard.finish(None,None,None)
                guard.port.stop.assert_called_once()
                guard.port.close_io.assert_called_once()

    def test_unexpected_notice_never_becomes_an_allowed_event(self):
        protocol=wire.Protocol(Mock(),Mock(),1)
        protocol.send=Mock()
        protocol.channel.read.return_value={'method':'private-notice','params':{'private':'synthetic'}}
        with self.assertRaisesRegex(RecordError,'^scoped-git-codex-unexpected-notice$'):
            protocol.call('initialize',{})

    def test_cleanup_never_overwrites_the_first_safe_refusal(self):
        from colvia.scoped_git_interruption import Interruption

        for error, code in (
            (RecordError('scoped-git-codex-unexpected-notice'),'scoped-git-codex-unexpected-notice'),
            (RecordError('private-detail'),'scoped-git-codex-protocol-refused'),
            (OSError(errno.EMFILE,'private-detail'),'scoped-git-codex-descriptor-limit'),
            (OSError(errno.ENFILE,'private-detail'),'scoped-git-codex-descriptor-limit'),
        ):
            with self.subTest(code=code),patch.object(adapter,'Guard') as guard, \
                    patch.object(adapter,'RuntimeChannel'),patch.object(adapter,'Protocol') as protocol:
                guard.return_value.finish.side_effect=OSError('private-cleanup-detail')
                protocol.return_value.startup.side_effect=error
                protocol.return_value.issued=False
                with self.assertRaisesRegex(RecordError,'^scoped-git-session-closure-unproven$') as caught:
                    adapter._execute(Mock(),Mock(),Path('/test'),(),(),{},(),{'agent':{'sha256':'a'*64}},Mock())
                issue=Interruption('start','work','head')
                issue.capture(caught.exception)
                self.assertEqual((issue.first,issue.step,issue.cleanup),
                                 (code,'darwin-active','scoped-git-session-closure-unproven'))
                self.assertNotIn('private',str(vars(caught.exception)))
                protocol.return_value.run.assert_not_called()

