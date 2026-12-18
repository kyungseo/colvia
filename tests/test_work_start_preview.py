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
    def managed(self, *args, session_entry=None, json_output=True):
        def workspace(root, *, readonly, allow_registration=True, revalidate_git=False, observe_git=False):
            self.workspace_calls.append((readonly,allow_registration))
            self.assertEqual(root,self.root)
            store = self.authority.store(readonly=readonly)
            return self.authority, store, LocalWorkspace(store,self.root,self.workspace,git=self.git,
                locator_reader=lambda: self.locator)
        if session_entry is None:
            session_entry = SimpleNamespace(lease=SimpleNamespace(hold=nullcontext,check=lambda:None),
                                            pointer={'manifest_sha256':'a'*64},workspace=workspace)
        output = StringIO()
        with redirect_stdout(output):
            code = main([*(['--json'] if json_output else []),'--root',str(self.root),*args],
                        entry=session_entry)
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

    def test_qualified_git_proposes_protected_before_first_record_without_starting(self):
        self.add_eol_fixture()
        self.set_fixture_rule(b'text=auto eol=lf')
        before = self.scope_head()
        with self.qualified():
            preview = self.managed('work','preview',self.work_name,*self.selection)
        self.assertEqual(self.workspace_calls,[(True,False)])
        self.assertEqual(self.scope_head(),before)
        self.assertFalse(preview['writes_records'])
        self.assertEqual((preview['state'],preview['recommended']),('protected-proposed','protected'))
        self.assertEqual(preview['compatibility_notice'],'first-protected-record-blocks-older-writers')
        self.assertEqual(preview['proposal']['changes'],{'value.ts':'modify'})
        self.assertEqual(preview['proposal']['check_inputs'],['check.ts'])
        self.assertEqual(preview['proposal']['check_command'],[self.exe,'check.ts'])
        self.assertEqual(preview['network'],{'tools':'work-only','checker':'blocked'})
        self.assertEqual(preview['protected_command'],'scoped-git plan')
        self.assertIn('이전 버전',human(preview))
        self.assertEqual(self.runner.starts,0)
        self.assertEqual(self.runner.checks,0)
        self.original_and_index()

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
        self.assertIn('--input',preview['missing'])
        self.assertIn('--target / --add / --delete / --rename',preview['missing'])
        self.assertEqual(self.scope_head(),before)

    def test_old_windows_build_does_not_offer_a_new_ordinary_work(self):
        host = 'colvia.platforms.windows_architecture.sys'
        before = self.scope_head()
        with (
            self.qualified(),
            patch(host, SimpleNamespace(platform='win32', getwindowsversion=lambda: SimpleNamespace(build=26299))),
            patch('colvia.work_start_preview.qualified_profile') as profile,
            patch('colvia.work_start_preview.managed_plan_tools') as tools,
        ):
            for selection in ([], self.selection):
                with self.subTest(selection=bool(selection)):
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
        self.assertEqual(preview['state'],'ordinary-choice-required')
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
                self.assertIn('〔가림〕',frame['body'])
                self.assertNotIn('first@example.invalid',frame['body'])
                return {'action':'accept','values':[],'selected':[]}
            yield approve

        with closing(self.authority.store()) as store:
            workspace = self.work(store).workspace
            with (patch('colvia.pseudonym_owner_selection.choose_source',return_value=(str(source),{})),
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
