"""The x64 pseudonym turn inherits the existing owned check before copy delivery."""

from contextlib import nullcontext
from dataclasses import replace
import json
from pathlib import Path, PureWindowsPath
from time import monotonic
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia.codec import RecordError, canonical_bytes
from colvia.platforms.windows_codex_edit_calls import FileEditCalls
from colvia.platforms.windows_codex_file_editor import EDIT_TOOL
from colvia.platforms.windows_codex_first_work import WorkAuthorization, _turn_result, observation_digests
from colvia.platforms.windows_codex_native_observer import AppliedToolPolicy, NativeToolOutcome, _NativeTurn
from colvia.platforms.windows_codex_owned_check import ApprovedCheck, OwnedCheckCalls, TOOL
from colvia.platforms.windows_codex_pseudonym_calls import PseudonymCalls
from colvia.platforms.windows_codex_scoped_startup import PROFILE, _policy, inspect_startup, prepare_scope
from colvia.platforms.windows_codex_sealed_check import CodexCheckBinding, check_codex
from colvia.platforms.windows_codex_startup_channel import StartupChannel
from colvia.platforms.windows_codex_versions import build
from colvia.platforms.windows_codex_x64_qualification import qualified_codex_x64
from colvia.platforms.windows_pseudonym_work import PseudonymWork

import test_windows_codex_arm64_file_worker as fixture


RUNTIME = build('x64')
MANIFEST = 'b'*64
SEARCH = (1234, 'd'*64)
PROJECT = r'C:\Original\project'
STORE = r'C:\Owner\pseudonym-work'
TARGET = r'C:\Work\editing\notes.md'
COPY = '# Approved synthetic copy\n'
GRANT_IDS = {'project_id':'fixture-project','document_id':'fixture-document','copy_id':'fixture-copy'}


def launch_scope():
    scope = prepare_scope(work_sha256='a'*64,architecture='x64',executable=r'C:\Tool\bin\codex.exe',
                          edit=r'C:\Work\editing',scratch=r'C:\Work\scratch',home=r'C:\Owner\codex-home',
                          writes=[TARGET],protected=[PROJECT,STORE],
                          native_inventory_sha256=RUNTIME.inventory_sha256(),verified_runtime=RUNTIME,
                          host_environment={'SYSTEMROOT':r'C:\Windows'})
    return replace(scope,code_mode_host=True,file_worker=True,pseudonym=True,portable_in_place=True,
                   search_member=SEARCH)


