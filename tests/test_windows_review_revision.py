"""Run the revision lifecycle through managed briefing and real Codex callbacks."""
from contextlib import closing, nullcontext
from hashlib import sha256
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia.codec import RecordError, canonical_bytes
from colvia import managed_scoped_git as admission
from colvia.managed_scoped_git import claude_installed_policy
from colvia.platforms import windows_codex_managed_start as managed
from colvia.platforms.windows_codex_edit_calls import FileEditCalls, PlannedFileEdits
from colvia.platforms.windows_codex_file_editor import EDIT_TOOL, FileEditReceipt, approved_file_ids
from colvia.platforms.windows_codex_native_inputs import PORTABLE_DIGEST
from colvia.platforms.windows_codex_owned_check import ApprovedCheck
from colvia.platforms.windows_codex_scoped_startup import prepare_scope
from colvia.platforms.windows_codex_versions import FIXED_VERSION, build
from colvia.platforms.windows_scoped_git import _prompt_guard
from colvia.scoped_git import ScopedGitWork, tool_identity
from colvia.scoped_git_records import WINDOWS_EXPANDED_AUDITED_PROFILES

import test_scoped_git_candidate as fixture
from test_windows_codex_arm64_file_worker import CHILD, READ, THREAD, TOKEN, TURN, notification, request


def digest(body):
    return sha256(body).hexdigest()


