from contextlib import contextmanager, redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import sys
import os
import json
import tempfile
import tomllib
import threading
import time
import unittest
from unittest.mock import Mock, patch

from colvia.cli import dispatch as cli_dispatch, parser
from colvia.codec import RecordError, canonical_bytes, decode_canonical
from colvia.group_worker_dispatch import Dispatch, RESULT_CHECK, digest, dispatch_plan, route
from colvia.platforms.windows_claude_worker import (
    ClaudeWorkerFailure, Conversation, LOGIN_REQUIRED, NO_EDITS, PROVIDER_ERROR,
    RESPONSE_INCOMPLETE, run as run_claude_worker,
)
from colvia.platforms.process import ProcessResult
from colvia.platforms.windows_group_workers import (
    CodexExecFailure, _codex_transport_failure, codex_exec_identity,
    read_codex_events, verify_codex_diagnostics, verify_codex_project_config,
    managed_instruction, check_instruction_inputs,
)
from colvia.work import WorkService
from test_grouped_acceptance import GroupFixture, available


class WorkerAdapterTests(unittest.TestCase):
    @patch('colvia.platforms.windows_architecture.require_group_architecture', return_value='x64')
    def test_dispatch_allows_windows_names_with_existing_path_checks(self, architecture):
        from colvia.group_records import WINDOWS_GROUP_VERSION

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            target, one, two = [root/name for name in ('target', '작업 하나', '작업 둘')]
            valid = "한글 폴더/Owner's (stage) [2]+메모’.md"
            for folder in (target, one, two):
                (folder/'한글 폴더').mkdir(parents=True)
                (folder/valid).write_text('synthetic')
            head = SimpleNamespace(kind='group.plan', version=WINDOWS_GROUP_VERSION, sha256='a'*64)
            members = [dict(work=label, workspace=label, head='head', plan='plan', goal='edit',
                            source_path=str(folder), state='planned', checks=[RESULT_CHECK],
                            scope=[valid])
                       for label, folder in [('one', one), ('two', two)]]
            group = SimpleNamespace(
                _selected=lambda _: SimpleNamespace(ref=head, payload={'platform':'windows-x64'}),
                view=lambda _: dict(head=head.sha256, receipt='b'*64, members=members,
                                    destination='destination', destination_path=str(target)),
                _source=lambda _: SimpleNamespace(workspace=SimpleNamespace(verify=lambda: None)),
                authority=root/'authority',
            )
            from colvia.group_owner_console import prepare_plan
            snapshot = group.view('pair')
            for member in members:
                member['title'] = member['work']
            group.view = lambda _: dict(snapshot,state='planned',required_checks=[])
            journal = root / 'journal'
            prepare_plan(group,'pair',{'codex':'codex.exe'},journal)
            self.assertFalse(journal.exists())
            assignments={'one':'claude','two':'claude'}
            plan=dispatch_plan(group,'pair','claude',assignments,{'claude':'claude.exe'},root/'journal')
            self.assertEqual([row['scope'] for row in plan['members']], [members[0]['scope']]*2)
            for invalid in ('한글 폴더/CON.txt', '한글 폴더/문서.md:ads', '한글 폴더/끝.', '한글 폴더/DOCUME~1.MD'):
                members[0]['scope']=[invalid]
                with self.assertRaises(RecordError):
                    dispatch_plan(group,'pair','claude',assignments,{'claude':'claude.exe'},root/'journal')

    def test_guide_is_validated_without_returning_its_bytes(self):
        from colvia.project_setup import BLOCK, LEGACY_BLOCK, PORTAL_BLOCK
        from colvia.platforms.project_launcher import project_block
        from colvia.platforms.windows_observation import Observer
        from test_foundation_windows_observation import FilesDouble

        with tempfile.TemporaryDirectory() as area:
            root = Path(area).resolve()
            guide, approved = root/'AGENTS.md', root/'approved.txt'
            approved.touch()
            for block in (BLOCK, LEGACY_BLOCK, PORTAL_BLOCK):
                expected = project_block(block, 'windows')
                for raw in (expected, b'Team text\n' + expected + b'Keep this\n'):
                    guide.write_bytes(raw)
                    with managed_instruction(root, [approved], observer=Observer(files=FilesDouble())) as observed:
                        self.assertEqual(observed, guide)
                    self.assertEqual(guide.read_bytes(), raw)
            for wrong in (b'other guide', b'team intro without newline' + expected, expected * 2):
                guide.write_bytes(wrong)
                with self.assertRaisesRegex(RecordError,'group-worker-managed-instruction-unverified'):
                    with managed_instruction(root, [approved], observer=Observer(files=FilesDouble())):
                        self.fail('invalid instructions were admitted')
            guide.unlink()
            with self.assertRaisesRegex(RecordError,'group-worker-managed-instruction-unverified'):
                with managed_instruction(root, [approved], observer=Observer(files=FilesDouble())):
                    self.fail('missing guide was admitted')
            os.link(approved, guide)
            with self.assertRaises(RecordError):
                with managed_instruction(root, [approved], observer=Observer(files=FilesDouble())):
                    self.fail('a hardlink was admitted')
            guide.unlink()
            guide.symlink_to(approved)
            with self.assertRaises((RecordError,OSError)):
                with managed_instruction(root, [approved], observer=Observer(files=FilesDouble())):
                    self.fail('a symlink was admitted')

    def test_mixed_team_instructions_remain_outside_the_worker(self):
        from colvia.project_setup import BLOCK, LEGACY_BLOCK, PORTAL_BLOCK
        from colvia.platforms.project_launcher import project_block
        from colvia.platforms.windows_observation import Observer
        from colvia.platforms.windows_group_workers import bind_worker_logins
        from test_foundation_windows_observation import FilesDouble

        with tempfile.TemporaryDirectory() as area:
            root = Path(area).resolve()
            project = root/'work'
            project.mkdir()
            private = root/'codex-home'
            private.mkdir()
            files = Mock()
            files.directory_identity.return_value = [7, 'a'*32, 1]
            stamp = [(7, 'b'*32, 1), 1, 100, 20, 27]
            @contextmanager
            def auth_stat(path, limit, *, with_stamp):
                self.assertEqual(path, private/'auth.json')
                self.assertTrue(with_stamp)
                yield None, stamp
            files.read_stream.side_effect = auth_stat
            entry = SimpleNamespace(home=SimpleNamespace(root=root, files=files))
            guide = project/'AGENTS.md'
            target = project/'note.txt'
            target.touch()
            observer = Observer(files=FilesDouble())
            rules = b'PRIVATE-TEAM-RULE\r\n'
            for version in (BLOCK, LEGACY_BLOCK, PORTAL_BLOCK):
                expected = project_block(version, 'windows')
                guide.write_bytes(rules + expected + rules)
                with managed_instruction(project, [target], observer=observer) as guide_path:
                    self.assertEqual(guide_path, guide)
            with patch('colvia.platforms.windows_observation.Observer', return_value=observer):
                member = dict(work='one',provider='codex',source_path=str(project),scope=['note.txt'])
                check_instruction_inputs([member])
                plan = dict(members=[member], dispatch_receipt='prior')
                display = {}
                bind_worker_logins(plan,entry,display)
                self.assertNotEqual(plan['dispatch_receipt'],'prior')
                self.assertEqual(display['dispatch_receipt'],plan['dispatch_receipt'])
                self.assertNotIn('PRIVATE',str(plan)+str(display))
                self.assertEqual(member['login']['source'],'protected-work-codex')
                receipt=plan['dispatch_receipt']
                stamp[-1]+=1
                bind_worker_logins(plan,entry,display)
                self.assertNotEqual(receipt,plan['dispatch_receipt'])
                self.assertNotIn('b'*32,str(plan)+str(display))
                for name in ('AGENTS.md','AGENTS.override.md'):
                    with self.subTest(name=name):
                        p = private/name
                        p.write_bytes(rules)
                        with self.assertRaisesRegex(RecordError,'isolated-login'):
                            bind_worker_logins(plan,entry,display)
                        p.unlink()
                for invalid in (rules, rules+expected*2, b'x'+expected, expected+b'<!-- colvia:managed:start -->',
                                rules+expected.replace(b'Colvia',b'Invalid')):
                    guide.write_bytes(invalid)
                    with self.assertRaisesRegex(RecordError, 'instruction-unverified'):
                        check_instruction_inputs([member])

    def test_isolated_permissions_bind_only_approved_files(self):
        from colvia.platforms.windows_group_workers import isolated_prefix, validate_worker_scope
        root = Path('/workspace')
        owned = root/'src'/'work.txt'
        launch, scratch, home = map(Path, ('/launch','/temp','/private'))
        guide = root/'AGENTS.md'
        argv = isolated_prefix('codex', [owned], launch, scratch, home, guide, Path('/control'))
        profile = tomllib.loads(argv[argv.index('windows.sandbox=mxc')+2])['permissions']['colvia_worker']
        self.assertFalse(profile['network']['enabled'])
        self.assertEqual(profile['filesystem'], {':minimal':'read',str(launch):'read',str(home):'deny',
                        str(scratch):'write',str(owned):'write',str(guide):'deny',str(Path('/control')):'deny'})
        self.assertIn('project_doc_max_bytes=0',argv)
        for path in ('AGENTS.md','deep/AGENTS.OVERRIDE.md','nested/claude.md','CLAUDE.local.md',
                     '.codex/config.toml','.git/config','.claude/settings.local.json','nested/.agents/a.md'):
            with self.assertRaisesRegex(RecordError, 'instruction-in-write'):
                validate_worker_scope([root/path], root)

    def test_mixed_worker_sandbox_controls_before_provider(self):
        from colvia.platforms.windows_group_workers import _NativeWorkers
        import shutil

        with tempfile.TemporaryDirectory() as area:
            base = Path(area).resolve()
            root, scratch, home = base/'project', base/'scratch', base/'private'
            for d in (root, scratch, home):
                d.mkdir()
            guide = root/'AGENTS.md'
            guide.write_bytes(b'PRIVATE-TEAM-RULE')
            owned = root/"Owner's (team) ’file.txt"
            owned.write_bytes(b'ORIGINAL')
            files = Mock()
            files.create_directory.side_effect = lambda p:p.mkdir()
            w = _NativeWorkers({}, files, None, None, None)
            w.login_home = home
            env = {'USERPROFILE': str(Path.home()), 'SystemRoot': str(base), 'CODEX_HOME': str(home)}
            launch = base/'launch-scratch'
            def probe(cmd,**kw):
                self.assertEqual(kw['cwd'],launch)
                self.assertIn('--include-managed-config',cmd)
                self.assertIn('[IO.File]::Open',cmd[-1])
                self.assertIn("Owner''s (team) '+[char]8217+'file.txt",cmd[-1])
                self.assertNotIn('PRIVATE-TEAM-RULE',str(cmd))
                shutil.copyfile(scratch/'probe-source.txt', scratch/'probe-copy.txt')
                return ProcessResult(0,b'verified',b'')
            def provider(cmd,**kw):
                self.assertEqual(kw['cwd'],launch)
                self.assertIn('project_doc_max_bytes=0',cmd)
                self.assertIn('--ignore-user-config',cmd)
                self.assertIn('--skip-git-repo-check',cmd)
                self.assertNotIn(b'PRIVATE-TEAM-RULE',kw['input_bytes'])
                kw['started'](1)
                self.assertFalse(kw['retain_stdout'])
                kw['stderr_size'](53)
                kw['progress'](b'{"type":"thread.started","thread_id":"test"}\n'
                               b'{"type":"item.completed","item":{"type":"command_execution"}}\n'
                               b'{"type":"turn.completed"}\n')
                return ProcessResult(0,b'',b'')
            def run():
                return w._codex(Path('codex'),root,[owned],scratch,env,'goal',guide,time.monotonic()+160,lambda:None)
            with (patch('colvia.platforms.windows_process.run',side_effect=probe),
                  patch('colvia.platforms.windows_process.run_provider',side_effect=provider) as invoked):
                self.assertEqual(run()['identity'],'test')
                invoked.assert_called_once()
            self.assertEqual(owned.read_bytes(),b'ORIGINAL')
            self.assertEqual(guide.read_bytes(),b'PRIVATE-TEAM-RULE')
            scratch=base/'new'
            scratch.mkdir()
            with (patch('colvia.platforms.windows_process.run',return_value=ProcessResult(1,b'',b'')),
                  patch('colvia.platforms.windows_process.run_provider') as invoked):
                with self.assertRaisesRegex(RecordError,'sandbox-unavailable'):
                    run()
                invoked.assert_not_called()

            for calls in (0, 1):
                scratch = base / f'login-change-{calls}'
                scratch.mkdir()
                launch = base / f'launch-{scratch.name}'
                checks = Mock(side_effect=[None] * calls + [RecordError('group-worker-login-changed')])
                with (patch('colvia.platforms.windows_process.run', side_effect=probe),
                      patch('colvia.platforms.windows_process.run_provider', side_effect=provider) as invoked):
                    with self.assertRaisesRegex(RecordError, 'group-worker-login-changed'):
                        w._codex(Path('codex'), root, [owned], scratch, env, 'goal', guide,
                                 time.monotonic() + 160, checks)
                    self.assertEqual(invoked.call_count, calls)
                    self.assertEqual(checks.call_count, calls + 1)

    def test_mixed_instruction_write_scope_is_rejected_before_launch(self):
        with tempfile.TemporaryDirectory() as area:
            root = Path(area).resolve()
            guide = root / 'agents.md'
            guide.write_bytes(b'test')
            item = dict(provider='claude', source_path=str(root), scope=[guide.name])
            for members in ([item], [item, dict(item, provider='codex')]):
                with self.assertRaisesRegex(RecordError, 'group-worker-instruction-in-write-scope'):
                    check_instruction_inputs(members)


    def test_three_routes_only(self):
        for coordinator, workers in (
            ('claude',{'one':'claude','two':'claude'}),
            ('codex',{'one':'codex','two':'codex'}),
            ('claude',{'one':'claude','two':'codex'}),
        ):
            self.assertEqual(route(coordinator,workers),workers)
        for coordinator, workers in (
            ('codex',{'one':'claude','two':'codex'}),
            ('codex',{'one':'claude','two':'claude'}),
            ('claude',{'one':'codex','two':'codex'}),
            ('claude',{'one':'claude','two':'other'}),
            ('claude',{'one':'claude'}),
        ):
            with self.assertRaisesRegex(RecordError,'group-worker-route-invalid'):
                route(coordinator,workers)

    def test_managed_group_help_preserves_the_qualified_surface(self):
        output = StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit) as exited:
            parser(managed=True).parse_args(['group', '--help'])
        self.assertEqual(exited.exception.code, 0)
        self.assertIn('accept', output.getvalue())
        self.assertNotIn('workers-', output.getvalue())

    def test_parallel_worker_selection_uses_the_qualified_codex_lease(self):
        from colvia.platforms.windows_group_workers import open_workers

        entry = Mock()
        entry.home.root = Path('/isolated')
        entry.home.os_name, entry.home.architecture = 'windows', 'x64'
        runtime = dict(path='/official/bin/codex.exe',version='0.175.0',sha256='a'*64)
        search = (120, 'b'*64)
        active = []

        @contextmanager
        def hold(*, requested):
            self.assertEqual(requested, runtime['path'])
            active.append(True)
            yield runtime, search
            active.pop()

        with (patch('colvia.platforms.windows_group_workers.native_required', return_value='x64'),
              patch('colvia.managed_scoped_git.qualified_profile') as qualification,
              patch('colvia.protected_tools.ProtectedTools') as provision):
            provision.return_value.hold_installed_codex.side_effect = hold
            with open_workers(entry,{'codex'},{'codex':runtime['path']}) as workers:
                self.assertEqual(workers.executables,{'codex':runtime})
                self.assertEqual(workers.codex_search, search)
                self.assertEqual(active,[True])
                self.assertFalse(workers.cancelled.is_set())
            self.assertFalse(active)
            self.assertTrue(workers.cancelled.is_set())
            qualification.assert_called_once_with(('windows','x64','codex'))
            provision.assert_called_once_with(entry,'codex',False)

    def test_parallel_codex_lease_rejects_changed_search_identity(self):
        from colvia.protected_tools import ProtectedTools, RecordError

        tools = object.__new__(ProtectedTools)
        tools.key = ('windows', 'x64', 'codex')
        tools.files = Mock()
        tools._release_catalog = Mock()
        tools.current_verified_codex = Mock(return_value={
            'path':'/official/release/bin/codex.exe', 'version':'0.175.0',
            'sha256':'a'*64, 'rg_sha256':'b'*64, 'rg_size':120,
        })
        active = []

        @contextmanager
        def hold(tool):
            self.assertEqual(tool,tools.current_verified_codex.return_value)
            active.append(True)
            try:
                yield SimpleNamespace(version='0.175.0', engine_sha256='a'*64), search
            finally:
                active.pop()

        tools.hold_verified_codex = hold
        with patch('colvia.platforms.windows_codex_native_inputs.hold_package_search_path') as checks:
            search = (120, 'b'*64)
            with tools.hold_installed_codex() as (runtime, pinned):
                self.assertEqual(runtime['version'],'0.175.0')
                self.assertEqual(pinned,search)
                self.assertEqual(active,[True])
            self.assertEqual(active,[])
            checks.assert_called_once_with(tools.files,Path('/official/release/codex-path'),
                                           search_member=search,architecture='x64')
            checks.reset_mock()
            with self.assertRaisesRegex(RecordError,'group-worker-executable-unqualified'):
                with tools.hold_installed_codex(requested='/other/codex.exe'):
                    self.fail('An unverified requested executable was admitted')
            self.assertEqual(active,[])
            checks.assert_not_called()
            search = (120, 'c'*64)
            with self.assertRaisesRegex(RecordError,'scoped-git-codex-runtime-changed'):
                with tools.hold_installed_codex():
                    self.fail('changed search image was admitted')
            checks.assert_not_called()
            self.assertEqual(active,[])

    def test_claude_checks_the_same_official_install_immediately_before_execution(self):
        from colvia.platforms.windows_group_workers import open_workers

        active = []
        identity = dict(path='/official/claude.exe',identity={'file':'installed'},sha256='a'*64)

        @contextmanager
        def image(path, role, *, files, expected_machine):
            self.assertEqual((str(path),role,expected_machine),(identity['path'],'agent',0x8664))
            active.append(True)
            try:
                yield identity
            finally:
                active.pop()

        def examine(*args, **kwargs):
            self.assertEqual(kwargs['architecture'], 'x64')
            self.assertEqual(active,[True])
            login=Path('/existing-real-login')
            if 'expected_login' in kwargs:
                self.assertEqual(kwargs['expected_login'],login)
                self.assertEqual(args[3]['CLAUDE_CODE_DISABLE_FEATURE_FLAGS'],'1')
            return login

        def run(*args, **kwargs):
            self.assertEqual(active,[True])
            return {'finished':True}

        with (tempfile.TemporaryDirectory() as tmp,
              patch('colvia.platforms.windows_group_workers.native_required', return_value='x64'),
              patch('colvia.protected_tools.ProtectedTools') as provision,
              patch('colvia.platforms.windows_scoped_git.opened_tool',side_effect=image),
              patch('colvia.platforms.windows_group_workers.verified_scoped_paths',return_value=[Path('/synthetic/approved')]),
              patch('colvia.platforms.windows_group_workers.env_for_worker',return_value={'USERPROFILE':str(Path(tmp)/'user')}),
              patch('colvia.platforms.windows_group_workers.examine',side_effect=examine) as preflight,
              patch('colvia.platforms.windows_claude_worker.run',side_effect=run) as execute):
            service = provision.return_value
            service.find_live_claude.return_value = identity['path']
            service.live_claude_version.return_value = '2.1.341 (Claude Code)'
            entry = Mock()
            entry.home.os_name, entry.home.architecture = 'windows', 'x64'
            with open_workers(entry,{'claude'}) as workers:
                self.assertEqual(workers.executables['claude'],
                                 dict(path=identity['path'],version='2.1.341',sha256='a'*64))
                item = dict(provider='claude',source_path='/synthetic',scope=['approved'],goal='Edit approved')
                self.assertEqual(workers(item,'matching',Path(tmp)),{'finished':True})
                identity['identity'] = {'file':'replaced'}
                with self.assertRaisesRegex(RecordError,'group-worker-executable-changed'):
                    workers(item,'changed',Path(tmp))
            service.find_live_claude.assert_called_once_with()
            self.assertEqual(service.live_claude_version.call_count,3)
            self.assertEqual(preflight.call_count,2)
            execute.assert_called_once()
            self.assertFalse(active)

    def test_parallel_cli_binds_the_plan_and_run_to_the_selected_runtime(self):
        entry, workspace, worker, authority = Mock(), Mock(), Mock(), Mock()
        authority.root = Path('/authority')
        workspace.connections.workspace.return_value = (None,Mock(root=Mock(path='/destination')),None)
        worker.executables = {'codex':dict(path='/official/bin/codex.exe',version='0.172.0',sha256='e'*64)}
        plan = {'dispatch_receipt':'selected-receipt','members':[]}
        route = ['--coordinator','codex','--worker','one=codex','--worker','two=codex']
        base = ['group','--destination','selected']
        location = ['pair','--journal-root','/private-journal']
        life = []

        @contextmanager
        def open_workers(actual, providers, requested):
            self.assertEqual((actual,providers,requested),(entry,{'codex'},{}))
            life.append('held')
            try:
                yield worker
            finally:
                life.pop()

        def run(value, **options):
            self.assertEqual(life,['held'])
            self.assertIs(value,plan)
            self.assertIs(options['native'],worker)
            return 'dispatched'

        def command(action, extra=()):
            arguments = [*base,action,*location,*extra]
            return cli_dispatch(parser(managed=True).parse_args(arguments),Mock(),workspace,authority,entry=entry)

        with (patch('colvia.platforms.windows_group_workers.native_required', return_value='x64'),
              patch('colvia.platforms.windows_group_workers.open_workers',side_effect=open_workers) as selected,
              patch('colvia.platforms.windows_group_workers.check_instruction_inputs') as gate,
              patch('colvia.cli.LocalWorkspace'),
              patch('colvia.group.GroupService') as grouped,
              patch('colvia.platforms.windows_architecture.require_group_architecture',return_value='x64'),
              patch('colvia.group_worker_dispatch.dispatch_plan',return_value=plan) as prepare,
              patch('colvia.group_worker_dispatch.Dispatch') as journal):
            grouped.return_value._selected.return_value = SimpleNamespace(
                ref=SimpleNamespace(kind='group.plan',version=3),payload={'platform':'windows-x64'})
            journal.return_value.run.side_effect = run
            gate.side_effect = RecordError('group-worker-managed-instruction-unverified')
            with self.assertRaisesRegex(RecordError,'group-worker-managed-instruction-unverified'):
                command('workers-plan',route)
            journal.return_value.run.assert_not_called()
            gate.side_effect = None
            self.assertEqual(command('workers-plan',route),plan)
            gate.assert_called_with(plan['members'])
            with self.assertRaisesRegex(RecordError,'group-worker-dispatch-stale'):
                command('workers-run',route+['--receipt','previous-runtime','--statement','approve'])
            journal.return_value.run.assert_not_called()
            self.assertEqual(command('workers-run',route+['--receipt',plan['dispatch_receipt'],
                                                         '--statement','approve']),'dispatched')
            self.assertIs(prepare.call_args.args[4],worker.executables)
            self.assertEqual(life,[])
            command('workers-resume')
            self.assertEqual(selected.call_count,4)
            # The selected login mode is part of the receipt, even for stale plans.
            self.assertEqual(gate.call_count,4)
            journal.return_value.resume.assert_called_once()

    def test_claude_denies_any_permission_request_before_tool_inventory(self):
        root=Path.cwd()
        worker=Conversation(root,[root/'unused.txt'],'synthetic','scope')
        request=dict(type='control_request',request_id='1',request=dict(
            subtype='can_use_tool',tool_name='Write',input={'file_path':str(root/'unused.txt')}))
        with self.assertRaisesRegex(RecordError,'group-worker-unknown-permission-request'):
            worker.receive(request)

    def test_codex_only_excludes_the_account_configuration(self):
        home = Path(Path.cwd().anchor) / 'synthetic-account'
        work = home / 'checkout' / 'worker'
        existing = {home / '.codex'}

        def lstat(path):
            if path not in existing:
                raise FileNotFoundError(path)

        with patch.object(type(home), 'resolve', return_value=home), \
             patch.object(type(home), 'lstat', autospec=True, side_effect=lstat) as inspect:
            verify_codex_project_config(work, home)
            self.assertNotIn(home / '.codex', [call.args[0] for call in inspect.call_args_list])
            rejected = 'group-worker-codex-project-config-unverified'
            with self.assertRaisesRegex(RecordError, rejected):
                verify_codex_project_config(home, home)
            for project in (work, work.parent):
                dot_codex = project / '.codex'
                existing.add(dot_codex)
                with self.assertRaisesRegex(RecordError, rejected):
                    verify_codex_project_config(work, home)
                existing.remove(dot_codex)

    @patch('colvia.platforms.claude_extensions.windows_inventory',new=lambda *a,**k:('future@builtin',))
    def test_claude_native_pipe_classifies_stops_and_closes_its_job(self):
        session = 'fixture-session'
        root = Path.cwd()
        handshake = [
            {'type':'control_response','response':{'subtype':'success','request_id':'startup',
                                                  'response':{'current_permission_mode':'manual'}}},
            {'type':'control_response','response':{'subtype':'success','request_id':'mcp',
                                                  'response':{'mcpServers':[]}}},
            {'type':'system','subtype':'init','session_id':session,'cwd':str(root),
             'tools':['Read','Edit','Write'],'plugins':[],'skills':[],'mcp_servers':[],'permissionMode':'manual'},
        ]
        terminal = {'type':'result','session_id':session,'subtype':'success','is_error':False}
        error = {'type':'assistant','session_id':session,'isApiErrorMessage':True,
                 'error':'authentication_failed','api_error_status':401,'message':'private-raw-input'}
        cases = (
            ([error], LOGIN_REQUIRED, 'authentication-failed','provider-response'),
            ([error | {'api_error_status':503}], PROVIDER_ERROR, 'provider-error','provider-response'),
            ([], RESPONSE_INCOMPLETE, 'response-incomplete','provider-response'),
            ([terminal], NO_EDITS, 'no-edit-result','edit-proof'),
            ([error | {'session_id':'other-turn'}], 'group-worker-turn-incomplete', 'unconfirmed','provider-response'),
        )
        for frames, code, category, stage in cases:
            with self.subTest(code=code):
                stream = iter((b''.join(json.dumps(frame).encode()+b'\n' for frame in handshake+frames),b''))
                api = Mock()
                job = api.start.return_value
                job.exited.return_value = True
                job.active.return_value = 0
                job.code.return_value = 0
                api.pipe.side_effect = [(1,2),(3,4),(5,6)]
                api.read_pipe.side_effect = lambda handle,size: next(stream) if handle==3 else b''
                api.write_pipe.side_effect = lambda handle,data: len(data)
                with patch('colvia.platforms.windows_job.JobAPI',return_value=api):
                    with self.assertRaisesRegex(ClaudeWorkerFailure, code) as result:
                        run_claude_worker(root/'irrelevant.exe',root,[root/'approved.txt'],session,{'TEMP':str(root)},
                                          'synthetic goal',cancelled=threading.Event(),startup_seconds=3)
                self.assertNotIn('--model',api.start.call_args.args[0])
                self.assertNotIn('--max-turns',api.start.call_args.args[0])
                detail=result.exception.diagnostics
                self.assertEqual((detail['category'],detail['first_failed'],detail['execution']),
                                 (category,stage,'closed'))
                self.assertIsNotNone(detail['last_passed'])
                self.assertNotIn(b'private-raw-input',canonical_bytes(detail))
                job.stop.assert_called_once_with()
                job.close.assert_called_once_with()

    @patch('colvia.platforms.claude_extensions.windows_inventory',new=lambda *a,**k:('future@builtin',))
    def test_claude_parallel_continues_when_real_turn_messages_arrive(self):
        from queue import Queue
        from types import SimpleNamespace

        from colvia.platforms import windows_claude_worker
        root = Path.cwd()
        approved = root/'approved.txt'
        session = 'fixture-session'
        handshake = [
            {'type':'control_response','response':{'subtype':'success','request_id':'startup',
                                                  'response':{'current_permission_mode':'manual'}}},
            {'type':'control_response','response':{'subtype':'success','request_id':'mcp',
                                                  'response':{'mcpServers':[]}}},
            {'type':'system','subtype':'init','session_id':session,'cwd':str(root),
             'tools':['Read','Edit','Write'],'plugins':[],'skills':[],'mcp_servers':[],'permissionMode':'manual'},
        ]
        edit = {'type':'tool_use','name':'Edit','id':'edit-call','input':{'file_path':str(approved)}}
        messages = [dict(type='assistant', session_id=session,
                         message={'id':f'message-{i}', 'content':[edit] if i == 11 else
                                  [{'type':'text','text':f'Completed part {i}'}]})
                    for i in range(12)]
        result = [
            {'type':'user','message':{'content':[{'type':'tool_result','tool_use_id':'edit-call'}]}},
            {'type':'result','session_id':session,'subtype':'success','is_error':False},
        ]
        packets = handshake + messages + result
        stream = iter((b''.join(json.dumps(frame).encode()+b'\n' for frame in packets), b''))
        api = Mock()
        job = api.start.return_value
        job.active.return_value = 0
        job.code.return_value = 0
        api.pipe.side_effect = [(1,2),(3,4),(5,6)]
        api.read_pipe.side_effect = lambda handle,size: next(stream) if handle==3 else b''
        api.write_pipe.side_effect = lambda handle,data: len(data)
        clock = SimpleNamespace(now=0)
        job.exited.side_effect = lambda: clock.now >= 14_400 + 48 * 11
        class SimulatedProvider(Queue):
            def get(self, *args, **kwargs):
                item = super().get(*args, **kwargs)
                if item[0] == 'line' and json.loads(item[1]).get('type') == 'assistant':
                    clock.now += 14_400 if clock.now == 0 else 48
                return item
        with patch('colvia.platforms.windows_job.JobAPI', return_value=api), \
             patch.object(windows_claude_worker, 'Queue', SimulatedProvider), \
             patch.object(windows_claude_worker, 'time',
                          SimpleNamespace(monotonic=lambda:clock.now, monotonic_ns=lambda:clock.now*10**9)):
            outcome = run_claude_worker(root/'unused.exe',root,[approved],session,{'TEMP':str(root)},
                                        'synthetic goal',cancelled=threading.Event(),startup_seconds=90)
        self.assertEqual(outcome['writes'], ['approved.txt'])
        self.assertTrue(outcome['job_closed'])
        self.assertEqual(clock.now, 14_400 + 48 * 11)
        job.stop.assert_not_called()
        job.close.assert_called_once_with()

    def test_claude_preflight_accepts_official_personal_pro_and_max(self):
        from colvia.platforms.windows_group_workers import examine

        cases = (
            ('pro', 'claude.ai', 'firstParty', True),
            ('max', 'claude.ai', 'firstParty', True),
            ('team', 'claude.ai', 'firstParty', False),
            ('max', 'api-key', 'firstParty', False),
            ('max', 'claude.ai', 'bedrock', False),
        )
        for plan, method, provider, allowed in cases:
            status = {'loggedIn':True,'authMethod':method,'apiProvider':provider,'subscriptionType':plan,'configDirectory':str(Path.cwd())}
            result = ProcessResult(0,json.dumps(status).encode(),b'')
            with (self.subTest(plan=plan,method=method,provider=provider),
                  patch('colvia.platforms.windows_group_workers.claude_managed_absent'),
                  patch('colvia.platforms.windows_process.run',return_value=result)):
                if allowed:
                    self.assertEqual(examine('claude','unused',Path.cwd(),{},threading.Event()),Path.cwd())
                else:
                    with self.assertRaisesRegex(ClaudeWorkerFailure,'group-worker-subscription-unavailable'):
                        examine('claude','unused',Path.cwd(),{},threading.Event())

    def test_claude_feature_environment_keeps_the_observed_login_root(self):
        from colvia.platforms.windows_group_workers import examine
        from colvia.platforms.claude_extensions import windows_feature_environment
        root=Path.cwd()
        status={'loggedIn':True,'authMethod':'claude.ai','apiProvider':'firstParty',
                'subscriptionType':'pro','configDirectory':str(root)}
        with patch('colvia.platforms.windows_group_workers.claude_managed_absent'), patch(
                'colvia.platforms.windows_process.run',side_effect=[
                    ProcessResult(0,json.dumps(status).encode(),b''),
                    ProcessResult(0,json.dumps(status).encode(),b''),
                    ProcessResult(0,json.dumps(dict(status,configDirectory=str(root/'changed'))).encode(),b''),
                ]) as run:
            env={'USERPROFILE':'original-home','APPDATA':'original-appdata'}
            login=examine('claude','unused',root,env,threading.Event())
            limited=windows_feature_environment(env)
            self.assertEqual(examine('claude','unused',root,limited,threading.Event(),expected_login=login),login)
            self.assertEqual(limited['USERPROFILE'],env['USERPROFILE'])
            self.assertNotIn('CLAUDE_CONFIG_DIR',limited)
            with self.assertRaisesRegex(ClaudeWorkerFailure,'group-worker-subscription-unavailable'):
                examine('claude','unused',root,limited,threading.Event(),expected_login=login)
            self.assertEqual(run.call_count,3)

    def test_claude_preflight_records_only_confirmed_login_failure(self):
        from colvia.platforms.windows_group_workers import examine

        for response,expected in (
            (b'{"loggedIn":false,"authMethod":"none","apiProvider":"firstParty","email":"fixture-secret"}',
             LOGIN_REQUIRED),
            (b'{"message":"fixture-secret"}', 'group-worker-subscription-unavailable'),
        ):
            with self.subTest(expected=expected), patch('colvia.platforms.windows_group_workers.claude_managed_absent'), \
                 patch('colvia.platforms.windows_process.run',return_value=ProcessResult(1,response,b'')):
                with self.assertRaisesRegex(ClaudeWorkerFailure,expected) as refused:
                    examine('claude','unused',Path.cwd(),{},threading.Event())
                diag=refused.exception.diagnostics
                self.assertEqual((diag['last_passed'],diag['first_failed'],diag['execution']),
                                 ('executable-check','login-check','not-started'))
                self.assertNotIn(b'fixture-secret',canonical_bytes(diag))

    def test_codex_incomplete_turn_has_no_claimed_result(self):
        values=(b'{"type":"thread.started","thread_id":"synthetic"}\n'
                b'{"type":"item.completed","item":{"type":"file_change"}}\n')
        with self.assertRaisesRegex(RecordError,'group-worker-turn-incomplete'):
            read_codex_events(values)
        self.assertEqual(read_codex_events(values+b'{"type":"turn.completed"}\n'),'synthetic')
        with self.assertRaisesRegex(RecordError,'group-worker-turn-incomplete'):
            read_codex_events(values+b'{"type":"turn.failed"}\n{"type":"turn.completed"}\n')


    def test_codex_returned_exit_and_protocol_are_independent(self):
        opened = b'{"type":"thread.started","thread_id":"do-not-record-thread"}\n'
        activity = b'{"type":"item.completed","item":{"type":"file_change","name":"do-not-record-path"}}\n'
        complete = b'{"type":"turn.completed","message":"do-not-record-message"}\n'
        failed = b'{"type":"error","message":"do-not-record-failure"}\n'
        valid = opened + activity + complete
        cases = (
            (0, 1, valid, True), (16, 1, valid, False), (0, 1, opened + activity, False),
            (16, 1, b'', False), (0, 1, opened + complete, False),
            (0, 1, opened + valid, False), (0, 1, valid + complete, False),
            (0, 1, valid + failed, False), (0, 1, valid.replace(b'do-not-record-thread', b''), False),
            (0, 1, valid.replace(b'\n', b'\r\n'), True),
            (0, 1, b'\xef\xbb\xbf' + valid, True), (0, 1, valid.rstrip(b'\n'), True),
            (0, 1, valid + b'\xff', False), (0, 1, valid + b'{', False),
            (0, 1, b'{"type":"item.completed","item":null}\n' + valid, False),
            (0, 1, b'{"type":"x"}\n' * 300 + b'q' * 70000, False), (0, 0, valid, False),
        )
        for exit_code, starts, stream, accepted in cases:
            with self.subTest(exit_code=exit_code, starts=starts, length=len(stream), accepted=accepted):
                # The r4 decision used the same parser after both process gates.
                try:
                    if exit_code != 0 or starts != 1:
                        raise RecordError('group-worker-turn-incomplete')
                    old = read_codex_events(stream)
                except (ValueError, AttributeError, RecursionError):
                    old = None
                self.assertEqual(old is not None, accepted)
                result = ProcessResult(exit_code, stream, b'do-not-record-stderr')
                if accepted:
                    self.assertEqual(codex_exec_identity(result, starts), old)
                    continue
                with self.assertRaises(CodexExecFailure) as refused:
                    codex_exec_identity(result, starts)
                observed = refused.exception.diagnostics
                self.assertEqual(observed['stage'], 'returned')
                self.assertEqual(observed['exit_code'], exit_code)
                self.assertEqual(observed['starts'], starts)
                self.assertEqual(observed['controller_stop'], 'none')
                self.assertEqual(observed['counts']['completed_turns'], min(stream.count(complete), 255))
                self.assertLessEqual(max(observed['counts'].values()), 255)
                self.assertNotIn(b'do-not-record', canonical_bytes(observed))

    def test_invalid_codex_result_keeps_original_worker_error(self):
        for result, reason in (
            (ProcessResult(-1, b'', b''), 'group-worker-turn-incomplete'),
            (ProcessResult(None, b'', b''), 'group-worker-turn-incomplete'),
            (SimpleNamespace(code=0, stderr=b''), 'group-worker-process-unavailable'),
        ):
            with self.subTest(reason=reason):
                with self.assertRaisesRegex(CodexExecFailure, reason) as refused:
                    codex_exec_identity(result, 1)
                observed = refused.exception.diagnostics
                self.assertEqual(observed['stage'], 'result-unavailable')
                self.assertIsNone(observed['exit_code'])
                verify_codex_diagnostics(observed)
        with self.assertRaises(CodexExecFailure) as refused:
            codex_exec_identity(ProcessResult(0xc0000005, b'', b''), 1)
        self.assertEqual(refused.exception.diagnostics['exit_code'], 0xc0000005)

    def test_codex_transport_does_not_claim_a_returned_exit(self):
        for reason, stop in (('process-timeout', 'timeout'), ('process-cancelled', 'cancel'),
                             ('windows-child-closure-unknown', 'unknown')):
            observed = _codex_transport_failure(RecordError(reason), 1)
            self.assertEqual(observed.code, reason)
            self.assertEqual(observed.diagnostics['stage'], 'transport')
            self.assertIsNone(observed.diagnostics['exit_code'])
            self.assertEqual(observed.diagnostics['controller_stop'], stop)
            with self.assertRaisesRegex(RecordError, 'group-worker-codex-diagnostics-invalid'):
                verify_codex_diagnostics(dict(observed.diagnostics, untrusted='do-not-record'))


