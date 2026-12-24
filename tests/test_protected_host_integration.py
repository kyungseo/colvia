"""Exercise standard x64 transport and refusal paths from the actual archive."""
from contextlib import contextmanager
from dataclasses import replace
from threading import Event
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia.codec import RecordError
from colvia.platforms import windows_codex_first_work as work
from colvia.platforms import windows_codex_native_inputs as inputs
from colvia.platforms import windows_codex_owned_startup as owned
from colvia.platforms import windows_codex_protected_host as host
from colvia.platforms import windows_codex_scoped_startup as scope
from colvia.platforms import windows_codex_startup_channel as startup
from colvia.platforms.windows_codex_managed_runner import QualifiedCodex
from colvia.platforms.windows_job import JobMemberIdentity, JobSnapshot, RetainedJobMember


def configured_scope():
    return scope.prepare_scope(work_sha256='a'*64, executable=r'C:\portable\bin\codex.exe',
        edit=r'C:\work\editing', scratch=r'C:\work\scratch', home=r'C:\auth\codex-home',
        writes=[r'C:\work\editing\sample.ts'], protected=[r'C:\project\src'],
        native_inventory_sha256=inputs.PORTABLE_DIGEST['x64'],
        host_environment={'SYSTEMROOT':r'C:\Windows'})


