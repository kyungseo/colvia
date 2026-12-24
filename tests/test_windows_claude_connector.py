"""Windows Claude local connector checks without a provider turn."""

from contextlib import nullcontext
from hashlib import sha256
from io import BytesIO, StringIO
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace
import json
import unittest
from unittest.mock import Mock, patch

from colvia.codec import RecordError, canonical_bytes
from colvia.platforms import windows_scoped_git as scoped
from colvia.platforms.process import ProcessResult
from colvia.platforms.windows_claude_worker import Conversation
from colvia.platforms.windows_scoped_git_audit import _lines, _trace_calls


SESSION = 'bbe7ebd2-fb24-4b70-b9a8-ff852ff55de7'
CURRENT = '2.1.340 (Claude Code)'
FALLBACK = '2.1.333 (Claude Code)'


class WindowsClaudeVersionTests(unittest.TestCase):
    def setUp(self):
        self.root = Path.cwd()/'synthetic-claude'
        self.agent = self.root/'claude.exe'
        self.shell = self.root/'powershell.exe'
        self.home = self.root/'private-login'
        self.tools = {'agent': {'path': str(self.agent)}}
        self.paths = {'agent': self.agent}
        self.auth = {'loggedIn': True, 'authMethod': 'claude.ai', 'apiProvider': 'firstParty', 'subscriptionType':'pro',
                     'configDirectory': str(self.home)}
        self.runner = scoped.ScopedRunner(Mock())

    def preflight(self, observed, selected, *, code=0):
        provisioned = Mock()
        provisioned.claude_version.return_value = selected
        self.provisioned = provisioned
        self.provider_run = Mock(side_effect=[
            ProcessResult(code, (observed+'\n').encode(), b''),
            ProcessResult(0, json.dumps(self.auth).encode(), b''),
        ])
        with (patch.object(self.runner, '_provisioned_tools', return_value=provisioned),
              patch.object(self.runner, 'inspect_tools', return_value=self.paths),
              patch.object(self.runner, '_pin', return_value=nullcontext()),
              patch.object(self.runner, '_signed_container_shell', return_value=self.shell),
              patch.object(self.runner, '_claude_runtime', return_value=({'CLAUDE_CONFIG_DIR': str(self.home)}, self.home)),
              patch('colvia.platforms.windows_group_workers.claude_managed_absent'),
              patch.object(scoped, '_host_env', return_value={}), patch.object(scoped, 'run', self.provider_run)):
            return self.runner._claude_preflight(self.tools)

    def test_catalog_to_launch_holds_agent_and_preserves_hooks(self):
        from contextlib import contextmanager
        from colvia.platforms import claude_extensions
        for arch in ('arm64','x64'):
            with self.subTest(architecture=arch):
                r=self.runner
                events=[]
                data={}
                plan=dict(tools=self.tools,target='test.md',title='synthetic')
                @contextmanager
                def pin(role,tool):
                    self.assertEqual((role,tool),('agent',self.tools['agent']))
                    events.append('pin')
                    yield
                    events.append('release')
                def inventory(agent,profile,*,architecture):
                    self.assertEqual((agent,architecture),(self.agent,arch))
                    self.assertEqual(profile,self.root/'probe-scratch')
                    events.append('inventory')
                    return ('future@builtin',)
                def launch(args,**kw):
                    self.assertEqual(args[0],str(self.agent))
                    self.assertEqual(kw['architecture'],arch)
                    self.assertEqual(kw['env']['CLAUDE_CONFIG_DIR'],str(self.home))
                    self.assertEqual(kw['env']['USERPROFILE'],str(self.root/'existing-home'))
                    self.assertEqual(kw['env']['CLAUDE_CODE_DISABLE_FEATURE_FLAGS'],'1')
                    settings=json.loads(data[self.root/'settings.json'])
                    self.assertIs(settings['enabledPlugins']['future@builtin'],False)
                    self.assertEqual(set(settings['hooks']),{'PreToolUse','UserPromptSubmit','SessionStart'})
                    events.append('launch')
                    raise RecordError('process-cancelled')
                r.files.create.side_effect=data.__setitem__
                r.files.read.side_effect=lambda path,_:b'allowed' if path.name=='approved.txt' else b'outside'
                r.files.read_stream.side_effect=lambda path,_:BytesIO(data[path])
                with (patch.object(r,'_pin',side_effect=pin),
                      patch.object(r,'architecture',return_value=arch),
                      patch.object(r,'scope_for',return_value={}),
                      patch.object(r,'write_paths',return_value=()),
                      patch.object(r,'_additional_login_roots',return_value=()),
                      patch.object(r,'_claude_preflight',return_value=(self.paths|{'checker':self.agent},self.shell,self.home,CURRENT)),
                      patch.object(r,'_claude_runtime',return_value=({'CLAUDE_CONFIG_DIR':str(self.home),'USERPROFILE':str(self.root/'existing-home'),'CLAUDE_CODE_DISABLE_FEATURE_FLAGS':'1'},self.home)),
                      patch.object(r,'request',return_value=ProcessResult(0,b'COLVIA_SCOPED_PROBE_OK',b'')),
                      patch.object(claude_extensions,'windows_inventory',side_effect=inventory),
                      patch.object(scoped,'run_provider',side_effect=launch)):
                    with (patch.object(claude_extensions,'windows_inventory',
                                       side_effect=RecordError(claude_extensions.ERROR)),
                          patch.object(scoped,'run_provider') as provider):
                        refused=r.start(self.root,plan)
                        provider.assert_not_called()
                        self.assertFalse(refused['protected'])
                        self.assertEqual(events,['pin','release'])
                    events.clear()
                    result=r.start(self.root,plan)
                self.assertEqual(events,['pin','inventory','launch','release'],result)
                self.assertFalse(result['protected'])

    def test_private_inventory_has_no_login_or_reused_profile(self):
        import os
        from colvia.platforms import claude_extensions as ext
        def verify(argv,**params):
            self.assertEqual(argv[0],str(self.agent))
            self.assertEqual(params['cwd'],scratch/'claude-catalog')
            self.assertEqual(params['env']['CLAUDE_CONFIG_DIR'],str(params['cwd']))
            self.assertEqual(params['env']['CLAUDE_CODE_DISABLE_FEATURE_FLAGS'],'1')
            self.assertNotIn('ANTHROPIC_API_KEY',params['env'])
            self.assertEqual(params['architecture'],'arm64')
            self.assertIs(params['cancelled'],cancelled)
            return ProcessResult(0,b'[{"id":"future@builtin"}]',b'')
        cancelled=lambda:False
        with (TemporaryDirectory() as root, patch.dict(os.environ,{'SYSTEMROOT':root},clear=True),
              patch('colvia.platforms.windows_process.run',side_effect=verify) as execute):
            scratch=Path(root)
            self.assertEqual(ext.windows_inventory(self.agent,scratch,architecture='arm64',
                             cancelled=cancelled),('future@builtin',))
            with self.assertRaisesRegex(RecordError,'catalog-profile'):
                ext.windows_inventory(self.agent,scratch)
            with self.assertRaises(RecordError):
                ext.windows_inventory(self.agent,None)
            del os.environ['SYSTEMROOT']
            with self.assertRaises(RecordError):
                ext.windows_inventory(self.agent,scratch/'claude-catalog')
            self.assertEqual(execute.call_count,1)

    def test_managed_version_must_match_before_authentication(self):
        self.assertEqual(self.preflight(CURRENT, CURRENT), (self.paths, self.shell, self.home, CURRENT))
        self.provisioned.verify_selected.assert_called_once_with(self.tools)
        self.provisioned.claude_version.assert_called_once_with(self.agent)
        self.assertEqual([call.args[0][1:] for call in self.provider_run.call_args_list],
                         [['--version'], ['auth', 'status']])
        for observed, selected, exit_code in [(FALLBACK, CURRENT, 0), (CURRENT, CURRENT, 1),
                (CURRENT+' extra', CURRENT, 0), (FALLBACK, '', 0), (CURRENT, None, 0)]:
            with self.subTest(observed=observed, selected=selected, exit_code=exit_code):
                with self.assertRaisesRegex(RecordError, 'scoped-git-agent-version-unqualified'):
                    self.preflight(observed, selected, code=exit_code)
                self.assertEqual(self.provider_run.call_count, 1)
        self.assertEqual(self.preflight(FALLBACK, None)[-1], FALLBACK)

    def test_managed_or_key_sources_never_become_personal_sign_in(self):
        for changes in (dict(authMethod='apiKey'),dict(apiProvider='other'),dict(subscriptionType='team'),
                        dict(subscriptionType=None)):
            with patch.dict(self.auth,changes), self.assertRaisesRegex(RecordError,'agent-login-required'):
                self.preflight(CURRENT,CURRENT)

    def test_version_does_not_substitute_for_login_or_its_directory(self):
        self.auth['configDirectory'] = str(self.root/'regular-login')
        with self.assertRaisesRegex(RecordError, 'scoped-git-session-policy-unproven'):
            self.preflight(CURRENT, CURRENT)
        self.auth['loggedIn'] = False
        with self.assertRaisesRegex(RecordError, 'scoped-git-agent-login-required'):
            self.preflight(CURRENT, CURRENT)

    def test_version_refusal_preserves_the_first_failure_without_launching(self):
        code = 'scoped-git-agent-version-unqualified'
        with (patch.object(self.runner, 'prepare_start', side_effect=RecordError(code)),
              patch.object(scoped, 'run_provider') as job):
            receipt = self.runner.start(self.root, {'tools': self.tools})
        self.assertEqual(receipt, {'closed': True, 'protected': False, 'child': 'not-launched',
                                   'reason': 'launch-preflight-failed', 'first_failure': code})
        job.assert_not_called()

