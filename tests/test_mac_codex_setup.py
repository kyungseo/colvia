"""The Mac Codex login and tools belong only to a verified copy release."""
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch
from colvia.codec import RecordError
from colvia.managed_scoped_git import managed_plan_tools, qualified_profile
from colvia.platforms.darwin_codex_in_place import CodexSetup, _agent, _login_command, _environment
from colvia.protected_tools import setup_service
from colvia.release_protected_tools import MAC_CODEX_PROFILE, SUPPLIES, ToolSupply, release_inventory, supply_for
from colvia.scoped_git_records import require_execution_agent

KEY = ('macos','arm64','codex')


class MacCopyTests(TestCase):
    def setUp(self):
        self.files = Mock()
        self.entry = NS(home=NS(os_name='macos',architecture='arm64',root=Path('/trial'),files=self.files),
                        lease=NS(verified=NS(release='0.7.1'),hold=nullcontext),
                        pointer={'manifest_sha256':'1'*64})

    def test_mac_codex_verification_message_identifies_the_verified_pair(self):
        from colvia.protected_tools import tool_setup_message
        from colvia.release_protected_tools import MAC_CODEX_VERSION
        setup = CodexSetup(self.entry)
        with patch.object(setup, '_tools', side_effect=RecordError('protected-tool-mac-codex-unverified')):
            failure = setup.preview()
        self.assertEqual(failure['state'], 'verification-required')
        for lang, detail in (('ko', '보조 도구'), ('en', 'helper')):
            with patch('colvia.ui_language.ui_language', return_value=lang):
                message = tool_setup_message(failure)
            self.assertIn(MAC_CODEX_VERSION, message)
            self.assertIn(detail, message)
            self.assertNotIn('login', message)
            self.assertNotIn('로그인', message)

    def test_moderation_failures_are_bounded_and_do_not_recommend_replay(self):
        from colvia.codex_copy_diagnostics import MODERATION_FAILURES
        from colvia.failure_guidance import specific
        from colvia.work_support import report
        from colvia.scoped_git_interruption import note_native_failure
        self.assertEqual(MODERATION_FAILURES, {'scoped-git-codex-moderation-' + name for name in (
            'envelope', 'binding', 'order', 'restricted', 'shape', 'conflict', 'final',
            'metadata-limit', 'unclassified-notice', 'mixed-notice', 'decision-format', 'misplaced',
        )})
        for code in MODERATION_FAILURES:
            self.assertTrue(note_native_failure(RecordError(code), 'darwin-active'))
            stop = dict(stage='start', first_failure=code, next_action='start-new-work',
                        new_review='none', metadata='private-marker')
            for lang, detail in (('ko', '안전 정책'), ('en', 'safety')):
                with patch('colvia.ui_language.ui_language', return_value=lang):
                    guidance = specific(code)
                draft = report(dict(state='abandoned', interruption=stop), language=lang,
                               mode='protected', channel='bug')
                self.assertIn(detail, guidance)
                self.assertIn(detail, draft['next_step'])
                self.assertNotIn('private-marker', str(draft))

    def test_stopped_policy_verification_never_recommends_a_new_turn(self):
        from colvia import scoped_git_interruption as stops
        from colvia.presentation import protected_interruption_message
        from colvia.work_support import report
        from colvia.codex_copy_diagnostics import MODERATION_FAILURES
        for code in MODERATION_FAILURES:
            details = dict(action='start',stage='edit',first_failure=code)
            head = NS(ref=NS(kind='scoped-git.abandoned'))
            chain = dict(plan=NS(payload=dict(title='Synthetic')),start=NS())
            service = Mock()
            service.closed_start_evidence.return_value = {'child':'closed'}
            with patch.object(stops,'_read_first',return_value=details):
                row = stops.observation(service,head,chain,'example')
            self.assertEqual(row['next_action'],'check-work-status')
            for language, label in (('ko','다시 실행하지'), ('en','Do not rerun')):
                with patch('colvia.ui_language.language_status',return_value={'language':language}):
                    for action in ('check-work-status','start-new-work'):
                        view = dict(row,next_action=action)
                        self.assertIn(label, protected_interruption_message(view))
                        draft = report(dict(state='abandoned',interruption=view),
                                       language=language,mode='protected',channel='bug')
                        self.assertEqual(draft['diagnosis']['next_action'],'check-work-status')
                        self.assertIn(label,draft['next_step'])

    def test_account_routing_and_verification_are_distinct_from_sign_in(self):
        from colvia.failure_guidance import specific
        from colvia.work_support import _OBSERVATIONS, _RESTART
        for index, language in enumerate(('ko', 'en')):
            with patch('colvia.ui_language.ui_language', return_value=language):
                for code in ('scoped-git-codex-workspace-routing-failed',
                             'scoped-git-codex-account-unverified','scoped-git-codex-subscription-unsupported'):
                    self.assertEqual(specific(code), _OBSERVATIONS[code][index] + ' ' + _RESTART[code][index])
                    self.assertNotEqual(specific(code), specific('scoped-git-codex-login-required'))
                    self.assertNotIn('auth.json', specific(code))

    def test_closure_uncertainty_keeps_the_first_refusal_but_never_advises_retry(self):
        from colvia.failure_guidance import specific
        from colvia.scoped_git_interruption import Interruption, note_native_failure, note_native_cleanup
        for reason in ('unexpected-notice', 'file-callback-unproven', 'descriptor-limit',
                       'protocol-refused', 'login-required', 'workspace-routing-failed',
                       'startup-unproven', 'account-unverified'):
            code = 'scoped-git-codex-' + reason
            first = note_native_failure(RecordError(code), 'darwin-active')
            failure = RecordError('scoped-git-session-closure-unproven')
            note_native_cleanup(failure, first)
            stop = Interruption('start', 'example', None)
            stop.capture(failure)
            details = stop.details(None, {}, failure.code)
            self.assertEqual(details['first_failure'], code)
            self.assertEqual(details['cleanup_failure'], failure.code)
            for language, refusal in (('ko', '다시 실행하지'), ('en', 'do not rerun')):
                with patch('colvia.ui_language.ui_language', return_value=language):
                    self.assertIn(refusal, specific(code, stopped=details))
        secret = 'scoped-git-codex-arbitrary-private-value'
        self.assertNotIn(secret, note_native_failure(RecordError(secret), 'darwin-active'))

    def test_copy_diagnostic_is_bounded_and_does_not_replace_cleanup(self):
        from colvia.codex_copy_diagnostics import FAILURES, codex_diagnostics
        from colvia.scoped_git_interruption import Interruption, note_native_failure, note_native_cleanup
        from colvia.work_support import _OBSERVATIONS
        self.assertFalse(FAILURES - _OBSERVATIONS.keys())
        sample = dict(last_passed_step='helper-verified', live=2, known=2, verified=1)
        for item in (dict(pid=99),dict(live=True),dict(verified=3),dict(known=100000),
                     dict(last_passed_step='private-value'),dict(known=-1)):
            self.assertEqual(codex_diagnostics(dict(codex_diagnostic=sample | item)), {})
        for code in FAILURES:
            first = note_native_failure(RecordError(code), 'darwin-active')
            error = RecordError('scoped-git-session-closure-unproven')
            note_native_cleanup(error, first)
            error._colvia_codex_diagnostics = dict(codex_diagnostic=sample, raw='private-value')
            attempt = Interruption('start', 'test', None)
            attempt.capture(error)
            details = attempt.details(None, {}, error.code)
            self.assertEqual(details['first_failure'],code)
            self.assertEqual(details['cleanup_failure'],error.code)
            self.assertEqual(details['codex_diagnostic'],sample)
            self.assertNotIn('private-value',repr(details))

    def test_verified_interruption_displays_only_bounded_local_evidence(self):
        from colvia.presentation import protected_interruption_message
        from colvia.codex_copy_diagnostics import STEPS, UNEXPECTED_NOTICE
        from colvia.work_support import report
        details = dict(last_passed_step='turn-started',known=1,verified=1,live=1)
        row = dict(work='demo',stage='edit',execution_status='closed',work_state='abandoned',
                   first_failure=UNEXPECTED_NOTICE,project_application='not-applied',new_review='none',
                   next_action='start-new-work',codex_diagnostic=details)
        for language, label in (('ko','마지막 확인 단계'),('en','Last verified step')):
            with patch('colvia.ui_language.language_status',return_value={'language':language}):
                for step in STEPS:
                    row['codex_diagnostic']=dict(details,last_passed_step=step)
                    self.assertIn(label,protected_interruption_message(row))
                row['codex_diagnostic']=dict(details,notice_kind='error',error_kind='transport')
                self.assertIn('transport',protected_interruption_message(row))
                public=report(dict(state='abandoned',interruption=row),mode='protected',
                              channel='bug',language=language)
                self.assertNotIn('transport',repr(public))
                self.assertNotIn('codex_diagnostic',repr(public))
                for malformed in (dict(notice_kind='private-method'),dict(pid=42),
                                  dict(notice_kind='error',error_kind='private-error')):
                    row['codex_diagnostic']=dict(details,**malformed)
                    text = protected_interruption_message(row)
                    self.assertNotIn(label,text)
                    self.assertNotIn('private-',text)

    def test_release_exposes_no_mac_codex_copy_setup_or_native_port(self):
        from colvia.managed_mac_scoped import native_port_factory
        from colvia.managed_scoped_git import active_admission
        from colvia.connect_readiness import _profiles
        from colvia.scoped_git_records import PSEUDONYM_ADMISSIONS

        self.assertIn(KEY, PSEUDONYM_ADMISSIONS)  # Record grammar, not a launch permission.
        self.assertNotIn((*KEY,True), SUPPLIES)
        self.assertEqual([(r['agent'],r['pseudonym']) for r in release_inventory(*KEY[:2])['profiles']],
                         [('claude-code',True)])
        with patch('colvia.connect_readiness._profile_readiness') as inspect:
            for version in ('0.7.0','0.7.1','0.7.2',None):
                self.entry.lease.verified.release = version
                self.assertIsNone(supply_for((*KEY,True),entry=self.entry))
                rows = list(_profiles(self.entry, 'scoped-git-release-unqualified'))
                self.assertEqual([(r['agent'],r['pseudonym']) for r in rows if r['supported']],
                                 [('claude-code',True)])
                with self.assertRaisesRegex(RecordError,'release-unqualified'):
                    setup_service(self.entry,'codex',True)
            inspect.assert_not_called()
        self.entry.lease.verified.release = '0.7.1'
        with (patch('colvia.managed_scoped_git.current_platform',return_value=KEY[:2]),
              patch.object(CodexSetup, '_tools') as probe):
            with self.assertRaisesRegex(RecordError,'release-unqualified'):
                active_admission(self.entry,'codex',{},pseudonym=True)
            with self.assertRaisesRegex(RecordError,'release-unqualified'):
                native_port_factory('codex',MAC_CODEX_PROFILE)
            for explicit in (dict(pseudonym=True),dict(pseudonym_grant='a'*64)):
                with self.assertRaisesRegex(RecordError,'release-unqualified'):
                    managed_plan_tools(self.entry,NS(agent=None,mxc=None,checker=None,agent_kind='codex',**explicit))
            probe.assert_not_called()
        self.assertFalse(self.files.mock_calls)

    def test_previous_copy_records_can_be_read_and_recovered_but_not_restarted(self):
        from colvia.managed_scoped_git import managed_service
        plan=NS(payload=dict(admission=dict(os='macos',architecture='arm64',agent='codex',
                                            profile=MAC_CODEX_PROFILE),pseudonym_grant='a'*64))
        for action in ('view','recovery-preview','resolve-effect','resolve-start'):
            service = Mock()
            self.assertIs(managed_service(self.entry,None,None,None,action,'sample',None,service=service),service)
            self.assertIsNone(service.runner)
            service.get.assert_not_called()
        for action in ('approve','start','submit','revise','accept'):
            service = Mock()
            service.get.return_value = (Mock(),dict(plan=plan))
            with self.assertRaisesRegex(RecordError,'release-unqualified'):
                managed_service(self.entry,None,None,None,action,'sample',None,service=service)
            service.begin_action.assert_not_called()
            self.assertIsNone(service.runner)

    def test_held_copy_interruption_does_not_ask_to_start_a_new_work(self):
        from colvia import scoped_git_interruption as stops

        plan = dict(title='Synthetic', pseudonym_grant='a'*64,
                    admission=dict(os='macos',architecture='arm64',agent='codex',profile=MAC_CODEX_PROFILE))
        chain = dict(plan=NS(payload=plan),start=NS())
        service = Mock()
        service.closed_start_evidence.return_value = dict(child='closed')
        head = NS(ref=NS(kind='scoped-git.abandoned'))
        details = dict(action='start',stage='edit',first_failure='scoped-git-codex-unexpected-notice')
        status = dict(masking='unknown',copy='unknown',local_restoration='unknown')
        with (patch.object(stops,'_read_first',return_value=details),
              patch('colvia.platforms.windows_pseudonym_work.pseudonym_status',return_value=status)):
            row = stops.observation(service,head,chain,'example')
            self.assertEqual(row['next_action'],'check-work-status')
            self.assertNotIn('action_command',row)
            self.assertEqual(row['pseudonym']['copy'],'unknown')
            self.assertEqual(row['execution_status'],'closed')

    def test_held_profile_has_no_start_or_submit_prompt_in_project_status(self):
        from colvia.project_status import _scoped_row
        from colvia.scoped_git_records import PREFIX

        admission = dict(os='macos',architecture='arm64',agent='codex',profile=MAC_CODEX_PROFILE)
        plan = NS(payload=dict(admission=admission,pseudonym_grant='a'*64),ref=NS(sha256='a'*64))
        with (patch('colvia.project_status.read_scoped_work') as read,
              patch('colvia.project_status._scoped_fields',return_value={'workspace':'w'})):
            for state in ('plan','approval','session'):
                read.return_value = {state:Mock(),'plan':plan}
                result = _scoped_row(PREFIX+'sample',plan.ref,Mock(),'w',accepted=False)
                self.assertEqual((result['group'],result['state']),('unavailable',state))
            read.return_value = {'acceptance':Mock(),'plan':plan}
            result = _scoped_row(PREFIX+'sample',plan.ref,Mock(),'w',accepted=True)
            self.assertEqual((result['group'],result['decision']),('accepted',plan.ref.sha256))

    @patch.dict(SUPPLIES,{(*KEY,True):ToolSupply((),())})
    def test_trial_only_supply_still_requires_the_exact_release(self):
        self.assertIsInstance(setup_service(self.entry,'codex',True),CodexSetup)
        for version in ('0.7.0','0.7.1','0.7.2',None):
            self.entry.lease.verified.release = version
            self.assertEqual(supply_for((*KEY,True),entry=self.entry) is not None,version=='0.7.1')
            self.assertIsNone(supply_for((*KEY,False),entry=self.entry))
        with self.assertRaises(RecordError):
            qualified_profile(KEY)
        row, = (item for item in release_inventory(*KEY[:2])['profiles'] if item['agent']=='codex')
        self.assertTrue(row['pseudonym'])
        self.assertEqual(set(row['explicit_in_place']['images']),{'codex','codex-code-mode-host'})
        self.assertEqual(row['packages'],[])

    @patch.dict(SUPPLIES,{(*KEY,True):ToolSupply((),())})
    def test_no_custom_images_or_javascript_execution(self):
        with patch('colvia.managed_scoped_git.current_platform',return_value=KEY[:2]):
            with self.assertRaisesRegex(RecordError,'agent-choice'):
                managed_plan_tools(self.entry,NS(agent='a',mxc='m',checker='c',agent_kind='codex',pseudonym_grant='a'*64))
        with patch('shutil.which',return_value='bin/codex'), self.assertRaises(RecordError):
            _agent()
        with self.assertRaises(RecordError):
            setup_service(self.entry,'codex',True,node='override')

    def test_private_sign_in_is_separate_and_force_chatgpt(self):
        with patch.dict('os.environ', {'OPENAI_API_KEY':'synthetic','CODEX_HOME':'/elsewhere'}):
            env = _environment(Path('/trial/codex-home'))
        self.assertEqual(env['HOME'],env['CODEX_HOME'])
        self.assertNotIn('OPENAI_API_KEY',env)
        self.assertEqual(env['CODEX_HOME'],'/trial/codex-home')
        argv = _login_command({'agent':{'path':'/native/codex'}})
        self.assertNotIn('--strict-config',argv)
        from colvia.platforms.darwin_codex_protocol import command
        self.assertIn('--strict-config', command('/native/codex',Path('/scratch')))
        self.assertEqual(argv[0],'/native/codex')
        self.assertIn('forced_login_method="chatgpt"',argv)
        self.assertIn('cli_auth_credentials_store="file"',argv)
        self.assertEqual(argv[-1],'login')

    def test_no_writes_before_receipt_and_no_implicit_authentication(self):
        setup = CodexSetup(self.entry)
        self.files.private_directory.side_effect=FileNotFoundError
        self.files.exclusion.return_value=nullcontext()
        with patch.object(setup,'_tools',return_value={'agent':{'sha256':'f'*64}}), \
             patch('shutil.disk_usage',return_value=NS(free=9999)):
            preview = setup.preview()
            self.assertEqual(preview['state'],'home-setup-required')
            self.entry.pointer['manifest_sha256']='2'*64
            with self.assertRaisesRegex(RecordError,'preflight-changed'):
                setup.prepare(preview['receipt'])
            self.files.create_directory.assert_not_called()
            self.files.create.assert_not_called()
            self.files.private_directory.side_effect=None
            self.files.read.return_value=b''
            self.files.exists.return_value=False
            with self.assertRaisesRegex(RecordError,'login-required'):
                setup.plan_paths()
            self.files.read.return_value=b'x'
            self.assertEqual(setup.preview()['state'],'verification-required')

    def test_closed_windows_or_mac_claude_records_cannot_authorize_this_work(self):
        profile = MAC_CODEX_PROFILE
        plan=NS(ref=NS(version=9),payload={'admission':dict(zip(('os','architecture','agent'),KEY),profile=profile)})
        for other in ['colvia-mac-claude-pptx','colvia-scoped-windows',profile]:
            with self.assertRaises(RecordError):
                require_execution_agent(plan,NS(ref=NS(version=1),payload={}),{'profile':other,'closed':True})