class RevisionProjectionTest(TestCase):
    def test_codex_revision_uses_the_predecessor_through_reads_and_edits(self):
        for arch in ('x64', 'arm64'):
            for expanded in (False, True):
                with self.subTest(arch=arch, expanded=expanded):
                    self.run_lifecycle(arch, expanded=expanded, agent='codex')

    def test_claude_uses_the_same_revision_lifecycle(self):
        for arch in ('x64', 'arm64'):
            with self.subTest(arch=arch):
                self.run_lifecycle(arch, expanded=True, agent='claude-code')

    def test_fixed_release_image_after_retirement(self):
        for arch in ('x64','arm64'):
            with self.subTest(arch=arch):
                self.run_lifecycle(arch,expanded=True,agent='claude-code',fixed=True)

    def run_lifecycle(self, arch, *, expanded, agent, fixed=False):
        trial = fixture.ScopedGitTests()
        try:
            trial.setUp()
            with closing(trial.authority.store()) as store:
                service = ScopedGitWork(store, trial.work(store).workspace, trial.authority)
                self.exercise(trial, service, arch, expanded, agent, fixed)
        finally:
            trial.tearDown()
            trial.doCleanups()

    def exercise(self, trial, service, arch, expanded, agent, fixed):
        root = trial.root
        project_files = {'value.ts':trial.target.read_bytes()}
        create, remove, rename = (), (), ()
        selected = ['value.ts']
        if expanded:
            (root/'nested').mkdir()
            fixture_bytes = {'nested/detail.js':b'nested original\n',
                             'nested/old.js':b'rename source\n',
                             'discard.js':b'delete source\n'}
            for name, body in fixture_bytes.items():
                (root/name).write_bytes(body)
            trial.command('add','--', *fixture_bytes)
            trial.command('commit','-qm','Synthetic scope','--', *fixture_bytes)
            project_files.update(fixture_bytes)
            trial.index = (root/'.git/index').read_bytes()
            selected.append('nested/detail.js')
            create, remove, rename = ('nested/new.js',), ('discard.js',), (('nested/old.js','nested/renamed.js'),)
        expected = {name:project_files[name] for name in selected}
        if expanded:
            expected.update({'nested/new.js':b'', 'nested/renamed.js':project_files['nested/old.js']})
        edits = [{'value.ts':b'first review\n'}]
        if expanded:
            edits[0].update({'nested/detail.js':b'first nested edit\n','nested/new.js':b'first added contents\n'})
        edits.extend([{'nested/new.js':b'second added contents\n'} if expanded else {'value.ts':b'second review\n'},
                      {'value.ts':b'third review\n'}])
        profile = managed.PROFILE if agent=='codex' else WINDOWS_EXPANDED_AUDITED_PROFILES[arch]
        manifest = 'b'*64
        approval = {'agent':agent, 'architecture':arch, 'os':'windows', 'profile':profile,
                    'runtime_manifest_sha256':manifest}
        engine = build(arch,FIXED_VERSION).engine_sha256
        service.admit = lambda tools: approval
        service.tool_inspector = lambda path,role: dict(
            tool_identity(str(trial.git.executable),role=role),
            **({'sha256':engine,'path':r'C:\Tools\bin\codex.exe'} if role=='agent' and agent=='codex' else {}))
        if agent=='claude-code':
            _, pins = admission.qualified_profile(('windows',arch,agent))
            service.tool_inspector = lambda path,role: dict(
                tool_identity(str(trial.git.executable),role=role),sha256=pins[role])
        service.runner = Mock(supports_expanded_plan=True, expands_multiple_edits=agent=='codex')
        claude_version = ('2.1.333' if fixed or arch=='x64' else '2.1.340') + ' (Claude Code)'
        auth_root = Path('/separate-test-login')
        if agent=='claude-code':
            if not fixed:
                service.approved_agent_policy = lambda _: (claude_installed_policy(),claude_version)
        current = 0
        code_scope = PureWindowsPath(r'C:\Trial\editing')
        entry = SimpleNamespace(pointer={'manifest_sha256':manifest},lease=Mock())
        released = {'platform':'windows','architecture':arch,'profile':profile,'runtime_manifest_sha256':manifest,
                    'protected_code_mode':True,'colvia_file_worker':True,'owned_scope_check':arch=='x64',
                    'tool_sha256':{'checker':'c'*64}}
        files = service.authority.files
        read_actual = files.read
        edit_identities = {}

        def prepare(_service, work, head, plan, decision, _binding, **_opts):
            nonlocal projected
            projected = service.edit_root(head)/'editing'
            launch = prepare_scope(work_sha256='1'*64, architecture=arch, executable=plan.payload['tools']['agent']['path'],
                edit=str(code_scope), scratch=r'C:\Trial\scratch', home=r'C:\Trial\home',
                writes=[str(code_scope/name) for name in expected], protected=[r'C:\Original'],
                native_inventory_sha256=PORTABLE_DIGEST[arch], host_environment={'SYSTEMROOT':r'C:\Windows'})
            return nullcontext((launch, launch.work_sha256, service.current_binding()[0].sha256))

        def identity_path(path):
            windows = PureWindowsPath(str(path))
            if windows.is_relative_to(code_scope):
                path = projected / windows.relative_to(code_scope).as_posix()
                state = path.stat()
                identity = (state.st_dev, state.st_ino)
                edit_identities[windows] = identity
                return identity
            raise AssertionError('unexpected fixture identity path')

        def read_path(path, limit=16384, *, expected_identity=None):
            windows = PureWindowsPath(str(path))
            if windows.is_relative_to(code_scope):
                path = projected / windows.relative_to(code_scope).as_posix()
                if windows in edit_identities:
                    self.assertIsNotNone(expected_identity)
                    state = path.stat()
                    self.assertEqual((state.st_dev, state.st_ino), expected_identity)
            return read_actual(path, limit)

        def start(directory, payload):
            if agent=='claude-code':
                # Claude gets the same owner-only projection through its managed runner.
                check_projection(directory/'editing')
                for name, body in edits[current].items():
                    (directory/'editing'/name).write_bytes(body)
                executable = payload['tools']['agent'] if fixed else {'path':'C:/Tools/claude.exe','sha256':'a'*64}
                config = {'tools':dict(payload['tools'],agent=executable),'session':f'fixture-{current}',
                          'agent_version':claude_version,'auth_root':str(auth_root),'file_audit':True}
                raw = canonical_bytes(config)
                files.create(directory/'session.json',raw)
                files.create(directory/'prompt-admission.json',_prompt_guard(config))
                proof = {'result_sha256':'3'*64,'file_hooks_sha256':'4'*64}
                files.create(directory/'headless-result.json',canonical_bytes(proof))
                report={'closed':True,'protected':True,'child':'closed','profile':profile,'probe_sha256':'c'*64,
                        'policy_sha256':'2'*64,'claude_headless':proof,
                        'session':config['session'],'agent_version':claude_version,
                        'mxc_sha256':payload['tools']['mxc']['sha256'],'shell_calls':{'count':0,'sha256':'d'*64},
                        'claude_launch':dict(executable,version=claude_version,config_sha256=digest(raw))}
                if fixed:
                    del report['claude_launch']
                return report
            check = lambda _files, launch, *_: ApprovedCheck('test',launch.work_sha256,manifest,'b'*64,'c'*64,lambda: None)
            return managed.start_reserved_codex(entry,service,directory,payload,payload['tools'],released,
                home=r'C:\Trial\home',host_environment={},observe=lambda: None,
                owned_check_factory=check if arch=='x64' else None)

        def check_projection(editing):
            self.assertEqual({name:(editing/name).read_bytes() for name in expected},expected)
            if agent=='codex':
                self.assertTrue(all(not (editing/name).exists() for name in (*remove,'nested/old.js')))

        def send_turn(launch, attempt, _text, *, read_projection, before_turn, expanded_preimages=None,
                      single_preimage_sha256=None, **_):
            # The Windows process and provider are fixture boundaries. The startup
            # plan, App Server handlers, closed projection and receipts are production code.
            check_projection(projected)
            before_turn()
            wire, members = [], []
            channel = SimpleNamespace(thread_id=THREAD, work_turn_id=TURN, work_progress=None, _send=wire.append)
            names = approved_file_ids(launch.writes) if expanded else {'approved-file':launch.writes[0]}
            ids = {path.relative_to(launch.edit).as_posix(): ident for ident,path in names.items()}

            def editor(path):
                def apply(before, replacement, *, authorize_input, binding=None):
                    if binding is not None:
                        binding.verify(launch,channel,str(path),before,replacement)
                    authorize_input()
                    (projected/path.relative_to(launch.edit).as_posix()).write_bytes(replacement)
                    child = type(CHILD)(CHILD.pid+len(members),CHILD.creation_filetime,CHILD.image_path_sha256)
                    members.append(child)
                    return FileEditReceipt(before,digest(replacement),'4'*64,child,TOKEN,
                                           binding.digest() if binding is not None else None)
                return SimpleNamespace(apply=apply,launch=launch)

            def exchange(tool, ident, args):
                item = notification(tool,ident,args)
                item['namespace']='colvia'
                calls.notification('item/started',item)
                frame = request(tool,ident,args)
                frame['params']['namespace']='colvia'
                calls.request(frame,TURN)
                reply = wire[-1]['result']['contentItems']
                item = notification(tool,ident,args,done=True,result=reply)
                item['namespace']='colvia'
                calls.notification('item/completed',item)
                return reply

            if expanded:
                calls = PlannedFileEdits(channel,THREAD,
                    {ident:(path,expanded_preimages[path]) for ident,path in names.items()},
                    read_projection,editor,namespace='colvia')
                blocked = notification(EDIT_TOOL,'outside',{'file_id':'unapproved',
                                       'before_sha256':'0'*64,'new_text':'unapproved'},done=False)
                blocked['namespace']='colvia'
                with self.assertRaisesRegex(RecordError,'scoped-git-codex-file-callback-unproven'):
                    calls.notification('item/started',blocked)
            else:
                calls = FileEditCalls(channel,THREAD,launch.writes[0],read_projection,editor(launch.writes[0]),
                                      arm64=arch=='arm64',authorize_write=(lambda *_: None) if arch=='x64' else None,
                                      namespace='colvia',preimage_sha256=single_preimage_sha256)
                self.assertEqual(single_preimage_sha256, digest(expected['value.ts']))
            for number, (name, body) in enumerate(edits[current].items()):
                ident = ids[name]
                before = digest(expected[name])
                for repetition in range(2):
                    items=exchange(READ,f'read-{number}-{repetition}',{'file_id':ident})
                    self.assertEqual(items[-1]['text'].encode(),expected[name])
                    self.assertTrue(items[0]['text'].endswith(before))
                exchange(EDIT_TOOL,f'edit-{number}',{'file_id':ident,'before_sha256':before,'new_text':body.decode()})
                items = exchange(READ,f'verify-{number}',{'file_id':ident})
                self.assertEqual(items[-1]['text'].encode(), body)
                self.assertTrue(items[0]['text'].endswith(digest(body)))
            if expanded and current==1:
                untouched = projected/'value.ts'
                prior = untouched.read_bytes()
                untouched.write_bytes(b'unauthorized projection drift\n')
                with self.assertRaisesRegex(RecordError,'scoped-git-codex-file-callback-unproven'):
                    calls.postimages()
                untouched.write_bytes(prior)
            calls.closed_digest(members)
            attempt.requested = True
            attempt.channel = SimpleNamespace(owned_closure_proven=True, work_progress=None)
            return {'state':'completed-and-closed','manifest_sha256':manifest,'work_sha256':launch.work_sha256,
                    'launch_sha256':launch.digest(),'file_postimages':calls.postimages(),
                    'provider_policy_status':'unconfirmed','thread_sha256':'5'*64,
                    'configuration_sha256':'6'*64,'scope_sha256':'7'*64,'turn_sha256':'8'*64}

        def check(sealed, scratch, plan, inputs):
            self.assertEqual(inputs,{'check.ts':b'committed check\n',**expected,**edits[current]})
            for name, body in inputs.items():
                self.assertEqual((sealed/name).read_bytes(),body)
            return {'exit':0,'stdout':'Sealed revision input checked','stderr':''}

        service.runner.start.side_effect = start
        service.runner.check.side_effect = check
        if agent=='claude-code':
            sealed_runner = fixture.ScopedRunner(files,managed_entry=entry)
            sealed_runner._provisioned_tools = Mock()
            sealed_runner._pinned_tool_paths = Mock(return_value={'checker':'signed/node.exe','mxc':'signed/wxc.exe'})
            sealed_runner._signed_container_shell = Mock(return_value='signed-shell')
            sealed_runner._provisioned_tools.return_value.claude_login_root.return_value = auth_root
            sealed_runner._check = lambda sealed,scratch,plan,inputs,*_: check(sealed,scratch,plan,inputs)
            service.runner.check_started.side_effect = sealed_runner.check_started
            provisioned = sealed_runner._provisioned_tools.return_value
            if fixed:
                # A fixed image remains part of the signed three-tool check
                # at submission. Only acceptance can run after retirement.
                def fixed_admission(tools):
                    with patch.object(admission, 'current_platform', return_value=('windows', arch)):
                        return admission.active_admission(entry, agent, tools)

                def fixed_check(sealed, scratch, plan, inputs):
                    tools = plan['tools']
                    self.assertEqual({role:tool['sha256'] for role,tool in tools.items()}, pins)
                    paths = {role:Path(tool['path']) for role,tool in tools.items()}
                    auth = canonical_bytes(dict(loggedIn=True, authMethod='claude.ai', apiProvider='firstParty',
                                                subscriptionType='pro', configDirectory=str(auth_root)))
                    replies = [SimpleNamespace(code=0, stdout=value) for value in (claude_version.encode(), auth)]
                    with (patch.object(sealed_runner, 'inspect_tools', return_value=paths),
                          patch.object(sealed_runner, '_pin', return_value=nullcontext()) as pin,
                          patch('colvia.platforms.windows_group_workers.claude_managed_absent'),
                          patch('colvia.platforms.windows_scoped_git._agent_env', return_value={}),
                          patch('colvia.platforms.windows_scoped_git.run', side_effect=replies) as run):
                        result = sealed_runner.check(sealed, scratch, plan, inputs)
                    pin.assert_called_once_with('agent', tools['agent'])
                    provisioned.verify_selected.assert_called_once_with(tools)
                    self.assertEqual([call.args[0] for call in run.call_args_list],
                                     [[str(paths['agent']), '--version'], [str(paths['agent']), 'auth', 'status']])
                    return result

                service.admit = fixed_admission
                service.runner.check.side_effect = fixed_check
                sealed_runner._signed_container_shell.return_value = Path('signed-shell')
                provisioned.claude_version.return_value = claude_version
                provisioned.claude_config.return_value = auth_root
            else:
                sealed_runner._claude_runtime = Mock(side_effect=AssertionError('completed CLI was reopened'))
        projected = None
        with (patch.object(managed,'qualified_scope',return_value=nullcontext(released)),
              patch.object(managed,'local',side_effect=lambda path:path),
              patch.object(managed,'_prepared_scope',side_effect=prepare),
              patch.object(managed,'WindowsCodexNativeStartup'),
              patch.object(managed,'run_approved_first_work',side_effect=send_turn),
              patch.object(files,'identity',side_effect=identity_path,create=True),
              patch.object(files,'read',side_effect=read_path)):
            plan=service.plan('plan','review',['value.ts',*selected[1:]],'Edit only approved files',
                              ['check.ts'],['check.ts'],agent='agent',mxc='mxc',checker='checker',
                              add=create,delete=remove,rename=rename)
            service.approve('approve','review',plan['receipt'],'Keep the approved scope')
            reviews = []
            for current in range(3):
                if reviews:
                    service.revise(f'revise-{current}','review',reviews[-1]['revise_receipt'],'Refine the previous review')
                if current==2:
                    trial.target.write_bytes(b'outside edit before restart\n')
                    with self.assertRaisesRegex(RecordError,'scoped-git-target-changed'):
                        service.start('restart-with-drift','review')
                    self.assertEqual(service.view('review')['state'],'revision')
                    trial.target.write_bytes(project_files['value.ts'])
                service.start(f'start-{current}','review')
                if agent=='claude-code':
                    entry.lease.check.reset_mock()
                    provisioned.reset_mock()
                review=service.submit(f'submit-{current}','review')
                if agent=='claude-code':
                    entry.lease.check.assert_called()
                    if fixed:
                        self.assertEqual(service.runner.check.call_count, current + 1)
                        service.runner.check_started.assert_not_called()
                    else:
                        provisioned.verify_foundation.assert_called_once()
                        sealed_runner._claude_runtime.assert_not_called()
                expected.update(edits[current])
                self.assertEqual(review['revision'],current+1)
                reviews.append(review)
                self.assertEqual({name:(root/name).read_bytes() for name in project_files},project_files)
                self.assertTrue(all(not (root/name).exists() for name in (*create,'nested/renamed.js')))
                trial.original_and_index()
            if agent=='claude-code':
                # A new process has the same project and an updated Colvia. The
                # old runner, edit folder and installed CLI are not evidence.
                if fixed:
                    tools = service.get('review')[1]['plan'].payload['tools']
                    with self.assertRaisesRegex(RecordError, 'scoped-git-release-tools-changed'):
                        service.admit(dict(tools, agent=dict(tools['agent'], sha256='0'*64)))
                entry.home=SimpleNamespace(os_name='windows',slots=Mock())
                entry.pointer={'manifest_sha256':'9'*64}
                recovery={'manifest_sha256':manifest,'slot':'previous'}
                entry.home.slots.selection.return_value=(b'protected',{'recovery':recovery})
                entry.home.slots.verify.return_value=SimpleNamespace(release='0.7.0',manifest_sha256=manifest)
                def select(action):
                    return admission.managed_service(entry,trial.authority,service.store,service.ws,
                                                     action,'review',agent,service=service)
                service=ScopedGitWork(service.store,service.ws,trial.authority)
                with (patch.object(admission,'current_platform',return_value=('windows',arch)),
                      patch('colvia.protected_tools.ProtectedTools') as provision):
                    provision.return_value.verify_foundation.side_effect=RecordError('missing-live-foundation')
                    select('view')
                    select('accept')
                    self.assertIsNotNone(service.verify_sealed_review)
                    select('recovery-preview')
                    self.assertIsNone(service.verify_sealed_review)
                    select('accept')
                    provision.assert_not_called()
                    _, verified_chain=service.get('review')
                    callback=service.verify_sealed_review
                    with self.assertRaisesRegex(RecordError,'recorded-review-unproven'):
                        callback(dict(verified_chain,submission=service.revision_predecessor(
                            verified_chain['revision'],verified_chain['approval'])[0]))
                    with patch.object(entry.home.slots,'verify',return_value=SimpleNamespace(
                            release='0.7.0',manifest_sha256='6'*64)):
                        with self.assertRaisesRegex(RecordError,'recorded-review-unproven'):
                            callback(verified_chain)
                    with self.assertRaisesRegex(RecordError,'scoped-git-.*unproven'):
                        with patch.object(service,'input_bytes',return_value={'check.ts':b'changed'}):
                            service.apply('bad-check','review',reviews[-1]['receipt'],'Reject changed check')
                    self.assertEqual(service.view('review')['state'],'submission')
            for number, review in enumerate(reviews,1):
                self.assertEqual(service.view('review',number)['submission'],review['submission'])
            with self.assertRaisesRegex(RecordError,'scoped-git-receipt-changed'):
                service.apply('old','review',reviews[0]['receipt'],'Reject stale acceptance')
            trial.target.write_bytes(b'external project edit\n')
            with self.assertRaisesRegex(RecordError,'scoped-git-target-changed'):
                service.apply('drift','review',reviews[-1]['receipt'],'Reject changed project')
            self.assertEqual(trial.target.read_bytes(),b'external project edit\n')
            trial.target.write_bytes(project_files['value.ts'])
            if agent=='claude-code':
                publish = service.publish
                def stop(operation, *args, **kwargs):
                    if operation.endswith('-complete'):
                        raise OSError('interrupted before acceptance')
                    return publish(operation,*args,**kwargs)
                with patch.object(service,'publish',side_effect=stop), self.assertRaises(OSError):
                    service.apply('stopped','review',reviews[-1]['receipt'],'Apply only the third review')
                service=ScopedGitWork(service.store,service.ws,trial.authority)
                with (patch.object(admission,'current_platform',return_value=('windows',arch)),
                      patch.object(admission,'qualified_profile',side_effect=AssertionError('live profile'))):
                    select('recovery-preview')
                    self.assertEqual(service.view('review')['state'],'effect')
                    select('accept')
            result=service.apply('latest','review',reviews[-1]['receipt'],'Apply only the third review')
            self.assertEqual(result['submission'],reviews[-1]['submission'])
            self.assertEqual({name:(root/name).read_bytes() for name in expected},expected)
            self.assertTrue(all(not (root/name).exists() for name in (*remove,'nested/old.js')))
            trial.original_and_index()