class HostTransportTests(TestCase):
    def test_protected_stream_crosses_old_total_on_each_direction_with_backpressure(self):
        from threading import Event, Lock
        from colvia.platforms import windows_codex_protected_host as transport

        prefix,limit,buffer = transport._H2_PREFACE,transport._STARTUP_DIRECTION_BYTES,transport._BUFFER
        for direction in ('to_host_bytes','from_host_bytes'):
            for work, size in ((False,limit),(False,limit+1),(True,limit-1),(True,limit),(True,limit+1)):
                with self.subTest(direction=direction,work=work,size=size):
                    broker = object.__new__(transport.ProtectedHost)
                    broker.work_turn_started = work
                    broker.expired = lambda:False
                    broker.worker = lambda *_:None
                    broker.lock = Lock()
                    broker.disconnected = Event()
                    broker.report = {'to_host_bytes':0,'from_host_bytes':0}
                    forwarded = []
                    remaining = size - (len(prefix) if direction=='to_host_bytes' else 0)
                    block = b'x'*buffer
                    def read(*_):
                        nonlocal remaining
                        count = min(buffer,remaining)
                        remaining -= count
                        return block[:count]
                    socket = SimpleNamespace(recv=read,sendall=lambda data:forwarded.append(len(data)),
                                             settimeout=lambda _:None)
                    broker.connection = None if direction=='to_host_bytes' else socket
                    broker.host = SimpleNamespace(write=lambda data:forwarded.append(len(data)),
                                                  a=SimpleNamespace(read_pipe=read),stdout=1)
                    transfer = (lambda:broker.handle_stream(socket,prefix)) if direction=='to_host_bytes' else broker.from_host
                    if work or size<=limit:
                        transfer()
                        self.assertEqual((broker.report[direction],sum(forwarded)),(size,size))
                        self.assertTrue(broker.disconnected.is_set())
                    else:
                        with self.assertRaisesRegex(RecordError,'protected-host-unproven'):
                            transfer()
                        self.assertLessEqual(sum(forwarded),limit)

    def test_pinned_settings_are_bound_without_changing_policy(self):
        standard = configured_scope()
        protected = replace(standard, code_mode_host=True)
        self.assertNotEqual(standard.digest(), protected.digest())
        self.assertEqual(scope._policy(standard), scope._policy(protected))
        argv = protected.argv()
        self.assertIn('features.code_mode_host=true', argv)
        self.assertIn('features.code_mode=false', argv)
        self.assertIn('features.incremental_tools=false', argv)
        self.assertIn('model="gpt-6.2-sol"', argv)
        with self.assertRaises(RecordError):
            replace(protected, architecture='arm64').argv()

    def test_admission_checks_model_feature_and_network(self):
        protected = replace(configured_scope(), code_mode_host=True)
        config = {
            'features': dict.fromkeys(scope._DENIED_FEATURES, False),
            'windows': {'sandbox':'mxc'}, 'approval_policy':'never',
            'default_permissions':scope.PROFILE, 'permissions':{scope.PROFILE:scope._policy(protected)},
            'forced_login_method':'chatgpt','mcp_servers':{},'project_doc_max_bytes':0,
            'web_search':'disabled','suppress_unstable_features_warning':True,'model':scope.CODE_MODE_MODEL,
        }
        config['features'].update(code_mode_host=True,incremental_tools=False,skip_host_skill_discovery=True)
        record={'config':config,'layers':[{'name':{'type':'sessionFlags'},'config':{}}]}
        scope._config_admitted(record, protected)
        for key, value in (('code_mode_host', False),('incremental_tools', True),('code_mode', True)):
            with self.subTest(key=key), patch.dict(config['features'], {key:value}), self.assertRaises(RecordError):
                scope._config_admitted(record, protected)
        with patch.dict(config, {'model':'other'}), self.assertRaises(RecordError):
            scope._config_admitted(record, protected)
        with patch.dict(config['permissions'][scope.PROFILE]['network'], {'enabled':True}), self.assertRaises(RecordError):
            scope._config_admitted(record, protected)

    def test_verified_installed_code_mode_uses_structured_flags_and_keeps_policy(self):
        legacy = replace(configured_scope(), code_mode_host=True)
        runtime = replace(legacy.runtime, version='0.176.0')
        installed = replace(legacy, runtime_version=runtime.version, verified_runtime=runtime)
        self.assertEqual(scope._policy(installed), scope._policy(legacy))
        argv = installed.argv()
        self.assertEqual(argv[-4:], ('app-server', '--strict-config', '--listen', 'stdio://'))
        for key, value in scope._STRUCTURED_FEATURES.items():
            self.assertIn('features.' + key + '=' + scope._toml(value), argv)
        self.assertIn('features.shell_tool=false', argv)
        self.assertIn('tools.experimental_request_user_input={"enabled"=false}', argv)

        features = dict.fromkeys(scope._DENIED_FEATURES + scope._CODE_MODE_TOOL_FLAGS, False)
        features.update(scope._STRUCTURED_FEATURES, incremental_tools=False, skip_host_skill_discovery=True)
        config = {
            'features': features,
            'windows': {'sandbox': 'mxc'}, 'approval_policy': 'never',
            'default_permissions': scope.PROFILE, 'permissions': {scope.PROFILE: scope._policy(installed)},
            'forced_login_method': 'chatgpt', 'mcp_servers': {}, 'project_doc_max_bytes': 0,
            'web_search': 'disabled', 'suppress_unstable_features_warning': True, 'model': scope.CODE_MODE_MODEL,
        }
        record = {'config': config, 'layers': [{'name': {'type': 'sessionFlags'}, 'config': {}}]}
        scope._config_admitted(record, installed)
        for key, value in (('code_mode_host', {'enabled': True}), ('code_mode', False),
                           ('shell_tool', True), ('multi_agent_v2', {'enabled': False})):
            with self.subTest(key=key), patch.dict(features, {key: value}), self.assertRaises(RecordError):
                scope._config_admitted(record, installed)

    def test_listener_injected_only_for_exact_protected_scope(self):
        protected = replace(configured_scope(), code_mode_host=True)
        events = []
        payload = SimpleNamespace(owned_closure_proven=False)
        def broker(files, launch, resources):
            self.assertIs(launch, protected)
            obj = SimpleNamespace(url='http://127.0.0.1:49999', report={})
            def remove():
                obj.report['appcontainer_profile_removed'] = True
                events.append('profile-removed')
            resources.callback(remove)
            return obj

        @contextmanager
        def open_job(argv, cwd, environment, *, seconds, before_resume, architecture, protected_host):
            self.assertEqual(argv, (*protected.argv(),'--code-mode-host',protected_host.url))
            self.assertEqual((cwd, environment, seconds, architecture),
                             (str(protected.edit), dict(protected.environment), 60, 'x64'))
            self.assertTrue(callable(before_resume))
            events.append('entered')
            yield payload
            payload.owned_closure_proven = True
            events.append('job-closed')

        native = inputs.WindowsCodexNativeStartup(None, None)
        with patch.object(host,'ProtectedHost',side_effect=broker) as make, \
                patch.object(inputs,'open_windows_startup_job',open_job):
            for argv, cwd, env in ((protected.argv(), r'C:\other',dict(protected.environment)),
                                   (protected.argv() + ('--other',), str(protected.edit),dict(protected.environment)),
                                   (protected.argv(), str(protected.edit),{})):
                with self.assertRaises(RecordError), native.open_owned(argv,cwd,env,seconds=60,
                        before_resume=lambda _:None,protected_scope=protected):
                    self.fail('changed scope was launched')
            make.assert_not_called()
            with native.open_owned(protected.argv(),str(protected.edit),dict(protected.environment),seconds=60,
                    before_resume=lambda _:None,protected_scope=protected) as managed:
                self.assertIs(managed,payload)
            self.assertEqual(events,['entered','job-closed','profile-removed'])
            self.assertTrue(payload.owned_closure_proven)

    def test_job_observer_and_host_are_attached_before_resume_and_stopped_on_cancel(self):
        for cancel in (False, True):
            with self.subTest(cancel=cancel):
                events = []
                child = SimpleNamespace(close=lambda:events.append('close-job'))
                handles = iter(range(1, 7))
                def launch(argv, cwd, env, streams, *, before_resume):
                    events.append('suspended')
                    before_resume(child)
                    events.append('resumed')
                    return child
                def attach(owned, deadline):
                    self.assertIs(owned,child)
                    events.append('host-attached')
                def finish(channel):
                    self.assertIs(channel.child,child)
                    events.append('stop-job')
                broker = SimpleNamespace(attach=attach, stop_transport=lambda:events.append('stop-listener'),
                                         confirm_closed=lambda:events.append('verify-host-closure'))
                api = SimpleNamespace(pipe=lambda:(next(handles),next(handles)),
                                      close=lambda _:None, start=launch)
                with patch.object(startup.StartupChannel,'start_readers'), \
                        patch.object(startup.StartupChannel,'finish',finish):
                    opts = dict(api=api,seconds=60,before_resume=lambda _:events.append('observer-attached'),
                                protected_host=broker)
                    with self.assertRaises(RecordError):
                        with startup.open_windows_startup_job((),'',{},**{**opts,'seconds':61}):
                            self.fail('over-limit startup')
                    try:
                        with startup.open_windows_startup_job((),'',{},**opts) as channel:
                            self.assertIs(channel.protected_host,broker)
                            events.append('turn-body')
                            if cancel:
                                raise KeyboardInterrupt()
                    except KeyboardInterrupt:
                        self.assertTrue(cancel)
                    self.assertTrue(channel.owned_closure_proven)
                    self.assertEqual(events, ['suspended','observer-attached','host-attached','resumed',
                        'turn-body','stop-listener','stop-job','close-job','verify-host-closure'])

    def test_silent_turn_after_timely_startup_does_not_expire(self):
        broker = object.__new__(host.ProtectedHost)
        broker.deadline, broker.host = 60, object()
        broker.work_turn_started = False
        broker.stopped, broker.failed, broker.disconnected = Event(), Event(), Event()
        channel = startup.StartupChannel(None,None,None,None,None,60)
        channel.protected_host = broker
        channel.thread_id = 'approved-thread'
        channel.work_progress = {}
        with patch.object(startup.time, 'monotonic', return_value=59), \
                patch.object(host, 'monotonic', return_value=59):
            self.assertEqual(channel.deadline, 60)
            channel.begin_work_turn()
            self.assertEqual(channel.deadline, float('inf'))
            with self.assertRaises(RecordError):
                channel.begin_work_turn()
        for passed in (300, 1800, 14_400):
            with self.subTest(passed=passed), patch.object(startup.time, 'monotonic', return_value=passed):
                channel.check_turn_wait()
                self.assertFalse(broker.expired())
        broker.disconnected.set()
        with self.assertRaisesRegex(RecordError, startup._CONNECTION_CLOSED):
            channel.check_turn_wait()
        broker.disconnected.clear()
        channel.stdout_eof.set()
        with self.assertRaisesRegex(RecordError, startup._CONNECTION_CLOSED):
            channel.check_turn_wait()
        expired = startup.StartupChannel(None,None,None,None,None,60)
        expired.thread_id = 'approved-thread'
        with patch.object(startup.time, 'monotonic', return_value=61), self.assertRaises(RecordError):
            expired.begin_work_turn()
        self.assertEqual(expired.deadline, 60)

    def test_pseudonym_uses_the_work_budget_after_proven_startup(self):
        broker = object.__new__(host.ProtectedHost)
        broker.deadline = 60
        broker.host = SimpleNamespace(original_identity=(2, 3))
        broker.work_turn_started = False
        broker.stopped, broker.failed = Event(), Event()
        broker.pair_is_live = lambda: 2
        channel = startup.StartupChannel(None, None, None, None, None, 60)
        channel.protected_host = broker
        channel.thread_id = 'approved-thread'
        startup_members = {JobMemberIdentity(2, 3, 'a'*64)}
        channel.job_monitor = Mock()
        channel.job_monitor.before_turn.return_value = startup_members
        channel._send = Mock()
        launch = replace(configured_scope(), code_mode_host=True, file_worker=True, pseudonym=True)
        clock = [59]

        def receive(*args, **kwargs):
            clock[0] = 61
            channel._guard()
            return 'completed-turn'

        with patch.object(startup.time, 'monotonic', side_effect=lambda: clock[0]), \
                patch.object(host, 'monotonic', side_effect=lambda: clock[0]), \
                patch.object(work, 'confirm_requirements'), \
                patch.object(work, 'confirm_completed_turn_requirements'), \
                patch.object(work, '_turn_result', side_effect=receive):
            result = work._first_work_turn(channel, channel.thread_id, launch, 'Synthetic Work',
                                          None, read_projection=None, requirements=None)
        self.assertEqual(result, (startup_members, 'completed-turn'))
        self.assertEqual((channel.deadline, broker.deadline), (float('inf'), 60))
        self.assertEqual(channel._send.call_args.args[0]['method'], 'turn/start')

    def test_socket_timeout_is_not_disconnect_during_an_admitted_turn(self):
        from threading import Lock

        broker = object.__new__(host.ProtectedHost)
        broker.host, broker.connection, broker.deadline = Mock(), None, 299
        broker.stopped, broker.failed, broker.disconnected = Event(), Event(), Event()
        broker.lock = Lock()
        broker.worker = Mock()
        broker.report = {}
        sock = Mock()
        sock.recv.side_effect = [TimeoutError, b'synthetic-frame', b'']
        broker.work_turn_started = False
        with patch.object(host, 'monotonic', return_value=200), self.assertRaises(TimeoutError):
            broker.handle_stream(sock,host._H2_PREFACE)
        broker.connection = None
        broker.work_turn_started = True
        sock.recv.side_effect = [TimeoutError, b'synthetic-frame', b'']
        with patch.object(host, 'monotonic', return_value=200):
            broker.handle_stream(sock,host._H2_PREFACE)
        self.assertEqual(broker.host.write.call_args_list[-1].args, (b'synthetic-frame',))
        self.assertEqual(broker.deadline, 299)
        self.assertFalse(broker.failed.is_set())
        with patch.object(host, 'monotonic', return_value=299):
            self.assertFalse(broker.expired())
        with self.assertRaisesRegex(RecordError, startup._CONNECTION_CLOSED):
            broker.check_connected()

    def test_only_bound_progress_updates_wait_status(self):
        channel = startup.StartupChannel(None,None,None,None,None,60)
        channel.thread_id = 'approved-thread'
        with patch.object(startup.time, 'monotonic', return_value=1):
            channel.begin_work_turn()
        channel._wait = Mock()
        progress = work.TurnProgress(channel)
        item = {'id':'reasoning-1','type':'reasoning'}
        delta = {'itemId':'reasoning-1','delta':'synthetic'}
        progress.item('item/started',item)
        progress.item('item/started',item)
        progress.delta('item/reasoning/textDelta',delta)
        progress.delta('item/reasoning/textDelta',delta)
        progress.delta('item/commandExecution/outputDelta',delta)
        self.assertEqual(channel._wait.note.call_count,2)

    def test_approved_quiet_operation_keeps_guard_and_its_own_deadline(self):
        channel = startup.StartupChannel(None, None, None, None, None, 60)
        channel.thread_id = 'approved-thread'
        clock = [0]
        with patch.object(startup.time, 'monotonic', side_effect=lambda: clock[0]):
            channel.begin_work_turn()
            clock[0] = 239
            with channel.quiet_work(17):
                self.assertEqual(256, channel.deadline)
                clock[0] = 241
                channel._guard()
                channel.note_work_progress()
            self.assertEqual(float('inf'), channel.deadline)
            clock[0] = 480
            with self.assertRaises(KeyboardInterrupt):
                with channel.quiet_work(17):
                    raise KeyboardInterrupt()
            self.assertEqual(float('inf'), channel.deadline)
            clock[0] = 495
            with self.assertRaisesRegex(RecordError, startup._OPERATION_TIMEOUT):
                with channel.quiet_work(17):
                    clock[0] = 513
                    channel._guard()
            self.assertEqual(float('inf'), channel.deadline)

    def test_worker_failure_reports_only_first_fixed_check(self):
        from threading import Lock

        broker = object.__new__(host.ProtectedHost)
        broker.stopped, broker.failed, broker.lock = Event(), Event(), Lock()
        broker.report, broker.threads = {}, []
        broker.worker('host.response', Mock(side_effect=BrokenPipeError('private text')))
        broker.threads[-1].join(2)
        broker.worker('host.stderr', Mock(side_effect=RuntimeError('private output')))
        broker.threads[-1].join(2)
        with self.assertRaises(RecordError) as failure:
            broker.check()
        progress = {}
        startup.record_work_refusal(progress, 'turn-receive', failure.exception)
        self.assertEqual(progress['first_refusal'], {
            'stage': 'turn-receive', 'code': host._ERROR, 'check': 'host.response',
        })
        failure.exception.check = 'private text'
        progress = {}
        startup.record_work_refusal(progress, 'turn-receive', failure.exception)
        self.assertEqual(progress['first_refusal'], {'stage': 'turn-receive', 'code': host._ERROR})
        broker.stopped.set()
        broker.failed.clear()
        broker.report.clear()
        broker.worker('host.peer', Mock(side_effect=TimeoutError))
        broker.threads[-1].join(2)
        broker.check()
        self.assertEqual(broker.report, {})

    def test_teardown_proof_is_required_and_no_native_ids_are_returned(self):
        broker = SimpleNamespace(check=Mock(), report={
            'host_pid':45, 'owned_app_pid':46, 'host_token_flags':{'app_container':True,'elevated':False},
            'host_capability_count':0,'profile_sid_matches_host_token':True,
            'host_sid_has_loopback_exemption':False,'host_token_login_home_directory_open_winerror':5,
            'host_closed':True,'remaining_active_tcp':0,'appcontainer_profile_removed':True,
            'to_host_bytes':24,'from_host_bytes':20})
        self.assertRegex(work._closed_host_digest(broker),r'^[0-9a-f]{64}$')
        for key, value in (('host_closed',False),('remaining_active_tcp',1),('appcontainer_profile_removed',False),
                           ('host_sid_has_loopback_exemption',True),('host_token_login_home_directory_open_winerror',0),
                           ('from_host_bytes',0),('host_capability_count',1)):
            with self.subTest(key=key), patch.dict(broker.report,{key:value}),self.assertRaises(RecordError):
                work._closed_host_digest(broker)

    def test_wrong_peer_is_closed_before_recv(self):
        broker = object.__new__(host.ProtectedHost)
        broker.work_turn_started = False
        broker.stopped = Event()
        broker.failed = Event()
        broker.deadline = float('inf')
        from threading import Lock
        broker.lock = Lock()
        broker.pending_connections = set()
        broker.report={'before_body_rejected':0}
        broker.app=SimpleNamespace(api=object(),process=object(),job=object())
        broker.expected_app=(31,56)
        broker.launch=configured_scope()
        sock=Mock()
        sock.getsockname.return_value=('127.0.0.1',49999)
        sock.getpeername.return_value=('127.0.0.1',59999)
        def end():
            broker.stopped.set()
        sock.close.side_effect=end
        broker.listener = SimpleNamespace(accept=lambda:(sock,None))
        real = host.allowed_peer
        with patch.object(host,'allowed_peer', lambda *args,**kwargs:
                real(*args, owner=lambda _local,_peer:32, identify=Mock(side_effect=AssertionError), **kwargs)):
            broker.accept()
        sock.recv.assert_not_called()
        sock.close.assert_called_once()
        self.assertEqual(broker.report['before_body_rejected'],1)

    def test_peer_creation_time_is_bound_to_the_held_app_handle(self):
        sock=Mock()
        sock.getsockname.return_value=('127.0.0.1',49999)
        sock.getpeername.return_value=('127.0.0.1',59999)
        child=SimpleNamespace(api=object(),process=object(),job=object())
        owner=lambda _local,_peer:31
        for creation in (56,57):
            identify=Mock(return_value=(31,creation))
            self.assertEqual(host.allowed_peer(sock,child,'codex.exe',(31,56),owner=owner,identify=identify),
                             creation==56)
            identify.assert_called_once_with(child.api,child.process,child.job,'codex.exe')
        sock.recv.assert_not_called()

    def test_x64_flat_worker_exposes_reading_only_for_the_approved_editing_copy(self):
        from colvia.platforms.windows_codex_edit_calls import _READ_TOOL
        from colvia.platforms.windows_codex_file_editor import EDIT_TOOL
        from colvia.platforms.windows_codex_owned_check import TOOL

        launch = replace(configured_scope(), code_mode_host=True, file_worker=True)
        captures = []
        responses = {
            'initialize': {'platformOs': 'windows', 'platformFamily': 'windows', 'codexHome': str(launch.home)},
            'account/read': {'account': {'type': 'chatgpt'}}, 'config/read': {}, 'experimentalFeature/list': {'data':[], 'nextCursor':None},
            'windowsSandbox/readiness': {'status': 'ready'}, 'mcpServerStatus/list': {},
        }

        def call(method, params):
            if method == 'thread/start':
                captures.append(params)
                raise RecordError('fixture-thread-start')
            return responses[method]

        channel = SimpleNamespace(call=call, notify=Mock(), protected_host=object())
        with (patch.object(scope, 'read_requirements'), patch.object(scope, '_config_admitted'),
              patch.object(scope, '_empty_mcp'), self.assertRaisesRegex(RecordError, 'fixture-thread-start')):
            scope.inspect_startup(channel, launch, owned_check=SimpleNamespace(check_id='fixture-check'))
        (params,) = captures
        tools = {tool['name']:tool['inputSchema']['properties'] for tool in params['dynamicTools']}
        self.assertEqual(set(tools), {_READ_TOOL, EDIT_TOOL, TOOL})
        self.assertEqual(tools[_READ_TOOL], {'file_id': {'type': 'string', 'enum': ['approved-file']}})
        self.assertEqual(tools[EDIT_TOOL]['file_id']['enum'], ['approved-file'])

    def test_reference_registration_is_separate_from_edit_permission(self):
        from colvia.platforms.windows_codex_edit_calls import _READ_TOOL
        from colvia.platforms.windows_codex_file_editor import EDIT_TOOL

        references = {f'approved-reference-{n}':f'자료 {n:02d}.md' for n in range(1,73)}
        for arch in ('x64','arm64'):
            launch = replace(configured_scope(),code_mode_host=True,file_worker=True,
                             expanded_file_worker=True,architecture=arch)
            captures = []
            responses = {
                'initialize': {'platformOs':'windows','platformFamily':'windows','codexHome':str(launch.home)},
                'account/read': {'account':{'type':'chatgpt'}},
                'config/read': {}, 'experimentalFeature/list': {'data':[], 'nextCursor':None}, 'windowsSandbox/readiness':{'status':'ready'},
                'mcpServerStatus/list': {},
            }

            def call(method, params):
                if method == 'thread/start':
                    captures.append(params)
                    raise RecordError('fixture-thread-start')
                return responses[method]

            channel = SimpleNamespace(call=call,notify=Mock(),protected_host=object())
            with (self.subTest(arch=arch), patch.object(scope,'read_requirements'),
                  patch.object(scope,'_config_admitted'), patch.object(scope,'_empty_mcp'),
                  self.assertRaisesRegex(RecordError,'fixture-thread-start')):
                scope.inspect_startup(channel,launch,approved_references=references)
            (params,) = captures
            tools = params['dynamicTools']
            if arch == 'arm64':
                tools = tools[0]['tools']
            by_name = {tool['name']:tool['inputSchema']['properties'] for tool in tools}
            self.assertEqual(by_name[EDIT_TOOL]['file_id']['enum'], ['approved-file-1'])
            self.assertEqual(by_name[_READ_TOOL]['file_id']['enum'], ['approved-file-1', *references])
            self.assertIn('offset_bytes',by_name[_READ_TOOL])
            self.assertIn('자료 20.md',params['developerInstructions'])

    def test_each_approved_reference_read_is_hash_bound_and_read_only(self):
        from hashlib import sha256
        from colvia.platforms.windows_codex_edit_calls import _READ_TOOL
        from colvia.platforms.windows_codex_file_editor import EDIT_TOOL, EXPANDED_EDIT_BYTES
        from colvia.platforms.windows_codex_reference_calls import ReferenceReadCalls, reference_labels

        launch = replace(configured_scope(),architecture='arm64',code_mode_host=True,file_worker=True)
        approved = {}
        contents = {}
        for n in range(1,21):
            path = launch.edit / f'자료 {n:02d}.md'
            contents[path] = (f'합성 참고 {n:02d}\\n').encode('utf-8')
            approved[f'approved-reference-{n}'] = path, sha256(contents[path]).hexdigest()
        channel = SimpleNamespace(_send=Mock(),work_progress={})
        edits = SimpleNamespace(pending=False,writing=False,active_read_count=0,postimages=Mock(return_value={'approved-edit':'a'*64}),
                                closed_digest=Mock(return_value='b'*64),
                                notification=Mock(side_effect=RecordError('unregistered-tool')))
        read = Mock(side_effect=contents.__getitem__)
        calls = ReferenceReadCalls(channel,'work-thread',launch,approved,read,edits)

        def event(file_id, call_id, tool=_READ_TOOL):
            return {'id':call_id,'tool':tool,'namespace':'colvia','arguments':{'file_id':file_id},
                    'status':'inProgress','success':None}

        def request(item, request_id, turn='work-turn'):
            return {'jsonrpc':'2.0','id':request_id,'method':'item/tool/call','params':{
                'threadId':'work-thread','turnId':turn,'callId':item['id'],'tool':item['tool'],
                'namespace':item['namespace'],'arguments':item['arguments']}}

        items = [event(file_id,f'call-{n}') for n,file_id in enumerate(approved,1)]
        for item in items:
            calls.notification('item/started',item)
        for n,item in enumerate(reversed(items),1):
            calls.request(request(item,n),'work-turn')
            reply = channel._send.call_args.args[0]['result']['contentItems']
            path, expected = approved[item['arguments']['file_id']]
            self.assertIn(expected,reply[0]['text'])
            self.assertEqual(reply[-1]['text'].encode('utf-8'),contents[path])
            calls.notification('item/completed',dict(item,status='completed',success=True,contentItems=reply))
        self.assertEqual(channel.work_progress['approved_reference_reads'],20)
        self.assertEqual(calls.postimages(),{'approved-edit':'a'*64})
        restarts = [event('approved-reference-1', name) for name in ('restart-reference','parallel-reference')]
        for item in restarts:
            calls.notification('item/started',item)
        repeated = []
        for n,item in enumerate(restarts,21):
            calls.request(request(item,n),'work-turn')
            reply = channel._send.call_args.args[0]['result']['contentItems']
            path, expected = approved['approved-reference-1']
            self.assertIn(expected,reply[0]['text'])
            self.assertEqual(reply[-1]['text'].encode('utf-8'),contents[path])
            repeated.append(dict(item,status='completed',success=True,contentItems=reply))
        for item in reversed(repeated):
            calls.notification('item/completed',item)
        self.assertEqual(channel.work_progress['approved_reference_reads'],20)
        for item in (event('approved-reference-1','edit-scope',EDIT_TOOL),
                     event('unapproved-reference','outside')):
            with self.assertRaises(RecordError):
                calls.notification('item/started',item)
        self.assertEqual(channel._send.call_count,22)
        self.assertEqual(read.call_count,22)
        for invalid_path in (launch.writes[0], launch.edit.parent/'outside.md'):
            with self.assertRaises(RecordError):
                reference_labels(launch,{'approved-reference-1':(invalid_path,'a'*64)})
        with self.assertRaises(RecordError):
            reference_labels(replace(launch,pseudonym=True),approved)

        file_id = 'approved-reference-1'
        file,_ = approved[file_id]
        for raw in (b'tampered', b'x'*(EXPANDED_EDIT_BYTES+1), contents[file]):
            approved_one = {file_id:(file,sha256(raw if len(raw)>EXPANDED_EDIT_BYTES else contents[file]).hexdigest())}
            limited = ReferenceReadCalls(channel,'work-thread',launch,approved_one,Mock(return_value=raw),edits)
            item=event(file_id,'single')
            limited.notification('item/started',item)
            turn = 'other-turn' if raw == contents[file] else 'work-turn'
            with self.assertRaises(RecordError):
                limited.request(request(item,23,turn),'work-turn')
            self.assertEqual(channel._send.call_count,22)

    def test_reference_offsets_survive_restarts_and_eof_is_bound_to_the_completed_call(self):
        from hashlib import sha256
        from colvia.platforms.windows_codex_edit_calls import _READ_TOOL
        from colvia.platforms.windows_codex_file_editor import EDIT_TOOL
        from colvia.platforms.windows_codex_reference_calls import ReferenceReadCalls

        launch = replace(configured_scope(),architecture='arm64',code_mode_host=True,file_worker=True)
        path = launch.edit / '동시 참고.md'
        file_id = 'approved-reference-1'
        raw = b'a'*2048 + b'b'*2048 + b'c'*2047 + '가 끝'.encode()
        pinned = sha256(raw).hexdigest()
        channel = SimpleNamespace(_send=Mock(),work_progress={})
        edits = SimpleNamespace(pending=True,writing=True,active_read_count=0,
                                request=Mock(),notification=Mock())
        read = Mock(return_value=raw)
        calls = ReferenceReadCalls(channel,'thread',launch,{file_id:(path,pinned)},read,edits)

        def start(call, offset, *, tool=_READ_TOOL, target=file_id):
            item = {'id':call,'tool':tool,'namespace':'colvia',
                    'arguments':{'file_id':target,'offset_bytes':offset},
                    'status':'inProgress','success':None}
            calls.notification('item/started',item)
            return item

        def request(item):
            calls.request({'jsonrpc':'2.0','id':item['id'],'method':'item/tool/call','params':{
                'threadId':'thread','turnId':'turn','callId':item['id'],'tool':item['tool'],
                'namespace':item['namespace'],'arguments':item['arguments']}},'turn')
            return channel._send.call_args.args[0]['result']['contentItems']

        first = start('first',0)
        first_reply = request(first)
        with self.assertRaises(RecordError):
            start('unissued',4096)
        second = start('second',2048)
        second_reply = request(second)
        restart = start('restart',0)
        restart_reply = request(restart)
        third = start('third',4096)
        third_reply = request(third)
        self.assertEqual([reply[-1]['text'].encode() for reply in
                          (first_reply,second_reply,restart_reply,third_reply)],
                         [raw[:2048],raw[2048:4096],raw[:2048],raw[4096:6143]])
        with self.assertRaises(RecordError):
            start('inside-utf8',6144)
        last = start('last',6143)
        last_reply = request(last)
        self.assertEqual(last_reply[-1]['text'],'가 끝')
        start('different-file-edit',0,tool=EDIT_TOOL,target='approved-file')
        self.assertEqual(edits.notification.call_count,1)
        repeat = start('repeat',0)
        repeat_reply = request(repeat)
        with self.assertRaises(RecordError):
            calls.notification('item/completed',dict(last,status='completed',success=True,
                                                     contentItems=repeat_reply))
        self.assertNotIn('approved_reference_reads',channel.work_progress)
        for item, reply in ((repeat,repeat_reply),(last,last_reply),(third,third_reply),
                            (restart,restart_reply),(second,second_reply),(first,first_reply)):
            self.assertIn(pinned,reply[0]['text'])
            calls.notification('item/completed',dict(item,status='completed',success=True,contentItems=reply))
        self.assertEqual(channel.work_progress['approved_reference_reads'],1)
        read.return_value = raw[:-1] + b'!'
        tampered = start('tampered',0)
        with self.assertRaises(RecordError):
            request(tampered)

    def test_long_reference_pages_remain_bounded_and_count_only_after_eof(self):
        from hashlib import sha256
        from colvia.platforms.windows_codex_edit_calls import _READ_PAGE_BYTES, _READ_TOOL
        from colvia.platforms.windows_codex_reference_calls import ReferenceReadCalls

        launch = replace(configured_scope(),architecture='arm64',code_mode_host=True,file_worker=True)
        raw = ('한글 테스트 파일\\n'*5000).encode('utf-8')[:51000].decode('utf-8','ignore').encode('utf-8')
        ident = 'approved-reference-1'
        path = launch.edit / '한글 참고.md'
        channel = SimpleNamespace(_send=Mock(),work_progress={})
        edits = SimpleNamespace(pending=False,writing=False,active_read_count=0)
        approved = {ident:(path,sha256(raw).hexdigest())}
        references = ReferenceReadCalls(channel,'thread',launch,approved,Mock(return_value=raw),edits)
        seen = bytearray()
        offset = 0
        for sequence in range(40):
            args = {'file_id':ident,'offset_bytes':offset}
            item = {'id':f'call-{sequence}','tool':_READ_TOOL,'namespace':'colvia',
                    'arguments':args,'status':'inProgress','success':None}
            references.notification('item/started',item)
            references.request({'jsonrpc':'2.0','id':sequence,'method':'item/tool/call','params':{
                'threadId':'thread','turnId':'turn','callId':item['id'],'tool':_READ_TOOL,
                'namespace':'colvia','arguments':args}},'turn')
            reply = channel._send.call_args.args[0]['result']['contentItems']
            page = reply[-1]['text'].encode('utf-8')
            self.assertLessEqual(len(page),_READ_PAGE_BYTES)
            references.notification('item/completed',dict(item,status='completed',success=True,
                                                           contentItems=reply))
            seen.extend(page)
            offset += len(page)
            if offset == len(raw):
                self.assertEqual(channel.work_progress['approved_reference_reads'],1)
                break
            self.assertNotIn('approved_reference_reads',channel.work_progress)
        self.assertEqual(bytes(seen),raw)

    def test_generic_observer_cannot_open_code_mode_registration(self):
        observed=Mock()
        for method in ('before_resume','watch_turn','verify_turn'):
            setattr(observed,method,Mock())
        row=QualifiedCodex('a'*64,'b'*64,observed,protected_code_mode=True)
        with self.assertRaises(RecordError):
            row.validate()


