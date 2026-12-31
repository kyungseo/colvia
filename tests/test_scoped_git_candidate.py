"""Isolated source CLI and record/effect proofs; native runner is injected."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager, nullcontext, redirect_stderr, redirect_stdout
from io import BytesIO, StringIO, TextIOWrapper
from hashlib import sha256
import json
import os
import subprocess
import tempfile
from threading import Barrier
import sys
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from colvia.adapters.git import Git
from colvia.cli import main, read_locator
from colvia.binding import WorkspaceRegistration
from colvia.codec import RecordError, canonical_bytes
from colvia.connection import Connections, PROJECT_KEY
from colvia.storage.files import PosixFiles
from colvia.scoped_git import ScopedGitWork
from colvia.platforms.windows_scoped_git import ScopedRunner
from colvia.workspace import LocalWorkspace
from colvia.effects import PENDING
from colvia.scoped_git_records import PREFIX
from test_foundation_git import GitFixture
from test_foundation_move import MoveFixture


class WindowsScopedToolTests(unittest.TestCase):
    @staticmethod
    def image():
        return b'MZ' + b'\x00'*58 + (64).to_bytes(4,'little') + b'PE\x00\x00' + b'\x00'*20

    def test_large_claude_is_hashed_in_bounded_reads(self):
        from colvia.platforms.windows_scoped_git import executable_digest
        from hashlib import sha256

        size = 416_165_024  # Observed Windows Claude 2.1.333 size.
        chunk = b'\x00' * (1024*1024)
        class LargeImage:
            def seek(self, offset):
                self.offset = offset

            def read(self, count):
                if not 0<count<=len(chunk):
                    raise AssertionError(f'unbounded read: {count}')
                start = self.offset
                stop = min(size,start+count)
                self.offset = stop
                if start>=len(header):
                    return chunk[:stop-start]
                return header[start:stop] + chunk[:max(0,stop-len(header))]

        header = self.image()
        source = LargeImage()
        source.seek(0)
        expected = sha256(header)
        full, tail = divmod(size-len(header),len(chunk))
        for _ in range(full):
            expected.update(chunk)
        expected.update(chunk[:tail])
        self.assertEqual(executable_digest(source,size,'agent'),expected.hexdigest())
        for role in ('mxc','checker'):
            with self.assertRaisesRegex(RecordError,'scoped-git-tool-size-unsupported'):
                executable_digest(source,size,role)
        with self.assertRaisesRegex(RecordError,'scoped-git-tool-size-unsupported'):
            executable_digest(source,512*1024**2+1,'agent')

    def test_live_claude_update_uses_current_signed_image_and_holds_exact_files_through_job(self):
        from colvia.managed_scoped_git import claude_installed_policy
        from colvia.platforms import windows_scoped_git as native

        agent = {'path':'C:/Tools/Version/claude.exe','sha256':'e'*64}
        plan = {'tools':{'agent':claude_installed_policy(),'mxc':{'path':'slot/wxc-exec.exe'},
                         'checker':{'path':'slot/node.exe'}}}
        selected_version = '2.1.340 (Claude Code)'
        files_held = set()

        @contextmanager
        def open_agent(path, role, **kw):
            self.assertEqual(path,Path(agent['path']))
            self.assertEqual((role,kw['expected_machine']),('agent',0xAA64))
            files_held.add(role)
            try:
                yield agent
            finally:
                files_held.remove(role)

        @contextmanager
        def pin(role, _tool):
            files_held.add(role)
            try:
                yield
            finally:
                files_held.remove(role)

        provisioned = Mock()
        provisioned.find_live_claude.return_value = Path(agent['path'])

        def verify_signed(tool):
            self.assertIn('agent',files_held)
            self.assertEqual(tool,agent)
            return selected_version

        provisioned.live_claude_version.side_effect = verify_signed
        runner = native.ScopedRunner(Mock(), managed_entry=object())
        runner._provisioned_tools = Mock(return_value=provisioned)
        runner._require_tool_runtime = Mock()
        runner.architecture = Mock(return_value='arm64')
        runner._pin = pin

        def run_job(_directory, resolved, *, live_version):
            self.assertEqual(files_held,{'agent','mxc','checker'})
            self.assertEqual(live_version,selected_version)
            self.assertEqual(resolved['tools']['agent'],agent)
            return {'closed':True,'protected':True}

        runner._start_bound = Mock(side_effect=run_job)
        with patch.object(native,'opened_tool',open_agent):
            prior = dict(agent,version='2.1.339 (Claude Code)',config_sha256='6'*64)
            session = dict(claude_launch=prior,agent_version=prior['version'],child='closed')
            with self.assertRaisesRegex(RecordError,'version-unsupported'):
                runner.inspect_start_tools(plan['tools'],approved_version='2.1.341')
            selected = runner.inspect_start_tools(plan['tools'],previous_session=session,approved_version='2.1.340')
            self.assertEqual(selected['agent'],agent)
            self.assertEqual(runner.start(Path('fixture'),plan,run_tools=selected),
                             {'closed':True,'protected':True})
            session['agent_version'] = prior['version'] = '2.1.341 (Claude Code)'
            with self.assertRaisesRegex(RecordError,'version-unsupported'):
                runner.inspect_start_tools(plan['tools'],previous_session=session)
            changed = dict(selected,agent=dict(agent,sha256='a'*64))
            self.assertEqual(runner.start(Path('fixture'),plan,run_tools=changed)['child'],'not-launched')
            self.assertFalse(files_held)
            provisioned.live_claude_version.side_effect = RecordError('scoped-git-agent-cli-unverified')
            refused = runner.start(Path('fixture'),plan)
            self.assertEqual((refused['child'],refused['first_failure']),
                             ('not-launched','scoped-git-agent-cli-unverified'))
            self.assertFalse(files_held)
            runner._start_bound.assert_called_once()

    def test_live_claude_prompt_and_tool_hooks_require_protected_mode_and_started_scope(self):
        from colvia.platforms.windows_scoped_git import _hook, verify_prompt_guard

        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            files = PosixFiles()
            audit = root/'audit'
            audit.mkdir()
            (audit/'transcript').write_bytes(b'"synthetic-session-transcript"')
            config = {'edit':str(root),'audit':str(audit),'session':'synthetic','agent_version':'2.1.340 (Claude Code)',
                      'reads':[str(root/'allowed.ts')],'target':str(root/'allowed.ts')}
            cfg = root/'session.json'
            prompt = {'hook_event_name':'UserPromptSubmit','permission_mode':'dontAsk','cwd':str(root),
                      'session_id':'synthetic','prompt':'unrecorded synthetic prompt'}

            def request(data):
                stdin = SimpleNamespace(buffer=BytesIO(canonical_bytes(data)))
                with patch('sys.stdin',stdin),redirect_stdout(StringIO()),redirect_stderr(StringIO()):
                    return _hook(files,cfg,config)

            tool = dict(prompt,hook_event_name='PreToolUse',tool_name='Write',
                        tool_input={'file_path':str(root/'outside.ts')})
            with self.assertRaisesRegex(RecordError,'scoped-git-claude-permission-mode-unproven'):
                request(tool)
            for forged in (dict(prompt,permission_mode='default'),dict(prompt,session_id='other'),
                           dict(prompt,cwd=str(root/'wrong'))):
                with self.assertRaisesRegex(RecordError,'scoped-git-claude-permission-mode-unproven'):
                    request(forged)
            self.assertEqual(request(prompt),0)
            verify_prompt_guard(files,cfg,config)
            self.assertNotIn(b'unrecorded synthetic prompt',(root/'prompt-admission.json').read_bytes())
            self.assertEqual(request(tool),2)
            with self.assertRaisesRegex(RecordError,'scoped-git-claude-permission-mode-unproven'):
                request(dict(tool,permission_mode='bypassPermissions'))

    def test_pe_signature_and_complete_read_are_required(self):
        from colvia.platforms.windows_scoped_git import executable_digest
        from hashlib import sha256

        valid = self.image()
        self.assertEqual(executable_digest(BytesIO(valid),len(valid),'agent'),sha256(valid).hexdigest())
        invalid = valid[:64]+b'DATA'+valid[68:]
        with self.assertRaisesRegex(RecordError,'scoped-git-not-executable'):
            executable_digest(BytesIO(invalid),len(invalid),'agent')
        with self.assertRaisesRegex(RecordError,'scoped-git-tool-changed'):
            executable_digest(BytesIO(valid),len(valid)+1,'agent')
        with self.assertRaisesRegex(RecordError,'scoped-git-tool-changed'):
            executable_digest(BytesIO(valid+b'changed'),len(valid),'agent')

    def test_start_pin_uses_the_same_role_and_rejects_changed_digest(self):
        from colvia.platforms import windows_scoped_git as native

        tool = {'path':'C:/fixture/claude.exe','identity':{'size':416_165_024},'sha256':'a'*64}
        files = object()
        runner = native.ScopedRunner(files)
        with patch.object(native,'opened_tool',return_value=nullcontext(dict(tool,sha256='b'*64))) as opened:
            with self.assertRaisesRegex(RecordError,'scoped-git-tool-changed'):
                with runner._pin('agent',tool):
                    self.fail('changed executable was admitted')
        opened.assert_called_once_with(Path(tool['path']),'agent',files=files,expected_machine=0x8664)


    def test_standard_node_directory_is_read_only_for_the_protected_shell(self):
        from colvia.platforms import windows_scoped_git as native

        system = r'C:\Windows'
        installed = r'C:\Program Files\nodejs'
        portable = r'C:\work\node.exe'
        shell = r'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe'
        scratch = Path('scratch')
        runner = native.ScopedRunner(object())
        args = native._ps_command(Path(shell),native._SHELL)
        config = {'shell':shell,'auth_root':'.claude',
                  'tools':{'checker':{'path':installed+r'\node.exe'}}}
        kwargs = {'allowed':('approved.ts',),'seconds':25}
        with (patch.object(native,'_host_env',return_value={'SYSTEMROOT':system}),
              patch.object(native,'program_files',return_value=r'C:\Program Files')):
            routed = json.loads(runner.request_policy('editing',scratch,config,args,**kwargs))
            checker = json.loads(runner.request_policy('sealed',scratch,config,
                                                       [config['tools']['checker']['path'],'test.cjs'],**kwargs))
            config['tools']['checker']['path'] = portable
            other = json.loads(runner.request_policy('editing',scratch,config,args,**kwargs))

        readonly = routed['filesystem']['readonlyPaths']
        env = dict(value.split('=',1) for value in routed['process']['env'])
        self.assertIn(installed,readonly)
        self.assertEqual(routed['filesystem']['readwritePaths'],['scratch','approved.ts'])
        self.assertEqual(routed['filesystem']['deniedPaths'],['.claude'])
        self.assertEqual(env['COLVIA_NPM_CMD'],installed+r'\npm.cmd')
        self.assertEqual(env['NPM_CONFIG_CACHE'],str(scratch/'npm-cache'))
        self.assertEqual(env['CACHE_DIR'],str(scratch))
        self.assertIn(portable,other['filesystem']['readonlyPaths'])
        for policy in (checker,other):
            self.assertNotIn(installed,policy['filesystem']['readonlyPaths'])
            self.assertFalse(any(value.startswith(('COLVIA_NPM_CMD=','CACHE_DIR='))
                                 for value in policy['process']['env']))

    def test_bundled_node_is_separate_from_direct_npm_project_check(self):
        from colvia.platforms import windows_scoped_git as native

        bundled = r'C:\Colvia\tools\node.exe'
        installed = r'C:\Program Files\nodejs'
        system = r'C:\Windows'
        shell = Path(r'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe')
        config = {'shell':str(shell),'auth_root':'.claude','tools':{'checker':{'path':bundled}}}
        runner = native.ScopedRunner(object())
        command = native._ps_command(shell,native._SHELL)
        with (patch.object(native,'program_files',return_value=r'C:\Program Files'),
              patch.object(native,'_host_env',return_value={'SYSTEMROOT':system,'NODE_OPTIONS':'untrusted'})):
            for text in ('npm test','npm.cmd run lint -- --quiet','npm --version'):
                variables = {'COLVIA_PS_SOURCE':native._encoded(text)}
                policy = json.loads(runner.request_policy('editing','scratch',config,command,
                                                          allowed=('approved.ts',),seconds=25,variables=variables))
                env = dict(value.split('=',1) for value in policy['process']['env'])
                self.assertEqual(env['COLVIA_NPM_CMD'],installed+r'\npm.cmd')
                self.assertTrue(env['PATH'].startswith(installed+';'))
                self.assertNotIn('NODE_OPTIONS',env)
                self.assertNotIn('NODE_PATH',env)
                self.assertIn('npm-userconfig',env['NPM_CONFIG_USERCONFIG'])
                self.assertIn(installed,policy['filesystem']['readonlyPaths'])
                self.assertNotIn(bundled,policy['filesystem']['readonlyPaths'])
            for text in ('Get-Content approved.ts','npm test; Get-Content approved.ts',
                         r'C:\Other\npm.cmd test','npm install','npm run lint --prefix other'):
                self.assertIsNone(runner._development_node(config,command,{'COLVIA_PS_SOURCE':native._encoded(text)}))
            self.assertIsNone(runner._development_node(config,[bundled,'check.cjs'],
                                                       {'COLVIA_PS_SOURCE':native._encoded('npm test')}))

    def test_project_npm_requires_the_standard_installed_node_before_audit(self):
        from colvia.platforms import windows_scoped_git as native
        from colvia.platforms.windows_project_npm import INSTALL_GUIDANCE

        request = dict(session_id='session',hook_event_name='PreToolUse',tool_name='PowerShell',
                       tool_input={'command':'npm test'},tool_use_id='tool')
        with (patch.object(native.sys,'stdin',TextIOWrapper(BytesIO(json.dumps(request).encode()))),
              patch.object(native,'program_files',return_value='synthetic-missing-program-files'),
              patch.object(native.audit,'register') as register,
              redirect_stderr(StringIO()) as stderr):
            self.assertEqual(native._hook(object(),Path('config'),{'session':'session'}),2)
            self.assertIn(INSTALL_GUIDANCE,stderr.getvalue())
            register.assert_not_called()

    def test_project_node_publisher_name_does_not_substitute_for_a_verified_signer(self):
        from types import SimpleNamespace
        from colvia.platforms.windows_project_npm import NODE_REQUIRED, verify_project_node
        from colvia.release_protected_tools import windows_node_image

        node, shell = Path('node.exe'), Path('powershell.exe')
        def verify(observation):
            def report(command, **options):
                self.assertIn('Get-AuthenticodeSignature',command[-1])
                self.assertIn('SignerCertificate.RawData',command[-1])
                return SimpleNamespace(code=0,stdout=json.dumps(observation).encode(),stderr=b'')

            verify_project_node(node,shell,report,lambda shell,body: [str(shell),body],
                                lambda path: repr(str(path)),{})
        base = dict(status='Valid',type='Authenticode',signer='OpenJS Foundation',version=[24,22,3])
        verify(dict(base,leaf=windows_node_image('x64').signer))
        verify(dict(base,leaf=windows_node_image('arm64').signer))
        for observation in (dict(base,leaf='f'*64),dict(base,leaf=None),
                            dict(base,leaf=windows_node_image('x64').signer,version=[True,22,3])):
            with self.assertRaisesRegex(RecordError,NODE_REQUIRED):
                verify(observation)

    def test_npm_entry_must_be_an_ordinary_single_link_file(self):
        from colvia.platforms import windows_scoped_git as native

        runner = native.ScopedRunner(object())
        with patch('colvia.platforms.windows_observation.Observer') as observer:
            observer.return_value.opened.side_effect = [
                nullcontext((1,{'directory':False,'links':1})),
                nullcontext((2,{'directory':False,'links':2})),
            ]
            with self.assertRaisesRegex(RecordError,'scoped-git-npm-entry-unqualified'):
                with runner._pin_npm('nodejs'):
                    self.fail('npm with an unsafe entry was admitted')


class Runner:
    def __init__(self):
        self.starts = 0
        self.known_failure = False
        self.checks = 0
        self.exit = 0
        self.protected = True
        self.closed = True

    def inspect_tools(self, tools):
        assert set(tools) == {'mxc','agent','checker'}

    def start(self, directory, plan):
        self.starts += 1
        if self.known_failure:
            return {'closed':True,'protected':False,'child':'not-launched','reason':'launch-failed'}
        target = directory/'editing'/plan['target']
        assert target.read_bytes() == b'Owner edit; value = 40;\n'
        target.write_bytes(b'Owner edit; value = 42;\n')
        return {'protected':self.protected,'closed':self.closed,'child':'closed',
                'probe_sha256':'a'*64,'output':'uncertified in-session output'}

    def check(self, sealed, scratch, plan, inputs):
        self.checks += 1
        assert plan['argv'] == ['check.ts']
        assert inputs[plan['target']] == (sealed/plan['target']).read_bytes()
        assert (sealed/'check.ts').read_bytes() == b'committed check\n'
        assert scratch.is_dir()
        return {'exit':self.exit,'stdout':'sealed check output','stderr':''}


class ScopedGitTests(GitFixture, MoveFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.target = self.root/'value.ts'
        self.checker = self.root/'check.ts'
        self.target.write_bytes(b'Base, value = 39;\n')
        self.checker.write_bytes(b'committed check\n')
        self.command('add','value.ts','check.ts')
        self.command('commit','-qm','Synthetic approved scope')
        self.manager_fixture(self.home,self.git)
        self.connect()
        (self.root/'.colvia-synthetic-scoped-git').write_bytes(b'colvia-scoped-git-synthetic-v1\n')
        # Bind the checker to the real base class before replacing the runner.
        # A first import under patch otherwise leaves a Mock subclass in sys.modules.
        from colvia.platforms import windows_codex_sealed_check
        self.runner = Runner()
        runner = patch('colvia.platforms.windows_scoped_git.ScopedRunner',return_value=self.runner)
        runner.start()
        self.addCleanup(runner.stop)
        self.target.write_bytes(b'Owner edit; value = 40;\n')
        self.peer = self.root/'report.md'
        self.peer.write_bytes(b'Peer staged content\n')
        self.command('add','report.md')
        self.peer.write_bytes(b'Peer working change\n')
        self.index = (self.root/'.git/index').read_bytes()
        self.work_name = 'fixture'

    def scoped_args(self, action, *extra, operation=None):
        argv = ['--source-development','--json','--root',str(self.root),
               '--authority',str(self.authority.root),'--project',self.project,
               '--workspace',self.workspace,'--git',str(self.git.executable)]
        if operation is not None:
            argv.extend(['--operation',operation])
        return [*argv,'scoped-git',action,self.work_name,*extra]

    def cli(self, action, *extra, operation=None, error=None):
        out=StringIO()
        with redirect_stdout(out):
            result = main(self.scoped_args(action,*extra,operation=operation))
        data = json.loads(out.getvalue())
        self.assertEqual(data.get('error'),error,data)
        self.assertEqual(result,0 if error is None else 2,data)
        return data

    def plan(self):
        executable = str(self.git.executable)
        return self.cli('plan','--synthetic-opt-in','--target','value.ts','--title','Fix a synthetic value','--input','check.ts',
            '--arg','check.ts','--mxc',executable,'--agent',executable,'--checker',executable)

    def ready(self):
        plan = self.plan()
        self.cli('approve','--receipt',plan['receipt'],'--statement','Owner approved the exact plan')
        return self.cli('start')

    @unittest.skipUnless(sys.platform == 'darwin', 'Darwin no-overwrite rename')
    def test_closed_check_failures_reclaim_only_owned_inputs(self):
        reference = b'// ' + b'x' * (2 * 1024 * 1024 - 4) + b'\n'
        self.checker.write_bytes(reference)
        self.command('add','--','check.ts')
        self.command('commit','-qm','Large synthetic input','--','check.ts')
        self.index = (self.root/'.git/index').read_bytes()
        self.ready()
        preserved = []

        def fail(sealed, scratch, plan, inputs):
            self.assertEqual((sealed/'check.ts').read_bytes(), reference)
            sidecar = scratch/'failure-output.txt'
            sidecar.write_bytes(b'private synthetic check diagnostic')
            preserved.append(sidecar)
            return dict(exit=1, stdout='', stderr='failed check', closure_verified=True)

        def copies():
            return list(self.authority.root.glob('scope-*/check-*/inputs/check.ts'))

        with patch.object(self.runner,'check',side_effect=fail):
            for _ in range(3):
                self.cli('submit', error='scoped-git-check-failed')
                self.assertEqual(copies(), [])
        self.assertEqual(self.projection().read_bytes(), b'Owner edit; value = 42;\n')
        self.assertEqual(len(preserved), 3)
        self.assertTrue(all(path.read_bytes() == b'private synthetic check diagnostic' for path in preserved))
        self.assertEqual(self.cli('view')['state'], 'session')
        self.original_and_index()
        def pass_check(sealed, scratch, plan, inputs):
            self.assertEqual((sealed/'check.ts').read_bytes(), reference)
            return dict(exit=0, stdout='passed check', stderr='', closure_verified=True)
        with patch.object(self.runner,'check',side_effect=pass_check):
            self.assertIn('receipt', self.cli('submit'))

    @unittest.skipUnless(sys.platform == 'darwin', 'Darwin no-overwrite rename')
    def test_check_retains_unclosed_replaced_and_changed_inputs(self):
        self.ready()
        copies = []

        def fail(sealed, scratch, plan, inputs):
            candidate = sealed/'check.ts'
            copies.append(candidate)
            if len(copies) == 1:
                return dict(exit=1, stdout='', stderr='unconfirmed close')
            if len(copies) == 2:
                candidate.unlink()
                self.authority.files.create(candidate, inputs['check.ts'])
            else:
                candidate.write_bytes(b'modified')
            return dict(exit=1, stdout='', stderr='failed check', closure_verified=True)

        with patch.object(self.runner,'check',side_effect=fail):
            for _ in range(3):
                self.cli('submit', error='scoped-git-check-failed')
        self.assertEqual([path.read_bytes() for path in copies], [self.checker.read_bytes()]*2+[b'modified'])
        self.assertEqual(self.cli('view')['state'], 'session')
        self.original_and_index()


    @unittest.skipUnless(sys.platform == 'darwin', 'Darwin no-overwrite rename')
    def test_committed_review_retires_owned_check_inputs_and_keeps_history(self):
        reference = b'// ' + b'x' * (2 * 1024 * 1024 - 4) + b'\n'
        self.checker.write_bytes(reference)
        self.command('add','--','check.ts')
        self.command('commit','-qm','Large synthetic check input','--','check.ts')
        self.index = (self.root/'.git/index').read_bytes()
        self.ready()
        observed = {}

        def checker(sealed, scratch, plan, inputs):
            self.assertEqual((sealed/'check.ts').read_bytes(), reference)
            self.assertEqual(set(p.name for p in sealed.iterdir()), {'check.ts', 'value.ts'})
            observed['root'] = sealed
            observed['log'] = scratch/'sample.log'
            observed['log'].write_bytes(b'Keep this checker diagnostic')
            return dict(exit=0,stdout='Passed',stderr='',closure_verified=True)

        with patch.object(self.runner,'check',side_effect=checker):
            review = self.cli('submit')
        self.assertEqual(list(observed['root'].iterdir()), [])
        self.assertEqual(observed['log'].read_bytes(), b'Keep this checker diagnostic')
        self.assertEqual(self.target.read_bytes(),b'Owner edit; value = 40;\n')
        self.original_and_index()
        body = b'Owner edit; value = 42;\n'
        self.assertEqual(list(self.authority.root.glob('scope-*/editing/value.ts')), [])
        self.assertEqual(self.cli('view','--revision','1')['reviewed'].encode(), body)
        self.assertEqual(self.accept(review)['state'], 'acceptance')
        self.assertEqual(self.target.read_bytes(), body)
        self.assertEqual(self.cli('view','--revision','1')['reviewed'].encode(), body)
        self.original_and_index()

    @unittest.skipUnless(sys.platform == 'darwin', 'Darwin no-overwrite rename')
    def test_successful_check_with_unknown_closure_or_replaced_input_preserves_it(self):
        observed = {}
        for replacement in (False, True):
            self.work_name = f'closure-or-replacement-{int(replacement)}'
            self.ready()

            def checker(sealed, scratch, plan, inputs):
                observed['candidate'] = candidate = sealed/'check.ts'
                observed['other'] = sealed/'value.ts'
                if replacement:
                    candidate.unlink()
                    self.authority.files.create(candidate,inputs['check.ts'])
                return dict(exit=0,stdout='Passed',stderr='',closure_verified=replacement)

            with patch.object(self.runner,'check',side_effect=checker):
                review = self.cli('submit')
            self.assertEqual(review['state'], 'submission')
            self.assertEqual(observed['candidate'].read_bytes(),self.checker.read_bytes())
            self.assertEqual(observed['other'].exists(),not replacement)
        self.original_and_index()

    @unittest.skipUnless(sys.platform == 'darwin', 'Darwin no-overwrite rename')
    def test_check_inputs_survive_a_failed_submission_publication(self):
        self.ready()
        observed = {}

        def checker(sealed, scratch, plan, inputs):
            observed['paths'] = sorted(sealed.iterdir())
            self.projection().write_bytes(b'Changed after check began')
            return dict(exit=0,stdout='Passed',stderr='',closure_verified=True)

        with patch.object(self.runner,'check',side_effect=checker):
            self.cli('submit',error='scoped-git-candidate-changed')
        self.assertEqual([p.name for p in observed['paths']], ['check.ts', 'value.ts'])
        self.assertEqual(observed['paths'][0].read_bytes(),self.checker.read_bytes())
        self.assertEqual(observed['paths'][1].read_bytes(),b'Owner edit; value = 42;\n')
        self.assertEqual(self.cli('view')['state'], 'session')
        self.original_and_index()


    @unittest.skipUnless(sys.platform == 'darwin', 'Darwin no-overwrite rename')
    def test_owned_editing_copies_are_recreated_from_reviews_on_consecutive_revisions(self):
        cases = [b'Revised locally; value = 41;\n',
                 b'Revised locally; value = 42;\n',
                 b'Revised locally; value = 43;\n']
        starting = [self.target.read_bytes(), *cases[:-1]]
        scopes = []

        def start(directory, plan):
            index = len(scopes)
            scopes.append(directory)
            copy = directory/'editing'
            self.assertEqual((copy/'value.ts').read_bytes(),starting[index])
            self.assertEqual((copy/'check.ts').read_bytes(),self.checker.read_bytes())
            (copy/'value.ts').write_bytes(cases[index])
            (directory/'scratch'/'worker-note').write_bytes(b'Synthetic recovery note')
            return dict(protected=True,closed=True,child='closed',probe_sha256='a'*64)

        def check(sealed, scratch, plan, inputs):
            return dict(exit=0,stdout='Passed',stderr='',closure_verified=True)

        with patch.object(self.runner,'start',side_effect=start), \
                patch.object(self.runner,'check',side_effect=check):
            start_status = self.ready()
            self.assertNotIn('editing_copy_inventory_sha256',start_status['session'])
            for index,body in enumerate(cases,1):
                review = self.cli('submit')
                self.assertEqual(review['reviewed'].encode(),body)
                self.assertEqual(list((scopes[-1]/'editing').iterdir()),[])
                self.assertTrue((scopes[-1]/'start-outcome.json').is_file())
                self.assertTrue((scopes[-1]/'scratch'/'worker-note').is_file())
                for number in range(1,index+1):
                    self.assertEqual(self.cli('view','--revision',str(number))['reviewed'].encode(), cases[number-1])
                if index < len(cases):
                    self.cli('revise','--receipt',review['revise_receipt'],'--statement','Revise the last review')
                    self.cli('start')
        self.assertEqual(self.target.read_bytes(),starting[0])
        self.assertEqual(len(set(scopes)),len(cases))
        self.assertEqual(self.accept(review)['state'],'acceptance')
        self.assertEqual(self.target.read_bytes(),cases[-1])
        self.original_and_index()

    @unittest.skipUnless(sys.platform == 'darwin', 'Darwin no-overwrite rename')
    def test_scope_replacement_blocks_submission_and_preserves_interrupted_editing(self):
        self.ready()
        scope = self.projection().parent.parent
        moved = scope.with_name('displaced-scope')
        scope.rename(moved)
        self.authority.files.create_directory(scope)

        def check(sealed, scratch, plan, inputs):
            return dict(exit=0,stdout='Passed',stderr='',closure_verified=True)

        with patch.object(self.runner,'check',side_effect=check) as checker:
            self.cli('submit',error='scoped-git-edit-identity')
            self.assertFalse(checker.called)
            self.assertEqual((moved/'editing'/'value.ts').read_bytes(),b'Owner edit; value = 42;\n')
            scope.rmdir()
            moved.rename(scope)
            self.assertEqual(self.cli('view')['state'],'session')
            review = self.cli('submit')
        self.assertEqual(list((scope/'editing').iterdir()),[])
        self.assertEqual(self.accept(review)['state'],'acceptance')
        self.original_and_index()

    @unittest.skipUnless(sys.platform == 'darwin', 'Darwin no-overwrite rename')
    def test_editing_retirement_leaves_replaced_clones_and_unknown_files(self):
        self.ready()
        copy = self.projection().parent
        replaced = copy/'check.ts'
        duplicate = copy/'not-in-the-approved-copy'
        self.authority.files.create(duplicate,self.checker.read_bytes())
        os.replace(duplicate,replaced)
        duplicate.write_bytes(b'Separate evidence')

        with patch.object(self.runner,'check',return_value=dict(exit=0,stdout='Passed',stderr='',closure_verified=True)):
            review = self.cli('submit')
        self.assertEqual(review['state'],'submission')
        self.assertFalse((copy/'value.ts').exists())
        self.assertEqual(replaced.read_bytes(),self.checker.read_bytes())
        self.assertEqual(duplicate.read_bytes(),b'Separate evidence')
        self.original_and_index()

    @unittest.skipUnless(sys.platform == 'darwin', 'Darwin no-overwrite rename')
    def test_editing_retirement_preserves_legacy_tampered_and_unclosed_copies(self):
        from colvia.scoped_copy_retention import EditingCopies

        for mode in ('legacy','tampered','unclosed'):
            with self.subTest(mode=mode):
                before = set(self.authority.root.glob('scope-*'))
                self.work_name = mode
                if mode == 'legacy':
                    with patch.object(EditingCopies,'save',return_value=None):
                        self.ready()
                else:
                    self.ready()
                scope, = set(self.authority.root.glob('scope-*'))-before
                if mode == 'tampered':
                    (scope/'edit-ownership.json').write_bytes(b'{}')
                with patch.object(self.runner,'check',
                                  return_value=dict(exit=0,stdout='Passed',stderr='',closure_verified=mode!='unclosed')):
                    self.assertEqual(self.cli('submit')['state'],'submission')
                self.assertEqual((scope/'editing'/'value.ts').read_bytes(),b'Owner edit; value = 42;\n')
                self.assertEqual((scope/'editing'/'check.ts').read_bytes(),self.checker.read_bytes())
        self.original_and_index()

    def accept(self, revision, **kwargs):
        return self.cli('accept','--receipt',revision['receipt'],'--statement','Accept exact revision',**kwargs)

    def git_candidate(self, action='prepare', operation='commit-review', *, message='Update value', receipt=None,
                      error=None, work=None):
        from test_foundation_git_candidate import AUTHOR
        private = self.home/'integration'
        private.mkdir(mode=0o700, exist_ok=True)
        prefix = self.scoped_args('view')
        args = prefix[:prefix.index('scoped-git')] + [
            'git-integration', action, operation, '--scratch', str(private)]
        if action == 'prepare':
            args += ['--work', work or self.work_name, '--message', message, '--author-name', AUTHOR['name'],
                     '--author-email', AUTHOR['email'], '--author-date', AUTHOR['date']]
        if action == 'apply':
            args += ['--receipt', receipt, '--statement', 'Record only the displayed change']
        if action == 'recover':
            args += ['--statement', 'Check the recorded outcome']
        out = StringIO()
        # Use the registered fixture Git with user/system config isolated.
        with patch('colvia.cli.Git', return_value=self.git), redirect_stdout(out):
            status = main(args)
        data = json.loads(out.getvalue())
        self.assertEqual(data.get('error'), error, data)
        self.assertEqual(status, 2 if error else 0, data)
        return data

    def test_git_preview_only_after_protected_acceptance_and_separate_approval(self):
        import base64
        self.ready()
        submitted = self.cli('submit')
        old = self.command('rev-parse','HEAD')
        self.git_candidate(error='git-accepted-result-required')
        self.accept(submitted)
        self.command('config','filter.lfs.required','true')
        self.command('config','core.autocrlf','true')
        preview = self.git_candidate()
        self.assertEqual(preview['state'], 'prepared')
        self.assert_git_schema_boundary()
        self.assertEqual(self.git_candidate('show')['receipt'], preview['receipt'])
        self.assertEqual(preview['files'], ['value.ts'])
        self.assertEqual(preview['unchecked_assets'], {})
        self.assertEqual(preview['message'], 'Update value')
        diff = base64.b64decode(preview['diff_base64'], validate=True)
        self.assertEqual(sha256(diff).hexdigest(),preview['diff_sha256'])
        self.assertIn(b'Owner edit; value = 42;',diff)
        self.assertNotIn(b'Peer staged',diff)
        other = self.git_candidate(operation='alternate', message='New message')
        self.git_candidate('apply', receipt=other['receipt'], error='git-integration-review-changed')
        self.assertEqual(old, self.command('rev-parse','HEAD'))
        self.original_and_index()
        result = self.git_candidate('apply', receipt=preview['receipt'])
        self.assertEqual(result['commit'],preview['commit'])
        self.assertEqual(self.command('show','HEAD:value.ts'),self.target.read_bytes())
        self.assertEqual(self.command('diff','--cached','--name-only'),b'report.md\n')
        self.assertEqual(self.command('show',':report.md'), b'Peer staged content\n')
        self.assertEqual(self.peer.read_bytes(), b'Peer working change\n')
        self.assertEqual(self.git_candidate('recover'),result)

    def assert_git_schema_boundary(self):
        from dataclasses import replace
        from colvia.codec import encode_envelope
        from colvia.git_integration import key
        from colvia.records import application_registry, link
        from colvia.scoped_git_records import select_work_head
        registry = application_registry()
        with closing(self.authority.store()) as store:
            state = store.head(key('commit-review'))
            plan_ref = link(registry.inspect(state,store.load(state),required=True),'plan')
            plan = registry.inspect(plan_ref,store.load(plan_ref),required=True)
            self.assertEqual(plan_ref.version,2)
            broken = dict(plan.payload, links=dict(plan.payload['links'], accepted=[len(plan.edges)]))
            with self.assertRaisesRegex(RecordError,'invalid-edge-index'):
                registry.inspect(*encode_envelope(plan_ref.kind,2,broken,plan.edges),required=True)
            invalid = dict(plan.payload,works=[])
            with self.assertRaisesRegex(RecordError,'git-work-selection-invalid'):
                registry.inspect(*encode_envelope(plan_ref.kind,2,invalid,plan.edges),required=True)
            downgraded = encode_envelope(plan_ref.kind,1,plan.payload,plan.edges)
            with self.assertRaisesRegex(RecordError,'dependency-kind-mismatch'):
                registry.inspect(*downgraded,required=True)
            edges = list(plan.edges)
            i, = plan.payload['links']['accepted']
            edges[i] = replace(edges[i],ref=replace(edges[i].ref,kind='work.head'))
            wrong = encode_envelope(plan_ref.kind,2,plan.payload,tuple(edges))
            with self.assertRaisesRegex(RecordError,'git-protected-acceptance-required'):
                registry.inspect(*wrong,required=True)
            with self.assertRaisesRegex(RecordError,'work-selection-ambiguous'):
                select_work_head(lambda _: state, self.work_name)

    def test_git_protected_stops_on_failed_check_and_changed_files(self):
        self.ready()
        self.accept(self.cli('submit'))
        old = self.command('rev-parse','HEAD')
        secret = 'ghp_' + 'SyntheticOnlyForTest12'*2
        failure = self.git_candidate(message=secret,error='git-credential-blocked')
        self.assertNotIn(secret, json.dumps(failure))
        self.assertEqual(failure['finding']['location'],'commit-message')
        with patch('colvia.git_integration.screen_candidate', side_effect=RecordError('git-attributes-unavailable')):
            self.git_candidate(error='git-attributes-unavailable')
        self.command('config','filter.synthetic.clean','touch invoked')
        attrs=self.root/'.git/info/attributes'
        attrs.write_text('value.ts filter=synthetic\n')
        self.git_candidate(error='git-transform-not-supported')
        self.assertFalse((self.root/'invoked').exists())
        attrs.unlink()
        self.command('config','--unset','filter.synthetic.clean')
        self.target.chmod(0o755)
        self.git_candidate(error='git-accepted-files-changed')
        self.target.chmod(0o644)
        previous = self.target.read_bytes()
        self.target.unlink()
        self.target.symlink_to(self.checker.name)
        self.git_candidate(error='git-accepted-files-changed')
        self.target.unlink()
        self.target.write_bytes(previous)
        approved = self.git_candidate(operation='after-repair')
        self.target.write_bytes(b'Edited after preview\n')
        self.git_candidate('apply','after-repair', receipt=approved['receipt'], error='git-integration-context-changed')
        self.assertEqual(old,self.command('rev-parse','HEAD'))
        self.original_and_index()
        self.target.write_bytes(previous)
        self.command('add','report.md')
        changed = (self.root/'.git/index').read_bytes()
        self.git_candidate('apply','after-repair',receipt=approved['receipt'],error='git-integration-context-changed')
        self.assertEqual(old,self.command('rev-parse','HEAD'))
        self.assertEqual(changed,(self.root/'.git/index').read_bytes())

    def test_git_protected_change_set_uses_only_reviewed_postimages(self):
        exe = str(self.git.executable)
        plan = self.cli('plan','--synthetic-opt-in','--add','new.ts','--delete','value.ts',
                        '--title','Replace selected file','--input','check.ts','--arg','check.ts',
                        '--mxc',exe,'--agent',exe,'--checker',exe)
        self.cli('approve','--receipt',plan['receipt'],'--statement','Approve replacement')
        def edit(directory, plan):
            (directory/'editing'/'new.ts').write_bytes(b'New synthetic content\n')
            return dict(protected=True,closed=True,child='closed',probe_sha256='a'*64)
        with patch.object(self.runner,'start',side_effect=edit), patch.object(self.runner,'check',
                return_value=dict(exit=0,stdout='checked',stderr='')):
            self.cli('start')
            review = self.cli('submit')
        self.accept(review)
        self.assertFalse(self.target.exists())
        self.target.write_bytes(b'Unexpected recreation\n')
        self.git_candidate(error='git-accepted-files-changed')
        self.target.unlink()
        preview = self.git_candidate()
        self.assertEqual(preview['files'],['new.ts','value.ts'])
        self.git_candidate('apply',receipt=preview['receipt'])
        self.assertEqual(self.command('show','HEAD:new.ts'),b'New synthetic content\n')
        self.assertNotIn(b'value.ts',self.command('ls-tree','--name-only','HEAD').splitlines())

    def test_git_protected_file_refusal_and_recovery(self):
        from colvia.platforms.darwin_git import DarwinGit
        from colvia.git_integration import GitIntegration
        secret = 'ghp_' + 'SyntheticOnlyForTest12'*2
        self.ready()
        self.projection().write_bytes(secret.encode() + b'\n')
        self.accept(self.cli('submit'))
        old = self.command('rev-parse','HEAD')
        blocked = self.git_candidate(error='git-credential-blocked')
        self.assertNotIn(secret, json.dumps(blocked))
        self.assertEqual(blocked['finding']['location'], 'value.ts')
        self.assertEqual(old,self.command('rev-parse','HEAD'))
        self.original_and_index()
        self.work_name = 'corrected'
        self.target.write_bytes(b'Owner edit; value = 40;\n')
        self.ready()
        self.git_candidate(error='git-accepted-result-required')
        self.accept(self.cli('submit'))
        preview = self.git_candidate(operation='corrected-preview')
        with closing(self.authority.store()) as store:
            workspace = LocalWorkspace(store,self.root,self.workspace,git=self.git,
                                       locator_reader=lambda: read_locator(str(self.root), self.git))
            service = GitIntegration(store,workspace,DarwinGit(self.root,self.home/'integration',self.git,create=False))
            def interrupt(phase):
                if phase == 'ref-observed':
                    raise RuntimeError('fixture interruption')
            with self.assertRaisesRegex(RuntimeError,'fixture interruption'):
                service.apply('corrected-preview', receipt=preview['receipt'],statement='Approve correction',
                              event=interrupt)
        recovered = self.git_candidate('recover','corrected-preview')
        self.assertEqual(recovered['commit'],preview['commit'])
        self.assertEqual(self.command('show','HEAD:value.ts'),self.target.read_bytes())
        self.assertEqual(self.command('show',':report.md'),b'Peer staged content\n')

    def projection(self):
        return next(self.authority.root.glob('scope-*/editing/value.ts'))

    def original_and_index(self):
        self.assertEqual(self.peer.read_bytes(),b'Peer working change\n')
        self.assertEqual((self.root/'.git/index').read_bytes(),self.index)
        self.assertEqual(self.command('show',':report.md'),b'Peer staged content\n')

    def test_apply_reviewed_bytes_only_and_replay_without_duplicate(self):
        self.ready()
        self.cli('start',error='scoped-git-start-already-reserved')
        self.assertEqual(self.runner.starts,1)
        revision = self.cli('submit')
        self.assertEqual(self.runner.checks,1)
        self.assertEqual(revision['reviewed'],'Owner edit; value = 42;\n')
        self.assertEqual(revision['check_output']['stdout'],'sealed check output')
        self.assertEqual(revision['check']['meaning'],'observed-exit-and-output-for-bound-inputs')
        self.projection().write_bytes(b'Unreviewed edit after submission\n')
        self.accept({'receipt':'wrong'},error='scoped-git-receipt-changed')
        accepted = self.accept(revision)
        replay = self.accept(revision)
        self.assertEqual(accepted['acceptance'],replay['acceptance'])
        self.assertEqual(self.target.read_bytes(),b'Owner edit; value = 42;\n')
        self.original_and_index()

    def test_live_claude_approval_binds_policy_and_seal_uses_started_version(self):
        from colvia.managed_scoped_git import claude_installed_policy
        from colvia.scoped_git_records import WINDOWS_EXPANDED_AUDITED_PROFILES
        from colvia.platforms.windows_scoped_git import _prompt_guard

        policy = claude_installed_policy()
        profile = WINDOWS_EXPANDED_AUDITED_PROFILES['arm64']
        admitted = {'agent':'claude-code','os':'windows','architecture':'arm64',
                    'profile':profile,'runtime_manifest_sha256':'b'*64}
        executable = str(self.git.executable)
        started_version = '2.1.340 (Claude Code)'
        started_sha = 'd'*64
        after = b'Owner edit; value = 42;\n'
        runner = ScopedRunner(self.authority.files, managed_entry=Mock(pointer={'manifest_sha256':'b'*64}))
        foundation = Mock()
        runner._provisioned_tools = Mock(return_value=foundation)
        runner._pinned_tool_paths = Mock(return_value={'checker':'signed-slot/node.exe','mxc':'signed-slot/wxc-exec.exe'})
        foundation.claude_login_root.return_value = Path('/private-test-login')
        runner._claude_runtime = Mock(side_effect=AssertionError('closed run reopened Claude'))
        runner._signed_container_shell = Mock(return_value='signed-shell')
        runner._check = Mock(return_value={'exit':0,'stdout':'sealed','stderr':''})

        def start(directory, plan):
            self.assertEqual(plan['tools']['agent'],policy)
            resolved = dict(plan['tools'],agent={'path':'C:/Example/Claude/claude.exe','sha256':started_sha})
            config = {'tools':resolved,'session':'fixture','agent_version':started_version,
                      'auth_root':'/private-test-login'}
            raw = canonical_bytes(config)
            self.authority.files.create(directory/'session.json',raw)
            self.authority.files.create(directory/'prompt-admission.json',_prompt_guard(config))
            (directory/'editing'/'value.ts').write_bytes(after)
            return {'closed':True,'child':'closed','protected':True,'session':'fixture',
                    'profile':profile,'probe_sha256':'c'*64,'agent_version':started_version,
                    'mxc_sha256':resolved['mxc']['sha256'],'shell_calls':{'count':0,'sha256':'e'*64},
                    'claude_launch':dict(resolved['agent'],version=started_version,
                                        config_sha256=sha256(raw).hexdigest())}

        def admit(checked_tools):
            # The supplier hash in this fixture differs from the retained
            # release image. Admission must see the already verified policy.
            if checked_tools['agent'] != policy:
                raise RecordError('scoped-git-agent-cli-unverified')
            return admitted

        def approve_installed_image(tool):
            self.assertEqual(tool['path'], executable)
            self.assertEqual(len(tool['sha256']), 64)
            return policy, '2.1.333 (Claude Code)'

        with closing(self.authority.store(readonly=True)) as store:
            service = ScopedGitWork(store,self.work(store).workspace,self.authority,runner=self.runner)
            service.admit = admit
            service.approved_agent_policy = approve_installed_image
            with self.assertRaisesRegex(RecordError, 'scoped-git-agent-cli-unverified'):
                service.plan(None,self.work_name,['value.ts'],'Change one protected file',
                             ['check.ts'],['check.ts'],mxc=executable,agent=executable,checker=executable,
                             preview=True,automatic_agent=False)
            with patch.object(self.runner, 'inspect_tools', wraps=self.runner.inspect_tools) as inspect:
                proposal = service.plan(None,self.work_name,['value.ts'],'Change one protected file',
                                        ['check.ts'],['check.ts'],mxc=executable,agent=executable,checker=executable,
                                        preview=True)
                self.assertEqual(inspect.call_args.args[0]['agent']['path'], executable)
            self.assertEqual(proposal['agent_policy'], policy)
            self.assertIsNone(store.head(PREFIX+self.work_name))

        with closing(self.authority.store()) as store:
            service = ScopedGitWork(store,self.work(store).workspace,self.authority,runner=self.runner)
            service.admit = admit
            service.approved_agent_policy = approve_installed_image
            plan = service.plan('cl-plan',self.work_name,['value.ts'],'Change one protected file',
                                ['check.ts'],['check.ts'],mxc=executable,agent=executable,checker=executable)
            self.assertEqual(plan['tools']['agent'],policy)
            self.assertNotIn('2.1.333 (Claude Code)',json.dumps(plan))
            _, chain = service.get(self.work_name)
            self.assertEqual(chain['plan'].ref.version,7)
            self.assertIn('schema:scoped-git.plan:7',store.requirements()['write'])
            service.approve('cl-approve',self.work_name,plan['receipt'],'Approve only value.ts')
            with patch.object(self.runner,'start',start):
                session = service.start('cl-start',self.work_name)
            self.assertEqual(session['session']['claude_launch']['sha256'],started_sha)
            self.assertEqual(session['session']['claude_launch']['version'],started_version)
            _, chain = service.get(self.work_name)
            directory = service.edit_root(chain['start'])
            cfg = directory/'session.json'
            raw = cfg.read_bytes()
            with patch.object(runner,'preflight',side_effect=AssertionError('must not start current Claude')), \
                 patch.object(self.runner,'check_started',runner.check_started,create=True):
                # Substituting the recorded agent, or any config byte, cannot create a review.
                cfg.write_bytes(raw.replace(started_sha.encode(),b'f'*64))
                with self.assertRaisesRegex(RecordError,'scoped-git-agent-launch-unproven'):
                    service.submit('cl-tampered',self.work_name)
                self.assertNotIn('submission',service.view(self.work_name))
                cfg.write_bytes(raw)
                review = service.submit('cl-submit',self.work_name)
            self.assertEqual(review['reviewed'],{'value.ts':after.decode()})
            self.assertEqual(review['session']['claude_launch'],session['session']['claude_launch'])
            self.assertEqual(runner._check.call_args.args[-1].keys(),{'mxc','checker'})
            foundation.find_live_claude.assert_not_called()
            foundation.verify_foundation.assert_called_once()
            self.assertEqual(self.target.read_bytes(),b'Owner edit; value = 40;\n')
            self.original_and_index()

    def test_arm64_file_v4_keeps_codex_status_through_acceptance(self):
        from colvia.presentation import human

        before = b'Owner edit; value = 40;\n'
        after = b'Owner edit; value = 42;\n'
        profile = 'colvia-scoped-windows'
        agent = str(self.git.executable)

        def start(directory, plan):
            self.assertEqual(list(plan['preimages']), ['value.ts'])
            path = directory/'editing'/'value.ts'
            self.assertEqual(path.read_bytes(), before)
            path.write_bytes(after)
            return {
                'closed': True, 'protected': True, 'child': 'closed', 'profile': profile,
                'probe_sha256': 'a'*64, 'provider_policy_status': 'unconfirmed',
            }

        def check(sealed, scratch, plan, inputs):
            self.assertEqual(inputs, {'check.ts': b'committed check\n', 'value.ts': after})
            self.assertEqual((sealed/'value.ts').read_bytes(), after)
            return {'exit': 0, 'stdout': 'sealed', 'stderr': ''}

        with closing(self.authority.store()) as store:
            workspace = self.work(store).workspace
            service = ScopedGitWork(store, workspace, self.authority, runner=self.runner)
            service.admit = lambda _: {'agent': 'codex', 'os': 'windows', 'architecture': 'arm64',
                                       'profile': profile, 'runtime_manifest_sha256': 'b'*64}
            plan = service.plan('arm-plan', self.work_name, ['value.ts'], 'One protected file',
                                ['check.ts'], ['check.ts'], mxc=agent, agent=agent, checker=agent)
            service.approve('arm-approve', self.work_name, plan['receipt'], 'Approve exactly value.ts')
            with patch.object(self.runner, 'start', start), patch.object(self.runner, 'check', check):
                service.start('arm-start', self.work_name)
                review = service.submit('arm-submit', self.work_name)
            self.assertEqual(self.target.read_bytes(), before)
            self.original_and_index()

            for shown in (review, service.view(self.work_name), service.view(self.work_name, 1)):
                self.assertEqual(shown['submission_version'], 4)
                self.assertEqual(shown['provider_policy_status'], 'unconfirmed')
                self.assertEqual(shown['reviewed'], {'value.ts': after.decode()})
                self.assertIn('Codex 최종 판정 미확인', human(shown))
                self.assertIn('안전 정책 승인은 확인되지 않았습니다', human(shown))
                self.assertIn('수락 여부를 결정', human(shown))
                with patch('colvia.ui_language.language_status', return_value={'language':'en'}):
                    self.assertIn('could not confirm safety approval', human(shown))
                    self.assertNotIn('could not confirm safety approval',
                                     human(dict(shown, provider_policy_status='confirmed')))
            with self.assertRaisesRegex(RecordError, 'scoped-git-receipt-changed'):
                service.apply('arm-wrong', self.work_name, 'wrong', 'Accept exact review')
            self.assertEqual(self.target.read_bytes(), before)
            accepted = service.apply('arm-apply', self.work_name, review['receipt'], 'Accept exact review')
            self.assertEqual(accepted['provider_policy_status'], 'unconfirmed')
            self.assertEqual(accepted['submission'], review['submission'])
            self.assertEqual(self.target.read_bytes(), after)
            self.original_and_index()

    def test_windows_codex_revised_review_accepts_with_retired_agent_only_when_proved(self):
        from colvia import managed_scoped_git as admission
        from colvia.platforms.windows_codex_managed_runner import ManagedCodexRunner
        from colvia.platforms.windows_codex_sealed_check import sealed_input_digest
        from colvia.platforms.windows_codex_start_bridge import _approved_reservation
        from colvia.records import link
        from colvia.scoped_git import tool_identity

        base = b'Owner edit; value = 40;\n'
        first = b'First review; value = 41;\n'
        final = b'Second review; value = 42;\n'
        profile = 'colvia-scoped-windows'
        original_manifest, new_manifest = 'a'*64, 'b'*64
        runner = self.runner
        for arch, expanded in (('x64',False),('arm64',False),('x64',True),('arm64',True)):
            with self.subTest(arch=arch, expanded=expanded), closing(self.authority.store()) as store:
                self.target.write_bytes(base)
                suffix = f'{arch}-{int(expanded)}'
                work = 'review-'+suffix
                key = ('windows',arch,'codex')
                slots = Mock()
                entry = SimpleNamespace(home=SimpleNamespace(root=self.home, os_name='windows', slots=slots),
                                        pointer={'manifest_sha256':original_manifest}, lease=Mock())
                workspace = self.work(store).workspace
                service = ScopedGitWork(store,workspace,self.authority,runner=runner)
                agent_path = r'C:\Official\Codex\0.175.0\bin\codex.exe'
                pins = dict(admission.qualified_profile(('windows',arch,'claude-code'))[1],agent='c'*64)
                slots.verify.return_value=SimpleNamespace(manifest_sha256=original_manifest, release='0.7.0')
                retired = False
                expected = base
                result = first
                calls = []
                scope = ['value.ts','helper.js'] if expanded else ['value.ts']

                def inspect(path, *, role):
                    original = tool_identity(str(self.git.executable),role=role)
                    return dict(original,path=agent_path if role=='agent' else original['path'],sha256=pins[role])

                @contextmanager
                def retain(tool):
                    self.assertEqual(tool['path'],agent_path)
                    if retired:
                        raise RecordError('scoped-git-codex-runtime-changed') from FileNotFoundError(agent_path)
                    yield

                def legacy_start():
                    original = choose('start')
                    # Reproduce a pre-upgrade reservation with no selector.
                    original.select_start_tools = None
                    return original

                def choose(action):
                    return admission.managed_service(entry,self.authority,store,workspace,action,work,'codex',
                                                     service=service)

                def start(directory, payload):
                    head,_ = service.get(work)
                    verified = SimpleNamespace(architecture=arch,engine_sha256=pins['agent'])
                    reserved,plan,_ = _approved_reservation(service,work,head.ref.sha256,
                        inspection_manifest_sha256=original_manifest,verified_runtime=verified,architecture=arch,
                        allow_revision=True)
                    self.assertEqual(reserved.ref.version,1 if expected==base else 2)
                    self.assertEqual(set(service.preimages(plan)),set(scope))
                    editing = directory/'editing'
                    self.assertEqual((editing/'value.ts').read_bytes(),expected)
                    if expanded:
                        self.assertEqual((editing/'helper.js').read_bytes(),b'')
                    (editing/'value.ts').write_bytes(result)
                    self.assertEqual(list(payload['preimages']),sorted(scope))
                    self.assertEqual('Preserve the project scope' in payload['title'],expected==first)
                    inputs = {'check.ts':b'committed check\n','value.ts':result}
                    if expanded:
                        inputs['helper.js'] = b''
                    calls.append('start')
                    return {'closed':True,'child':'closed','protected':True,'profile':profile,
                            'agent_version':'0.175.0','provider_policy_status':'unconfirmed',
                            'probe_sha256':'1'*64,'binding_sha256':'2'*64,'turn_sha256':'3'*64,
                            'scope_sha256':'4'*64,'policy_sha256':'5'*64,
                            'sealed_input_sha256':sealed_input_digest(inputs),
                            'codex_launch':{'path':agent_path,'sha256':pins['agent'],'version':'0.175.0',
                                            'portable_sha256':'6'*64,'launch_sha256':'7'*64,
                                            'search_identity_sha256':'8'*64},
                            'codex_job':{'observed_package_executables':['bin/codex.exe'],
                                         'other_observed_children':0,'unobserved_children':0}}

                def check(sealed, scratch, plan, inputs):
                    self.assertEqual((sealed/'value.ts').read_bytes(),result)
                    self.assertEqual(inputs['check.ts'],b'committed check\n')
                    calls.append('seal')
                    return {'exit':0,'stdout':'test independently sealed','stderr':''}

                with (patch.object(admission,'profile_key',return_value=key),
                      patch('colvia.platforms.windows_architecture.native_windows_architecture',return_value=arch),
                      patch.object(admission,'qualified_profile',return_value=(profile,pins)),
                      patch.object(admission,'_qualified_codex'),
                      patch('colvia.protected_tools.ProtectedTools') as provision,
                      patch.object(ManagedCodexRunner,'inspect_tools',side_effect=runner.inspect_tools),
                      patch.object(ManagedCodexRunner,'inspect_start_tools',return_value=None) as selector,
                      patch.object(ManagedCodexRunner,'start',side_effect=start),
                      patch.object(ManagedCodexRunner,'check',side_effect=check)):
                    supply=provision.return_value
                    supply.uses_installed_codex.return_value=True
                    supply.hold_verified_codex.side_effect=retain
                    service.tool_inspector=inspect
                    service.admit=lambda tools:admission.active_admission(entry,'codex',tools)
                    plan=service.plan('plan-'+suffix,work,['value.ts'],'Protected edit',
                        ['check.ts'],['check.ts'],mxc='synthetic',agent=agent_path,checker='synthetic',
                        add=('helper.js',) if expanded else ())
                    service.approve('approve-'+suffix,work,plan['receipt'],'Approve listed files')
                    with self.assertRaisesRegex(RecordError,'scoped-git-release-tools-changed'):
                        choose('start').start('invalid-'+suffix,work)
                    self.assertEqual(service.view(work)['state'],'approval')
                    with patch.object(ManagedCodexRunner,'inspect_start_tools',None):
                        with self.assertRaisesRegex(RecordError,'scoped-git-agent-launch-unproven'):
                            choose('start')
                    selector.return_value=dict(service.get(work)[1]['plan'].payload['tools'])
                    selector.return_value['agent']=dict(selector.return_value['agent'],sha256='d'*64)
                    with self.assertRaisesRegex(RecordError,'scoped-git-agent-selection-unrecorded'):
                        choose('start').start('ambiguous-'+suffix,work)
                    legacy_start().start('start-first-'+suffix,work)
                    retired=True
                    self.assertEqual(service.view(work)['state'],'session')
                    entry.lease.verified=SimpleNamespace(manifest_sha256=original_manifest,release='0.7.0')
                    review=choose('submit').submit('submit-first-'+suffix,work)
                    version = 3 if expanded else 4 if arch=='arm64' else 2
                    self.assertEqual(review['submission_version'],version)
                    revised=choose('revise').revise('revise-'+suffix,work,review['revise_receipt'],
                                                   'Preserve the project scope')
                    self.assertEqual(revised['previous_submission'],review['submission'])
                    self.assertEqual(service.view(work,1)['reviewed']['value.ts'],first.decode())
                    retired=True
                    with self.assertRaisesRegex(RecordError,'scoped-git-codex-runtime-changed'):
                        selector.side_effect=RecordError('scoped-git-codex-runtime-changed')
                        choose('start').start('missing-'+suffix,work)
                    self.assertEqual(service.view(work)['state'],'revision')
                    self.assertEqual(self.target.read_bytes(),base)
                    retired=False
                    expected,result=first,final
                    legacy_start().start('start-second-'+suffix,work)
                    latest=choose('submit').submit('submit-second-'+suffix,work)
                    self.assertEqual(latest['revision'],2)
                    self.assertNotEqual(latest['submission'],review['submission'])
                    self.assertEqual(calls,['start','seal','start','seal'])
                    self.original_and_index()
                    self.assertEqual(self.target.read_bytes(),base)

                    retired=True
                    entry.pointer['manifest_sha256']=new_manifest
                    recovery={'slot':'old-verified','manifest_sha256':original_manifest}
                    slots.selection.return_value=(b'protected pointer',{'recovery':recovery})
                    supply.hold_verified_codex.reset_mock()
                    with patch.object(admission,'qualified_profile',side_effect=AssertionError('new release')):
                        accepted=choose('accept')
                    with self.assertRaisesRegex(RecordError,'scoped-git-receipt-changed'):
                        accepted.apply('old-'+suffix,work,review['receipt'],'Do not apply the superseded review')
                    self.target.write_bytes(b'Changed by another editor\n')
                    with self.assertRaisesRegex(RecordError,'scoped-git-target-changed'):
                        accepted.apply('changed-'+suffix,work,latest['receipt'],'Accept exact review')
                    self.target.write_bytes(base)
                    stored_raw=service.raw
                    _,chain=service.get(work)
                    output=link(chain['submission'],'output')
                    with patch.object(service,'raw',side_effect=lambda ref:
                            canonical_bytes({'stdout':'changed','stderr':''}) if ref==output else stored_raw(ref)):
                        with self.assertRaisesRegex(RecordError,'scoped-git-codex-recorded-seal-unproven'):
                            accepted.apply('bad-seal-'+suffix,work,latest['receipt'],'Accept exact review')
                    self.assertEqual(service.view(work)['state'],'submission')
                    self.assertEqual(self.target.read_bytes(),base)

                    accepted=accepted.apply('accept-'+suffix,work,latest['receipt'],'Accept exact review')
                    self.assertEqual(accepted['submission'],latest['submission'])
                    self.assertEqual(self.target.read_bytes(),final)
                    self.assertEqual(service.view(work,1)['submission'],review['submission'])
                    self.original_and_index()
                    self.assertEqual(calls,['start','seal','start','seal'])
                    supply.hold_verified_codex.assert_not_called()
                    slots.verify.assert_called_with(recovery)
                if expanded:
                    (self.root/'helper.js').unlink()

    def test_windows_managed_plan_keeps_approved_references_and_an_explicit_check(self):
        from colvia.platforms.windows_codex_managed_runner import ManagedCodexRunner
        from colvia.scoped_git_records import check_input_count

        references = [f'reference-{index:02d}.md' for index in range(72)]
        files = ['another.ts', 'unit.js', *references]
        for name in files:
            (self.root/name).write_bytes(b'synthetic committed file\n')
        self.command('add','--',*files)
        self.command('commit','-qm','Track the synthetic reference inputs','--',*files)
        executable = str(self.git.executable)
        targets = ['value.ts', 'another.ts', 'unit.js']
        inputs = ['check.ts', *references]

        for arch in ('x64', 'arm64'):
            for agent in ('codex', 'claude-code'):
                with self.subTest(arch=arch, agent=agent), closing(self.authority.store()) as store:
                    service = ScopedGitWork(store, self.work(store).workspace, self.authority, runner=self.runner)
                    service.admit = lambda _: {'agent':agent, 'os':'windows', 'architecture':arch,
                                               'profile':'synthetic-test-profile', 'runtime_manifest_sha256':'b'*64}
                    work = f'twenty-{arch}-{agent}'
                    with patch.object(self.runner, 'expands_multiple_edits',
                                      agent == 'codex' and ManagedCodexRunner.expands_multiple_edits, create=True):
                        with self.assertRaisesRegex(RecordError, 'scoped-git-overlapping-input'):
                            service.plan(f'{work}-duplicate', work, targets, 'Duplicate reference',
                                         [*inputs,references[-1]], ['check.ts'], mxc=executable,
                                         agent=executable, checker=executable)
                        self.assertIsNone(store.head(PREFIX+work))
                        service.plan(f'{work}-plan', work, targets, 'Review approved references',
                                     inputs, ['check.ts'], mxc=executable,
                                     agent=executable, checker=executable)
                    _, chain = service.get(work)
                    plan = chain['plan']
                    self.assertEqual(plan.ref.version, 5 if agent == 'codex' else 4)
                    self.assertEqual(set(plan.payload['preimages']), set(targets))
                    self.assertEqual(set(plan.payload['inputs']), set(inputs))
                    self.assertEqual(set(service.input_bytes(plan)), set(inputs))
                    with self.assertRaisesRegex(RecordError, 'scoped-git-input-limit'):
                        check_input_count(inputs, admission=plan.payload['admission'], pseudonym=True)
        for admission in (None, {'agent':'claude-code','os':'macos'}):
            with self.assertRaisesRegex(RecordError, 'scoped-git-input-limit'):
                check_input_count(inputs, admission=admission)

    def test_outside_process_changes_approved_target_before_apply(self):
        self.ready()
        revision = self.cli('submit')
        self.target.write_bytes(b'Colleague changed the approved target\n')
        self.accept(revision,error='scoped-git-target-changed')
        self.assertEqual(self.target.read_bytes(),b'Colleague changed the approved target\n')
        self.assertEqual(self.cli('view')['state'],'submission')
        self.original_and_index()

    def test_failed_sealed_check_cannot_submit(self):
        self.runner.exit = 43
        self.ready()
        self.cli('submit',error='scoped-git-check-failed')
        self.assertEqual(self.cli('view')['state'],'session')
        self.assertEqual(self.target.read_bytes(),b'Owner edit; value = 40;\n')

    def test_unproven_session_cannot_publish_or_restart(self):
        plan=self.plan()
        self.cli('approve','--receipt',plan['receipt'],'--statement','Owner approved')
        self.runner.protected=False
        self.cli('start',error='scoped-git-session-abandoned')
        self.assertEqual(self.cli('view')['state'],'abandoned')
        self.cli('submit',error='scoped-git-closed-session-required')
        self.cli('start',error='scoped-git-start-already-reserved')
        self.assertEqual(self.runner.starts,1)
        self.assertEqual(self.runner.checks,0)

    def test_managed_codex_refusal_is_reported_and_cannot_submit(self):
        plan = self.plan()
        self.cli('approve', '--receipt', plan['receipt'], '--statement', 'Owner approved')
        code = 'scoped-git-codex-managed-policy-changed'
        outcome = {'closed': True, 'protected': False, 'child': 'closed',
                   'reason': 'policy-unproven', 'start_issue': code}
        with patch.object(self.runner, 'start', return_value=outcome):
            self.cli('start', error=code)
        self.assertEqual(self.cli('view')['state'], 'abandoned')
        self.cli('submit', error='scoped-git-closed-session-required')
        self.assertEqual(self.runner.checks, 0)
        self.original_and_index()

    def test_view_distinguishes_current_start_from_an_old_closed_work(self):
        from colvia.presentation import human

        active = dict(work='current-work', title='Current project work', work_state='start',
                      execution_status='unknown', stage='start', first_failure=None,
                      project_application='check-required', new_review='none', next_action='check-work-status')
        closed = dict(active, work='old-work', title='Older work', work_state='abandoned',
                      execution_status='closed', stage='edit', first_failure='scoped-git-codex-file-callback-unproven',
                      project_application='not-applied', next_action='start-new-work')
        current_text = human(dict(kind='scoped-git-work', state='start', interruption=active))
        old_text = human(dict(kind='scoped-git-work', state='abandoned', interruption=closed))
        self.assertEqual('시작 예약 확인 중 · current-work', current_text.splitlines()[0])
        self.assertNotIn('멈춘 단계', current_text)
        self.assertEqual('종료된 보호 Work 기록 · old-work', old_text.splitlines()[0])
        self.assertIn('최초 실패', old_text)

    def test_changed_search_preparation_keeps_current_approval(self):
        from colvia.auto_notice import _blocking
        from colvia.presentation import protected_interruption_message
        code = 'protected-tool-codex-rg-verification-required'
        plan = self.plan()
        self.cli('approve','--receipt',plan['receipt'],'--statement','Owner approved')
        with patch.object(self.runner,'inspect_tools',side_effect=RecordError(code)):
            result = self.cli('start',error=code)
        self.assertTrue(_blocking(SimpleNamespace(group='scoped-git',work=self.work_name),result))
        note = result['interruption']
        self.assertEqual(note['next_action'],'prepare-codex-search')
        self.assertEqual(self.cli('view')['state'],'approval')
        self.assertEqual(self.runner.starts,0)
        for lang, next_step in (('ko','같은 Work'),('en','same Work')):
            with patch('colvia.ui_language.ui_language',return_value=lang):
                self.assertIn(next_step,protected_interruption_message(note))
        self.cli('start')
        self.assertEqual(self.runner.starts,1)

    def test_changed_codex_path_keeps_approval_and_closed_work_recoverable(self):
        from colvia.presentation import protected_interruption_message

        code = 'scoped-git-codex-runtime-changed'
        plan = self.plan()
        self.cli('approve','--receipt',plan['receipt'],'--statement','Owner approved')
        with patch.object(self.runner,'inspect_tools',side_effect=RecordError(code)):
            early = self.cli('start',error=code)['interruption']
        self.assertEqual(early,self.cli('view')['interruption'])
        self.assertEqual(early['next_action'],'check-codex-and-start')
        self.assertIn('scoped-git start',early['action_command'])
        self.assertEqual(early['execution_status'],'not-launched')
        self.assertEqual(self.runner.starts,0)
        self.cli('start')
        with patch.object(self.runner,'check',side_effect=RecordError(code)):
            stopped = self.cli('submit',error=code)['interruption']
        self.assertEqual(stopped,self.cli('view')['interruption'])
        self.assertEqual(stopped['next_action'],'check-records-and-submit')
        self.assertEqual(stopped['project_application'],'not-applied')
        self.assertEqual(stopped['new_review'],'none')
        self.assertIn('원본 반영 · 미반영',protected_interruption_message(stopped))
        self.assertIn('scoped-git submit',stopped['action_command'])
        self.assertEqual(self.target.read_bytes(),b'Owner edit; value = 40;\n')
        self.original_and_index()
        self.assertIn('submission',self.cli('submit'))
        self.assertEqual(self.runner.starts,1)
        self.original_and_index()

    def test_claude_login_refusal_survives_abandoning_the_start(self):
        runner = ScopedRunner(self.authority.files)
        plan = self.plan()
        self.cli('approve','--receipt',plan['receipt'],'--statement','Owner approved')
        with patch.object(runner,'prepare_start',side_effect=RecordError('scoped-git-agent-login-required')), \
                patch.object(self.runner,'start',runner.start):
            self.cli('start',error='scoped-git-agent-login-required')
        self.assertEqual(self.cli('view')['state'],'abandoned')
        self.cli('submit',error='scoped-git-closed-session-required')
        self.assertEqual(self.target.read_bytes(),b'Owner edit; value = 40;\n')

    def test_idle_timeout_reports_original_review_and_next_action_with_closure_evidence(self):
        from colvia.presentation import protected_interruption_message

        code = 'scoped-git-codex-work-idle-timeout'
        outcome = {'protected': False, 'reason': 'policy-unproven',
                   'failure_stage': 'edit', 'first_failure': code}
        for closed in (False, True):
            with self.subTest(closed=closed):
                self.work_name = f'idle-timeout-{int(closed)}'
                plan = self.plan()
                self.cli('approve', '--receipt', plan['receipt'], '--statement', 'Owner approved')
                result = dict(outcome, closed=closed, child='closed' if closed else 'unknown')
                error = ('scoped-git-session-abandoned' if closed
                         else 'scoped-git-session-closure-unproven')
                with patch.object(self.runner, 'start', return_value=result):
                    stopped = self.cli('start', error=error)['interruption']
                self.assertEqual(stopped['first_failure'], code)
                self.assertEqual(stopped['execution_status'], 'closed' if closed else 'unknown')
                self.assertEqual(stopped['next_action'], 'start-new-work' if closed else 'check-work-status')
                if closed:
                    self.assertEqual(stopped['project_application'], 'not-applied')
                    self.assertEqual(stopped['new_review'], 'none')
                for language, checks in (
                    ('ko', ('한동안 확인하지 못해', '반영하지 않았고', '새 검토판도 생성되지 않았습니다', '새 Work로')),
                    ('en', ('no new Work progress', 'project files were preserved', 'no new review was created', 'starting a new Work')),
                ) if closed else (
                    ('ko', ('한동안 확인하지 못해', '원본 반영 ·', '이번 실행의 새 검토판 ·',
                            '종료됐는지 확인하지 못했습니다', '상태를 먼저 확인')),
                    ('en', ('no new Work progress', 'Project files ·', 'New review in this run ·',
                            'could not confirm that this Work ended', 'Check the Work status first')),
                ):
                    with patch('colvia.ui_language.ui_language', return_value=language), \
                            patch('colvia.presentation.ui_language', return_value=language):
                        message = protected_interruption_message(stopped)
                    for check in checks:
                        self.assertIn(check, message)
        self.original_and_index()

    def test_authentication_and_cleanup_survive_status_read_without_authorizing_restart(self):
        from colvia.scoped_git_interruption import note_native_cleanup
        from colvia.updates.uninstall import removal_work

        plan = self.plan()
        self.cli('approve','--receipt',plan['receipt'],'--statement','Owner approved')
        cleanup = 'scoped-git-process-group-mismatch'
        cause = 'scoped-git-mac-claude-login-required'
        error = RecordError(cleanup)
        error._colvia_registered_reaped = True
        note_native_cleanup(error, (cause, 'darwin-active'))
        with patch.object(self.runner,'start',side_effect=error):
            stopped = self.cli('start',error=cleanup)['interruption']
        for detail in (stopped, self.cli('view')['interruption']):
            self.assertEqual(detail['first_failure'],cause)
            self.assertEqual(detail['cleanup_failure'],cleanup)
            self.assertIs(detail['registered_reaped'],True)
            self.assertEqual(detail['execution_status'],'unknown')
            self.assertEqual(detail['next_action'],'check-work-status')
        self.cli('resolve-start',error='scoped-git-session-closure-unproven')
        self.cli('start',error='scoped-git-start-already-reserved')
        self.cli('submit',error='scoped-git-closed-session-required')
        with closing(self.authority.store(readonly=True)) as store:
            self.assertTrue(removal_work(store)[1])

        original = self.work_name
        self.work_name = 'separate-request'
        self.ready()
        self.assertEqual(self.cli('view')['state'], 'session')
        self.work_name = original
        self.assertEqual(self.cli('view')['state'], 'start')

    def test_unknown_closure_preserves_the_start_reservation(self):
        plan=self.plan()
        self.cli('approve','--receipt',plan['receipt'],'--statement','Owner approved')
        self.runner.closed=False
        self.cli('start',error='scoped-git-session-closure-unproven')
        self.assertEqual(self.cli('view')['state'],'start')
        self.cli('start',error='scoped-git-start-already-reserved')
        self.cli('submit',error='scoped-git-closed-session-required')

    def test_input_collision_does_not_reserve_or_launch(self):
        plan = self.plan()
        self.cli('approve','--receipt',plan['receipt'],'--statement','Approve the exact draft')
        with patch.object(ScopedGitWork,'input_bytes',return_value={'VALUE.ts':b'invalid fixture'}):
            self.cli('start',error='scoped-git-overlapping-input')
        self.assertEqual(self.cli('view')['state'],'approval')
        self.assertEqual(self.runner.starts,0)
        self.assertFalse(list(self.authority.root.glob('scope-*')))

    def test_unknown_runner_exception_keeps_reservation(self):
        plan = self.plan()
        self.cli('approve','--receipt',plan['receipt'],'--statement','Approve the exact draft')
        with patch.object(self.runner,'start',side_effect=OSError('interrupted; no child observation')):
            self.cli('start',error='workspace-access-unavailable')
        self.cli('resolve-start',error='scoped-git-session-closure-unproven')
        self.cli('submit',error='scoped-git-closed-session-required')
        self.assertEqual(self.cli('view')['state'],'start')

    def test_missing_child_state_is_not_a_closure_receipt(self):
        plan = self.plan()
        self.cli('approve','--receipt',plan['receipt'],'--statement','Approve the exact draft')
        with patch.object(self.runner,'start',return_value={'closed':True,'protected':False}):
            self.cli('start',error='scoped-git-session-closure-unproven')
        self.cli('resolve-start',error='scoped-git-session-closure-unproven')
        self.cli('submit',error='scoped-git-closed-session-required')
        self.assertEqual(self.cli('view')['state'],'start')

    def test_known_no_launch_can_resolve_after_pending_race(self):
        self.runner.known_failure = True
        plan = self.plan()
        self.cli('approve','--receipt',plan['receipt'],'--statement','Approve the exact draft')
        publish = ScopedGitWork.publish
        def contend(service, operation, *args, **kwargs):
            if operation.endswith('-abandoned'):
                with closing(self.authority.store()) as other:
                    other.commit_heads(operation='other-reserved',expected={PENDING:None},
                        changes={PENDING:other.head(PROJECT_KEY)},validate=lambda _:None)
            return publish(service,operation,*args,**kwargs)
        with patch.object(ScopedGitWork,'publish',contend):
            self.cli('start',error='external-effect-pending')
        self.assertEqual(self.cli('view')['state'],'start')
        self.cli('resolve-start',error='external-effect-pending')
        self.cli('start',error='scoped-git-start-already-reserved')
        with closing(self.authority.store()) as other:
            pin=other.head(PENDING)
            other.commit_heads(operation='other-completed',expected={PENDING:pin},
                               changes={PENDING:None},validate=lambda _:None)
        self.assertEqual(self.cli('resolve-start')['reason'],'launch-failed')
        self.assertEqual(self.cli('resolve-start')['state'],'abandoned')
        self.cli('submit',error='scoped-git-closed-session-required')
        self.assertEqual(self.runner.starts,1)

    def test_concurrent_starts_have_one_reservation_and_launch(self):
        plan = self.plan()
        self.cli('approve','--receipt',plan['receipt'],'--statement','Approve the exact draft')
        reserve = Barrier(2,timeout=15)
        publish = ScopedGitWork.publish
        def overlap(service, operation, *args, **kwargs):
            if operation.endswith('-reserve'):
                reserve.wait()
            return publish(service,operation,*args,**kwargs)
        def invoke(number):
            with closing(self.authority.store()) as store:
                git = Git(self.git.executable)
                workspace = LocalWorkspace(store,self.root,self.workspace,git=git,
                    locator_reader=lambda:read_locator(self.root,git))
                service = ScopedGitWork(store,workspace,self.authority,runner=self.runner)
                try:
                    return service.start('race-'+str(number),self.work_name)['state']
                except RecordError as error:
                    return error.code
        with patch.object(ScopedGitWork,'publish',overlap), ThreadPoolExecutor(2) as workers:
            results=list(workers.map(invoke,(1,2)))
        self.assertCountEqual(results,['session','head-conflict'])
        self.assertEqual(self.runner.starts,1)

    def test_linked_worktree_uses_own_index_and_preserves_shared_metadata(self):
        self.ready()
        primary = self.root
        primary_index = self.index
        linked = self.home/'linked'
        self.command('worktree','add','-qb','linked',str(linked))
        top = self.git.topology(linked)
        workspace=WorkspaceRegistration(str(uuid4()),top.root,top.gitdir)
        with closing(self.authority.store()) as store:
            connections=Connections(store)
            connections.register(operation='connect-linked',locator=read_locator(linked,self.git),observed=top,
                workspace=workspace,registrations=connections.registrations(top,complete=True),
                verify_topology=lambda:self.git.topology(linked))
        self.root,self.workspace,self.work_name = linked,workspace.workspace,'linked-work'
        self.target,self.peer=linked/'value.ts',linked/'report.md'
        (linked/'.colvia-synthetic-scoped-git').write_bytes(b'colvia-scoped-git-synthetic-v1\n')
        self.target.write_bytes(b'Owner edit; value = 40;\n')
        self.peer.write_bytes(b'Peer staged content\n')
        self.command('add','report.md')
        self.peer.write_bytes(b'Peer working change\n')
        self.index=(Path(top.gitdir.path)/'index').read_bytes()
        common=Path(top.common.path)
        def snapshot():
            return {p.relative_to(common):p.read_bytes() for p in common.rglob('*') if p.is_file()}
        metadata=snapshot()
        self.assertTrue((linked/'.git').is_file())
        self.ready()
        self.assertEqual(self.accept(self.cli('submit'))['state'],'acceptance')
        self.assertEqual(self.target.read_bytes(),b'Owner edit; value = 42;\n')
        self.assertEqual((primary/'.git/index').read_bytes(),primary_index)
        self.assertEqual((Path(top.gitdir.path)/'index').read_bytes(),self.index)
        self.assertEqual(self.command('show',':report.md'),b'Peer staged content\n')
        self.assertEqual(self.peer.read_bytes(),b'Peer working change\n')
        self.assertEqual(snapshot(),metadata)

    def test_old_reader_and_existing_writer_refuse_opted_in_authority(self):
        from colvia.storage.authority import Authority
        from colvia.storage.sqlite import runtime_capabilities

        previous = {cap for cap in runtime_capabilities() if not cap.startswith('schema:scoped-git.')}
        legacy = Authority(self.authority.root,project=self.project,reader_capabilities=previous,writer_capabilities=previous)
        with closing(legacy.store()) as preopened:
            self.plan()
            from colvia.codec import RecordError
            with self.assertRaisesRegex(RecordError,'store-reader-capability-unavailable'):
                preopened.root()
            with self.assertRaisesRegex(RecordError,'store-reader-capability-unavailable'):
                legacy.store(readonly=True)

    def test_interrupted_exact_effect_recovers_using_durable_reservation(self):
        self.ready()
        revision = self.cli('submit')

        original = ScopedGitWork.publish
        def interrupt(instance, operation, *args, **kwargs):
            if operation.endswith('-complete'):
                raise OSError('Synthetic loss after native apply')
            return original(instance,operation,*args,**kwargs)
        with patch.object(ScopedGitWork,'publish',interrupt):
            self.accept(revision,error='workspace-access-unavailable')
        with closing(self.authority.store()) as store:
            self.assertEqual(store.head(PENDING),store.head(PREFIX+'fixture'))
        self.assertEqual(self.target.read_bytes(),b'Owner edit; value = 42;\n')
        self.assertEqual(self.accept(revision)['state'],'acceptance')
        with closing(self.authority.store()) as store:
            self.assertIsNone(store.head(PENDING))
        self.original_and_index()


    def add_multi_targets(self):
        self.names=('alpha.ts','middle.ts','value.ts')
        self.before={'alpha.ts':b'owner alpha\n','middle.ts':b'owner middle\n',
                     'value.ts':b'Owner edit; value = 40;\n'}
        self.after={name:('reviewed '+name+'\n').encode() for name in self.names}
        for name in self.names:
            (self.root/name).write_bytes(self.before[name])
        self.command('add','alpha.ts','middle.ts')
        self.command('commit','-qm','Add two eligible targets','--','alpha.ts','middle.ts')
        self.index=(self.root/'.git/index').read_bytes()

    def multi_revision(self):
        edits=dict(self.after)
        def start(directory, plan):
            self.assertEqual(sorted(plan['preimages']),list(self.names))
            for name in self.names:
                path=directory/'editing'/name
                self.assertEqual(path.read_bytes(),self.before[name])
                path.write_bytes(edits[name])
            return {'protected':True,'closed':True,'child':'closed','probe_sha256':'b'*64}
        def check(sealed,scratch,plan,inputs):
            self.assertEqual(inputs,{'check.ts':b'committed check\n',**edits})
            self.assertEqual({path.name:path.read_bytes() for path in sealed.iterdir()},inputs)
            return {'exit':0,'stdout':'all sealed targets checked','stderr':''}
        git=str(self.git.executable)
        targets=[arg for name in reversed(self.names) for arg in ('--target',name)]
        args=[*targets,'--title','Review existing files together','--input','check.ts','--arg','check.ts',
              '--mxc',git,'--agent',git,'--checker',git]
        plan=self.cli('plan','--synthetic-opt-in',*args)
        self.assertEqual(plan['targets'],list(self.names))
        self.cli('approve','--receipt',plan['receipt'],'--statement','Approve all listed paths')
        with patch.object(self.runner,'start',start),patch.object(self.runner,'check',check):
            self.cli('start')
            revision=self.cli('submit')
        self.assertEqual(revision['reviewed'],{name:raw.decode() for name,raw in edits.items()
                                              if raw!=self.before[name]})
        self.assertEqual(revision['check_output']['stdout'],'all sealed targets checked')
        return revision

    def stored_acceptances(self):
        with closing(self.authority.store()) as store:
            return store.db.execute("SELECT count(*) FROM objects WHERE kind='scoped-git.acceptance' AND published=1").fetchone()[0]

    def terminate_after(self, revision, slot, *, point='after-install'):
        source = '''
import os
import sys
from unittest.mock import Mock, patch
from colvia.cli import main
from colvia.platforms.darwin_effects import DarwinEffects

cut = int(sys.argv[1])
where = sys.argv[2]
original = DarwinEffects.apply_one
def apply(port, manifest, index, *, before_effect):
    def after(event):
        if index == cut and event == where:
            os._exit(73)
    return original(port, manifest, index, before_effect=before_effect, event=after)
with patch.object(DarwinEffects, "apply_one", apply):
    raise SystemExit(main(sys.argv[3:]))
'''
        args=self.scoped_args('accept','--receipt',revision['receipt'],'--statement','Accept exact revision')
        env=dict(os.environ,PYTHONPATH=str(Path(__file__).resolve().parents[1]/'src'))
        optimization=['-O']*sys.flags.optimize
        crashed=subprocess.run([sys.executable,*optimization,'-B','-c',source,str(slot),point,*args],
                               env=env,capture_output=True,timeout=90)
        self.assertEqual(crashed.returncode,73,crashed.stderr.decode())
        self.assertEqual(self.stored_acceptances(),0)
        with closing(self.authority.store()) as store:
            self.assertEqual(store.head(PENDING),store.head(PREFIX+self.work_name))

    def interrupt_and_retry(self, slot):
        self.add_multi_targets()
        revision=self.multi_revision()
        self.projection().write_bytes(b'Unreviewed projection after the review\n')
        self.terminate_after(revision,slot)
        for index,name in enumerate(self.names):
            body=self.after[name] if index<=slot else self.before[name]
            self.assertEqual((self.root/name).read_bytes(),body)
        accepted=self.accept(revision)
        self.assertEqual(self.accept(revision)['acceptance'],accepted['acceptance'])
        self.assertEqual(self.stored_acceptances(),1)
        for name in self.names:
            self.assertEqual((self.root/name).read_bytes(),self.after[name])
        self.original_and_index()

    def test_multi_file_retry_after_first_install(self):
        self.interrupt_and_retry(0)

    def test_multi_file_retry_after_middle_install(self):
        self.interrupt_and_retry(1)

    def test_multi_file_retry_after_last_install(self):
        self.interrupt_and_retry(2)

    def test_multi_file_never_touches_unchanged_approved_path(self):
        self.add_multi_targets()
        self.after['middle.ts']=self.before['middle.ts']
        original_inode=(self.root/'middle.ts').stat().st_ino
        revision=self.multi_revision()
        self.assertNotIn('middle.ts',revision['reviewed'])
        self.accept(revision)
        self.assertEqual((self.root/'middle.ts').stat().st_ino,original_inode)
        self.assertEqual((self.root/'middle.ts').read_bytes(),self.before['middle.ts'])
        self.assertEqual(self.stored_acceptances(),1)
        self.original_and_index()

    def test_multi_conflict_before_any_apply_protects_every_target(self):
        self.add_multi_targets()
        revision=self.multi_revision()
        path=self.root/'middle.ts'
        path.write_bytes(b'colleague before application')
        self.accept(revision,error='scoped-git-target-changed')
        self.assertEqual(path.read_bytes(),b'colleague before application')
        for name in ('alpha.ts','value.ts'):
            self.assertEqual((self.root/name).read_bytes(),self.before[name])
        self.assertEqual(self.stored_acceptances(),0)
        self.original_and_index()

    def test_keep_current_releases_a_removal_gap_without_accepting(self):
        self.add_multi_targets()
        revision=self.multi_revision()
        self.terminate_after(revision,1,point='after-evacuate')
        peer=self.root/'middle.ts'
        preview=self.cli('recovery-preview')
        saved=Path(preview['paths']['middle.ts']['original_copy'])
        self.assertTrue(preview['paths']['middle.ts']['vacant_path_with_verified_original'])
        self.assertEqual(saved.read_bytes(),self.before['middle.ts'])
        self.assertEqual(preview['paths']['middle.ts']['original_sha256'],sha256(saved.read_bytes()).hexdigest())
        peer.write_bytes(b'colleague in vacant name\n')
        self.accept(revision,error='effect-path-unknown')
        self.cli('resolve-effect','--receipt',preview['receipt'],'--statement','Keep current files',
                 error='scoped-git-recovery-preview-changed')
        self.assertEqual((self.root/'value.ts').read_bytes(),self.before['value.ts'])
        git=str(self.git.executable)
        def follow_on(name, target, expected=None):
            self.work_name=name
            args=['--synthetic-opt-in','--target',target,'--title','Plan new work from current file',
                  '--input','check.ts','--arg','check.ts','--mxc',git,'--agent',git,'--checker',git]
            return self.cli('plan',*args,error=expected)
        follow_on('same-target','middle.ts','external-effect-pending')
        follow_on('other-target','value.ts','external-effect-pending')
        self.work_name='fixture'
        preview=self.cli('recovery-preview')
        self.assertEqual(preview['paths']['middle.ts']['state'],'foreign')
        self.assertFalse(preview['paths']['middle.ts']['vacant_path_with_verified_original'])
        self.assertEqual(preview['paths']['alpha.ts']['state'],'published')
        command=['--receipt',preview['receipt'],'--statement','Keep current files']
        self.assertEqual(self.cli('resolve-effect',*command)['state'],'released')
        self.assertEqual(self.cli('resolve-effect',*command)['state'],'released')
        with closing(self.authority.store()) as store:
            self.assertIsNone(store.head(PENDING))
        self.accept(revision,error='scoped-git-effect-released')
        self.assertEqual(self.stored_acceptances(),0)
        self.assertEqual(saved.read_bytes(),self.before['middle.ts'])
        self.assertEqual(Path(self.cli('recovery-preview')['paths']['middle.ts']['original_copy']),saved)
        self.assertEqual(peer.read_bytes(),b'colleague in vacant name\n')
        self.assertEqual((self.root/'alpha.ts').read_bytes(),self.after['alpha.ts'])
        from colvia.presentation import human
        text=human(preview)
        for message in ('다른 파일이 있음','확인한 원본 사본','수락 0건','resolve-effect'):
            self.assertIn(message,text)
        for name,target in (('same-target','middle.ts'),('other-target','value.ts')):
            plan=follow_on(name,target)
            self.cli('approve','--receipt',plan['receipt'],'--statement','Approve new plan')
            def start(directory, payload):
                self.assertEqual((directory/'editing'/target).read_bytes(),(self.root/target).read_bytes())
                return {'protected':True,'closed':True,'child':'closed','probe_sha256':'b'*64}
            with patch.object(self.runner,'start',start):
                self.assertEqual(self.cli('start')['state'],'session')
        self.original_and_index()

    def test_preview_and_release_refuse_an_active_effect_lock(self):
        self.add_multi_targets()
        revision=self.multi_revision()
        self.terminate_after(revision,0)
        preview=self.cli('recovery-preview')
        source = """
