"""Read-only managed Work recommendations against real synthetic Git records."""
from contextlib import ExitStack, nullcontext, redirect_stdout
from io import StringIO
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from colvia import cli, managed_scoped_git
from colvia.cli import main, parser
from colvia.codec import RecordError
from colvia.presentation import human
from colvia.scoped_git import tool_identity
from colvia.scoped_git_records import WINDOWS_EXPANDED_AUDITED_PROFILES
from colvia.workspace import LocalWorkspace
from test_scoped_git_text_auto import TextAutoCases


class MacClaudeInstallMessages(unittest.TestCase):
    def test_install_layout_and_version_refusals_explain_different_actions(self):
        from pathlib import Path
        from colvia.codec import RecordError
        from colvia.platforms.darwin_pptx_in_place import verify_claude
        from colvia.presentation import MESSAGES

        home = Path('/synthetic-home')
        cases = (
            (home/'bin'/'claude', 'scoped-git-mac-claude-install-layout-unsupported', '설치 방식'),
            (home/'.local'/'share'/'claude'/'versions'/'2.1.339',
             'scoped-git-mac-claude-version-unsupported', '2.1.340 이상'),
        )
        for path, error, guidance in cases:
            with (self.subTest(error=error),
                  patch('colvia.platforms.darwin_pptx_in_place.Path.home',return_value=home)):
                with self.assertRaisesRegex(RecordError,error):
                    verify_claude({'path':str(path)})
                self.assertIn(guidance,MESSAGES[error])