def wire(**event):
    return json.dumps(dict(session_id=SESSION,**event)).encode()+b'\n'


class WindowsClaudePrintTests(unittest.TestCase):
    config_dir = Path.cwd()/'synthetic-print'
    edit = config_dir/'editing'
    tools = ['Read','Edit','Write','PowerShell']

    def init(self, **changes):
        return wire(**(dict(type='system',subtype='init',cwd=str(self.edit),tools=self.tools,
                          permissionMode='dontAsk',mcp_servers=[],plugins=[],skills=[])|changes))

    def success(self, **changes):
        return wire(**(dict(type='result',subtype='success',is_error=False,stop_reason='end_turn')|changes))

    def observe(self, clock=lambda:0):
        result = scoped.ProtectedPrint(SESSION,self.edit,self.tools,clock=clock)
        result.launched(11)
        return result

    def test_complete_owned_stream_with_long_quiet_turn(self):
        for duration in (721,14401):
            with self.subTest(duration=duration):
                now = [0]
                observed = self.observe(lambda:now[0])
                self.assertFalse(observed.receive(self.init()[:37]))
                self.assertTrue(observed.receive(self.init()[37:]))
                now[0] = duration
                observed.health()
                self.assertFalse(observed.receive(wire(type='assistant',message={'content':'still working'})))
                self.assertTrue(observed.receive(self.success()))
                self.assertEqual(observed.completed(),sha256(self.success().rstrip(b'\n')).hexdigest())
                now[0] += 5
                with self.assertRaisesRegex(RecordError,'print-exit-timeout'):
                    observed.health()

    def test_residual_extension_blocks_without_replaying_a_turn(self):
        for path in ('builtin','external'):
            stream=self.observe()
            with self.assertRaisesRegex(RecordError,'init-plugins-active'):
                stream.receive(self.init(plugins=[dict(name='future',path=path)])+self.success())
            self.assertFalse(stream.started)
            self.assertIsNone(stream.result_sha256)

    def test_bad_start_is_rejected_before_a_success(self):
        for data,code in ((self.init(permissionMode='default'),'init-permission'),
                          (self.init(cwd=str(self.edit.parent)),'init-cwd'),
                          (self.init(tools=['Read','Edit','Write']),'init-tools'),
                          (self.init(mcp_servers=[{}]),'init-mcp'),
                          (self.init(tools=[*self.tools,'Agent']),'init-tools'),
                          (wire(type='assistant',message={}),'print-start-unproven'),
                          (self.success(),'print-start-unproven'),(wire(type='user'),'print-start-unproven'),
                          (wire(type='tool_use'),'print-start-unproven')):
            with self.subTest(data=data):
                with self.assertRaisesRegex(RecordError,code):
                    self.observe().receive(data)
        now = [0]
        observed = self.observe(lambda:now[0])
        now[0] = 91
        with self.assertRaisesRegex(RecordError,'print-start-unproven'):
            observed.health()

    def test_result_requires_correct_session_no_error_and_complete_framing(self):
        for data in (self.success(is_error=True),self.success(permission_denials=[{'tool_name':'Read'}]),
                     self.success(stop_reason='tool_deferred'),self.success()+self.success(),
                     self.success().replace(SESSION.encode(),b'foreign-session'),
                     b'not-json\n',wire(type='control_request')):
            with self.subTest(data=data):
                with self.assertRaisesRegex(RecordError,'print-result-unproven'):
                    self.observe().receive(self.init()+data)
        for data in (b'',self.success()[:-1],self.success()+b'{'):
            with self.subTest(data=data):
                observed = self.observe()
                observed.receive(self.init()+data)
                with self.assertRaisesRegex(RecordError,'print-result-unproven'):
                    observed.completed()
        error = wire(type='assistant',isApiErrorMessage=True,error='authentication_failed',api_error_status=401)
        with self.assertRaisesRegex(RecordError,'login-expired'):
            self.observe().receive(error)

    def run_scope(self, *frames, code=0, error=None, architecture='x64'):
        runner = scoped.ScopedRunner(Mock())
        files = runner.files
        files.read_stream.side_effect = lambda path,limit:nullcontext(BytesIO(b'policy'))
        files.read.side_effect = lambda path,limit:b'probe' if path.name=='probe-receipt.json' else b'policy'
        config = {'session':SESSION,'edit':str(self.edit),'auth_root':str(self.config_dir/'login'),
                  'audit':str(self.config_dir/'shell-audit'), 'file_audit':str(self.config_dir/'file-audit')}
        settings = self.config_dir/'settings.json'
        pinned = ((settings,b'policy'),)
        agent = self.config_dir/'claude.exe'
        def provider(argv,**options):
            self.assertEqual(options['architecture'],architecture)
            self.assertEqual(options['input_bytes'],b'')
            self.assertFalse(options['retain_stdout'])
            self.assertEqual(options['env']['CLAUDE_CODE_DISABLE_CLAUDE_MDS'],'1')
            options['started'](11)
            for frame in frames:
                options['progress'](frame)
            if error is not None:
                raise error
            return ProcessResult(code,b'',b'')
        def audit(*args,file_proof):
            file_proof.append('a'*64)
            return {'count':0,'sha256':'b'*64}
        with (patch.object(runner,'prepare_start',return_value=(config,[str(agent)],pinned,b'probe',CURRENT)),
              patch.object(runner,'_pin',return_value=nullcontext()),
              patch.object(runner,'architecture',return_value=architecture),
              patch.object(runner,'_claude_runtime',return_value=({},Path(config['auth_root']))),
              patch.object(scoped,'run_provider',side_effect=provider),
              patch.object(scoped,'verify_prompt_guard'),
              patch.object(scoped.audit,'verify',side_effect=audit) as proof):
            self.proof=proof
            return runner.start(self.config_dir,{'tools':{'agent':{'path':str(agent)}}})

    def test_only_closed_verified_stream_reaches_post_exit_audit(self):
        for architecture in ('x64','arm64'):
            with self.subTest(architecture=architecture):
                result = self.run_scope(self.init(),self.success(),architecture=architecture)
                self.assertTrue(result['protected'])
                self.assertEqual(result['child'],'closed')
                self.assertEqual(result['agent_version'],CURRENT)
                self.assertEqual(result['claude_headless']['file_hooks_sha256'],'a'*64)
                self.proof.assert_called_once()

    def test_process_cancel_output_limit_and_unknown_closure_never_become_review(self):
        for code,error,reason in (
                (0,KeyboardInterrupt(),'cancelled'),(130,None,'cancelled'),(1,None,'process-exited'),
                (0,RecordError('process-output-limit'),'print-output-limit'),
                (0,RecordError('windows-provider-shutdown-timeout'),'child-exit-timeout')):
            with self.subTest(reason=reason):
                result = self.run_scope(self.init(),self.success(),code=code,error=error)
                self.assertFalse(result['protected'])
                self.assertEqual(result['child'],'closed')
                self.assertTrue(result['first_failure'].endswith(reason))
                self.proof.assert_not_called()
        with self.assertRaisesRegex(RecordError,'session-closure-unproven'):
            self.run_scope(self.init(),self.success(),error=RecordError('windows-pipe-closure-unknown'))
        self.proof.assert_not_called()
        result = self.run_scope(self.init(),self.success(is_error=True,api_error_status=401))
        self.assertEqual(result['start_issue'],'scoped-git-agent-login-required')
        self.assertFalse(result['protected'])

    def test_prompt_guard_checks_exact_text_and_accepts_line_ending_equivalence(self):
        files = Mock()
        config = {'session':SESSION,'edit':str(self.edit),'audit':str(self.config_dir/'shell-audit'),
                  'file_audit':str(self.config_dir/'file-audit'),
                  'prompt_sha256':scoped._prompt_fingerprint('Synthetic goal\nsecond line')}
        base = dict(session_id=SESSION,cwd=str(self.edit),permission_mode='dontAsk',hook_event_name='UserPromptSubmit')
        cfg = self.config_dir/'session.json'
        for request in (dict(base,prompt='different request'),dict(base,prompt='Synthetic goal\nsecond line',cwd='/')):
            with (patch.object(scoped.sys,'stdin',SimpleNamespace(buffer=BytesIO(json.dumps(request).encode()))),
                  self.assertRaisesRegex(RecordError,'permission-mode-unproven')):
                scoped._hook(files,cfg,config)
        files.create.assert_not_called()
        request = dict(base,prompt=' Synthetic goal\r\nsecond line  ')
        with patch.object(scoped.sys,'stdin',SimpleNamespace(buffer=BytesIO(json.dumps(request).encode()))):
            self.assertEqual(scoped._hook(files,cfg,config),0)
        self.assertEqual(files.create.call_args.args[0].name,'prompt-admission.json')

    def test_file_receipts_bind_scope_and_exact_transcript_calls(self):
        with TemporaryDirectory() as work:
            folder = Path(work)
            shell, calls, requests = (folder/name for name in ('audit','file-audit','requests'))
            for path in (shell,calls,requests): path.mkdir()
            path = folder/'approved.js'
            trace = folder/'projects'/'work'/(SESSION+'.jsonl')
            config = {'session':SESSION,'edit':str(folder),'auth_root':str(folder),
                      'file_audit':str(calls),'requests':str(requests),'reads':[str(path)],'target':str(path)}
            (shell/'transcript').write_bytes(json.dumps(str(trace)).encode())
            files = Mock()
            files.read.side_effect = lambda path,limit:path.read_bytes()
            files.create.side_effect = self.write_once
            files.create_private_output.side_effect = self.write_once
            names = ('Read','Edit','Write')
            tools = [{'type':'tool_use','id':'toolu_'+tool,'name':tool,'input':{'file_path':str(path)}} for tool in names]
            results = [{'type':'tool_result','tool_use_id':tool['id']} for tool in tools]
            trace_raw = wire(type='assistant',message={'content':tools})+wire(type='user',message={'content':results})
            observed = lambda raw: nullcontext((BytesIO(raw),len(raw)))
            with patch.object(scoped.audit,'_open_transcript',side_effect=lambda *_:observed(trace_raw)) as opening:
                with self.assertRaisesRegex(RecordError,'shell-proof-unavailable'):
                    scoped.audit.verify(files,shell,config,Mock(),file_proof=[])
                for tool in names: scoped.audit.record_file_call(files,config,'toolu_'+tool,tool,str(path))
                proof = []
                self.assertEqual(scoped.audit.verify(files,shell,config,Mock(),file_proof=proof)['count'],0)
                self.assertEqual(len(proof[0]),64)
                with self.assertRaises(FileExistsError):
                    scoped.audit.record_file_call(files,config,'toolu_Read','Read',str(path))
                for bad in (trace_raw+trace_raw,trace_raw[:-1],wire(type='assistant',message={'content':tools}),
                            trace_raw.replace(b'approved.js',b'outside.js')):
                    with self.subTest(bad=bad):
                        opening.side_effect = lambda *_:observed(bad)
                        with self.assertRaisesRegex(RecordError,'shell-proof-unavailable'):
                            scoped.audit.verify(files,shell,config,Mock(),file_proof=[])

    @staticmethod
    def write_once(path,content):
        with path.open('xb') as stream:
            stream.write(content)