class X64PseudonymRuntime(TestCase):
    def test_registration_keeps_native_probe_and_requires_verified_installed_search(self):
        from colvia.platforms.windows_codex_owned_native import prepare_native_owned_check
        from colvia.platforms.windows_pptx_pseudonym_provider import open_pptx_provider

        ordinary = qualified_codex_x64()
        pseudonym = qualified_codex_x64(pseudonym=True)
        pseudonym.validate()
        self.assertIs(pseudonym.owned_check_factory, prepare_native_owned_check)
        self.assertIs(pseudonym.owned_check_factory, ordinary.owned_check_factory)
        self.assertIs(pseudonym.pseudonym_provider, open_pptx_provider)
        self.assertIsNotNone(pseudonym.observe)
        self.assertNotEqual(pseudonym.evidence_sha256, ordinary.evidence_sha256)
        with self.assertRaises(RecordError):
            replace(pseudonym,owned_check_factory=None).validate()

        launch = launch_scope()
        policy = _policy(launch)
        self.assertEqual(policy['network'],{'enabled':False})
        self.assertEqual({path:policy['filesystem'][path] for path in (PROJECT,STORE,TARGET)
                          if path in policy['filesystem']}, {PROJECT:'deny',STORE:'deny'})
        self.assertEqual(policy['filesystem'][str(launch.edit)],'read')
        self.assertEqual(launch.tool_namespace,'colvia')
        for missing in ({'verified_runtime':None}, {'search_member':None}, {'portable_in_place':False}):
            with self.subTest(missing=missing), self.assertRaises(RecordError):
                replace(launch,**missing).argv()

    def test_app_server_advertises_only_the_fixed_check_copy_and_edit(self):
        launch = launch_scope()
        check = ApprovedCheck('fixed-check', launch.work_sha256, MANIFEST, 'e'*64, 'f'*64, Mock())
        work = SimpleNamespace(grant=GRANT_IDS,initial=fixture.digest(fixture.INITIAL))
        captured = []
        answers = {
            'initialize': {'platformOs':'windows','platformFamily':'windows','codexHome':str(launch.home)},
            'account/read': {'account':{'type':'chatgpt'}},
            'config/read': {}, 'experimentalFeature/list': {'data':[], 'nextCursor':None},
            'windowsSandbox/readiness': {'status':'ready'},
            'mcpServerStatus/list': {},
        }

        def call(method, params):
            if method == 'thread/start':
                captured.append(params)
                raise RecordError('fixture-thread-start')
            return answers[method]

        channel = SimpleNamespace(call=call,notify=Mock(),protected_host=object())
        with (patch('colvia.platforms.windows_codex_scoped_startup.read_requirements'),
              patch('colvia.platforms.windows_codex_scoped_startup._config_admitted'),
              patch('colvia.platforms.windows_codex_scoped_startup._empty_mcp')):
            with self.assertRaisesRegex(RecordError,'scoped-git-codex-startup-unproven'):
                inspect_startup(channel,launch,pseudonym_work=work)
            self.assertEqual(captured,[])
            with self.assertRaisesRegex(RecordError,'fixture-thread-start'):
                inspect_startup(channel,launch,pseudonym_work=work,owned_check=check)

        (request,) = captured
        (namespace,) = request['dynamicTools']
        self.assertEqual(namespace['name'],'colvia')
        self.assertEqual([tool['name'] for tool in namespace['tools']],[EDIT_TOOL,TOOL,'prepare_copy','read_result'])
        check_schema = namespace['tools'][1]['inputSchema']
        self.assertFalse(check_schema['additionalProperties'])
        self.assertEqual(check_schema['properties'],{'check_id':{'type':'string','enum':['fixed-check']}})
        self.assertTrue(request['developerInstructions'].startswith('First call colvia_run_approved_check '))
        self.assertIn('ready response of prepare_copy',request['developerInstructions'])
        self.assertEqual(request['permissions'],PROFILE)
        self.assertEqual(request['runtimeWorkspaceRoots'],[str(launch.edit)])

    def run_turn(self, first_action):
        replies = []

        def send(_handle, payload):
            replies.append(json.loads(payload))
            return len(payload)

        channel = StartupChannel(SimpleNamespace(write_pipe=send),None,1,2,3,monotonic()+5)
        channel.thread_id = fixture.THREAD
        channel.work_progress = {}
        launch = launch_scope()
        editor = fixture.FixtureEditor(channel,TARGET)
        editor.launch = launch
        target, = launch.writes
        grant = dict(GRANT_IDS,work='fixture',target=target.name,registration_sha256='a'*64,
                     result_id='result-fixture',source_sha256=fixture.digest(b'synthetic-original'),
                     names_sha256=fixture.digest(b'{}'))
        raw = canonical_bytes(grant)
        commitment = fixture.digest(raw)
        files = Mock()
        files.exists.return_value = False
        files.read.return_value = raw
        service = SimpleNamespace(authority=SimpleNamespace(root=Path('/test-authority'),files=files),
                                  current_binding=lambda:(SimpleNamespace(sha256='a'*64),None))
        plan = SimpleNamespace(payload={'pseudonym_grant':commitment,'work':'fixture',
                                        'preimages':{target.name:{}}})
        driver = SimpleNamespace(prepare=Mock(return_value=COPY),ready=lambda:True,
                                 safe_for_agent=lambda body:body==COPY,
                                 safe_for_result=lambda body:body==fixture.CHANGED.decode())
        work = PseudonymWork(service,plan,lambda:None,lambda:editor.current,driver,fixture.digest(fixture.INITIAL))
        _, scope = observation_digests(launch)
        approval = WorkAuthorization(launch.digest(),launch.work_sha256,'3'*64,MANIFEST)
        proof = SimpleNamespace(thread_id=fixture.THREAD,scope_sha256=scope)
        watch = _NativeTurn(proof,approval,'4'*64,None,code_mode=True)
        check_identity = replace(fixture.CHILD,pid=58)
        member = SimpleNamespace(identity=check_identity,observed_command_sha256='e'*64,
                                 exit_code=lambda:0,observed_token=fixture.TOKEN)

        def native_check(_channel, dispatch):
            policy = AppliedToolPolicy(dispatch,check_identity,'owned-shell','mxc',scope,'f'*64,'f'*64,'e'*64)
            outcome = NativeToolOutcome(dispatch,check_identity,'2'*64,True)
            return policy,outcome,member

        check = ApprovedCheck('fixed-check',launch.work_sha256,MANIFEST,'e'*64,'f'*64,Mock(side_effect=native_check))
        binding = FileEditCalls(channel,fixture.THREAD,target,editor.read,editor,pseudonym_work=work,
                                namespace=launch.tool_namespace)
        calls = OwnedCheckCalls(channel,fixture.THREAD,approval,'4'*64,check,
                               PseudonymCalls(channel,fixture.THREAD,work,binding),watch,
                               namespace=launch.tool_namespace)

        def rpc_tool(tool, ident, args):
            started = dict(fixture.notification(tool,ident,args),namespace='colvia')
            yield fixture.notice('item/started',item=started)
            frame = fixture.request(tool,ident,args)
            frame['params'].update(namespace='colvia',supportedResultFormat='structuredContent')
            yield frame
            receipt = replies[-1]['result']['contentItems']
            done = dict(fixture.notification(tool,ident,args,done=True,result=receipt),namespace='colvia')
            yield fixture.notice('item/completed',item=done)

        def peer():
            yield {'id':1,'result':{'turn':{'id':fixture.TURN,'status':'inProgress'}}}
            yield fixture.notice('turn/started',turn={'id':fixture.TURN,'status':'inProgress'})
            if first_action == 'shell':
                yield fixture.notice('item/started',item={'type':'commandExecution','id':'unapproved'})
                return
            if first_action == 'prepare':
                yield from rpc_tool('prepare_copy','early',GRANT_IDS)
                return
            yield from rpc_tool(TOOL,'check',{'check_id':'fixed-check'})
            yield from rpc_tool('prepare_copy','copy',GRANT_IDS)
            ready = json.loads(replies[-1]['result']['contentItems'][0]['text'])
            self.assertEqual(ready['markdown'],COPY)
            yield from rpc_tool(EDIT_TOOL,'edit',{'file_id':ready['file_id'],'before_sha256':ready['before_sha256'],
                                               'new_text':fixture.CHANGED.decode()})
            for index in range(18):
                copy_read = rpc_tool('prepare_copy',f'copy-again-{index}',dict(GRANT_IDS,part=1))
                result_read = rpc_tool('read_result',f'result-again-{index}',
                                       dict(GRANT_IDS,sha256=fixture.digest(fixture.CHANGED)))
                yield next(copy_read)
                yield next(result_read)
                yield next(copy_read)
                self.assertEqual(json.loads(replies[-1]['result']['contentItems'][0]['text'])['markdown'],COPY)
                done_copy = next(copy_read)
                yield next(result_read)
                self.assertEqual(json.loads(replies[-1]['result']['contentItems'][0]['text'])['markdown'],
                                 fixture.CHANGED.decode())
                yield from result_read
                yield done_copy
            answer = {'id':'final','type':'agentMessage','phase':'final_answer',
                      'text':'The approved edit is complete.','moderation':None}
            yield fixture.notice('item/completed',item=answer)
            yield fixture.notice('turn/completed',turn={'id':fixture.TURN,'status':'completed','error':None,
                                                       'itemsView':'summary','items':[answer]})

        frames = peer()
        channel.frames = SimpleNamespace(get=lambda timeout:next(frames))
        with patch.object(work,'verify_selected_source'):
            if first_action == 'check':
                clock = [0]

                def delayed_frame(timeout):
                    clock[0] += 14_400 if clock[0] == 82 else 41
                    return next(frames)

                channel.frames.get = delayed_frame
                with patch('colvia.platforms.windows_codex_startup_channel.time.monotonic',
                           side_effect=lambda: clock[0]):
                    channel.begin_work_turn()
                    result = _turn_result(channel,1,fixture.THREAD,None,launch=launch,read_projection=editor.read,
                                          edit_calls=calls,owned_check=True)
                self.assertGreater(clock[0],14_400)
                self.assertEqual(result,(fixture.TURN,calls.claims(),{},{TARGET:fixture.digest(fixture.CHANGED)}))
                self.assertEqual(editor.binding.grant_sha256,commitment)
                self.assertEqual(work.finish(fixture.digest(fixture.CHANGED))['copy_sha256'],fixture.digest(COPY.encode()))
                self.assertEqual(len(replies),39)
                self.assertEqual([reply['id'] for reply in replies[:3]],['check-request','copy-request','edit-request'])
                self.assertEqual(replies[-1]['id'],'result-again-17-request')
                check.execute.assert_called_once()
                driver.prepare.assert_called_once()
                with self.assertRaises(RecordError):
                    calls.closed_digest([check_identity])
                self.assertEqual(len(calls.closed_digest(editor.children)),64)
            else:
                with self.assertRaises(RecordError):
                    _turn_result(channel,1,fixture.THREAD,None,launch=launch,read_projection=editor.read,
                                 edit_calls=calls,owned_check=True)
                self.assertEqual(replies,[])
                self.assertEqual(editor.current,fixture.INITIAL)
                check.execute.assert_not_called()
                driver.prepare.assert_not_called()

    def test_managed_start_stops_before_prepare_when_owned_proof_or_search_is_unavailable(self):
        from colvia.platforms import windows_codex_managed_start as managed

        plan_payload = {'work':'fixture','title':'Format the approved copy','pseudonym_grant':'c'*64,
                        'tools':{'mxc':{'path':r'C:\Tools\wxc-exec.exe'},
                                 'agent':{'path':r'C:\Tool\bin\codex.exe','sha256':RUNTIME.engine_sha256}}}
        plan = SimpleNamespace(ref=SimpleNamespace(version=6),payload=plan_payload)
        head = SimpleNamespace(ref=SimpleNamespace(sha256='a'*64))
        directory = r'C:\Work'
        service = SimpleNamespace(get=lambda _:(head,{}),store=object(),edit_root=lambda _:directory,
                                  authority=SimpleNamespace(files=object()))
        entry = SimpleNamespace(home=SimpleNamespace(os_name='windows'))
        release = {'platform':'windows','architecture':'x64','profile':PROFILE,'runtime_manifest_sha256':MANIFEST,
                   'pseudonym_documents':True,'protected_code_mode':True,'colvia_file_worker':True,
                   'owned_scope_check':True}
        fixtures = ((True,RUNTIME,SEARCH,True), (False,RUNTIME,SEARCH,False),
                    (True,RUNTIME,None,False), (True,None,SEARCH,False))
        for factory, runtime, search, prepared in fixtures:
            with self.subTest(factory=factory, runtime=runtime is not None, search=search is not None):
                with (patch.object(managed,'qualified_scope',return_value=nullcontext(release)),
                      patch.object(managed,'guard'), patch.object(managed,'WindowsCodexNativeStartup'),
                      patch.object(managed,'_approved_reservation',return_value=(head,plan,object())),
                      patch.object(managed,'_prepared_scope',side_effect=RecordError('fixture-before-launch')) as scope,
                      patch.object(managed,'run_approved_first_work') as turn,
                      patch('colvia.protected_tools.ProtectedTools') as tools,
                      patch('colvia.platforms.windows_scoped_git.ScopedRunner') as runner,
                      patch('colvia.platforms.windows_scoped_git._host_env',return_value={'SYSTEMROOT':r'C:\Windows'}),
                      patch('colvia.platforms.windows_codex_mxc_check.probe_process_container')):
                    runner.return_value._pin.return_value = nullcontext()
                    tools.return_value.uses_installed_codex.return_value = True
                    tools.return_value.hold_verified_codex.return_value = nullcontext((runtime,search))
                    result = managed.start_reserved_codex(
                        entry,service,directory,plan_payload,plan_payload['tools'],release,
                        home=r'C:\Owner\codex-home',host_environment={},observe=lambda:None,
                        pseudonym_provider=lambda:None,owned_check_factory=(lambda:None) if factory else None)
                    self.assertEqual(result['child'],'not-launched')
                    self.assertFalse(result['protected'])
                    self.assertEqual(scope.called,prepared,result)
                    turn.assert_not_called()

    def test_turn_keeps_native_check_and_bound_edit_receipt(self):
        self.run_turn('check')

    def test_turn_declines_copy_before_check_and_builtin_shell(self):
        for attempted in ('prepare','shell'):
            with self.subTest(attempted=attempted):
                self.run_turn(attempted)

    def test_independent_seal_rejects_missing_verified_runtime(self):
        admission = {'agent':'codex','os':'windows','profile':PROFILE,'architecture':'x64',
                     'runtime_manifest_sha256':MANIFEST}
        plan = {'admission':admission,'pseudonym_grant':'a'*64,'tools':{'agent':{'sha256':RUNTIME.engine_sha256}}}
        binding = CodexCheckBinding(MANIFEST,RUNTIME.inventory_sha256(),'c'*64,r'C:\Owner\codex-home')
        sealed, scratch = PureWindowsPath(r'C:\Seal\inputs'), PureWindowsPath(r'C:\Seal\scratch')
        with patch('colvia.platforms.windows_codex_sealed_check._CodexChecker') as seal:
            with self.assertRaisesRegex(RecordError,'scoped-git-codex-check-unqualified'):
                check_codex(object(),sealed,scratch,plan,{},qualify=lambda *args:nullcontext(binding))
            seal.assert_not_called()
            binding = replace(binding,verified_runtime=RUNTIME)
            check_codex(object(),sealed,scratch,plan,{},qualify=lambda *args:nullcontext(binding))
            self.assertEqual(seal.call_args.kwargs,{'architecture':'x64','verified_runtime':RUNTIME})
            seal.return_value.check.assert_called_once()