class ManagedPreviewTests(TextAutoCases):
    def managed(self, *args, session_entry=None, json_output=True, expect_error=False, release='0.7.1'):
        def workspace(root, *, readonly, allow_registration=True, revalidate_git=False, observe_git=False):
            self.workspace_calls.append((readonly,allow_registration))
            self.assertEqual(root,self.root)
            store = self.authority.store(readonly=readonly)
            return self.authority, store, LocalWorkspace(store,self.root,self.workspace,git=self.git,
                locator_reader=lambda: self.locator)
        if session_entry is None:
            lease = SimpleNamespace(hold=nullcontext, check=lambda:None, verified=SimpleNamespace(release=release))
            session_entry = SimpleNamespace(lease=lease, pointer={'manifest_sha256':'a'*64},workspace=workspace)
        output = StringIO()
        with redirect_stdout(output):
            code = main([*(['--json'] if json_output else []),'--root',str(self.root),*args],
                        entry=session_entry)
        if expect_error:
            self.assertNotEqual(code,0,output.getvalue())
        else:
            self.assertEqual(code,0,output.getvalue())
        return json.loads(output.getvalue()) if json_output else output.getvalue()

    def setUp(self):
        super().setUp()
        from colvia.cli import read_locator

        self.locator = read_locator(self.root,self.git)
        self.workspace_calls = []
        self.exe = str(self.git.executable)
        self.selection = ['--agent-kind','claude-code','--title','Synthetic protected work',
            '--target','value.ts','--input','check.ts','--arg','check.ts',
            '--mxc',self.exe,'--agent',self.exe,'--checker',self.exe]

    def qualified(self):
        key = ('windows','arm64','claude-code')
        pins = {role:tool_identity(self.exe,role=role)['sha256'] for role in ('mxc','agent','checker')}
        stack = ExitStack()
        # Preview reads current_platform(); the installed plan gate reads the
        # host sys.platform. Give both stages the same Windows stand-in so a Mac
        # test host does not route this Windows fixture into the Mac port gate.
        stack.enter_context(patch.object(cli,'sys',SimpleNamespace(platform='win32')))
        stack.enter_context(patch('colvia.platforms.windows_architecture.sys',
                                  SimpleNamespace(platform='win32',
                                      getwindowsversion=lambda: SimpleNamespace(build=26300))))
        stack.enter_context(patch('colvia.protected_tools.ProtectedTools',
                                  **{'return_value.is_live_claude.return_value':True}))
        stack.enter_context(patch.multiple(managed_scoped_git,current_platform=lambda:key[:2],
                              QUALIFIED={key:(WINDOWS_EXPANDED_AUDITED_PROFILES['arm64'],pins)}))
        return stack

    def test_cross_platform_ordinary_default(self):
        before = self.scope_head()
        with (patch('colvia.work_start_preview.managed_plan_tools') as tools,
              patch('colvia.work_start_preview.qualified_profile') as profiles,
              patch.object(LocalWorkspace,'observe',side_effect=AssertionError('full plan observation'))):
            for system, arch in (('windows','x64'), ('windows','arm64'), ('macos','arm64')):
                for kind, lang in (([], 'ko'), (['--kind','ordinary'], 'en')):
                    with (self.subTest(platform=system, arch=arch, kind=kind),
                          patch('colvia.managed_scoped_git.current_platform',return_value=(system,arch)),
                          patch('colvia.ui_language.ui_language',return_value=lang)):
                        value = self.managed('work','preview',self.work_name,*kind,
                                             '--target','value.ts','--add','reports/new.md')
                        self.assertEqual((value['state'],value['recommended'],value['ordinary_command']),
                                         ('ordinary-proposed','ordinary','ordinary plan'))
                        self.assertEqual(value['proposal']['scope'],['value.ts','reports/new.md'])
                        self.assertFalse(value['writes_records'])
                        self.assertNotIn('requested_network',value)
                        self.assertNotIn('login_command',value)
                        visible = human(value)
                        self.assertIn('수락 전' if lang=='ko' else 'before acceptance',visible)
                        self.assertIn('변경이 남습니다' if lang=='ko' else 'Edits remain',visible)
                        self.assertIn('1만' if lang=='ko' else '10,000',visible)
                        self.assertNotIn('scoped-git plan',visible)
                        self.assertIn('추가 · "reports/new.md"' if lang=='ko' else 'Add · "reports/new.md"', visible)
                        self.assertIn('수정 · "value.ts"' if lang=='ko' else 'Modify · "value.ts"', visible)
            tools.assert_not_called()
            profiles.assert_not_called()
        self.assertEqual(self.scope_head(),before)
        self.assertFalse((self.root/'reports').exists())
        self.assertEqual((self.runner.starts,self.runner.checks),(0,0))

    def test_ordinary_rename_and_removal_are_visible_before_planning(self):
        with patch('colvia.ui_language.ui_language',return_value='en'):
            result = self.managed('work','preview',self.work_name,'--rename','value.ts','draft.ts',
                                  '--delete','check.ts')
            self.assertEqual(result['proposal']['changes'],{'check.ts':'delete'})
            self.assertEqual(result['proposal']['renames'],{'value.ts':'draft.ts'})
            self.assertEqual(set(result['proposal']['scope']),{'value.ts','draft.ts','check.ts'})
            self.assertIn('Delete · "check.ts"',human(result))
            self.assertIn('Rename · "value.ts" → "draft.ts"',human(result))
            self.original_and_index()

    def test_size_warning_reuses_checked_index(self):
        before = self.scope_head()
        for count in (10_000,10_001):
            for lang, suggestion in (('ko','Git 보호 Work'),('en','protected Git Work')):
                with (self.subTest(count=count,lang=lang),patch.object(type(self.git),'index',return_value=range(count)) as index,
                      patch('colvia.managed_scoped_git.current_platform',return_value=('windows','x64')),
                      patch('colvia.ui_language.ui_language',return_value=lang)):
                    result = self.managed('work','preview',self.work_name,'--target','value.ts')
                    self.assertEqual(result['tracked_paths'],count)
                    self.assertEqual(index.call_count,1)
                    visible = human(result)
                    for term in ('Windows x64','146.6','51.49','2.555','26.184','57.179','9.235',suggestion,
                                 '한 번 측정' if lang=='ko' else 'one Windows',
                                 '사람이나 모델' if lang=='ko' else 'people or the model'):
                        self.assertEqual(term in visible,count > 10_000,term)
                    self.assertNotIn('시제품',visible)
                    self.assertNotIn('prototype',visible)
        self.assertEqual(self.scope_head(),before)

    def test_explicit_protection_does_not_offer_ordinary(self):
        before = self.scope_head()
        request = ('work','preview',self.work_name,'--kind','protected')
        with self.qualified(), patch('colvia.work_start_preview._verify_ordinary') as alternate:
            shown = self.managed(*request,*self.selection)
            self.assertEqual(shown['state'],'protected-proposed')
            self.assert_no_switch(shown)
            for extras in (['--network','external'],['--pseudonym-grant','a'*64,'--network','external']):
                refused = self.managed(*request,*self.selection,*extras)
                self.assertEqual(refused['state'],'protected-unavailable')
                self.assert_no_switch(refused)
            with patch('colvia.work_start_preview.present',return_value=True):
                refused = self.managed(*request,*self.selection)
                self.assertEqual(refused['reason']['code'],'scoped-git-worktree-required')
                self.assert_no_switch(refused)
            with patch('colvia.managed_scoped_git.current_platform',return_value=('macos','arm64')):
                refused = self.managed(*request,'--agent-kind','codex','--target','value.ts')
                self.assertEqual(refused['state'],'protected-unavailable')
                self.assert_no_switch(refused)
            alternate.assert_not_called()
        self.assertEqual(self.scope_head(),before)

    def test_mac_codex_copy_is_refused_before_intake_without_an_ordinary_alternative(self):
        before = self.scope_head()
        with (patch('colvia.managed_scoped_git.current_platform',return_value=('macos','arm64')),
              patch('colvia.pseudonym_intake.commitment_for') as intake,
              patch('colvia.work_start_preview.managed_plan_tools') as tools,
              patch('colvia.work_start_preview._verify_ordinary') as ordinary):
            for lang in ('ko','en'):
                for flag in (['--pseudonym'],['--pseudonym-grant','a'*64]):
                    with patch('colvia.ui_language.ui_language',return_value=lang):
                        result=self.managed('work','preview',self.work_name,'--agent-kind','codex',
                                            '--target','value.ts',*flag)
                        self.assertEqual(result['state'],'protected-unavailable')
                        self.assertEqual(result['reason']['code'],'scoped-git-release-unqualified')
                        self.assertIn('Claude Code',result['reason']['message'])
                        self.assertNotIn('login_command',result)
                        self.assertNotIn('setup',result)
                        self.assert_no_switch(result)
            intake.assert_not_called()
            tools.assert_not_called()
            ordinary.assert_not_called()
        self.assertEqual(before,self.scope_head())

    def test_copy_preview_distinguishes_new_selection_from_an_existing_grant(self):
        before = self.scope_head()
        request = ('work','preview',self.work_name,'--kind','protected','--agent-kind','claude-code',
                   '--pseudonym','--target','summary.md','--title','Summary')
        with (patch('colvia.managed_scoped_git.current_platform',return_value=('macos','arm64')),
              patch('colvia.pseudonym_intake.request_copy',side_effect=AssertionError('opened a picker')),
              patch('colvia.work_start_preview.managed_plan_tools',return_value={}) as tools,
              patch('colvia.work_start_preview.managed_service') as service):
            result = self.managed(*request)
            self.assertEqual(result['state'],'pseudonym-owner-selection-required')
            self.assertFalse(result['writes_records'])
            self.assert_no_switch(result)
            tools.assert_not_called()
            service.assert_not_called()
            plan = service.return_value.plan
            plan.return_value = dict(title='Summary',changes={'summary.md':'add'},renames={},
                                     new_directories=[],check_command=['check'],check_inputs=[])
            with patch('colvia.pseudonym_intake.commitment_for',return_value='a'*64) as grant:
                result = self.managed(*request)
            self.assertEqual(grant.call_args.args[1:],(self.work_name,'summary.md'))
            self.assertEqual(result['state'],'protected-proposed')
            self.assertTrue(plan.call_args.kwargs['preview'])
            self.assertEqual(plan.call_args.kwargs['pseudonym_grant'],'a'*64)
            self.assertNotIn('ordinary_command',result)
        self.assertEqual(self.scope_head(),before)

    def test_conflicting_copy_or_protection_arguments_stop(self):
        for args in (['--pseudonym'],['--pseudonym-grant','1'*64],['--input','check.ts'],
                     ['--agent-kind','codex'],['--reuse-prettier'],['--network','work-only'],['--network','external']):
            with self.subTest(args=args):
                refusal = self.managed('work','preview',self.work_name,'--kind','ordinary',*args)
                self.assertEqual(refusal['reason']['code'],'work-preview-mode-conflict')
                self.assert_no_switch(refusal)

    def test_repeated_mode_or_explicit_network_never_switches_to_direct_edits(self):
        from contextlib import redirect_stderr

        for repeated in (['--kind','protected','--kind','ordinary'],
                         ['--network','external','--network','work-only']):
            with self.subTest(arguments=repeated), redirect_stderr(StringIO()), self.assertRaises(SystemExit):
                parser(managed=True).parse_args(['work','preview',self.work_name,*repeated])
        with self.qualified():
            preview = self.managed('work','preview',self.work_name,'--network','work-only')
            self.assertEqual(preview['state'],'protected-inputs-required')
            self.assert_no_switch(preview)

    def test_ordinary_preview_does_not_bypass_git_policy_or_invalid_files(self):
        before = self.scope_head()
        for args in (['--target','missing.ts'],['--add','value.ts'],['--delete','.git/index'],
                     ['--rename','value.ts','check.ts'],['--target','value.ts','--delete','value.ts']):
            with self.subTest(args=args):
                result = self.managed('work','preview',self.work_name,*args)
                self.assertEqual(result['state'],'ordinary-unavailable')
                self.assertNotIn('ordinary_command',result)
        with patch.object(type(self.git),'index',side_effect=RecordError('unmerged-index')):
            refused = self.managed('work','preview',self.work_name,'--add','new.md')
            self.assertEqual(refused['reason']['code'],'unmerged-index')
            self.assertNotIn('ordinary_command',refused)
        self.assertEqual(before,self.scope_head())

    def test_complete_attribute_diagnostics_only(self):
        from colvia.adapters.git import _only_attribute_syntax
        name = b'# is not a valid attribute name: .gitattributes:2\n'
        negative = (b'warning: Negative patterns are ignored in git attributes\n'
                    b"Use '\\!' for literal leading exclamation.\n")
        io = b'warning: unable to access attributes: permission denied\n'
        macro = b'[attr]example text not allowed: src/.gitattributes:3\n'
        for ok in (name,name[1:],macro,negative,name+negative,negative.replace(b'\n',b'\r\n')):
            self.assertTrue(_only_attribute_syntax(ok))
        for bad in (b'',b'\n',io,io+name,negative+io,macro+io,name[:-1],negative.splitlines(True)[0],name+b'\n'):
            self.assertFalse(_only_attribute_syntax(bad))

    def test_ordinary_alternative_requires_consistent_repository_and_existing_inputs(self):
        before = self.scope_head()
        draft = self.root/'draft.md'
        draft.write_bytes(b'local\n')
        selection = list(self.selection)
        selection[selection.index('value.ts')] = draft.name
        with self.qualified():
            def preview():
                return self.managed('work','preview',self.work_name,*selection)
            self.assertEqual(preview()['state'],'ordinary-choice-required')
            (self.root/'.git/info/attributes').write_bytes(b'*.ts bad?=ignored\n')
            lock = self.root/'.git/index.lock'
            lock.touch()
            self.assert_no_switch(preview())
            lock.unlink()
            draft.unlink()
            self.assert_no_switch(preview())
            selection[selection.index('--target')] = '--add'
            self.assertEqual(preview()['state'],'ordinary-choice-required')
            selection[selection.index('check.ts')] = 'missing.ts'
            self.assert_no_switch(preview())
        self.assertEqual(before,self.scope_head())

    def test_ordinary_choice_for_unsupported_attribute_macro_does_not_hide_policy_loss(self):
        folder = self.root/'sub'
        folder.mkdir()
        (folder/'draft.md').write_bytes(b'local\n')
        rules = folder/'.gitattributes'
        rules.write_bytes(b'[attr]example text\n')
        selection = self.selection.copy()
        selection[selection.index('value.ts')] = 'sub/draft.md'
        with self.qualified():
            def preview():
                return self.managed('work','preview',self.work_name,*selection)
            self.assertEqual(preview()['state'],'ordinary-choice-required')
            rules.unlink()
            rules.mkdir()
            self.assert_no_switch(preview())

    def test_per_worktree_settings_require_effective_policy_and_no_lock(self):
        self.command('config','extensions.worktreeConfig','true')
        settings = self.root/'.git/config.worktree'
        before = self.scope_head()
        with self.qualified():
            def preview():
                return self.managed('work','preview',self.work_name,*self.selection)
            settings.write_bytes(b'[core]\n sparseCheckout=false\n')
            self.assertEqual(preview()['state'],'ordinary-choice-required')
            lock = self.root/'.git/HEAD.lock'
            lock.touch()
            self.assert_no_switch(preview())
            lock.unlink()
            settings.write_bytes(b'[core]\n sparseCheckout=true\n')
            self.assert_no_switch(preview())
        self.assertEqual(before,self.scope_head())

    def test_protected_limits_are_not_git_failures(self):
        before = self.scope_head()
        (self.root/'local.md').write_bytes(b'local\n')
        (self.root/'.git/info/exclude').write_bytes(b'local.md\n')
        (self.root/'draft.ts').write_bytes(b'draft\n')
        (self.root/'large.csv').write_bytes(b'x'*(4*1024*1024+1))
        (self.root/'small.csv').write_bytes(b'x\n')
        self.command('add','large.csv','small.csv')
        self.command('update-index','--chmod=+x','value.ts')
        self.command('commit','-qm','fixture')
        with self.qualified():
            for target,check in (('local.md','check.ts'),('small.csv','draft.ts'),
                                 ('large.csv','check.ts'),('value.ts','check.ts')):
                with self.subTest(target=target):
                    selection = [target if v=='value.ts' else check if v=='check.ts' else v for v in self.selection]
                    preview = self.managed('work','preview',self.work_name,*selection)
                    self.assertEqual(preview['state'],'ordinary-choice-required',preview)
                    self.assertIn('ordinary_command',preview)
        self.assertEqual(before,self.scope_head())

    def test_count_and_line_endings_offer_choice_only_after_git_check(self):
        before = self.scope_head()
        (self.root/'.gitattributes').write_bytes(b'*.txt text eol=lf\n')
        (self.root/'memo.txt').write_bytes(b'a\n')
        self.command('add','memo.txt','.gitattributes')
        self.command('commit','-qm','line endings')
        (self.root/'memo.txt').write_bytes(b'a\r\n')
        names = [f'local-{number}.txt' for number in range(70)]
        for name in names:
            (self.root/name).write_bytes(b'x\n')
        with self.qualified():
            for paths,code in ((['memo.txt'],'scoped-git-eol-preimage-mismatch'),
                               (names,'scoped-git-target-limit')):
                selection = self.selection.copy()
                i = selection.index('--target')
                selection[i:i+2] = [arg for path in paths for arg in ('--target',path)]
                result = self.managed('work','preview',self.work_name,*selection)
                self.assertEqual(result['state'],'ordinary-choice-required',result)
                self.assertEqual(result['reason']['code'],code)
                lock = self.root/'.git/index.lock'
                lock.touch()
                self.assert_no_switch(self.managed('work','preview',self.work_name,*selection))
                lock.unlink()
        self.assertEqual(before,self.scope_head())

    def test_qualified_git_proposes_protected_before_first_record_without_starting(self):
        self.add_eol_fixture()
        self.set_fixture_rule(b'text=auto eol=lf')
        before = self.scope_head()
        with self.qualified():
            preview = self.managed('work','preview',self.work_name,*self.selection)
        self.assertEqual(self.workspace_calls,[(True,False)])
        self.assertEqual(self.scope_head(),before)
        self.assertFalse(preview['writes_records'])
        self.assertEqual((preview['state'],preview.get('recommended')),('protected-proposed','protected'),preview)
        self.assertEqual(preview['compatibility_notice'],'first-protected-record-blocks-older-writers')
        self.assertEqual(preview['login'],'not-checked')
        self.assertEqual(preview['login_command'],'manage protected-tools-login claude-code')
        self.assertNotIn('login_command',preview['proposal'])
        self.assertEqual(preview['proposal']['changes'],{'value.ts':'modify'})
        self.assertEqual(preview['proposal']['check_inputs'],['check.ts'])
        self.assertEqual(preview['proposal']['check_command'],[self.exe,'check.ts'])
        self.assertEqual(preview['network'],{'tools':'work-only','checker':'blocked'})
        self.assertEqual(preview['protected_command'],'scoped-git plan')
        self.assertIn('이전 버전',human(preview))
        self.assertEqual(self.runner.starts,0)
        self.assertEqual(self.runner.checks,0)
        self.original_and_index()

    def assert_no_switch(self, result):
        self.assertNotIn('ordinary_command',result)
        rendered = human(result)
        for words in ('ordinary plan','일반 Work','ordinary Work'):
            self.assertNotIn(words,rendered)

    def test_inconclusive_or_unknown_errors_never_offer_ordinary(self):
        from colvia.scoped_git_attributes import AttributeRefusal
        before = self.scope_head()
        errors = [RecordError(code) for code in (
            'git-executable-changed','git-topology-changed','worktree-backlink-mismatch',
            'sparse-worktree-not-supported','git-process-timeout','git-ref-unavailable',
            'scoped-git-attribute-or-ignore-unsupported','scoped-git-unavailable-index',
            'scoped-git-release-unqualified','scoped-git-worktree-required',
            'scoped-git-external-network-unavailable','scoped-git-unsupported-filename',
            'scoped-git-eol-text-required','unknown-future-error')]
        errors.extend((OSError(),PermissionError(),AttributeRefusal('value.ts','text')))
        with self.qualified():
            for error in errors:
                with (self.subTest(error=str(error)),
                      patch('colvia.work_start_preview.managed_plan_tools',side_effect=error)):
                    result = self.managed('work','preview',self.work_name,*self.selection)
                    self.assertEqual(result['state'],'protected-unavailable')
                    self.assert_no_switch(result)
                    if isinstance(error, AttributeRefusal):
                        self.assertIn('value.ts',human(result))
        self.assertEqual(before,self.scope_head())
        self.assertEqual((self.runner.starts,self.runner.checks),(0,0))

    def test_login_hint_belongs_only_to_the_matching_provider_and_platform(self):
        before = self.scope_head()
        with (self.qualified(), patch('colvia.work_start_preview.qualified_profile'),
              patch('colvia.work_start_preview.managed_plan_tools',return_value={}),
              patch('colvia.work_start_preview.managed_service') as service,
              patch('colvia.work_start_preview.require_codex_plan_scope'),
              patch('colvia.connect_readiness._dedicated_login') as login):
            plan = dict(title='Preview', changes={}, renames={}, new_directories=[],
                        check_command=['check'], check_inputs=['check.ts'])
            service.return_value.plan.return_value = plan
            for os_name, arch in (('windows','arm64'), ('windows','x64'), ('macos','arm64')):
                cases = [('claude-code',True), ('codex',True)] if os_name=='macos' else [
                    ('claude-code',False), ('claude-code',True), ('codex',False), ('codex',True)]
                for agent, masked in cases:
                    with (self.subTest(platform=os_name, arch=arch, agent=agent, masked=masked),
                          patch('colvia.work_start_preview.profile_key',return_value=(os_name,arch,agent))):
                        args = ['--agent-kind',agent,*self.selection[2:]]
                        if masked:
                            args += ['--pseudonym-grant','1'*64]
                        result = self.managed('work','preview',self.work_name,*args)
                        self.assertEqual(result.get('proposal'),plan,result)
                        self.assertNotIn('login_command',plan)
                        if os_name=='macos' and agent=='claude-code':
                            self.assertNotIn('login_command',result)
                            self.assertNotIn('login',result)
                            check = result['sign_in_check']
                            self.assertEqual((check['by'],check['when'],check['subscription_requests']),
                                             ('agent','before-start',1))
                            self.assertNotIn('approval_id',check)
                            self.assertNotIn('sign_in_check',plan)
                            flags = check['arguments']
                            self.assertEqual(flags[-1],'OK')
                            self.assertIn('--safe-mode',flags)
                            self.assertIn('--no-session-persistence',flags)
                            for flag, setting in (('--max-turns','1'),('--tools',''),('--setting-sources',''),
                                                  ('--permission-mode','dontAsk'),('--output-format','json')):
                                self.assertEqual(flags[flags.index(flag)+1],setting)
                            for lang, phrase in [('ko','개인 구독 사용량'),('en','personal subscription usage')]:
                                with patch('colvia.ui_language.ui_language',return_value=lang):
                                    preview = self.managed('work','preview',self.work_name,*args)
                                    self.assertIn(phrase,human(preview))
                                    self.assertNotIn('--print',human(preview))
                            continue
                        self.assertNotIn('sign_in_check',result)
                        expected = 'manage protected-tools-login '+agent+(' --pseudonym' if masked else '')
                        self.assertEqual(result['login'],'not-checked')
                        self.assertEqual(result['login_command'],expected)
                        for lang, phrase in [('ko','확인하지 않았습니다'),('en','has not checked')]:
                            with patch('colvia.ui_language.language_status',return_value={'language':lang}):
                                shown = human(result)
                                self.assertIn(phrase,shown)
                                launcher = './colvia ' if os_name=='macos' else r'.\colvia.cmd '
                                self.assertIn(launcher+expected,shown.splitlines())
                                self.assertEqual('PowerShell' in shown,os_name=='windows')
            login.assert_not_called()
        self.assertEqual(before,self.scope_head())

    def test_pseudonym_has_no_ordinary_alternative_even_in_success(self):
        from colvia.scoped_git_attributes import UnsupportedAttribute
        before = self.scope_head()
        with (self.qualified(), patch('colvia.work_start_preview.qualified_profile'),
              patch('colvia.work_start_preview.managed_plan_tools',return_value={}),
              patch('colvia.work_start_preview.managed_service') as service):
            args = ['--pseudonym-grant','1'*64]
            for opts, state in (([], 'protected-inputs-required'),
                                (['--agent-kind','claude-code'], 'protected-inputs-required'),
                                (['--network','external'], 'protected-unavailable')):
                result = self.managed('work','preview',self.work_name,*args,*opts)
                self.assertEqual(result['state'],state)
                self.assert_no_switch(result)
            service.assert_not_called()
            plan = service.return_value.plan
            plan.return_value = dict(title='Preview',changes={},renames={},new_directories=[],
                                     check_command=['check'],check_inputs=['check.ts'])
            proposal = self.managed('work','preview',self.work_name,*self.selection,*args)
            self.assertEqual(proposal['state'],'protected-proposed')
            self.assertTrue(service.call_args.kwargs['pseudonym'])
            self.assert_no_switch(proposal)
            plan.side_effect = UnsupportedAttribute('value.ts','filter')
            result = self.managed('work','preview',self.work_name,*self.selection,*args)
            self.assertEqual(result['state'],'protected-unavailable')
            self.assert_no_switch(result)
        self.assertEqual(before,self.scope_head())

    def test_git_busy_markers_are_not_an_alternate_mode(self):
        before = self.scope_head()
        index = (self.root/'.git/index').read_bytes()
        for name in ('index.lock','HEAD.lock','packed-refs.lock','MERGE_HEAD','REBASE_HEAD',
                     'CHERRY_PICK_HEAD','REVERT_HEAD','BISECT_LOG','rebase-merge','rebase-apply','sequencer'):
            marker = self.root/'.git'/name
            with self.subTest(marker=name), self.qualified():
                directory = name in ('rebase-merge','rebase-apply','sequencer')
                if directory:
                    marker.mkdir()
                else:
                    marker.touch(exist_ok=False)
                try:
                    preview = self.managed('work','preview',self.work_name,*self.selection)
                    self.assertEqual(preview['state'],'protected-unavailable')
                    self.assert_no_switch(preview)
                finally:
                    marker.rmdir() if directory else marker.unlink()
        self.assertEqual(index,(self.root/'.git/index').read_bytes())
        self.assertEqual(self.scope_head(),before)
        self.assertEqual((self.runner.starts,self.runner.checks),(0,0))

    def test_git_failure_precedes_network_and_attribute_alternatives(self):
        self.add_eol_fixture()
        self.set_fixture_rule(b'filter=synthetic-fixture')
        index = self.root/'.git/index'
        before = self.scope_head()
        with self.qualified():
            for case in ('index.lock','MERGE_HEAD','sparse','corrupt'):
                marker = index.parent/case
                if case == 'sparse':
                    self.command('config','core.sparseCheckout','true')
                elif case == 'corrupt':
                    index.write_bytes(b'invalid index')
                else:
                    marker.touch(exist_ok=False)
                saved = index.read_bytes()
                try:
                    for network in ('external','work-only'):
                        with self.subTest(case=case,network=network):
                            result = self.managed('work','preview',self.work_name,*self.selection,
                                                  '--network',network)
                            self.assertEqual(result['state'],'protected-unavailable')
                            self.assert_no_switch(result)
                            self.assertEqual(index.read_bytes(),saved)
                finally:
                    if case == 'sparse':
                        self.command('config','--unset','core.sparseCheckout')
                    elif case != 'corrupt':
                        marker.unlink()
        self.assertEqual(before,self.scope_head())

    def test_folder_is_not_an_alternative_and_stage_evidence_is_stable(self):
        from colvia.work_impact import git_basis
        src = self.root/'src'
        (src/'sub').mkdir(parents=True)
        (src/'sub/b.ts').write_bytes(b'other\n')
        (src/'a.ts').write_bytes(b'file\n')
        (src/'.gitattributes').write_bytes(b'*.ts text\n')
        self.command('add','--','src')
        self.command('commit','-qm','Nested target')
        ws = SimpleNamespace(git=self.git,root=self.root)
        names = ['src','src/a.ts']
        self.assertEqual(git_basis(ws,names),git_basis(ws,names,new_plan=True))
        selection = list(self.selection)
        selection[selection.index('value.ts')] = 'src'
        before = self.scope_head()
        with self.qualified():
            for damaged in (False,True):
                if damaged:
                    oid = self.command('rev-parse','HEAD:src/sub').decode().strip()
                    obj = self.root/'.git/objects'/oid[:2]/oid[2:]
                    obj.rename(obj.with_name('fixture-held-object'))
                result = self.managed('work','preview',self.work_name,*selection,'--network','external')
                self.assertEqual(result['reason']['code'],'scope-entry-not-regular')
                self.assert_no_switch(result)
        self.assertEqual(before,self.scope_head())

    def test_unmerged_outside_selection_disables_only_the_ordinary_option(self):
        import subprocess

        oid = self.command('rev-parse','HEAD:value.ts').strip()
        rows = b''.join(b'100644 '+oid+b' '+stage+b'\telsewhere.ts\n' for stage in (b'1',b'2',b'3'))
        subprocess.run([self.exe,'-C',str(self.root),'update-index','--index-info'],
                       env=self.env,input=rows,check=True)
        index = self.root/'.git/index'
        original = index.read_bytes()
        before = self.scope_head()
        with self.qualified():
            early = self.managed('work','preview',self.work_name,*self.selection,'--network','external')
            self.assertEqual(early['state'],'protected-unavailable')
            self.assertEqual(early['reason']['code'],'unmerged-index')
            self.assert_no_switch(early)
            proposal = self.managed('work','preview',self.work_name,*self.selection)
            self.assertEqual(proposal['state'],'protected-proposed')
            self.assert_no_switch(proposal)
            reason = proposal['ordinary_unavailable']
            self.assertEqual(reason['code'],'unmerged-index')
            self.assertIn(reason['message'],human(proposal))
            direct = self.managed('ordinary','plan',self.work_name,'--title','Test','--goal','Edit',
                                  '--path','value.ts','--check','Check',expect_error=True)
            self.assertEqual(direct['error'],'unmerged-index')
        self.assertEqual(original,index.read_bytes())
        self.assertEqual(before,self.scope_head())

    def test_index_rule_descendant_is_not_part_of_target_basis(self):
        from colvia.work_impact import git_basis
        src = self.root/'src'
        rules = src/'.gitattributes'
        rules.mkdir(parents=True)
        (src/'a.ts').write_bytes(b'target\n')
        child = rules/'unrelated'
        child.write_bytes(b'unrelated\n')
        nested = rules/'child'/'.gitattributes'
        nested.parent.mkdir()
        nested.write_bytes(b'unrelated nested rules\n')
        self.command('add','--','src')
        self.command('commit','-qm','Historical directory')
        oid = self.command('rev-parse','HEAD:src/.gitattributes/child/.gitattributes').decode().strip()
        obj = self.root/'.git/objects'/oid[:2]/oid[2:]
        obj.rename(obj.with_name('fixture-held-object'))
        child.unlink()
        nested.unlink()
        nested.parent.rmdir()
        rules.rmdir()
        ws = SimpleNamespace(git=self.git,root=self.root)
        self.assertEqual(git_basis(ws,['src/a.ts']),git_basis(ws,['src/a.ts'],new_plan=True))
        plan = self.managed('ordinary','plan',self.work_name,'--title','Test','--goal','Edit',
                            '--path','src/a.ts','--check','Check')
        self.assertEqual(plan['receipt'],self.managed('ordinary','plan-review',self.work_name)['receipt'])

    def test_direct_plan_rejects_attribute_directory(self):
        (self.root/'src').mkdir()
        (self.root/'src/a.ts').write_bytes(b'target\n')
        (self.root/'src/.gitattributes').mkdir()
        before = self.scope_head()
        result = self.managed('ordinary','plan',self.work_name,'--title','Test','--goal','Edit',
                              '--path','src/a.ts','--check','Check',expect_error=True)
        self.assertIn('unsafe-metadata-file',json.dumps(result))
        self.assertEqual(before,self.scope_head())

    def test_selected_objects_only_and_compatible_basis(self):
        from colvia.work_impact import git_basis
        self.add_eol_fixture()
        self.set_fixture_rule(b'filter=synthetic-fixture')
        other = self.root/'unrelated.txt'
        other.write_bytes(b'unrelated synthetic file\n')
        self.command('add','--',other.name)
        self.command('commit','-qm','Unrelated object')
        ws = SimpleNamespace(git=self.git,root=self.root)
        previous = git_basis(ws,['value.ts'])
        def remove_object(spec):
            oid = self.command('rev-parse',spec).decode().strip()
            obj = self.root/'.git/objects'/oid[:2]/oid[2:]
            obj.rename(obj.with_name('fixture-'+obj.name))
        remove_object('HEAD:unrelated.txt')
        with patch.object(self.git,'_run',wraps=self.git._run) as run:
            self.assertEqual(previous,git_basis(ws,['value.ts'],new_plan=True))
            self.assertEqual(1,sum(call.args[1][0]=='cat-file' for call in run.call_args_list))
        with self.qualified():
            value = self.managed('work','preview',self.work_name,*self.selection)
            self.assertEqual(value['state'],'ordinary-choice-required')
        self.target.write_bytes(b'new staged target\n')
        self.command('add','--','value.ts')
        remove_object(':value.ts')
        with self.assertRaisesRegex(RecordError,'git-observation-unavailable'):
            git_basis(ws,['value.ts'],new_plan=True)

    def test_missing_tree_and_nested_policy_block_early_alternatives(self):
        subdir = self.root/'src'
        subdir.mkdir()
        (subdir/'value.ts').write_bytes(self.target.read_bytes())
        (self.root/'.gitattributes').write_bytes(b'*.ts filter=example\n')
        self.command('add','--','src/value.ts','.gitattributes')
        self.command('commit','-qm','Synthetic nested files')
        selection = list(self.selection)
        selection[selection.index('value.ts')]='src/value.ts'
        before = self.scope_head()
        with self.qualified():
            for case, spec in (('healthy',None),('directory',None),('missing-tree','HEAD^{tree}'),
                               ('missing-parent','HEAD:src'),('missing-blob','HEAD:src/value.ts'),
                               ('missing-rule','HEAD:.gitattributes')):
                if case == 'directory':
                    (subdir/'.gitattributes').mkdir()
                if spec:
                    oid = self.command('rev-parse',spec).decode().strip()
                    obj = self.root/'.git/objects'/oid[:2]/oid[2:]
                    held = obj.with_name('fixture-held-object')
                    if case == 'missing-rule':
                        (self.root/'.gitattributes').unlink()
                    obj.rename(held)
                try:
                    for network in ('external','work-only'):
                        with self.subTest(case=case,network=network):
                            result = self.managed('work','preview',self.work_name,*selection,'--network',network)
                            if case == 'healthy':
                                self.assertEqual(result['state'],'ordinary-choice-required')
                            else:
                                self.assertEqual(result['state'],'protected-unavailable',result)
                                self.assert_no_switch(result)
                finally:
                    if case == 'directory':
                        (subdir/'.gitattributes').rmdir()
                    if spec:
                        held.rename(obj)
        self.assertEqual(before,self.scope_head())
        self.assertEqual((0,0),(self.runner.starts,self.runner.checks))

    def test_policy_warning_and_unreadable_override_precede_alternatives(self):
        self.add_eol_fixture()
        self.set_fixture_rule(b'filter=synthetic-fixture')
        before = self.scope_head()
        original = self.attributes.read_bytes()
        override = self.root/'.git/info/attributes'
        with self.qualified():
            for case in ('directory','warning'):
                if case == 'directory':
                    override.mkdir()
                else:
                    self.attributes.write_bytes(original+b'value.ts bad?=broken\n')
                try:
                    for network in ('work-only','external'):
                        with self.subTest(case=case,network=network):
                            result = self.managed('work','preview',self.work_name,*self.selection,
                                                  '--network',network)
                            if case == 'warning':
                                self.assertEqual(result['state'],'ordinary-choice-required')
                                self.assertEqual(result['ordinary_command'],'ordinary plan')
                                if network == 'work-only':
                                    self.assertEqual(result['reason']['code'],'git-attributes-unavailable')
                            else:
                                self.assertEqual(result['state'],'protected-unavailable')
                                self.assert_no_switch(result)
                finally:
                    if case == 'directory':
                        override.rmdir()
                    else:
                        self.attributes.write_bytes(original)
        self.assertEqual(before,self.scope_head())

    def test_damaged_branch_blocks_direct_ordinary_plan_and_external_preview(self):
        self.command('symbolic-ref','HEAD','refs/heads/damaged')
        before = self.scope_head()
        with self.qualified():
            for broken in (b'9'*40,b'0'*40,b'bad ref'):
                (self.root/'.git/refs/heads/damaged').write_bytes(broken+b'\n')
                result = self.managed('work','preview',self.work_name,*self.selection,'--network','external')
                self.assertEqual(result['state'],'protected-unavailable')
                self.assert_no_switch(result)
            result = self.managed('ordinary','plan',self.work_name,'--title','Work','--goal','Edit',
                                  '--path','value.ts','--check','Check',expect_error=True)
            self.assertIn('git-topology-changed',json.dumps(result))
        self.assertEqual(before,self.scope_head())

    def test_absence_does_not_include_unreadable_git_metadata(self):
        import os
        from colvia.adapters.git import discover
        from colvia.platforms.git_candidate import absent
        original = os.lstat
        marker = self.root/'.git'
        def deny(name,*args,**kwargs):
            if str(name) == str(marker):
                raise failure()
            return original(name,*args,**kwargs)
        for failure in (PermissionError, OSError, NotADirectoryError):
            with self.subTest(failure=failure), patch.object(os,'lstat',side_effect=deny):
                with self.assertRaises(failure):
                    discover(self.root,self.git)
                with self.assertRaises(failure):
                    absent(marker)
        self.assertEqual('git',discover(self.root,self.git).kind)

    def test_first_transient_topology_failure_retries_without_switching(self):
        once = self.git._topology_once
        def retry(*args,**kwargs):
            if wrapped.call_count == 1:
                raise RecordError('git-topology-changed')
            return once(*args,**kwargs)
        with (self.qualified(),patch.object(self.git,'_topology_once',side_effect=retry) as wrapped,
              patch.object(self.git,'require_unborn',side_effect=AssertionError('unexpected probe'))):
            result = self.managed('work','preview',self.work_name,*self.selection)
            self.assertEqual(result['state'],'protected-proposed')
            self.assertGreaterEqual(wrapped.call_count,2)

    def test_failed_observation_does_not_probe_or_infer_unborn_head(self):
        with (self.qualified(), patch.object(self.git,'require_unborn') as probe,
              patch('colvia.work_start_preview.managed_plan_tools',
                    side_effect=RecordError('git-observation-unavailable'))):
            result = self.managed('work','preview',self.work_name,*self.selection)
            self.assertEqual(result['reason']['code'],'git-observation-unavailable')
            self.assert_no_switch(result)
            probe.assert_not_called()

    def test_incomplete_attribute_evidence_is_not_an_unsupported_setting(self):
        from colvia.scoped_git_attributes import _attribute_rows, UnsupportedAttribute
        valid = b'value.ts\0filter\0example\0'
        for data in (valid+valid, valid+b'missing\0text\0set\0', valid+b'value.ts\0text\0\xff\0'):
            with self.assertRaises(RecordError) as raised:
                _attribute_rows(data,['value.ts'],effective_query=True)
            self.assertNotIsInstance(raised.exception,UnsupportedAttribute)
        with self.assertRaises(UnsupportedAttribute):
            _attribute_rows(valid,['value.ts'],effective_query=True)

    def test_windows_first_commit_is_separate_from_checkout_failure(self):
        self.command('symbolic-ref','HEAD','refs/heads/new-baseline')
        before = self.scope_head()
        source = self.target.read_bytes()
        index = (self.root/'.git/index').read_bytes()
        with self.qualified():
            preview = self.managed('work','preview',self.work_name,*self.selection)
            self.assertEqual(('protected-unavailable','scoped-git-first-commit-required'),
                             (preview['state'],preview['reason']['code']))
            self.assertNotIn('ordinary_command',preview)
            self.assertTrue(any(phrase in preview['reason']['message'].lower()
                                for phrase in ('first commit', '첫 커밋')))
            from colvia.connect_readiness import readiness_reason
            for selector, phrase in ((lambda ko,en: ko, '별도로 승인'), (lambda ko,en: en, 'approve it separately')):
                with patch('colvia.connect_readiness.ui_text', side_effect=selector):
                    self.assertIn(phrase,readiness_reason('scoped-git-first-commit-required')['message'])
            broken = self.root/'.git/refs/heads/new-baseline'
            broken.write_bytes(b'invalid reference\n')
            failed = self.managed('work','preview',self.work_name,*self.selection)
            self.assertEqual(('protected-unavailable','git-observation-unavailable'),
                             (failed['state'],failed['reason']['code']))
        self.assertEqual((before, source, index),
                         (self.scope_head(),self.target.read_bytes(),(self.root/'.git/index').read_bytes()))

    def test_qualified_but_missing_inputs_does_not_offer_ordinary_as_default(self):
        before = self.scope_head()
        with self.qualified():
            preview = self.managed('work','preview',self.work_name,'--agent-kind','claude-code')
        self.assertEqual(preview['state'],'protected-inputs-required')
        self.assertNotIn('recommended',preview)
        self.assert_no_switch(preview)
        self.assertIn('--input',preview['missing'])
        self.assertIn('--target / --add / --delete / --rename',preview['missing'])
        self.assertEqual(self.scope_head(),before)

    def test_old_windows_build_blocks_protection_without_changing_the_ordinary_default(self):
        host = 'colvia.platforms.windows_architecture.sys'
        before = self.scope_head()
        with (
            self.qualified(),
            patch(host, SimpleNamespace(platform='win32', getwindowsversion=lambda: SimpleNamespace(build=26299))),
            patch('colvia.work_start_preview.qualified_profile') as profile,
            patch('colvia.work_start_preview.managed_plan_tools') as tools,
        ):
            default = self.managed('work','preview',self.work_name,'--target','value.ts')
            self.assertEqual('ordinary-proposed',default['state'])
            for selection in (['--kind','protected'], self.selection):
                with self.subTest(selection=selection):
                    outcome = self.managed('work','preview',self.work_name,*selection)
                    self.assertEqual('protected-unavailable', outcome['state'])
                    self.assertEqual('scoped-git-windows-build-unqualified', outcome['reason']['code'])
                    self.assertIn('26300 이상',human(outcome))
                    self.assertIn('Windows 업데이트',human(outcome))
                    self.assertNotIn('ordinary_command',outcome)
                    self.assertNotIn('recommended',outcome)
        profile.assert_not_called()
        tools.assert_not_called()
        self.assertEqual(before,self.scope_head())
        self.assertEqual(0,self.runner.starts)
        self.original_and_index()

    def test_unproven_mxc_capability_does_not_offer_ordinary_work(self):
        code = 'scoped-git-mxc-capability-unproven'
        before = self.scope_head()
        with self.qualified(), patch('colvia.work_start_preview.managed_plan_tools',side_effect=RecordError(code)):
            outcome = self.managed('work','preview',self.work_name,*self.selection)
        self.assertEqual('protected-unavailable',outcome['state'])
        self.assertEqual(code,outcome['reason']['code'])
        self.assertIn('운영체제와 Colvia 설치',human(outcome))
        self.assertNotIn('ordinary_command',outcome)
        self.assertEqual(before,self.scope_head())
        self.original_and_index()

    def test_empty_public_table_explicit_ordinary_choice_remains_required(self):
        before = self.scope_head()
        result = self.managed('work','preview',self.work_name,*self.selection)
        self.assertEqual(result['state'],'ordinary-choice-required')
        self.assertEqual(result['reason']['code'],'scoped-git-release-unqualified')
        self.assertEqual(result['ordinary_command'],'ordinary plan')
        self.assertNotIn('recommended',result)
        self.assertEqual(self.scope_head(),before)
        self.assertEqual(self.workspace_calls,[(True,False)])

    def test_previous_release_cannot_open_a_windows_claude_copy_or_offer_an_ordinary_fallback(self):
        before = self.scope_head()
        for arch in ('arm64', 'x64'):
            for release in ('0.7.0', '0.7.2', None):
                with (self.subTest(arch=arch, release=release),
                      patch('colvia.managed_scoped_git.current_platform', return_value=('windows', arch)),
                      patch('colvia.platforms.windows_architecture.native_windows_architecture', return_value=arch),
                      patch('colvia.platforms.windows_architecture.require_windows_protection_build'),
                      patch('colvia.pseudonym_intake.commitment_for', side_effect=AssertionError('opened a copy')),
                      patch('colvia.work_start_preview.managed_plan_tools', side_effect=AssertionError('prepare'))):
                    result = self.managed('work', 'preview', self.work_name, '--agent-kind', 'claude-code',
                                          '--target', 'summary.md', '--pseudonym', release=release)
                    self.assertEqual(result['state'], 'protected-unavailable')
                    self.assertEqual(result['reason']['code'], 'scoped-git-release-unqualified')
                    self.assertNotIn('ordinary_command', result)
                    self.assertNotIn('login_command', result)
                    self.assertEqual(before, self.scope_head())

    def test_windows_claude_copy_without_evidence_has_no_ordinary_fallback(self):
        before = self.scope_head()
        for arch, label in (('arm64','ARM64'), ('x64','x64')):
            for lang, detail in (('ko','가명 Work'), ('en','pseudonymous Work')):
                with (self.subTest(arch=arch, language=lang),
                      patch('colvia.ui_language.language_status',return_value={'language':lang}),
                      patch('colvia.work_start_preview.profile_key',return_value=('windows',arch,'claude-code')),
                      patch('colvia.platforms.windows_architecture.require_windows_protection_build'),
                      patch.dict('colvia.release_protected_tools.WINDOWS_CLAUDE_COPY_EVIDENCE',clear=True),
                      patch('colvia.work_start_preview.managed_plan_tools',side_effect=AssertionError('prepare'))):
                    result = self.managed('work','preview',self.work_name,'--agent-kind','claude-code',
                                          '--pseudonym-grant','a'*64)
                    self.assertEqual(result['state'],'protected-unavailable')
                    self.assertEqual(result['reason']['code'],'scoped-git-release-unqualified')
                    for text in (label, detail, 'Claude Code'):
                        self.assertIn(text,result['reason']['message'])
                    self.assertNotIn('ordinary_command',result)
                    self.assertEqual(before,self.scope_head())

    def test_arm64_ordinary_requires_release_evidence_before_showing_tool_preparation(self):
        from colvia.platforms import windows_architecture

        before = self.scope_head()
        with patch.object(managed_scoped_git,'current_platform',return_value=('windows','arm64')), \
             patch.object(windows_architecture,'sys',SimpleNamespace(platform='win32',
                 getwindowsversion=lambda: SimpleNamespace(build=26300))), \
             patch.object(windows_architecture,'native_windows_architecture',return_value='arm64'), \
             patch.dict(managed_scoped_git.QUALIFIED_ARM64_FILE,clear=True), \
             patch.dict(managed_scoped_git.QUALIFIED_ARM64_PSEUDONYM,clear=True), \
             patch('colvia.work_start_preview.managed_plan_tools',side_effect=AssertionError('must not prepare')):
            for options, label in (((), '일반 파일 보호'),
                                   (('--pseudonym-grant', 'a'*64), '가명 사본 보호')):
                with self.subTest(protection=label):
                    result = self.managed('work','preview',self.work_name,'--agent-kind','codex',*options)
                    self.assertEqual(result['state'],'protected-unavailable')
                    self.assertEqual(result['reason']['code'],'scoped-git-release-unqualified')
                    self.assertIn(label+' 검증',human(result))
                    self.assertNotIn('ordinary_command',result)
                    self.assertEqual(self.scope_head(),before)

    def test_missing_agent_cli_and_unverified_bytes_are_distinct_and_read_only(self):
        before = self.scope_head()
        with self.qualified():
            selection = self.selection[:]
            selection[selection.index('--agent')+1] = str(self.root/'missing-agent')
            missing = self.managed('work','preview',self.work_name,*selection)
            profile,pins = managed_scoped_git.qualified_profile(('windows','arm64','claude-code'))
            with patch.dict(managed_scoped_git.QUALIFIED, {
                ('windows','arm64','claude-code'):(profile,dict(pins,agent='f'*64)),
            }):
                unverified = self.managed('work','preview',self.work_name,*self.selection)
        for result,code in ((missing,'scoped-git-agent-cli-missing'),
                            (unverified,'scoped-git-agent-cli-unverified')):
            with self.subTest(code=code):
                self.assertEqual(result['state'],'protected-unavailable')
                self.assertEqual(result['reason']['code'],code)
                self.assertNotIn('ordinary_command',result)
        self.assertEqual(self.scope_head(),before)

    def test_external_network_discloses_reason_without_relaxing_the_protection(self):
        before = self.scope_head()
        with self.qualified():
            result = self.managed('work','preview',self.work_name,*self.selection,'--network','external')
        self.assertEqual(result['state'],'ordinary-choice-required')
        self.assertEqual(result['reason']['code'],'scoped-git-external-network-unavailable')
        self.assertNotIn('proposal',result)
        self.assertEqual(self.scope_head(),before)

    def test_git_attribute_denial_reports_path_and_attribute_without_recording(self):
        self.add_eol_fixture()
        self.set_fixture_rule(b'filter=synthetic-fixture')
        before = self.scope_head()
        with self.qualified():
            result = self.managed('work','preview',self.work_name,*self.selection)
        self.assertEqual(result['state'],'ordinary-choice-required')
        self.assertEqual(result['reason']['code'],'scoped-git-attribute-or-ignore-unsupported')
        self.assertEqual((result['reason']['path'],result['reason']['attribute']),('value.ts','filter'))
        self.assertIn('일반 Work',human(result))
        self.assertEqual(self.scope_head(),before)

    def test_bad_check_contract_is_refused_at_preview_instead_of_after_accepting_mode(self):
        before = self.scope_head()
        with self.qualified():
            preview = self.managed('work','preview',self.work_name,*self.selection,'--arg','unknown.ts')
        self.assertEqual(preview['state'],'protected-unavailable')
        self.assertNotIn('ordinary_command',preview)
        self.assertNotIn('일반 Work',human(preview))
        self.assertEqual(preview['reason']['code'],'scoped-git-invalid-check')
        self.assertEqual(self.scope_head(),before)

    def test_explicit_protected_plan_materializes_only_after_the_readonly_preview(self):
        before = self.scope_head()
        with self.qualified():
            preview = self.managed('work','preview',self.work_name,*self.selection)
            self.assertEqual(preview['state'],'protected-proposed')
            self.assertEqual(self.scope_head(),before)
            plan = self.managed('scoped-git','plan',self.work_name,*self.selection)
        self.assertEqual(plan['state'],'plan')
        self.assertEqual(self.scope_head()[1].kind,'scoped-git.plan')
        self.assertEqual(self.runner.starts,0)
        saved = self.scope_head()
        with patch('colvia.work_start_preview.qualified_profile',side_effect=AssertionError('unneeded')):
            state = self.managed('work','preview',self.work_name)
            screen = self.managed('work','preview',self.work_name,json_output=False)
            command = screen.splitlines()[-1]
            self.assertEqual(f'scoped-git view {self.work_name}', command)
            self.assertEqual(self.work_name, self.managed(*command.split())['work'])
        self.assertEqual(state['existing'],{'protected':'scoped-git view'})
        self.assertEqual(self.scope_head(),saved)

    def test_existing_ordinary_work_continues_without_the_new_preview(self):
        with patch('colvia.work_start_preview.preview_work_start',side_effect=AssertionError('wrong entry')):
            plan = self.managed('ordinary','plan',self.work_name,'--title','Existing ordinary','--goal','Edit value',
                                '--path','value.ts','--check','Check the value')
            inquiry = self.managed('ordinary','plan-review',self.work_name)
        self.assertEqual(plan['receipt'],inquiry['receipt'])
        before = self.scope_head()
        with patch('colvia.work_start_preview.qualified_profile',side_effect=AssertionError('unneeded')):
            result = self.managed('work','preview',self.work_name)
            screen = self.managed('work','preview',self.work_name,json_output=False)
            command = screen.splitlines()[-1]
            self.assertEqual(f'ordinary view {self.work_name}', command)
            self.assertEqual(self.work_name, self.managed(*command.split())['work'])
        self.assertEqual(result['state'],'existing-work')
        self.assertEqual(result['existing'],{'ordinary':'ordinary view'})
        self.assertEqual(self.scope_head(),before)

    def test_pseudonym_output_guidance_keeps_codes_and_stops_before_selection(self):
        from colvia.scoped_git_records import pseudonym_target

        before = self.scope_head()
        self.assertEqual(pseudonym_target(['summary.md']), ['summary.md'])
        for language, detail in (('ko', '프로젝트 최상위'), ('en', 'project root')):
            with (self.subTest(language=language),
                  patch('colvia.ui_language.language_status', return_value={'language':language}),
                  patch('colvia.work_start_preview.profile_key', return_value=('macos','arm64','claude-code')),
                  patch('colvia.pseudonym_intake.commitment_for', side_effect=AssertionError('grant lookup')),
                  patch('colvia.work_start_preview.managed_plan_tools', side_effect=AssertionError('tools'))):
                args = ['--agent-kind','claude-code','--pseudonym','--target']
                for name, code in (('민감한보고서.md','scoped-git-unsupported-filename'),
                                   ('docs/report.md','scoped-git-unsupported-filename'),
                                   ('report.MD','scoped-git-pseudonym-copy-unproven')):
                    result = self.managed('work','preview',self.work_name,*args,name)
                    self.assertEqual(result['state'],'protected-unavailable')
                    self.assertEqual(result['reason']['code'],code)
                    self.assertNotIn('ordinary_command',result)
                    plan = self.managed('scoped-git','plan',self.work_name,'--title','Sample',*args,name,
                                        expect_error=True)
                    self.assertEqual(plan,{'error':code,'message':result['reason']['message']})
                    for message in (human(result),plan['message']):
                        self.assertIn('summary.md',message)
                        self.assertIn(detail,message)
                        self.assertNotIn(name,message)
                with (patch('colvia.work_start_preview.qualified_profile'),
                      patch('colvia.work_start_preview.managed_plan_tools',
                            side_effect=RecordError('scoped-git-unsupported-filename'))):
                    ordinary = self.managed('work','preview',self.work_name,*self.selection)
                    self.assertEqual(ordinary['reason']['code'],'scoped-git-unsupported-filename')
                    self.assertNotIn('summary.md',human(ordinary))
                self.assertEqual(before,self.scope_head())

    def test_unsupported_copy_request_stops_before_loading_renderer(self):
        from contextlib import closing
        from colvia.cli import dispatch

        entry = SimpleNamespace(home=SimpleNamespace(os_name='windows',architecture='x86'))
        args = parser(managed=True).parse_args(['scoped-git','request-copy','fixture','--target','value.ts'])
        with closing(self.authority.store()) as store, patch.dict(
                'sys.modules', {'colvia.pseudonym_review_session':None}):
            with self.assertRaisesRegex(RecordError,'scoped-git-release-unqualified'):
                dispatch(args,store,self.work(store).workspace,self.authority,entry=entry)

    def test_x64_copy_request_records_owner_approval_and_plans_new_target(self):
        from contextlib import closing, contextmanager
        from functools import partial
        from colvia.cli import dispatch
        from colvia.pseudonym_intake import commitment_for
        from colvia.pseudonym_review_session import review_new_copy
        from colvia.release_protected_tools import release_inventory
        from colvia.scoped_git import ScopedGitWork

        entry = SimpleNamespace(home=SimpleNamespace(os_name='windows',architecture='x64'))
        args = parser(managed=True).parse_args(['scoped-git','request-copy','masked','--target','result.md'])
        source = self.root.with_name('synthetic-pseudonym-input.txt')
        raw = b'Synthetic source with contact first@example.invalid.\n'
        source.write_bytes(raw)

        @contextmanager
        def window():
            def approve(frame):
                self.assertIn('〔Masked〕',frame['body'])
                self.assertNotIn('first@example.invalid',frame['body'])
                return {'action':'accept','values':[],'selected':[]}
            yield approve

        with closing(self.authority.store()) as store:
            workspace = self.work(store).workspace
            with (patch('colvia.ui_language.ui_language',return_value='en'),
                  patch('colvia.pseudonym_owner_selection.choose_source',return_value=(str(source),{})),
                  patch('colvia.pseudonym_review_session.review_new_copy',new=partial(review_new_copy,window=window))):
                approved = dispatch(args,store,workspace,self.authority,entry=entry)
            self.assertEqual(approved['status'],'approved')
            self.assertNotIn('first@example.invalid',json.dumps(approved))
            service = ScopedGitWork(store,workspace,self.authority,runner=self.runner)
            service.admit = lambda tools: {'agent':'codex','architecture':'x64','os':'windows',
                    'profile':'colvia-scoped-windows','runtime_manifest_sha256':'a'*64}
            grant = commitment_for(service,'masked','result.md')
            plan = service.plan('plan-x64-ga','masked','result.md','Edit the approved synthetic copy',
                                ['check.ts'],['check.ts'],agent=self.exe,mxc=self.exe,checker=self.exe,
                                pseudonym_grant=grant)
            self.assertEqual(plan['targets'],['result.md'])
            self.assertEqual(service.get('masked')[1]['plan'].ref.version,9)
            self.assertFalse((self.root/'result.md').exists())
            self.assertEqual(source.read_bytes(),raw)
        supplies = {row['pseudonym']:row for row in release_inventory('windows','x64')['profiles']
                    if row['agent']=='codex'}
        self.assertEqual(supplies[True]['packages'],supplies[False]['packages'])

    def test_source_only_cli_does_not_expose_installed_recommendation(self):
        manage = parser(managed=True).parse_args(['work','preview','fixture'])
        self.assertEqual((manage.group,manage.action,manage.network),('work','preview','work-only'))
        source = parser(managed=False)
        self.assertNotIn('work',source._subparsers._group_actions[0].choices)


def load_tests(loader, _standard, _pattern):
    return unittest.TestSuite(ManagedPreviewTests(name) for name in loader.getTestCaseNames(ManagedPreviewTests)
                              if name in vars(ManagedPreviewTests))