class WindowsClaudeTranscriptTests(unittest.TestCase):
    def test_only_the_bound_transcript_uses_extended_native_observation(self):
        from colvia.platforms import windows_scoped_git_audit as audit
        from colvia.storage.windows import local_path

        windows_path = r'C:\Users\fixture\claude-home\projects' + '\\' + 'work-' + 'a'*210
        windows_path += '\\' + SESSION + '.jsonl'
        with self.assertRaisesRegex(RecordError, 'windows-local-path-required'):
            local_path(windows_path)
        self.assertEqual(audit.transcript_spelling(windows_path), windows_path)
        for unsafe in ('relative.jsonl', r'\\server\workspace\trace.jsonl',
                       r'C:\workspace\..\trace.jsonl', r'C:\workspace\NUL.jsonl'):
            with self.subTest(unsafe=unsafe):
                with self.assertRaises(RecordError):
                    audit.transcript_spelling(unsafe)

        approved = Path.cwd() / 'fake-private-auth'
        safe = approved / 'projects' / 'fixture' / (SESSION + '.jsonl')
        outside = approved.parent / 'other-auth' / 'projects' / 'fixture' / safe.name
        config = {'session': SESSION, 'auth_root': str(approved)}
        files = Mock()
        for rejected in (outside, safe.with_name('foreign.jsonl')):
            with self.subTest(rejected=rejected):
                files.read.return_value = json.dumps(str(rejected)).encode()
                with patch.object(audit, '_open_transcript') as reader:
                    with self.assertRaisesRegex(RecordError, 'scoped-git-shell-proof-unavailable'):
                        audit.verify(files, approved / 'audit', config, Mock())
                reader.assert_not_called()

        with (patch.object(audit, 'sys', SimpleNamespace(platform='win32')),
              patch('colvia.platforms.windows_observation.Observer') as observer):
            state = {'directory':False,'links':1,'size':7}
            observer.return_value.opened.return_value = nullcontext(('handle',state))
            files._stream_handle.return_value = nullcontext(BytesIO(b'fixture'))
            with audit._open_transcript(files, safe) as (stream,size):
                self.assertEqual((stream.read(8),size),(b'fixture',7))
            observer.assert_called_once_with(files=files)
            observer.return_value.opened.assert_called_once_with(
                safe, read=True, spellings=audit.transcript_spelling, extended=True
            )
            files._stream_handle.assert_called_once_with('handle')
            for key,invalid in (('links',2),('directory',True)):
                with self.subTest(key=key):
                    observer.return_value.opened.return_value = nullcontext(('handle',dict(state,**{key:invalid})))
                    with self.assertRaisesRegex(RecordError,'shell-proof-unavailable'):
                        with audit._open_transcript(files,safe):
                            self.fail('unsafe transcript opened')


    def test_audit_streams_large_transcript_and_preserves_legacy_receipt_digest(self):
        from colvia.platforms import windows_scoped_git_audit as audit
        from colvia.storage.files import PosixFiles

        files = PosixFiles()
        with TemporaryDirectory() as work:
            root = Path(work).resolve()
            shell, policies, file_audit, projects = (root/name for name in
                                                   ('audit','requests','file-audit','projects'))
            for path in (shell,policies,file_audit,projects):
                path.mkdir()
            folder = projects/'work'
            folder.mkdir()
            trace = folder/(SESSION+'.jsonl')
            target = str(root/'approved.js')
            config = dict(session=SESSION,edit=str(root),auth_root=str(root),file_audit=str(file_audit),
                          requests=str(policies),reads=[target],target=target)
            audit.capture_transcript(files,shell,config,trace)
            policy = b'synthetic private policy'
            command = 'Write-Output "검사"'
            payload = command.encode('utf-16-le')
            padding = wire(type='system',text='a'*(512*1024))
            file_call = dict(type='tool_use',name='Read',id='toolu_Read',input={'file_path':target})
            file_result = dict(type='tool_result',tool_use_id='toolu_Read',content='확인')
            audit.record_file_call(files,config,'toolu_Read','Read',target)
            digest_rows = []
            with trace.open('xb') as stream:
                stream.write(wire(type='assistant',message={'content':[file_call]}))
                stream.write(wire(type='user',message={'content':[file_result]}).replace(b'\n',b'\r\n'))
                for number in reversed(range(130)):
                    ident, tool = f'{number:032x}', f'toolu_{number}'
                    audit.register(files,shell,SESSION,tool,payload,ident)
                    fingerprint = audit.claim(files,shell,SESSION,ident,payload)
                    files.create(policies/(ident+'.json'),policy)
                    audit.complete(files,shell,ident,fingerprint,sha256(policy).hexdigest(),0)
                    receipt = files.read(shell/(ident+'.receipt'),4096)
                    digest_rows.append([ident,fingerprint,sha256(receipt).hexdigest()])
                    stream.write(wire(type='assistant',message={'content':[
                        dict(type='tool_use',name='PowerShell',id=tool,input={'command':command})]}))
                    if number%4==0:
                        stream.write(padding)
            self.assertGreater(trace.stat().st_size,16*1024**2)
            allowed = lambda *_:False
            proof = []
            receipts = audit.verify(files,shell,config,allowed,file_proof=proof)
            self.assertEqual(receipts,dict(count=130,sha256=sha256(canonical_bytes(sorted(digest_rows))).hexdigest()))
            receipt = files.read(next(file_audit.iterdir()),4096)
            self.assertEqual(proof,[sha256(canonical_bytes([sha256(receipt).hexdigest()])).hexdigest()])
            with trace.open('ab') as stream:
                end = stream.tell()
                stream.write(wire(type='assistant',message={'content':[
                    dict(type='tool_use',name='PowerShell',id='toolu_1',input={'command':command})]}))
            untouched = []
            with self.assertRaisesRegex(RecordError,'shell-proof-unavailable'):
                audit.verify(files,shell,config,allowed,file_proof=untouched)
            self.assertEqual(untouched,[])
            with trace.open('r+b') as stream:
                stream.truncate(end)
            self.assertEqual(audit.verify(files,shell,config,allowed,file_proof=[]),receipts)

    def test_transcript_row_and_exact_length_are_checked_during_streaming(self):
        from colvia.platforms import windows_scoped_git_audit as audit

        with patch.object(audit,'PRINT_FRAME_LIMIT',16):
            self.assertEqual(list(_lines(BytesIO(b'x'*16+b'\n'),17)),[b'x'*16+b'\n'])
            with self.assertRaisesRegex(RecordError,'audit-frame-limit'):
                list(_lines(BytesIO(b'x'*17+b'\n'+b'{}\n'),21))
        for raw,size in ((b'{}',2),(b'{}\n',4),(b'{}\n',2)):
            with self.subTest(raw=raw,size=size),self.assertRaisesRegex(RecordError,'shell-proof-unavailable'):
                list(_lines(BytesIO(raw),size))

    def test_private_file_receipt_avoids_unnecessary_long_temporary_name(self):
        from pathlib import PureWindowsPath
        from colvia.platforms import windows_scoped_git_audit as audit
        from colvia.storage.windows import LOCAL_PATH_LIMIT, local_path, prepared_path

        folder = PureWindowsPath('C:/Users/fixture/AppData/Local', 'x'*28, 'authorities') / ('a'*36)
        folder = folder / ('scope-'+'b'*32) / 'file-audit'
        files = Mock()
        config = dict(session=SESSION,file_audit='fixture')
        audit.record_file_call(files,config,'toolu_Approved','Read','approved.js')
        path, payload = files.create_private_output.call_args.args
        files.create.assert_not_called()
        with self.assertRaisesRegex(RecordError,'windows-local-path-required'):
            local_path(prepared_path(folder/path.name,'a'*32))
        self.assertLessEqual(len(local_path(folder/path.name)),LOCAL_PATH_LIMIT)
        self.assertLessEqual(len(local_path(folder/('.prepared-'+'a'*32))),LOCAL_PATH_LIMIT)
        self.assertEqual(json.loads(payload)['id'],'toolu_Approved')

    def test_large_shell_count_uses_explicit_session_schema(self):
        from colvia.scoped_git_records import WINDOWS_AUDITED_PROFILE, schemas, session_proof_version

        definitions = {schema.version:schema for schema in schemas() if schema.kind=='scoped-git.session'}
        for count in (0,127,128,129,130,10_000):
            proof = dict(closed=True,protected=True,child='closed',profile=WINDOWS_AUDITED_PROFILE,
                         probe_sha256='a'*64,shell_calls=dict(count=count,sha256='b'*64))
            version = 1 if count<=128 else 2
            self.assertEqual(session_proof_version(proof),version)
            data = dict(session=proof,links={'previous':[0]})
            definitions[version].payload(data)
            with self.assertRaisesRegex(RecordError,'shell-proof-unavailable'):
                definitions[3-version].payload(data)


