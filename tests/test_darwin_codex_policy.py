"""Mac copy outcome binding. The fake provider and closure never launch a process."""
from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia.codec import RecordError
from colvia.platforms import darwin_codex_copy as adapter, darwin_scoped_git as runner
from colvia.pseudonym_builtin_check import CHECK_ENV, CHECK_FILE
from colvia.scoped_git import ScopedGitWork
from colvia.scoped_git_records import require_execution_agent, schemas


class SessionPolicy(TestCase):
    def setUp(self):
        self.receipt = dict(grant_sha256='a'*64,copy_sha256='b'*64,edit_sha256=sha256(b'local').hexdigest())
        admission = dict(os='macos',architecture='arm64',agent='codex',profile=adapter.PROFILE)
        self.plan = NS(ref=NS(version=6),payload=dict(admission=admission,inputs={},argv=[CHECK_FILE],
                       check_environment=CHECK_ENV,pseudonym_grant='a'*64))
        self.start = NS(ref=NS(version=1),payload={})
        self.schema = next(s for s in schemas() if s.kind=='scoped-git.session' and s.version==1)

    def observed(self,status):
        closure = dict(returncode=0,policy_sha256='c'*64,boundary_sha256='d'*64,evidence_sha256='e'*64)
        tool = NS(provider='codex',tools=adapter.HOST_TOOLS,session='copy-session',digest=lambda:'f'*64)
        self.launch = tool
        result = dict(launch_sha256=tool.digest(),session=tool.session,child='closed',closure=closure)
        bound = NS(launch=tool,goal=NS(digest=lambda:'1'*64),digest=lambda:'2'*64)
        host = Mock()
        host.read_target.return_value = (b'local',None)
        host.work.plan = self.plan
        host.work.grant = dict(preview_sha256='b'*64,source_sha256='3'*64,names_sha256='4'*64)
        host.work.finish.return_value = self.receipt
        protocol = NS(provider_policy_status=status,initial=None,thread='thread',turn='turn',
                      response={},audit={'names':[],'partial':False})
        with patch.object(adapter,'owner_inputs',return_value=(host.work.root,host.work.grant,None,None)):
            return adapter._complete(result,host,bound,protocol,Mock())

    def verify(self,observation):
        with patch.object(runner,'_verify_process_closure'),patch.object(runner,'_matches_provider',return_value=True):
            return runner.verified_result(self.launch,observation,adapter.PROFILE,
                                          closure_launch_sha256='2'*64,image_sha256='9'*64)

    def session(self,status):
        observation = self.observed(status)
        result = self.verify(observation)
        self.assertTrue(result['protected'])
        return result | {k:observation[k] for k in ('approved_goal_sha256','bound_launch_sha256','pseudonym')}

    def payload(self,session):
        self.schema.payload(dict(session=session,links={'previous':[0]}))

    def test_status_is_bound_to_probes_closure_and_recorded_revision(self):
        for status in ('unconfirmed','confirmed'):
            session = self.session(status)
            self.payload(session)
            require_execution_agent(self.plan,self.start,session)
            view = Mock()
            view.reviewed_refs.return_value = {}
            view.raw.return_value = b'{}'
            view.obj.return_value = NS(payload={'session':session})
            submitted = NS(ref=NS(sha256='c'*64,version=4),
                           payload=dict(check={},links={'output':[0],'previous':[1]}),
                           edges=[NS(ref='output'),NS(ref='session')])
            shown = ScopedGitWork.submission_view(view,self.plan,submitted)
            self.assertEqual(shown['provider_policy_status'],status)
            self.assertNotIn('mac_codex_policy_sha256',shown)
        before,after = self.session('unconfirmed'),self.session('confirmed')
        self.assertNotEqual(before['probe_sha256'],after['probe_sha256'])
        self.assertNotEqual(before['mac_codex_policy_sha256'],after['mac_codex_policy_sha256'])

    def test_observation_cannot_promote_a_missing_or_unconfirmed_verdict(self):
        for invalid in (None,False,'true','permitted'):
            with self.assertRaises(RecordError):
                self.observed(invalid)
        for field in ('provider_policy_status','mac_codex_policy_sha256'):
            original = self.observed('unconfirmed')
            del original[field]
            refused = self.verify(original)
            self.assertFalse(refused['protected'])
            self.assertTrue(refused['closed'])
            self.assertEqual(refused['child'],'closed')
        original = self.observed('unconfirmed')
        original['provider_policy_status'] = 'confirmed'
        self.assertFalse(self.verify(original)['protected'])
        original = self.observed('confirmed')
        original['probes']['managed_settings_checked']['sha256'] = '0'*64
        self.assertFalse(self.verify(original)['protected'])

    def test_missing_or_substituted_fields_fail_both_record_and_chain_validation(self):
        session = self.session('unconfirmed')
        for key,value in (('launch_sha256','1'*64),('probe_sha256','a'*64),('closure_sha256','2'*64),
                          ('provider_policy_status','confirmed'),('provider_policy_status',False),
                          ('provider_policy_status',None),('mac_codex_policy_sha256','0'*64),
                          ('mac_codex_policy_sha256',None)):
            bad = deepcopy(session)
            if value is None:
                del bad[key]
            else:
                bad[key] = value
            with self.subTest(key=key,value=value):
                with self.assertRaises(RecordError):
                    self.payload(bad)
                with self.assertRaises(RecordError):
                    require_execution_agent(self.plan,self.start,bad)

    def test_older_sessions_do_not_need_a_mac_codex_verdict(self):
        for profile,extras in (('colvia-scoped-windows',{}),
                               ('colvia-scoped-windows',{'provider_policy_status':'unconfirmed'}),
                               ('colvia-mac-claude-pptx',{})):
            old = dict(profile=profile,closed=True,protected=True,probe_sha256='b'*64,**extras)
            self.payload(old)
            require_execution_agent(NS(payload={}),self.start,old)
            with self.assertRaises(RecordError):
                self.payload(old | {'mac_codex_policy_sha256':'d'*64})