class ParallelStreamTests(unittest.TestCase):
    mib = 1024 * 1024
    opened = b'{"type":"thread.started","thread_id":"test"}\n'
    edited = b'{"type":"item.completed","item":{"type":"file_change","id":"a"}}\n'
    done = b'{"type":"turn.completed"}\n'

    @staticmethod
    def fill(head, tail, size):
        notice = b'{"type":"assistant","session_id":"s","message":{"content":[]}}\n'
        if head.startswith(b'{"type":"thread.started"'):
            notice = b'{"type":"notice.info","level":"info","message":"display"}\n'
        count, rest = divmod(size - len(head) - len(tail), 8192)
        return head + (notice[:-1].ljust(8191) + b'\n') * count + b' ' * rest + tail

    # Captured from exec --json 0.179.0 with an isolated local provider.
    turn = b'{"type":"turn.started"}\n'
    wrapper = b'{"type":"item.started","item":{"id":"item_0","type":"tool_call","tool":"exec"}}\n'

    def test_exec_tool_wrappers_do_not_credit_progress_or_edits(self):
        from colvia.platforms.windows_group_workers import CodexProgress

        closed = self.wrapper.replace(b'item.started', b'item.completed')
        stream = CodexProgress(version='0.179.0')
        self.assertFalse(stream(self.opened + self.turn))
        self.assertFalse(stream(self.wrapper))
        self.assertTrue(stream(self.edited))
        for tool in (b'exec', b'update_plan', b'apply_patch', b'write_stdin', b'wait'):
            # Completion may arrive without a start. Splitting a line or
            # repeating it must never reset the inactivity timer.
            wire = closed.replace(b'exec', tool)
            for chunk in (wire[:12], wire[12:], wire):
                self.assertFalse(stream(chunk))
        self.assertEqual(stream.counts['activity_events'], 1)
        self.assertEqual(stream.notices, {'item.tool_call'})
        self.assertEqual(len(stream.seen), 1)
        stream(self.done.rstrip())
        self.assertEqual(stream.finish(), 'test')
        raw = self.opened + self.turn + self.wrapper + self.edited + closed + self.done
        self.assertEqual(read_codex_events(raw), 'test')
        for events in (raw.replace(self.edited, b''), raw.replace(self.done, b''),
                       raw.replace(self.done, b'{"type":"turn.failed"}\n'),
                       raw + b'{"type":"error"}\n'):
            with self.subTest(events=events), self.assertRaises(RecordError):
                read_codex_events(events)

    def test_exec_only_credits_known_activity_across_protocol_extensions(self):
        from colvia.platforms.windows_group_workers import CodexProgress

        # Shapes seen in exec --json followed by deliberately unrecognized
        # labels. These are one-way reports, never host tool requests.
        items = [
            dict(type='tool_call', tool=name, status='completed', call_id='c', arguments='{}')
            for name in ('request_user_input', 'request_permissions', 'get_account_info',
                         'confirm_plan', 'list_agent_models', 'no_such_tool', 'vendor.tool')
        ] + [
            dict(type='mcp_tool_call', server='codex', tool='list_mcp_resource_templates',
                 arguments={}, result={'content':[], 'structured_content':None}),
            dict(type='collab_tool_call', tool='wait', receiver_thread_ids=[]),
            dict(type='context_compaction'), dict(type='function_call', tool='exec'),
            dict(type='tool_activity', payload={'permission':'unknown'}),
            dict(type='image_view', path='private'), dict(type='plan', text='private'),
            dict(type='usage_report', tokens=3), dict(type='error', severity='warning'),
        ]
        def wire(event):
            return json.dumps(event).encode() + b'\n'

        frames = [wire(dict(type='future.action', level='unknown', request_id='r'))]
        for stage in ('started', 'updated', 'completed'):
            frames.extend(wire(dict(type='item.' + stage, item=dict(i, id='extension')))
                          for i in items)
        stream = CodexProgress(version='0.179.0')
        stream(self.opened + self.turn)
        for frame in frames:
            self.assertFalse(stream(frame))
        self.assertFalse(stream.seen)
        self.assertEqual(stream.counts['activity_events'], 0)
        self.assertNotIn('private', str(stream.notices))
        self.assertTrue(stream(wire(dict(type='item.completed', item=dict(type='file_change',
            id='a', error=None, call_id='c', changes=[dict(path_uri='file:///a', diff='edit')])))))
        self.assertEqual(stream.counts['activity_events'], 1)
        self.assertTrue(stream(wire(dict(type='turn.completed', status='completed', stop_reason='end'))))
        self.assertFalse(stream(b''.join(frames)))
        self.assertEqual(stream.finish(), 'test')
        for end in (self.done, b'', self.done + b'{"type":"error"}'):
            with self.assertRaises(RecordError):
                read_codex_events(self.opened + self.turn + b''.join(frames) + end)

    def test_known_failure_beats_any_extensions_and_success_exit(self):
        payload = self.opened + self.turn + self.wrapper + self.edited
        for events in (payload, payload + self.done * 2, self.opened + payload + self.done,
                       payload + b'{"type":"turn.failed"}\n' + self.done,
                       payload + self.done + b'{"type":"error"}'):
            with self.subTest(events=events), self.assertRaises(CodexExecFailure):
                codex_exec_identity(ProcessResult(0, events, b''), 1)
        with self.assertRaises(CodexExecFailure):
            codex_exec_identity(ProcessResult(1, payload + self.done, b''), 1)

    def test_extensions_do_not_relax_json_validation_or_allow_late_activity(self):
        end = self.opened + self.edited + self.done
        for bad in (b'{"type":"error","type":"turn.completed"}',
                    b'{"type":"turn.completed","usage":{"n":1,"n":2}}',
                    b'{"type":"turn.completed","usage":NaN}',
                    b'{"type":"turn.completed","future":Infinity}',
                    b'{"type":"turn.completed","x":-Infinity}', b'{'):
            with self.subTest(bad=bad), self.assertRaises(RecordError):
                read_codex_events(self.opened + self.edited + bad)
        for stage in ('started','updated','completed'):
            for activity in ('file_change','command_execution'):
                wire = json.dumps(dict(type='item.' + stage, item=dict(type=activity,id='late'))).encode()
                for suffix in (b'', b'\n'):
                    with self.subTest(stage=stage, activity=activity, suffix=suffix), self.assertRaises(RecordError):
                        read_codex_events(end + wire + suffix)

    def test_late_edit_stops_job_but_an_unknown_report_does_not(self):
        from test_foundation_windows_process import Pipes
        from colvia.platforms.windows_group_workers import CodexProgress
        from colvia.platforms.windows_process import run_provider

        for late in (False, True):
            stream = CodexProgress()
            api = Pipes(out=self.opened + self.edited + self.done + self.wrapper +
                        (self.edited if late else b''))
            def run():
                return run_provider(['fixture'], cwd='.', env={}, input_bytes=b'', api=api,
                                    output_limit=self.mib, progress=stream, retain_stdout=False,
                                    cancelled=lambda: False)
            if late:
                with self.assertRaisesRegex(RecordError, 'group-worker-turn-incomplete'):
                    run()
                self.assertTrue(api.job.stopped)
            else:
                self.assertEqual(codex_exec_identity(run(), 1, stream), 'test')
            self.assertTrue(api.job.closed)

    def test_exec_warning_is_not_an_error_or_evidence_of_work(self):
        from colvia.platforms.windows_group_workers import CodexProgress, isolated_prefix
        # Captured exec --json 0.179.0, with the local config path substituted.
        warning = dict(id='item_0', type='error', severity='warning', message=(
            'Under-development features enabled: skip_host_skill_discovery. '
            'Under-development features are incomplete and may behave unpredictably. '
            'To suppress this warning, set `suppress_unstable_features_warning = true` in HOME/config.toml.'))
        def wire(item):
            return json.dumps(dict(type='item.completed',item=item)).encode()+b'\n'
        prefix = isolated_prefix('codex',[], 'launch','scratch','home','guide','canary')
        for option in ('features.skip_host_skill_discovery=true','suppress_unstable_features_warning=true'):
            i = prefix.index(option)
            self.assertEqual(prefix[i-1], '-c')
        stream = CodexProgress()
        self.assertFalse(stream(self.opened + wire(warning)))
        self.assertFalse(stream(wire(dict(warning,id='item_1',message=(
            'Model metadata for `stub-model` not found. Defaulting to fallback metadata; '
            'this can degrade performance and cause issues.')))))
        self.assertTrue(stream(self.edited + self.done))
        self.assertFalse(stream(wire(warning)))
        self.assertEqual(stream.finish(),'test')
        self.assertEqual(stream.notices, {'item.error.warning'})
        self.assertEqual(stream.counts['activity_events'], 1)
        with self.assertRaises(RecordError):
            read_codex_events(self.opened+wire(warning)+self.done)

    def test_legacy_exec_startup_item_is_distinct_from_network_error(self):
        from colvia.platforms.windows_group_workers import CodexProgress
        # Actual 0.172 framing, synthetic model and no local paths.
        startup = (b'{"type":"item.completed","item":{"id":"item_1","type":"error",'
                   b'"message":"Model metadata for `stub-model` not found. Defaulting to fallback metadata; '
                   b'this can degrade performance and cause issues."}}\n')
        turn = b'{"type":"turn.started"}\n'
        network = b'{"type":"error","message":"Reconnecting... waiting for network (Connection failed: error sending request)"}\n'
        for version in ('0.172.0','0.175.0','0.177.0'):
            stream=CodexProgress(version=version)
            self.assertFalse(stream(self.opened+startup+turn))
            self.assertEqual(stream.counts['activity_events'],0)
            self.assertEqual(stream.notices,{'item.error'})
            stream(self.edited+self.done)
            self.assertEqual(stream.finish(),'test')
            for extra in (network,b'{"type":"turn.failed"}\n'):
                with self.subTest(version=version),self.assertRaises(RecordError):
                    stream=CodexProgress(version=version)
                    stream(self.opened+startup+turn+extra+self.edited+self.done)
                    stream.finish()

    def test_codex_stream_does_not_charge_stdout_or_stderr_to_turn(self):
        from test_foundation_windows_process import Pipes
        from colvia.platforms.windows_group_workers import CodexProgress
        from colvia.platforms.windows_process import run_provider

        for size in (self.mib-1, self.mib, self.mib+1, 17*self.mib):
            with self.subTest(size=size):
                raw = self.fill(self.opened, self.edited + self.done, size)
                api = Pipes(out=raw, err=b'e' * (self.mib+1))
                stream = CodexProgress()
                result = run_provider(['fixture'], cwd='.', env={}, input_bytes=b'', api=api,
                                      output_limit=self.mib, progress=stream, retain_stdout=False,
                                      stderr_size=stream.stderr_bytes, cancelled=lambda: False)
                self.assertEqual(codex_exec_identity(result, 1, stream), 'test')
                self.assertEqual((result.stdout, result.stderr), (b'', b''))
                self.assertEqual((stream.size, stream.err_size), (size, self.mib+1))
                self.assertFalse(stream.pending)
                self.assertTrue(api.job.closed)
                self.assertEqual((len(api.closed), len(set(api.closed))), (6, 6))

    def test_single_frame_at_transport_boundary_and_failed_reader_cleanup(self):
        from test_foundation_windows_process import Pipes
        from colvia.platforms.windows_group_workers import CodexProgress
        from colvia.platforms.windows_process import PARALLEL_FRAME_LIMIT, run_provider

        for delta in (-1, 0, 1):
            for truncated in (False, True):
                with self.subTest(delta=delta, truncated=truncated):
                    size = PARALLEL_FRAME_LIMIT + delta
                    terminal = self.done.rstrip() if not truncated else b'{'
                    raw = self.opened + self.edited + terminal.ljust(size)
                    api = Pipes(out=raw)
                    stream = CodexProgress()
                    def drive():
                        return run_provider(['fixture'], cwd='.', env={}, input_bytes=b'', api=api,
                                            output_limit=self.mib, progress=stream, retain_stdout=False,
                                            stderr_size=stream.stderr_bytes, cancelled=lambda: False)
                    if delta > 0:
                        with self.assertRaisesRegex(RecordError, 'group-worker-output-limit'):
                            drive()
                        self.assertTrue(api.job.stopped)
                    elif truncated:
                        result = drive()
                        with self.assertRaisesRegex(CodexExecFailure, 'group-worker-turn-incomplete'):
                            codex_exec_identity(result, 1, stream)
                    else:
                        self.assertEqual(codex_exec_identity(drive(), 1, stream), 'test')
                    self.assertTrue(api.job.closed)
                    self.assertEqual((len(api.closed),len(set(api.closed))), (6,6))

    def test_codex_late_failure_and_duplicate_progress(self):
        from colvia.platforms.windows_group_workers import CodexProgress
        for end in (b'{"type":"error"}', b'{', self.done, b'{"type":"turn.failed"}\n'):
            stream = CodexProgress()
            self.assertFalse(stream(self.opened + self.edited[:5]))
            self.assertTrue(stream(self.edited[5:]))
            self.assertFalse(stream(self.edited))
            self.assertTrue(stream(self.done))
            self.assertFalse(stream(end))
            with self.assertRaises(CodexExecFailure):
                codex_exec_identity(ProcessResult(0, b'', b''), 1, stream)

    def test_worker_response_guidance_in_both_languages(self):
        from colvia.presentation import failure
        for code, ko, en in (
            ('windows-pipe-closure-unknown', '연결이', 'connection closed'),
            ('group-worker-output-limit', '한 건', 'One worker response'),
            ('group-worker-output-truncated', '끝나기 전에', 'ended early'),
            ('group-worker-output-after-completion', '완료 뒤', 'after completion'),
            ('group-worker-turn-incomplete', '검토판', 'review'),
        ):
            for language, fragment in [('ko', ko), ('en', en)]:
                with patch('colvia.ui_language.ui_language', return_value=language):
                    self.assertIn(fragment, failure(code))

    def test_retained_oversize_diagnostics_still_have_an_exit(self):
        with self.assertRaises(CodexExecFailure) as raised:
            codex_exec_identity(ProcessResult(0, b'x'*(16*self.mib+1), b''), 1)
        self.assertEqual(raised.exception.diagnostics['stage'], 'returned')
        self.assertEqual(raised.exception.diagnostics['stdout_size'], 'over-64k')

    def test_frame_limit_is_local_to_one_pending_line(self):
        from colvia.platforms.windows_process import parallel_lines, PARALLEL_FRAME_LIMIT
        pending = bytearray()
        block = b'x' * (PARALLEL_FRAME_LIMIT // 2)
        self.assertEqual(list(parallel_lines(pending, block)), [])
        self.assertEqual([len(s) for s in parallel_lines(pending, block+b'\nnext\n')],
                         [PARALLEL_FRAME_LIMIT, 4])
        self.assertEqual(list(parallel_lines(pending, block+block)), [])
        with self.assertRaisesRegex(RecordError, 'group-worker-output-limit'):
            list(parallel_lines(pending, b'!\n'))

    @patch('colvia.platforms.claude_extensions.windows_inventory',new=lambda *a,**k:('future@builtin',))
    def claude(self, size, suffix=b'', *, cancel=False, failure=None, close_failure=False, slow=False):
        from test_foundation_windows_process import Pipes

        root = Path.cwd()
        approved = root/'approved.txt'
        frames = [
            {'type':'control_response','response':{'subtype':'success','request_id':'startup',
                                                   'response':{'current_permission_mode':'manual'}}},
            {'type':'control_response','response':{'subtype':'success','request_id':'mcp',
                                                   'response':{'mcpServers':[]}}},
            {'type':'system','subtype':'init','session_id':'s','cwd':str(root),
             'tools':['Read','Edit','Write'],'plugins':[],'skills':[],'mcp_servers':[],'permissionMode':'manual'},
            {'type':'assistant','session_id':'s','message':{'content':[
                {'type':'tool_use','name':'Edit','id':'a','input':{'file_path':str(approved)}}]}},
            {'type':'user','message':{'content':[{'type':'tool_result','tool_use_id':'a'}]}},
            {'type':'result','session_id':'s','subtype':'success','is_error':False},
        ]
        lines = [json.dumps(e).encode()+b'\n' for e in frames]
        data = self.fill(b''.join(lines[:3]), b''.join(lines[3:]), size) + suffix
        class CheckedPipes(Pipes):
            def close(self, handle):
                if handle in self.closed:
                    raise OSError('double close')
                super().close(handle)
                if close_failure and handle == self.outputs[0]:
                    raise OSError('reader close failed')
        api = CheckedPipes(out=data, err=b'x'*(self.mib+1))
        cancelled = threading.Event()
        from queue import Queue
        blocked = threading.Event()

        class PausedConsumer(Queue):
            def put(self, item, *args, **kwargs):
                if self.full():
                    blocked.set()
                return super().put(item, *args, **kwargs)

            def get(self, *args, **kwargs):
                if not blocked.wait(2):
                    raise AssertionError('producer never filled the queue')
                if cancel:
                    cancelled.set()
                return super().get(*args, **kwargs)

        with (patch('colvia.platforms.windows_job.JobAPI',return_value=api),
              patch('colvia.platforms.windows_claude_worker.Queue', PausedConsumer if slow or cancel else Queue)):
            def start():
                return run_claude_worker(root/'unused.exe',root,[approved],'s',{'TEMP':str(root)},'test',
                                         cancelled=cancelled,startup_seconds=10)
            if failure:
                with self.assertRaisesRegex(ClaudeWorkerFailure, failure) as caught:
                    start()
                self.assertEqual(caught.exception.diagnostics['execution'], 'unknown' if close_failure else 'closed')
                self.assertTrue(api.job.stopped)
            else:
                self.assertEqual(start()['writes'], ['approved.txt'])
        self.assertTrue(api.job.closed)
        self.assertEqual((len(api.closed), len(set(api.closed))), (6, 6))

    def test_two_concurrent_streams_are_independent(self):
        from concurrent.futures import ThreadPoolExecutor
        from colvia.platforms.windows_group_workers import CodexProgress

        barrier = threading.Barrier(2, timeout=5)
        def reduce_stream(identity, end):
            stream = CodexProgress()
            stream(self.opened.replace(b'test', identity) + self.edited)
            barrier.wait()
            stream(self.done + end)
            return codex_exec_identity(ProcessResult(0, b'', b''), 1, stream)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(reduce_stream, b'one', b'')
            second = pool.submit(reduce_stream, b'two', b'{"type":"error"}')
            self.assertEqual(first.result(), 'one')
            with self.assertRaises(CodexExecFailure):
                second.result()

    def test_claude_full_queue_and_reader_close_failures(self):
        self.claude(self.mib, slow=True)
        self.claude(self.mib, close_failure=True, failure='windows-pipe-closure-unknown')
        self.claude(self.mib, cancel=True, close_failure=True, failure='process-cancelled')

    def test_claude_backpressure_and_large_stderr(self):
        for size in (self.mib-1, self.mib, self.mib+1, 17*self.mib):
            with self.subTest(size=size):
                self.claude(size)

    def test_claude_stream_refuses_truncation_late_result_and_cancel(self):
        self.claude(self.mib+1, b'{', failure='group-worker-output-truncated')
        self.claude(self.mib+1, b'{"type":"result","session_id":"s","subtype":"success","is_error":false}\n',
                    failure='group-worker-turn-incomplete')
        self.claude(self.mib+1, b'{"type":"assistant","message":{"content":[{"type":"text","text":"ok"}]}}\n')
        self.claude(self.mib+1, b'{"type":"assistant","message":{"content":[{"type":"tool_use"}]}}\n',
                    failure='group-worker-output-after-completion')
        self.claude(self.mib+1, cancel=True, failure='process-cancelled')


@unittest.skipUnless(sys.platform=='darwin' and available(),'native common group fixture unavailable')
class GroupDispatchTests(GroupFixture,unittest.TestCase):
    def dispatch(self):
        for root in (self.root,*self.paths):
            (root/'second.csv').write_bytes(b'item,total\nbeta,0\n')
        self.checks[0]['argv']=[sys.executable,'-B','-c',
            "from pathlib import Path; assert Path('report.md').read_bytes()==b'alpha\\n'; "
            "assert Path('second.csv').read_bytes()==b'item,total\\nbeta,23\\n'"]
        for index,scope in enumerate(('report.md','second.csv')):
            self.sources[index].plan(operation=self.op(),work='member'+str(index),title='Edit one file',
                                     goal='Write the intended row',scope=[scope],checks=[RESULT_CHECK])
        group=self.create()
        journal=self.home/'dispatch';journal.mkdir(mode=0o700)
        plan=dict(group='pair',journal=str(journal),group_head=group['head'],group_receipt=group['receipt'],
                  members=[member | {'provider':'claude'} for member in group['members']])
        plan['dispatch_receipt']=digest(plan)
        return Dispatch(self.group,'pair',journal),plan

    def test_first_local_dispatch_validates_under_lock_before_reservation(self):
        controller, plan = self.dispatch()
        initial = self.store.root().ref
        def changed():
            raise RecordError('group-worker-dispatch-stale')
        with self.assertRaisesRegex(RecordError, 'group-worker-dispatch-stale'):
            controller.run(plan, receipt=plan['dispatch_receipt'], statement='Synthetic decision',
                           native=lambda *_: self.fail('No paid launch'), first_dispatch_check=changed)
        self.assertEqual(self.store.root().ref, initial)
        self.assertFalse(controller.path.exists())
        with self.assertRaisesRegex(RecordError, 'group-worker-dispatch-stale'):
            controller.run(plan, receipt=plan['dispatch_receipt'], statement='Fresh decision',
                           native=lambda *_: self.fail('No paid launch'), first_dispatch_check=changed)
        with controller._lock():
            controller._reserve(plan)
        with self.assertRaisesRegex(RecordError, 'group-worker-dispatch-already-reserved'):
            controller.run(plan, receipt=plan['dispatch_receipt'], statement='Repeated decision',
                           native=lambda *_: self.fail('No paid launch'), first_dispatch_check=changed)

    def test_mixed_parallel_approval_and_paired_review(self):
        from colvia.project_setup import BLOCK
        from colvia.platforms.project_launcher import project_block
        from colvia.platforms.windows_observation import Observer
        from test_foundation_windows_observation import FilesDouble
        from colvia.platforms.windows_group_workers import bind_worker_logins

        rules = b'TEAM-ONLY\r\n' + project_block(BLOCK,'windows') + b'AFTER\n'
        for root in (self.root,*self.paths):
            (root/'AGENTS.md').write_bytes(rules)
        controller,plan = self.dispatch()
        for member in plan['members']:
            member['provider']='codex'
        old=digest({k:v for k,v in plan.items() if k!='dispatch_receipt'})
        (self.home/'codex-home').mkdir()
        with patch('colvia.platforms.windows_observation.Observer',return_value=Observer(files=FilesDouble())):
            check_instruction_inputs(plan['members'])
        with patch('colvia.platforms.windows_group_workers.login_stamp',return_value='c'*64):
            bind_worker_logins(plan,SimpleNamespace(home=SimpleNamespace(root=self.home,files=Mock())))
        self.assertNotIn('TEAM-ONLY',str(plan))
        self.assertNotEqual(old,plan['dispatch_receipt'])
        with self.assertRaisesRegex(RecordError,'dispatch-stale'):
            controller.run(plan, receipt=old, statement='Expired approval', native=lambda *_:self.fail())
        self.assertFalse(controller.path.exists())
        barrier = threading.Barrier(2)
        writes = {'report.md':b'alpha\n','second.csv':b'item,total\nbeta,23\n'}
        def edit(item, session, _area):
            self.assertEqual(item['login']['source'], 'protected-work-codex')
            barrier.wait(5)
            path=item['scope'][0]
            (Path(item['source_path'])/path).write_bytes(writes[path])
            return dict(identity=session,provider='codex',closed_ns=time.monotonic_ns(),exit=0,
                        job_closed=True,writes=item['scope'])
        result=controller.run(plan, receipt=plan['dispatch_receipt'], statement='Approve isolated pair', native=edit)
        self.assertEqual(result['submitted'],2)
        self.assertEqual(controller.resume(), result)
        self.group.candidate(operation=self.op(), group='pair')
        checked=self.group.check(operation=self.op(), group='pair')
        self.assertEqual(checked['state'],'review')
        self.assertEqual((self.root/'report.md').read_bytes(),b'synthetic report\n')
        self.assertEqual(self.execute(checked)['accepted'],2)
        for root in (self.root,*self.paths):
            self.assertEqual((root/'AGENTS.md').read_bytes(),rules)

    def test_exact_two_overlapping_results_recovered_and_group_accepted(self):
        controller,plan=self.dispatch()
        overlap=threading.Barrier(2)
        writes={'report.md':b'alpha\n','second.csv':b'item,total\nbeta,23\n'}
        def worker(item, session, _area):
            overlap.wait(5)
            path=item['scope'][0]
            (Path(item['source_path'])/path).write_bytes(writes[path])
            return dict(identity=session,provider=item['provider'],closed_ns=time.monotonic_ns(),exit=0,job_closed=True,writes=item['scope'])
        shown=controller.run(plan,receipt=plan['dispatch_receipt'],statement='Approve exact group and dispatch',native=worker)
        self.assertEqual(shown['submitted'],2)
        self.assertTrue(shown['ready_for_group_candidate'])
        before=self.store.root().ref
        self.assertEqual(controller.resume(),shown)
        self.assertEqual(self.store.root().ref,before)
        self.assertEqual((self.root/'report.md').read_bytes(),b'synthetic report\n')
        self.group.candidate(operation=self.op(),group='pair')
        checked=self.group.check(operation=self.op(),group='pair')
        self.assertEqual(checked['state'],'review')
        self.assertEqual(self.execute(checked)['accepted'],2)
        self.assertEqual((self.root/'second.csv').read_bytes(),writes['second.csv'])

    def test_failed_spawn_preserves_submitted_peer_without_relaunch(self):
        controller,plan=self.dispatch()
        seen=[]
        def worker(item,session,area):
            seen.append(item['work'])
            if item['work']=='member1':
                raise TypeError('synthetic malformed provider message')
            (Path(item['source_path'])/'report.md').write_bytes(b'alpha\n')
            return dict(identity=session,provider=item['provider'],closed_ns=time.monotonic_ns(),exit=0,job_closed=True,writes=item['scope'])
        result=controller.run(plan,receipt=plan['dispatch_receipt'],statement='Approve group and dispatch',native=worker)
        self.assertEqual(result['submitted'],1)
        self.assertFalse(result['ready_for_group_candidate'])
        self.assertEqual(result['workers']['member1']['phase'],'stopped')
        self.assertEqual(result['workers']['member1']['error_type'],'TypeError')
        self.assertEqual(controller.resume(),result)
        self.assertCountEqual(seen,['member0','member1'])
        with self.assertRaises(RecordError):
            self.group.candidate(operation=self.op(),group='pair')


    def test_coordinator_interrupt_reuses_finished_lane_without_launching_either_again(self):
        from concurrent.futures import wait as original_wait

        controller, plan = self.dispatch()
        started = []
        cancelled = threading.Event()
        waiting = threading.Event()

        def worker(item, session, _area):
            started.append(item['work'])
            if item['work']=='member1':
                waiting.set()
                if not cancelled.wait(5):
                    raise TimeoutError('coordinator did not signal cancellation')
                raise RecordError('process-cancelled')
            self.assertTrue(waiting.wait(5))
            (Path(item['source_path'])/'report.md').write_bytes(b'alpha\n')
            return dict(identity=session,provider=item['provider'],exit=0,job_closed=True,writes=item['scope'])

        worker.cancelled = cancelled

        def interrupt_after_one(pending, **opts):
            if len(pending)==1:
                raise KeyboardInterrupt()
            return original_wait(pending,**opts)

        with (patch('colvia.group_worker_dispatch.wait',side_effect=interrupt_after_one),
              self.assertRaises(KeyboardInterrupt)):
            controller.run(plan,receipt=plan['dispatch_receipt'],statement='Approve exact group',native=worker)
        result = controller.resume()
        self.assertEqual(result['workers']['member0']['phase'],'submitted')
        self.assertEqual(result['workers']['member1']['reason'],'group-worker-incomplete')
        self.assertEqual(result['submitted'],1)
        self.assertTrue(cancelled.is_set())
        self.assertEqual(controller.resume(),result)
        self.assertCountEqual(started,['member0','member1'])
        self.assertEqual((self.root/'report.md').read_bytes(),b'synthetic report\n')

    def test_approval_published_before_checkpoint_is_recovered_without_launch(self):
        controller, plan = self.dispatch()
        with patch.object(controller, '_save', side_effect=OSError('lost dispatch checkpoint')):
            with self.assertRaises(OSError):
                controller.run(plan, receipt=plan['dispatch_receipt'], statement='Approve exact fixtures',
                               native=lambda *_: self.fail('No worker may launch before the checkpoint'))
        recorded_head = self.store.root().ref
        recovered = controller.resume()
        self.assertEqual(recorded_head, self.store.root().ref)
        self.assertEqual(recovered['submitted'], 0)
        self.assertFalse(recovered['ready_for_group_candidate'])
        self.assertTrue(all(lane['phase'] == 'stopped' for lane in recovered['workers'].values()))
        self.assertEqual(controller.resume(), recovered)

    def test_unrecorded_approval_leaves_exact_prelaunch_reservation_reusable(self):
        controller, plan = self.dispatch()
        def no_worker(*_):
            self.fail('No worker may launch before approval')
        with patch.object(controller.grouped, 'approve', side_effect=RecordError('synthetic-approval-refusal')):
            with self.assertRaisesRegex(RecordError, 'synthetic-approval-refusal'):
                controller.run(plan, receipt=plan['dispatch_receipt'], statement='Approve exact fixtures', native=no_worker)
        reserved = controller.resume()
        self.assertTrue(all(lane['phase'] == 'reserved' for lane in reserved['workers'].values()))
        unrelated = dict(plan, group_receipt='unrelated')
        with self.assertRaisesRegex(RecordError, 'group-worker-dispatch-already-reserved'):
            controller.run(unrelated, receipt=plan['dispatch_receipt'], statement='Approve exact fixtures', native=no_worker)

        def worker(item, session, _area):
            path = item['scope'][0]
            (Path(item['source_path']) / path).write_bytes(b'Synthetic worker result\n')
            return dict(identity=session, provider=item['provider'], exit=0, job_closed=True, writes=[path])

        result = controller.run(plan, receipt=plan['dispatch_receipt'], statement='Approve exact fixtures', native=worker)
        self.assertEqual(result['submitted'], 2)
        for work, lane in result['workers'].items():
            self.assertEqual(lane['session'], reserved['workers'][work]['session'])

    def test_checked_submission_refusal_is_terminal_and_keeps_the_peer(self):
        controller, plan = self.dispatch()
        submits = []
        original = WorkService.submit

        def submit(worker, **kwargs):
            submits.append(kwargs['work'])
            if kwargs['work'] == 'member0':
                raise RecordError('worker-result-observation-changed')
            return original(worker, **kwargs)

        def worker(item, session, _area):
            path = item['scope'][0]
            (Path(item['source_path']) / path).write_bytes(b'Synthetic worker result\n')
            return dict(identity=session, provider=item['provider'], exit=0, job_closed=True, writes=[path])

        with patch.object(WorkService, 'submit', submit):
            result = controller.run(plan, receipt=plan['dispatch_receipt'], statement='Approve exact fixtures', native=worker)
            self.assertEqual(controller.resume(), result)
        self.assertCountEqual(submits, ['member0', 'member1'])
        self.assertEqual(result['submitted'], 1)
        self.assertEqual(result['workers']['member0']['phase'], 'stopped')
        self.assertEqual(result['workers']['member0']['reason'], 'worker-result-observation-changed')
        self.assertEqual(result['workers']['member1']['phase'], 'submitted')


    def test_checkpoint_failure_cancels_an_open_peer_and_prevents_submission(self):
        controller, plan = self.dispatch()
        both_started = threading.Barrier(2)
        peer_closed = threading.Event()

        def worker(item, session, _area):
            both_started.wait(5)
            if item['work'] == 'member1':
                if not worker.cancelled.wait(5):
                    self.fail('Peer did not receive the cancellation signal')
                peer_closed.set()
                raise RecordError('process-cancelled')
            path = item['scope'][0]
            (Path(item['source_path']) / path).write_bytes(b'Synthetic worker result\n')
            return dict(identity=session, provider=item['provider'], exit=0, job_closed=True, writes=[path])

        worker.cancelled = threading.Event()
        original = controller._save

        def save(raw, state):
            if state['work']['member0']['phase'] == 'ready':
                raise OSError('Synthetic checkpoint error during collection')
            return original(raw, state)

        with patch.object(controller, '_save', save):
            with self.assertRaisesRegex(OSError, 'checkpoint error'):
                controller.run(plan, receipt=plan['dispatch_receipt'], statement='Approve exact fixtures', native=worker)
        self.assertTrue(peer_closed.is_set())
        result = controller.resume()
        self.assertEqual(result['submitted'], 0)
        self.assertTrue(all(lane['phase'] == 'stopped' for lane in result['workers'].values()))


    def test_claude_failures_reopen_with_same_next_action_and_leave_original_unchanged(self):
        from colvia.presentation import human

        controller,plan=self.dispatch()
        target=self.root/'report.md'
        index=self.root/'.git/index'
        before=(target.read_bytes(),index.read_bytes())
        attempts=[]
        def worker(item,session,area):
            attempts.append(item['work'])
            code=LOGIN_REQUIRED if item['work']=='member0' else RESPONSE_INCOMPLETE
            raise ClaudeWorkerFailure(code,'tool-inventory','provider-response','closed')

        result=controller.run(plan,receipt=plan['dispatch_receipt'],statement='Approve synthetic Work',native=worker)
        self.assertEqual(controller.resume(),result)
        self.assertCountEqual(attempts,['member0','member1'])
        self.assertEqual((target.read_bytes(),index.read_bytes()),before)
        self.assertEqual(result['submitted'],0)
        self.assertTrue(all(not item['original_applied'] and not item['new_review']
                            for item in result['worker_outcomes'].values()))
        self.assertEqual(result['worker_outcomes']['member0']['next_action'],'check-claude-login')
        self.assertEqual(result['worker_outcomes']['member1']['next_action'],'inspect-work')
        output=human(result)
        for fragment in ('원본 미반영','새 검토판 없음','Claude 인증 실패','응답 미완료','평소 Claude Code'):
            self.assertIn(fragment,output)
        with self.assertRaisesRegex(RecordError,'group-all-submissions-required'):
            self.group.candidate(operation=self.op(),group='pair')
        raw=controller.files.read(controller.path,256*1024)
        altered=decode_canonical(raw)
        altered['work']['member0']['claude_diagnostics']['first_failed']='private-content'
        controller.files.replace(controller.path, canonical_bytes(altered), raw)
        with self.assertRaisesRegex(RecordError,'group-worker-claude-diagnostics-invalid'):
            controller.resume()

    def test_codex_failure_diagnostics_are_stopped_and_recovered_with_proved_peer(self):
        controller, plan = self.dispatch()
        plan['members'][1]['provider'] = 'codex'
        del plan['dispatch_receipt']
        plan['dispatch_receipt'] = digest(plan)
        attempts = []

        def worker(item, session, _area):
            attempts.append(item['provider'])
            if item['provider'] == 'codex':
                return codex_exec_identity(ProcessResult(9, b'', b'do-not-record'), 1)
            path = item['scope'][0]
            (Path(item['source_path']) / path).write_bytes(b'Synthetic worker result\n')
            return dict(identity=session, provider=item['provider'], exit=0, job_closed=True, writes=[path])

        result = controller.run(plan, receipt=plan['dispatch_receipt'], statement='Approve exact fixtures', native=worker)
        self.assertEqual(result['submitted'], 1)
        self.assertFalse(result['ready_for_group_candidate'])
        self.assertEqual(result['workers']['member0']['phase'], 'submitted')
        self.assertNotIn('codex_diagnostics', result['workers']['member0'])
        self.assertEqual(result['workers']['member1']['phase'], 'stopped')
        self.assertEqual(result['workers']['member1']['codex_diagnostics']['exit_code'], 9)
        self.assertEqual(controller.resume(), result)
        self.assertCountEqual(attempts, ['claude', 'codex'])
        captured = controller.files.read(controller.path, 256 * 1024)
        self.assertNotIn(b'do-not-record', captured)
        changed = decode_canonical(captured)
        changed['work']['member1']['codex_diagnostics']['unknown'] = 'field'
        controller.files.replace(controller.path, canonical_bytes(changed), captured)
        with self.assertRaisesRegex(RecordError, 'group-worker-codex-diagnostics-invalid'):
            controller.resume()
        self.assertCountEqual(attempts, ['claude', 'codex'])