class WindowsClaudeNoticesTests(unittest.TestCase):
    def rate(self, status='allowed', **changes):
        return {'type': 'rate_limit_event', 'session_id': SESSION, 'uuid': SESSION,
                'rate_limit_info': {'status': status, 'utilization': .05, 'overageStatus': 'rejected'},
                **changes}

    def audit(self, *rows):
        raw = b''.join(json.dumps(row).encode()+b'\n' for row in rows)
        return dict(_trace_calls(_lines(BytesIO(raw),len(raw)),SESSION,{'Edit':{'approved.txt'}}))

    def edit(self, path='approved.txt'):
        return {'type': 'assistant', 'sessionId': SESSION, 'notice_field': {'new': 'data'},
                'message': {'content': [{'type': 'tool_use', 'name': 'Edit',
                            'id': 'toolu_edit', 'input': {'file_path': path}}]}}

    def test_transcript_ignores_informational_rows_and_preserves_rejections(self):
        status = {'type': 'system', 'subtype': 'notification', 'sessionId': SESSION, 'new': [1, 2]}
        shaped = self.rate('allowed_warning')
        shallow = {'type': 'rate_limit_event', 'sessionId': SESSION, 'utilization': .05}
        self.assertEqual(self.audit(status, shaped, self.edit(), shaped, shallow, status), {})
        for failure in (self.rate('rejected'), self.rate(session_id='foreign'),
                        self.rate(rate_limit_info=None), self.rate(rate_limit_info={'status': 'maybe'}),
                        {**shallow, 'status': 'rejected'},
                        {**self.edit(), 'isApiErrorMessage': True},
                        {**self.edit(), 'session_id': 'foreign'},
                        {'type': 'result', 'session_id': SESSION, 'subtype': 'error', 'is_error': True},
                        {'type': 'result', 'session_id': SESSION, 'subtype': 'success'}):
            with self.subTest(failure=failure):
                with self.assertRaisesRegex(RecordError, 'scoped-git-shell-proof-unavailable'):
                    self.audit(self.edit(), failure)
        with self.assertRaisesRegex(RecordError, 'scoped-git-shell-proof-unavailable'):
            self.audit(status, self.edit('outside.txt'))

    def test_worker_notices_neither_authorize_tools_nor_complete_a_turn(self):
        root = Path.cwd()
        worker = Conversation(root, [root/'approved.txt'], SESSION, 'synthetic prompt')
        init = {'type': 'system', 'subtype': 'init', 'session_id': SESSION, 'cwd': str(root),
                'tools': ['Read', 'Edit', 'Write'], 'plugins': [], 'skills': [], 'mcp_servers': [], 'permissionMode': 'manual'}
        info = {'type': 'system', 'subtype': 'status', 'session_id': SESSION, 'status': 'requesting'}
        success = {'type': 'result', 'subtype': 'success', 'session_id': SESSION, 'is_error': False}
        def control(key,**body):
            return dict(type='control_response',response=dict(subtype='success',request_id=key,response=body))
        self.assertEqual(worker.receive(control('startup',current_permission_mode='manual'))['request_id'],'mcp')
        self.assertEqual(worker.receive(control('mcp',mcpServers=[]))['type'],'user')
        worker.prompt_sent=True
        self.assertIsNone(worker.receive(init))
        for row in (info, self.rate(), self.rate(), info):
            self.assertIsNone(worker.receive(row))
        self.assertEqual(worker.calls, {})
        self.assertFalse(worker.result)
        request = {'type': 'control_request', 'session_id': SESSION, 'request_id': 'local-call',
                   'request': {'subtype': 'can_use_tool', 'tool_name': 'Write',
                               'input': {'file_path': str(root/'outside.txt')}}}
        self.assertEqual(worker.receive(request)['response']['response']['behavior'], 'deny')
        for failure in (self.rate('rejected'), self.rate(rate_limit_info=None), {**info, 'session_id': 'foreign'},
                        {**request, 'session_id': 'foreign'}, {**success, 'is_error': None},
                        {**success, 'is_error': True}, {**success, 'subtype': 'error'}):
            with self.subTest(failure=failure):
                code='group-worker-claude-provider-error' if failure.get('is_error') is True else 'group-worker-turn-incomplete'
                with self.assertRaisesRegex(RecordError,code):
                    worker.receive(failure)
        self.assertFalse(worker.result)
        self.assertIsNone(worker.receive(success))
        self.assertTrue(worker.result)


if __name__ == '__main__':
    unittest.main()
