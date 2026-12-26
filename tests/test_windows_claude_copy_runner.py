"""Exercise the managed route without starting a CLI or connecting to a provider."""
from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia import connect_readiness, managed_scoped_git as managed, release_protected_tools as catalog
from colvia.codec import RecordError, canonical_bytes
from colvia.platforms import windows_claude_copy as runner
from colvia.protected_tools import ProtectedTools
from colvia.storage.files import PosixFiles
from test_windows_claude_copy_records import Fixture, OBSERVED, TARGET


class AdmissionTests(TestCase):
    def test_capability_does_not_change_recovery_inventory_or_other_architecture(self):
        for arch in ('x64','arm64'):
            f = Fixture(arch)
            before = canonical_bytes(catalog.release_inventory('windows', arch))
            f.entry.home = NS(root=Path('home'), os_name='windows', architecture=arch, files=Mock())
            with (patch.dict(catalog.WINDOWS_CLAUDE_COPY_EVIDENCE, {}, clear=True),
                  patch.object(managed, 'current_platform', return_value=f.key[:2]),
                  patch('colvia.platforms.windows_architecture.native_windows_architecture', return_value=arch)):
                with self.assertRaises(RecordError):
                    managed.qualified_profile(f.key, pseudonym=True)
                self.assertIsNone(ProtectedTools(f.entry, 'claude-code', True).supply)
                self.assertFalse(list(connect_readiness._profiles(f.entry, 'scoped-git-worktree-required'))[-1]['supported'])
                catalog.WINDOWS_CLAUDE_COPY_EVIDENCE[f.key] = 'f'*64
                profile, pins = managed.qualified_profile(f.key, pseudonym=True)
                self.assertEqual(profile, f.admission['profile'])
                self.assertEqual(pins, managed.qualified_profile(f.key)[1])
                self.assertIs(ProtectedTools(f.entry, 'claude-code', True).supply, catalog.SUPPLIES[(*f.key,False)])
                self.assertTrue(list(connect_readiness._profiles(f.entry, 'scoped-git-worktree-required'))[-1]['supported'])
                self.assertEqual(before, canonical_bytes(catalog.release_inventory('windows', arch)))
                other = 'arm64' if arch == 'x64' else 'x64'
                self.assertFalse(catalog.windows_claude_copy_supported(('windows', other, 'claude-code')))
                args = NS(agent_kind='claude-code', pseudonym_grant='a'*64, mxc='x', agent='y', checker='z')
                with self.assertRaises(RecordError):
                    managed.managed_plan_tools(f.entry, args)
                with self.assertRaises(RecordError):
                    managed.active_admission(f.entry, 'claude-code', f.tools, pseudonym=True)
                selected = dict(f.tools, agent=managed.claude_installed_policy())
                with patch.object(ProtectedTools, 'verify_foundation') as verify:
                    self.assertEqual(managed.active_admission(f.entry,'claude-code',selected,pseudonym=True),f.admission)
                    verify.assert_called_once_with(selected)
                    f.entry.lease.verified.release = '0.7.0'
                    self.assertIsNone(ProtectedTools(f.entry, 'claude-code', True).supply)
                    self.assertFalse(list(connect_readiness._profiles(
                        f.entry, 'scoped-git-worktree-required'))[-1]['supported'])
                    self.assertIsNotNone(ProtectedTools(f.entry, 'claude-code', False).supply)
                    with self.assertRaises(RecordError):
                        managed.active_admission(f.entry,'claude-code',selected,pseudonym=True)
                    verify.assert_called_once()

    def test_personal_subscription_must_be_bound_to_one_profile(self):
        home = Path('dedicated')
        auth = dict(loggedIn=True, authMethod='claude.ai', apiProvider='firstParty',
                    configDirectory=str(home), subscriptionType='pro')
        self.assertTrue(runner._validate_status(auth, 0, home))
        self.assertTrue(runner._validate_status(dict(auth,subscriptionType='max'), 0, home))
        for key,value in (('loggedIn',1),('loggedIn',False),('authMethod','api'),('apiProvider','other'),
                          ('configDirectory','other'),('subscriptionType','team')):
            self.assertFalse(runner._validate_status(dict(auth,**{key:value}),0,home))
        self.assertFalse(runner._validate_status(auth,1,home))


class RunnerTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        f = self.f = Fixture()
        self.chain = f.round()
        home = f.entry.home = NS(root=root, os_name='windows', architecture='x64', files=PosixFiles())
        self.plan = self.chain['plan'].payload
        self.directory = root/'authorities'/'p'/'scope'
        self.target = self.directory/'editing'/TARGET
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b'Original')
        self.signed = f.tools
        self.execution = dict(self.plan, tools=self.signed)
        self.head = self.chain['start']
        self.service = NS(get=lambda _: (self.head,self.chain), requires_pseudonym_owner_review=True,
                          edit_root=lambda _: self.directory)
        self.runner = runner.CopyRunner(home.files, managed_entry=f.entry, service=self.service)
        self.profile = root/'claude-home'
        self.profile.mkdir(mode=0o700)
        self.provisioned = Mock()
        self.provisioned.claude_config.return_value = self.profile
        self.runner._provisioned_tools = lambda: self.provisioned
        self.runner._excluded = lambda _: (root/'authorities',root/'workspace')
        self.owner = NS(verify_approval=Mock())
        self.owner.grant = self.plan['pseudonym_grant']
        self.enterContext(patch.object(runner,'open_pseudonym_work',return_value=nullcontext(self.owner)))
        self.enterContext(patch.object(runner,'windows_inventory',return_value=()))
        self.enterContext(patch('colvia.platforms.windows_group_workers.claude_managed_absent'))
        self.probe = NS(run_auth=Mock(return_value=(True,dict(authenticated=True,scope_sha256='1'*64))),
                        run_sdk=Mock(side_effect=self._run_sdk),verify_proof=Mock(return_value=True))
        self.enterContext(patch.dict(sys.modules, {'colvia.platforms.windows_claude_copy_mxc':self.probe}))
        self.interact = self.enterContext(patch('colvia.platforms.windows_claude_copy_sdk.run_copy',
                                                side_effect=self._host))

    def _host(self, wire, owner, files, path, session, cwd, version, goal):
        self.assertEqual(version, OBSERVED.split(' ')[0])
        self.assertEqual(goal,self.plan['title'])
        self.assertEqual(path,self.target)
        self.assertEqual(cwd.name,'work')
        path.write_bytes(b'Edited')
        return dict(grant_sha256=owner.grant,copy_sha256='4'*64,edit_sha256=sha256(b'Edited').hexdigest())

    def _run_sdk(self, *, argv, interact, **other):
        self.assertNotIn(self.plan['title'], str(argv))
        self.assertNotIn(self.plan['pseudonym_grant'], str(argv))
        self.assertEqual(argv[argv.index('--tools')+1], '')
        self.assertIn('--strict-mcp-config', argv)
        return interact(Mock()), dict(scope_sha256='1'*64, argv_sha256=runner._hash(argv))

    def start(self):
        return self.runner._start_bound(self.directory,self.execution,live_version=OBSERVED)

    def test_one_turn_seal_and_check_without_rediscovering_agent(self):
        session = self.start()
        self.assertTrue(session.get('protected'), session)
        self.probe.run_auth.assert_called_once()
        self.probe.run_sdk.assert_called_once()
        self.assertEqual(self.probe.run_auth.call_args.kwargs['denied'],self.probe.run_sdk.call_args.kwargs['denied'])
        self.interact.assert_called_once()
        self.head = self.chain['session'] = NS(payload=dict(session=session))
        self.assertTrue(runner.verify_recorded_session(self.chain))
        self.runner._provisioned_tools = Mock(side_effect=AssertionError)
        self.runner._pinned_tool_paths = Mock(return_value={})
        self.runner._signed_container_shell = Mock(return_value=Path('shell'))
        self.runner._check = Mock(return_value={'exit':0})
        def check():
            return self.runner.check_started(None,None,self.plan,{},self.directory,session)
        with (patch.object(ProtectedTools,'verify_foundation'),
              patch.object(ProtectedTools,'claude_login_root',return_value=self.profile)):
            self.assertEqual(check(),{'exit':0})
            (self.directory/runner._RECEIPT).write_bytes(b'{}')
            with self.assertRaises(RecordError):
                check()
        self.runner._check.assert_called_once()

    def test_unapproved_or_fixed_route_cannot_start(self):
        self.execution['title'] = 'Other'
        with self.assertRaises(RecordError):
            self.runner._approved(self.directory, self.execution)
        self.assertFalse(self.runner._start_bound(self.directory,self.plan)['protected'])
        self.assertFalse(self.start()['protected'])
        self.probe.run_auth.assert_not_called()
        self.interact.assert_not_called()

    def test_refused_status_and_bad_proof_stop_before_sdk(self):
        for passed in (False,True):
            with self.subTest(authenticated=passed):
                self.probe.run_auth.return_value = (passed,dict(authenticated=passed))
                self.probe.verify_proof.return_value = False
                self.assertFalse(self.start()['protected'])
                self.probe.run_sdk.assert_not_called()

    def test_ordinary_agent_directories_are_excluded_when_present(self):
        root = self.profile.parent
        user = root/'user'
        self.service.authority = NS(root=root/'authorities'/'p')
        self.service.ws = NS(root=root/'project')
        self.owner.root = self.service.authority.root/'private'
        original = root/'original.txt'
        base = [root/'authorities',self.service.ws.root,original]
        with (patch.object(runner,'_host_env',return_value={'USERPROFILE':str(user)}),
              patch('colvia.pseudonym_intake.verify_source',return_value=canonical_bytes(str(original)))):
            excluded = runner.CopyRunner._excluded
            self.assertEqual(excluded(self.runner,self.owner),tuple(base))
            for parent in (root/'codex-home',user/'.claude',user/'.codex'):
                parent.mkdir(parents=True)
                base.append(parent)
                self.assertEqual(excluded(self.runner,self.owner),tuple(base))

    def test_login_failure_identifies_dedicated_route(self):
        self.probe.run_auth.return_value = (False,dict(authenticated=False))
        self.assertEqual(self.start()['first_failure'],'scoped-git-claude-copy-login-required')
        self.probe.run_sdk.assert_not_called()

    def test_profile_change_after_auth_prevents_first_user_frame(self):
        def swap(**arguments):
            self.profile.rename(self.profile.with_name('retired'))
            self.profile.mkdir(mode=0o700)
            return self._run_sdk(**arguments)
        self.probe.run_sdk.side_effect = swap
        self.assertFalse(self.start()['protected'])
        self.probe.run_sdk.assert_called_once()
        self.interact.assert_not_called()

    def test_changed_policy_scope_does_not_seal(self):
        self.probe.run_auth.return_value = (True,dict(authenticated=True,scope_sha256='0'*64))
        self.assertFalse(self.start()['protected'])
        self.assertFalse((self.directory/runner._RECEIPT).exists())

    def test_no_false_receipt_on_unknown_child_closure(self):
        self.probe.run_sdk.side_effect = RecordError('windows-child-closure-unknown')
        with self.assertRaisesRegex(RecordError,'closure-unknown'):
            self.start()
        self.assertFalse((self.directory/runner._RECEIPT).exists())