class OwnedJobCreationTests(TestCase):
    def test_only_identical_system_console_can_normalize_image_case(self):
        from hashlib import sha256
        from colvia.platforms import windows_job

        expected = r'C:\Windows\System32\conhost.exe'
        observed = r'C:\WINDOWS\SYSTEM32\conhost.exe'
        with patch.object(windows_job, 'samefile', return_value=True) as same:
            self.assertEqual(windows_job._system_console_identity(observed, expected),
                             sha256(expected.encode('utf-16-le')).hexdigest())
            self.assertIsNone(windows_job._system_console_identity(
                r'C:\Users\example\conhost.exe', expected))
            same.assert_called_once_with(observed, expected)
        with patch.object(windows_job, 'samefile', return_value=False):
            self.assertIsNone(windows_job._system_console_identity(observed, expected))


    def test_short_work_child_is_observed_after_the_startup_gate(self):
        from pathlib import PureWindowsPath
        from queue import Empty, Queue
        from threading import Event
        from colvia.platforms.windows_codex_job_monitor import JobMonitor
        from colvia.platforms.windows_codex_search import confirm_owned_search_census

        for identified in (True, False):
            with self.subTest(identified=identified):
                events = Queue()
                looked_up = Event()
                member = OwnedStartupReobservationTests.member(101)
                member.exited.return_value = True
                handles = SimpleNamespace(pid=100, members=lambda: (100,),
                                          matches_assigned_child=lambda: True,
                                          snapshot=lambda: JobSnapshot(1, 1, False))

                def open_member(pid, **options):
                    self.assertEqual((pid, options), (101, {'confirm_exited_image': True}))
                    looked_up.set()
                    return member if identified else None

                def next_process():
                    try:
                        return events.get(timeout=.01)
                    except Empty:
                        return None

                handles.open_member = open_member
                monitor = JobMonitor(handles)
                try:
                    monitor.start_before_resume(SimpleNamespace(next_process=next_process, close=lambda: None),
                                                frozenset(('a'*64,)))
                    startup = monitor.before_turn()
                    events.put(101)
                    self.assertTrue(looked_up.wait(1))
                    members, coverage = monitor.finish(JobSnapshot(2, 0, True))
                    self.assertEqual(startup, frozenset())
                    self.assertEqual(members, (member.identity,) if identified else ())
                    self.assertEqual(coverage['after_cleanup'].record(),
                                     {'total': 2, 'active': 0, 'retained': 1 + identified,
                                      'unobserved': 1 - identified})
                    channel = SimpleNamespace(work_progress={})
                    launch = SimpleNamespace(architecture='arm64', executable=PureWindowsPath(
                        'C:/Codex/bin/codex.exe'))
                    if identified:
                        confirm_owned_search_census(launch, channel, startup, members, coverage)
                    else:
                        with self.assertRaises(RecordError):
                            confirm_owned_search_census(launch, channel, startup, members, coverage)
                        self.assertEqual(channel.work_progress['search_census']['failed'],
                                         ['full-job-coverage'])
                finally:
                    monitor.close()

    def test_early_receipt_needs_an_owned_handle_and_a_verified_clean_exit(self):
        from hashlib import sha256
        from threading import Event
        from colvia.platforms.windows_codex_job_monitor import JobMonitor
        from colvia.platforms.windows_codex_startup_channel import record_work_refusal

        system_console = 'C:/Windows/System32/conhost.exe'
        console_hash = sha256(system_console.encode('utf-16-le')).hexdigest()
        for fault in ('none', 'same-console', 'unidentified', 'unrecognized-image',
                      'invalid-exit-time', 'nonzero-exit', 'console-nonzero-exit',
                      'missing-handle', 'missing-image-os-error'):
            with self.subTest(fault=fault):
                captured=Event()
                process=OwnedStartupReobservationTests.member(101)
                is_console = fault in ('same-console', 'console-nonzero-exit')
                raw_image = 'b'*64 if is_console or fault == 'unrecognized-image' else 'a'*64
                process.identity = JobMemberIdentity(101,1001,raw_image,console_hash if is_console else None)
                process.exited.return_value = True
                process.exit_code.return_value = {
                    'nonzero-exit': 1, 'console-nonzero-exit': 0xc000013a,
                }.get(fault, 0)
                if fault == 'invalid-exit-time':
                    process.exit_filetime.return_value = 999
                def open_member(pid, **options):
                    self.assertEqual(pid,101)
                    self.assertEqual(options,{'confirm_exited_image':True,'expected_console':system_console})
                    captured.set()
                    if fault=='missing-handle':
                        raise RecordError('windows-job-observation-unproven')
                    if fault == 'missing-image-os-error':
                        error = OSError('do not publish this text')
                        error.colvia_observation_check = 'job.process-image'
                        raise error
                    return None if fault=='unidentified' else process
                handles=SimpleNamespace(pid=100,members=lambda:(100,),open_member=open_member,
                                        matches_assigned_child=lambda:True,
                                        snapshot=lambda:JobSnapshot(2,1,False))
                def notifications():
                    yield 101
                    while True:
                        monitor._startup_stop.wait(.01)
                        yield None
                events=Mock(next_process=Mock(side_effect=notifications()))
                monitor=JobMonitor(handles)
                self.addCleanup(monitor.close)
                monitor.start_before_resume(events,frozenset(('a'*64,console_hash)),
                                            system_console=system_console)
                self.assertTrue(captured.wait(2))
                if fault in ('none','same-console'):
                    self.assertEqual(monitor.before_turn(),frozenset((process.identity,)))
                else:
                    code = 'scoped-git-codex-job-coverage-unproven'
                    with self.assertRaisesRegex(RecordError, code) as stopped:
                        monitor.before_turn()
                    expected = {
                        'unrecognized-image': 'job.startup-unapproved-image',
                        'invalid-exit-time': 'job.startup-exit-time',
                        'nonzero-exit': 'job.startup-nonzero-exit',
                        'console-nonzero-exit': 'job.startup-nonzero-exit',
                        'missing-handle': 'job.startup-member-observation',
                        'missing-image-os-error': 'job.process-image',
                    }.get(fault)
                    progress = {}
                    stage = 'native-startup-job-members'
                    record_work_refusal(progress, stage, stopped.exception)
                    refusal = {'stage': stage, 'code': code}
                    if expected is not None:
                        refusal['check'] = expected
                    if fault in ('nonzero-exit', 'console-nonzero-exit'):
                        refusal['member'] = {'role': 'system-console' if is_console else 'codex-cli',
                                             'exit_code': process.exit_code.return_value}
                    self.assertEqual(progress['first_refusal'], refusal)
                    stopped.exception.check = 'do not publish this text'
                    progress = {}
                    record_work_refusal(progress, stage, stopped.exception)
                    self.assertEqual(progress['first_refusal'], {'stage': stage, 'code': code})
                if fault in ('none', 'same-console'):
                    events.close.assert_not_called()
                monitor.close()
                events.close.assert_called_once()