import sys
from colvia.platforms.darwin_effects import DarwinEffects
with DarwinEffects(sys.argv[1],sys.argv[2]).exclusion(create=False):
    print('locked',flush=True)
    sys.stdin.read()
"""
        child=subprocess.Popen([sys.executable,'-B','-c',source,str(self.root),str(self.authority.root)],
                               stdin=subprocess.PIPE,stdout=subprocess.PIPE)
        with closing(child.stdin),closing(child.stdout):
            try:
                self.assertEqual(child.stdout.readline(),b'locked\n')
                self.cli('recovery-preview',error='effect-busy')
                self.cli('resolve-effect','--receipt',preview['receipt'],'--statement','Keep current files',
                         error='effect-busy')
                with closing(self.authority.store()) as store:
                    self.assertEqual(store.head(PENDING),store.head(PREFIX+'fixture'))
                self.assertEqual(self.stored_acceptances(),0)
            finally:
                child.stdin.close()
                if child.poll() is None:
                    try:
                        child.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait(timeout=10)
        self.assertEqual(child.returncode,0)
        self.assertEqual(self.cli('resolve-effect','--receipt',preview['receipt'],
                                  '--statement','Keep current files')['state'],'released')
        self.accept(revision,error='scoped-git-effect-released')

    def test_recovery_receipt_changes_when_current_permissions_change(self):
        self.add_multi_targets()
        revision=self.multi_revision()
        self.terminate_after(revision,0)
        first=self.cli('recovery-preview')
        published=self.root/'alpha.ts'
        original=self.root/'middle.ts'
        for path,mode in ((published,0o600),(original,0o640)):
            path.chmod(mode)
            self.cli('resolve-effect','--receipt',first['receipt'],'--statement','Keep current files',
                     error='scoped-git-recovery-preview-changed')
            first=self.cli('recovery-preview')
            self.assertEqual(first['paths'][path.name]['state'],'unverifiable')
            self.assertEqual(first['paths'][path.name]['reason'],'managed-file-metadata')
        self.cli('resolve-effect','--receipt',first['receipt'],'--statement','Keep current files')
        self.assertEqual(published.stat().st_mode&0o777,0o600)
        self.assertEqual(original.stat().st_mode&0o777,0o640)
        self.assertEqual(published.read_bytes(),self.after['alpha.ts'])
        self.assertEqual(original.read_bytes(),self.before['middle.ts'])
        self.assertEqual(self.stored_acceptances(),0)

    def test_read_only_preview_and_release_with_missing_stage_and_busy_index(self):
        self.add_multi_targets()
        revision=self.multi_revision()
        self.terminate_after(revision,1,point='after-evacuate')
        first=self.cli('recovery-preview')
        saved=Path(first['paths']['middle.ts']['original_copy'])
        moved=saved.parent.with_name('original-stage-preserved-for-test')
        saved.parent.rename(moved)
        index=self.root/'.git/index'
        index_lock=index.with_suffix('.lock')
        index_lock.write_bytes(b'concurrent staging reservation')
        watched=(index,index_lock,self.root/'alpha.ts',moved/saved.name,
                 self.authority.root/'effect.lock')
        def snapshot():
            return [(p.read_bytes(),p.stat().st_mode,p.stat().st_mtime_ns) for p in watched]
        original=snapshot()
        with closing(self.authority.store()) as store:
            heads=tuple(store.head(name) for name in (PENDING,PREFIX+'fixture'))
        preview=self.cli('recovery-preview')
        self.assertEqual(snapshot(),original)
        with closing(self.authority.store()) as store:
            self.assertEqual(tuple(store.head(name) for name in (PENDING,PREFIX+'fixture')),heads)
        self.assertIsNone(preview['paths']['middle.ts']['original_copy'])
        self.assertFalse(preview['paths']['middle.ts']['vacant_path_with_verified_original'])
        self.cli('resolve-effect','--receipt',first['receipt'],'--statement','Keep current files',
                 error='scoped-git-recovery-preview-changed')
        self.cli('resolve-effect','--receipt',preview['receipt'],'--statement','Keep current files')
        self.assertEqual(snapshot(),original)
        self.assertFalse((self.root/'middle.ts').exists())
        self.assertEqual(self.stored_acceptances(),0)
        with closing(self.authority.store()) as store:
            self.assertIsNone(store.head(PENDING))

    def test_retry_preserves_colleague_edit_of_earlier_installed_file(self):
        self.add_multi_targets()
        revision=self.multi_revision()
        self.terminate_after(revision,0)
        earlier=self.root/'alpha.ts'
        earlier.write_bytes(b'colleague after first install')
        self.accept(revision,error='effect-path-unknown')
        self.assertEqual(earlier.read_bytes(),b'colleague after first install')
        for name in ('middle.ts','value.ts'):
            self.assertEqual((self.root/name).read_bytes(),self.before[name])
        self.assertEqual(self.stored_acceptances(),0)
        self.original_and_index()

    def test_multi_file_linked_worktree_preserves_both_indexes(self):
        self.add_multi_targets()
        primary_index=self.root/'.git/index'
        original_index=primary_index.read_bytes()
        linked=self.home/'linked-multi'
        self.command('worktree','add','-qb','linked-multi',str(linked))
        top=self.git.topology(linked)
        workspace=WorkspaceRegistration(str(uuid4()),top.root,top.gitdir)
        with closing(self.authority.store()) as store:
            connections=Connections(store)
            connections.register(operation='link-multi',locator=read_locator(linked,self.git),observed=top,
                workspace=workspace,registrations=connections.registrations(top,complete=True),
                verify_topology=lambda:self.git.topology(linked))
        self.root,self.workspace=linked,workspace.workspace
        (linked/'.colvia-synthetic-scoped-git').write_bytes(b'colvia-scoped-git-synthetic-v1\n')
        for name,body in self.before.items():
            (linked/name).write_bytes(body)
        self.peer=linked/'report.md'
        self.peer.write_bytes(b'Peer staged content\n')
        self.command('add','report.md')
        self.peer.write_bytes(b'Peer working change\n')
        linked_index=Path(top.gitdir.path)/'index'
        index=linked_index.read_bytes()
        common=Path(top.common.path)
        def snapshot():
            return {path.relative_to(common):path.read_bytes() for path in common.rglob('*') if path.is_file()}
        shared=snapshot()
        revision=self.multi_revision()
        self.accept(revision)
        self.assertEqual(self.stored_acceptances(),1)
        self.assertEqual(snapshot(),shared)
        self.assertEqual(linked_index.read_bytes(),index)
        self.assertEqual(primary_index.read_bytes(),original_index)
        self.assertEqual(self.peer.read_bytes(),b'Peer working change\n')
        for name,body in self.after.items():
            self.assertEqual((linked/name).read_bytes(),body)


class WindowsHookBoundaryTests(unittest.TestCase):
    def test_python_hook_wrapper_blocks_input_error(self):
        from colvia.platforms import windows_scoped_git as native

        stderr=StringIO()
        with (patch.object(native,'main',side_effect=ValueError('untrusted stdin')),
              redirect_stderr(stderr), self.assertRaises(SystemExit) as failure):
            exec(native._BOOTSTRAP,{})
        self.assertEqual(failure.exception.code,2)
        self.assertNotIn('untrusted stdin',stderr.getvalue())

    def test_unapproved_write_gets_blocking_exit(self):
        from colvia.platforms import windows_scoped_git as native

        request={'tool_name':'Write','session_id':'fixture','hook_event_name':'PreToolUse',
                 'tool_input':{'file_path':'/fixture/b.ts'}}
        config={'session':'fixture','reads':['/fixture/b.ts'],'target':'/fixture/a.ts'}
        stdin=TextIOWrapper(BytesIO(json.dumps(request).encode('utf-8')))
        with patch.object(sys,'stdin',stdin), redirect_stderr(StringIO()), redirect_stdout(StringIO()) as output:
            code=native._hook(None,Path('/fixture/session.json'),config)
        self.assertEqual(code,2)
        self.assertEqual(output.getvalue(),'')

    def hook(self, folder, tool_input):
        from colvia.platforms import windows_scoped_git as native

        request={'tool_name':'PowerShell','session_id':'fixture','tool_use_id':'toolu_fixture',
                 'hook_event_name':'PreToolUse','tool_input':tool_input}
        stdin=TextIOWrapper(BytesIO(json.dumps(request).encode('utf-8')))
        with patch.object(sys,'stdin',stdin),redirect_stdout(StringIO()) as output,redirect_stderr(StringIO()):
            code=native._hook(PosixFiles(),folder/'session.json',{'session':'fixture','audit':str(folder)})
        return code,output.getvalue()

    def test_shell_passes_command_as_data(self):
        from colvia.platforms import windows_scoped_git as native

        raw="Write-Output 'a b'\nWrite-Output \"A `$B\""
        with tempfile.TemporaryDirectory() as path:
            folder=Path(path).resolve()
            status,output=self.hook(folder,{'command':raw,'run_in_background':True,'description':'Fixture'})
            request=next(folder.glob('*.request'))
            self.assertEqual(json.loads(request.read_bytes())['tool'],'toolu_fixture')
        self.assertEqual(status,0)
        decision=json.loads(output)['hookSpecificOutput']['updatedInput']
        self.assertIn(native._encoded(raw),decision['command'])
        self.assertNotIn(raw,decision['command'])
        self.assertIs(decision['run_in_background'],False)

    def test_shell_rejects_unknown_fields_and_always_sets_background_false(self):
        with tempfile.TemporaryDirectory() as path:
            folder=Path(path).resolve()
            self.assertEqual(self.hook(folder,{'command':'Get-Location','extra':True}),(2,''))
            self.assertFalse(list(folder.glob('*.request')))
            status, output=self.hook(folder,{'command':'Get-Location'})
            self.assertEqual(status,0)
            payload=json.loads(output)['hookSpecificOutput']['updatedInput']
            self.assertIs(payload['run_in_background'],False)

    def test_receipt_requires_matching_observed_call_and_policy(self):
        from hashlib import sha256
        from colvia.platforms import windows_scoped_git_audit as audit

        files=PosixFiles()
        with tempfile.TemporaryDirectory() as path:
            root=Path(path).resolve()
            logs,policies=root/'audit',root/'policies'
            files.create_directory(logs)
            files.create_directory(policies)
            files.create(logs/'transcript',b'fixture')
            command='Get-Location'
            ident='a'*32
            def verify(content):
                trace={'sessionId':'fixture','type':'assistant','message':{'content':content}}
                raw_trace = json.dumps(trace).encode('utf-8')+b'\n'
                return audit._verified_receipts(files,logs,policies,'fixture',
                                                audit._lines(BytesIO(raw_trace),len(raw_trace)),lambda *_:False)
            tool={'type':'tool_use','name':'PowerShell','id':'toolu_1','input':{'command':command}}
            with self.assertRaisesRegex(RecordError,'scoped-git-shell-proof-unavailable'):
                verify([tool])
            raw=command.encode('utf-16-le')
            audit.register(files,logs,'fixture','toolu_1',raw,ident)
            with self.assertRaisesRegex(RecordError,'scoped-git-shell-proof-unavailable'):
                audit.claim(files,logs,'fixture',ident,b'other')
            digest=audit.claim(files,logs,'fixture',ident,raw)
            with self.assertRaises(FileExistsError):
                audit.claim(files,logs,'fixture',ident,raw)
            with self.assertRaises(FileNotFoundError):
                verify([tool])
            policy=b'fixture policy'
            files.create(policies/(ident+'.json'),policy)
            audit.complete(files,logs,ident,digest,sha256(policy).hexdigest(),0)
            self.assertEqual(verify([tool])['count'],1)
            extra=policies/'unused.json'
            files.create(extra,b'{}')
            with self.assertRaisesRegex(RecordError,'scoped-git-shell-proof-unavailable'):
                verify([tool])
            extra.unlink()
            with self.assertRaisesRegex(RecordError,'scoped-git-shell-proof-unavailable'):
                verify([dict(tool,input={'command':'Get-Item'})])
            with self.assertRaisesRegex(RecordError,'scoped-git-shell-proof-unavailable'):
                verify([tool,dict(tool,id='toolu_no_hook')])
            receipt=logs/(ident+'.receipt')
            receipt.write_bytes(canonical_bytes({'request':'b'*64,'policy':sha256(policy).hexdigest(),'exit':0}))
            with self.assertRaisesRegex(RecordError,'scoped-git-shell-proof-unavailable'):
                verify([tool])


class WindowsApplyRecoveryTests(unittest.TestCase):
    def test_parent_preparation_recovery_observes_ntfs_without_claiming_publication(self):
        from colvia.platforms.windows_scoped_effects import ScopedWindowsEffects

        path = Path('src/old.ts')
        original = {'path':str(path),'sha256':'original'}
        approved = {'path':str(path),'sha256':'approved'}
        manifest = {'ancestors':{'src':[1,2,3]}}
        item = {'path':str(path),'pre':original,'pre_native':[1,3,4],'post':approved,'post_native':[1,4,5]}
        access = {'security':'intact','attributes':32}
        pin = {'metadata':access}

        class Port:
            describe_parent_preparation_target = ScopedWindowsEffects.describe_parent_preparation_target

            @contextmanager
            def destination(self,name,ancestors):
                yield path

            def inspect(self,target,name):
                return next(self.observations)

        port = Port()
        cases = {
            'original':[(original,[1,3,4])]*2,
            'foreign':[(approved,[1,4,5])]*2,
            'missing':[(None,None)],
            'unverifiable':[(original,[1,3,4]),(approved,[1,4,5])],
        }
        with patch('colvia.scoped_git.sys.platform','win32'), patch(
            'colvia.platforms.windows_scoped_effects.metadata',return_value=access
        ):
            for state,observations in cases.items():
                with self.subTest(state=state):
                    port.observations = iter(observations)
                    result = ScopedGitWork.recovery_target(None,port,manifest,0,item,pin,None,None,preparing=True)
                    self.assertEqual(result['state'],state)
                    if state=='unverifiable':
                        self.assertEqual(result['reason'],'managed-target-changed')

    def test_remove_gap_resume_replay_and_foreign_file(self):
        class NativeModel:
            def __init__(self, root, failure):
                self.target=root/'candidate.ts'
                self.target.write_bytes(b'original')
                self.original=root/'recovery.ts'
                self.original.write_bytes(b'original')
                self.post=root/'replacement.ts'
                self.post.write_bytes(b'approved')
                self.failure=failure
                self.intent=False
                self.accepts=0

            @contextmanager
            def destination(self, path, ancestors):
                yield self.target

            def classify(self, manifest, recovery, meta):
                if not self.target.exists():
                    return 'missing'
                body=self.target.read_bytes()
                if body==b'approved' and not self.post.exists():
                    return 'published'
                return 'original' if body==b'original' else 'foreign'

            def verify_copy(self, manifest, recovery, original):
                image=self.original if original else self.post
                if image.read_bytes()!=(b'original' if original else b'approved'):
                    raise RecordError('invalid-test-recovery')

            def mark_removal(self, manifest, reverse):
                self.intent=True

            def remove_exact(self, path, pre, identity, meta, before):
                before()
                path.unlink()
                if self.failure=='remove':
                    raise InterruptedError('after removal')

            def recoverable_gap(self, manifest, recovery, restoring):
                if not self.intent or not self.post.exists():
                    return False
                self.verify_copy(manifest,recovery,True)
                self.verify_copy(manifest,recovery,False)
                return True

            def install_private(self, manifest, recovery, meta, original):
                if self.failure=='peer-race':
                    self.target.write_bytes(b'colleague')
                # Model the actual no-replace rename with an atomic filesystem operation.
                os.link(self.post,self.target)
                self.post.unlink()
                if self.failure=='install':
                    raise InterruptedError('after publication')

            @contextmanager
            def pin_final(self, manifest, recovery, meta, restoring):
                if self.classify(manifest,recovery,meta)!='published':
                    raise RecordError('test-not-published')
                yield

            def finish(self, validate):
                validate(None)
                self.accepts += 1

        manifest={'items':[{'path':'candidate.ts','pre':{},'pre_native':[]}],'ancestors':{}}
        for mode in ('remove','install','peer','peer-race','no-intent','tampered'):
            with self.subTest(mode=mode),tempfile.TemporaryDirectory() as root:
                native=NativeModel(Path(root),'install' if mode=='install' else 'remove')
                def apply():
                    ScopedGitWork.apply_windows(None,native,manifest,{}, {}, lambda:None,native.finish)
                with self.assertRaises(InterruptedError):
                    apply()
                self.assertEqual(native.accepts,0)
                native.failure = 'peer-race' if mode=='peer-race' else None
                if mode=='peer':
                    native.target.write_bytes(b'colleague')
                if mode=='no-intent':
                    native.intent=False
                if mode=='tampered':
                    native.original.write_bytes(b'unverified')
                if mode in ('peer','peer-race','no-intent','tampered'):
                    with self.assertRaises((RecordError,FileExistsError)):
                        apply()
                    self.assertEqual(native.accepts,0)
                    if mode.startswith('peer'):
                        self.assertEqual(native.target.read_bytes(),b'colleague')
                    else:
                        self.assertFalse(native.target.exists())
                else:
                    apply()
                    self.assertEqual(native.accepts,1)
                    self.assertEqual(native.target.read_bytes(),b'approved')