class OwnedStartupReobservationTests(TestCase):
    def setUp(self):
        self.launch = replace(configured_scope(), code_mode_host=True, file_worker=True)
        self.app = object()
        self.broker = object.__new__(host.ProtectedHost)
        self.broker.launch = self.launch
        self.broker.app = self.app
        self.broker.expected_app = (100, 1000)
        self.broker.failed = Event()
        self.broker.host = SimpleNamespace(original_identity=(101, 1001), identify=Mock(return_value=(101, 1001)))
        self.broker.report = {
            'host_token_flags': {'app_container': True, 'elevated': False},
            'host_capability_count': 0, 'profile_sid_matches_host_token': True,
            'host_sid_has_loopback_exemption': False,
            'host_token_login_home_directory_open_winerror': 5,
            'host_token_projection_write_open_winerror': 5,
        }
        self.handles = SimpleNamespace(pid=100, matches_assigned_child=Mock(return_value=True),
                                       creation_filetime=Mock(return_value=1000), snapshot=Mock(),
                                       members=Mock())
        self.host_member = self.member(101)
        self.helper = self.member(102)
        self.monitor = SimpleNamespace(handles=self.handles, sample=Mock(),
                                       startup_members=Mock(return_value=(self.host_member, self.helper)))
        self.channel = SimpleNamespace(child=self.app, protected_host=self.broker, thread_id='thread',
                                       job_monitor=self.monitor, work_progress={}, _guard=Mock())
        self.observer = owned._OwnedStartup(architecture='x64', pseudonym=False)

    @staticmethod
    def member(pid):
        member = Mock(spec=RetainedJobMember)
        member.identity = JobMemberIdentity(pid, 900+pid, 'a'*64)
        member.exited.return_value = False
        member.exit_filetime.return_value = 2000
        member.exit_code.return_value = 0
        return member

    def observe(self):
        with self.observer.before_resume(self.handles, self.launch):
            with self.observer(self.channel, self.launch, 'thread') as proof:
                return proof

    def set_censuses(self, first, rest):
        self.handles.snapshot.side_effect = [JobSnapshot(1, 1, False), first, *rest]

    def clean_exit_between_queries(self):
        self.set_censuses(JobSnapshot(3, 3, False), [JobSnapshot(3, 2, False)])
        self.handles.members.side_effect = [(100, 101), (100, 101)]
        self.helper.exited.side_effect = [False, True, True]

    def test_stable_members_need_no_reobservation(self):
        self.set_censuses(JobSnapshot(3, 3, False), [])
        self.handles.members.return_value = (100, 101, 102)
        self.assertTrue(self.observe().startup_probe_children_closed)
        self.assertEqual(self.monitor.sample.call_count, 1)
        self.helper.exit_filetime.assert_not_called()

    def test_same_held_helper_clean_exit_rechecks_entire_startup_once(self):
        self.clean_exit_between_queries()
        proof = self.observe()
        self.assertIs(proof.channel, self.channel)
        self.assertIs(proof.suspended.handles, self.handles)
        self.assertEqual(self.channel._guard.call_count, 2)
        self.assertEqual(self.broker.host.identify.call_count, 2)
        self.assertEqual(self.monitor.sample.call_count, 2)
        self.assertEqual(self.handles.members.call_count, 2)
        self.helper.exit_filetime.assert_called_once()
        self.helper.exit_code.assert_called_once()

    def test_already_proven_exit_before_accounting_rechecks_once(self):
        self.clean_exit_between_queries()
        self.set_censuses(JobSnapshot(3, 2, False), [JobSnapshot(3, 2, False)])
        self.assertTrue(self.observe().startup_probe_children_closed)
        self.assertEqual(self.monitor.sample.call_count, 2)

    def test_unknown_member_or_lifetime_gap_cannot_use_helper_exit(self):
        for first, members in ((JobSnapshot(4, 3, False), (100, 101)),
                               (JobSnapshot(3, 3, False), (100, 101, 777)),
                               (JobSnapshot(3, 1, False), (100, 101))):
            with self.subTest(first=first, members=members):
                self.clean_exit_between_queries()
                self.set_censuses(first, [])
                self.handles.members.side_effect = [members]
                self.monitor.sample.reset_mock()
                with self.assertRaisesRegex(RecordError, owned._ERROR):
                    self.observe()
                self.assertEqual(self.monitor.sample.call_count, 1)
                self.helper.exit_filetime.assert_not_called()

    def test_helper_must_be_closed_by_the_same_handle_with_zero_exit(self):
        for fault in ('still-live', 'unconfirmed-exit', 'nonzero-exit'):
            with self.subTest(fault=fault):
                self.clean_exit_between_queries()
                self.monitor.sample.reset_mock()
                self.helper.exit_filetime.side_effect = (RecordError('windows-job-observation-unproven')
                                                         if fault=='unconfirmed-exit' else None)
                self.helper.exit_code.return_value = 4 if fault=='nonzero-exit' else 0
                if fault=='still-live':
                    self.helper.exited.side_effect = [False, False]
                with self.assertRaises(RecordError):
                    self.observe()
                self.assertEqual(self.monitor.sample.call_count, 1)

    def test_protected_host_exit_is_never_a_helper_exit(self):
        self.clean_exit_between_queries()
        self.handles.members.side_effect = [(100, 102)]
        self.host_member.exited.side_effect = [False, True]
        with self.assertRaisesRegex(RecordError, owned._ERROR):
            self.observe()
        self.assertEqual(self.monitor.sample.call_count, 1)
        self.host_member.exit_filetime.assert_not_called()

    def test_retry_refuses_if_the_host_stops_or_policy_changes(self):
        for fault in ('host', 'policy'):
            with self.subTest(fault=fault):
                self.clean_exit_between_queries()
                self.broker.report['host_token_flags']['elevated'] = False
                self.monitor.sample.reset_mock()
                def identify():
                    if self.monitor.sample.call_count:
                        if fault=='host':
                            return None
                        self.broker.report['host_token_flags']['elevated'] = True
                    return self.broker.host.original_identity
                self.broker.host.identify.side_effect = identify
                with self.assertRaises(RecordError):
                    self.observe()
                self.assertEqual(self.monitor.sample.call_count, 1)
        self.broker.host.identify.side_effect = None

    def test_retry_checks_same_job_members_and_has_no_third_sample(self):
        self.clean_exit_between_queries()
        self.handles.members.side_effect = [(100, 101), (100, 101, 777)]
        with self.assertRaisesRegex(RecordError, owned._ERROR):
            self.observe()
        self.assertEqual(self.monitor.sample.call_count, 2)
        self.assertEqual(self.handles.members.call_count, 2)

    def test_retry_refuses_a_newly_retained_handle(self):
        self.clean_exit_between_queries()
        self.monitor.startup_members.side_effect = [
            (self.host_member, self.helper), (self.host_member, self.helper, self.member(777))]
        with self.assertRaisesRegex(RecordError, owned._ERROR):
            self.observe()
        self.assertEqual(self.monitor.sample.call_count, 2)
