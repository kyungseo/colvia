"""Protected startup must not confuse a provider's defaults with the approved tool set."""
import json
from pathlib import Path
import sys
from time import monotonic
import unittest
from unittest.mock import patch

from colvia.codec import RecordError
from colvia.platforms.codex_protected_features import (
    DENIED_FEATURES, MAC_LEGACY, METHOD, exact_feature, feature_audit, feature_page,
    neutral, unavailable, validate_audit,
)
from colvia.platforms.windows_codex_scoped_startup import _DENIED_FEATURES


class ProtectedFeatures(unittest.TestCase):
    def test_shared_policy_and_integer_aliases(self):
        self.assertIs(DENIED_FEATURES,_DENIED_FEATURES)
        for literal in (True, False):
            self.assertFalse(exact_feature(int(literal),literal))
            self.assertFalse(exact_feature(dict(enabled=int(literal)),dict(enabled=literal)))
        self.assertFalse(exact_feature(dict(enabled=False,other=True),dict(enabled=False)))
        self.assertTrue(neutral({'model_provider':'openai','model_providers':{},'developer_instructions':''}))
        for field in ('instructions','model_instructions_file','developer_instructions','model_provider','model_providers'):
            self.assertFalse(neutral({field:'fixture'}))

    def test_unclassified_effective_and_explicit_features(self):
        calls=[]
        def page(i,p):
            self.assertTrue(feature_page(p))
            calls.append(i)
            if not i:
                return {'data':[dict(name='future_default',defaultEnabled=True,enabled=True)],'nextCursor':'2'}
            return dict(data=[dict(name='off',enabled=False),dict(name='unknown_active',enabled=True)],nextCursor=None)
        audit=feature_audit([dict(unknown_active=True,new_feature={'enabled':True},code_mode_host=True,
                                  skip_host_skill_discovery=True,indeterminate=1)],page)
        self.assertEqual(audit,dict(names=['future_default','new_feature','unknown_active'],partial=False))
        self.assertEqual(calls,[0,1])
        validate_audit(audit)
        for value in (['a','a'],['b','a'],['a.'],['A'],['x'*65],["hidden\nname"],[1]):
            with self.assertRaises(RecordError):
                validate_audit(dict(audit,names=value))

    def test_no_extra_configuration_or_unknown_paths_in_session(self):
        self.assertTrue(unavailable(dict(id=8,error={'code':-32601}),8))
        self.assertFalse(unavailable(dict(id=8,error={'code':-32601}),9))
        self.assertFalse(unavailable(dict(id=8,error={'code':-32601},result={}),8))
        for params in (dict(limit=True),dict(limit=64,extra=0),dict(limit=64,cursor=[])):
            self.assertFalse(feature_page(params))
        for reply in ({},{'data':None},{'data':[],'nextCursor':'loop'},{'data':[None]}):
            report=feature_audit([{'private/fixture':True,'observed':True}],lambda *_:reply)
            self.assertEqual(report,dict(names=['observed'],partial=True))
        report=feature_audit([{f'feature_{i}':True for i in range(300)}],lambda *_:{})
        validate_audit(report)
        self.assertEqual(len(report['names']),128)
        self.assertTrue(report['partial'])

    @unittest.skipUnless(sys.platform=='darwin','Mac source-only port')
    def test_mac_all_denials_checked_at_both_boundaries(self):
        from colvia.platforms.darwin_scoped_git import _codex_overrides
        from colvia.platforms.darwin_scoped_goal import CodexPolicyReadback
        opts=_codex_overrides(Path('/edit'),[],Path('/scratch'))
        for key in DENIED_FEATURES+MAC_LEGACY:
            self.assertIn('features.'+key+'=false',opts)
        features=dict.fromkeys(DENIED_FEATURES+MAC_LEGACY,False)
        features.update(skip_host_skill_discovery=True)
        config=dict(features=features,forced_login_method='chatgpt',project_doc_max_bytes=0,
                    mcp_servers={},web_search='disabled',model_provider='openai')
        class Pipe:
            def write(self,raw):
                self.request=json.loads(raw)
                return len(raw)
            def read(self,deadline):
                ident=self.request['id']
                if self.request['method']==METHOD:
                    return dict(id=ident,result=dict(data=[dict(name='new_default',enabled=True)],nextCursor=None))
                if self.request['method']=='config/read':
                    return dict(id=ident,result=dict(config=dict(config,features=dict(features))))
                return dict(id=ident,result=dict(requirements=None,supportsIndependentSpeedModes=True))
        def gate():
            return CodexPolicyReadback(Pipe(),cwd='/edit',observe=lambda:None,deadline=monotonic()+10)
        for key in (*DENIED_FEATURES,*MAC_LEGACY,'skip_host_skill_discovery'):
            g=gate()
            g.before_thread()
            with patch.dict(features,{key:int(features[key])}):
                with self.assertRaises(RecordError):
                    g.before_goal()
                with self.assertRaises(RecordError):
                    gate().before_thread()
        g=gate()
        with patch.dict(features,dict(first_enabled=True)):
            g.before_thread()
        g.before_goal()
        self.assertEqual(g.audit,dict(names=['first_enabled','new_default'],partial=False))

    def test_recovery_explains_provider_and_policy(self):
        from colvia.failure_guidance import specific
        for lang,policy in (('ko','관리자'),('en','administrator')):
            with patch('colvia.ui_language.ui_language',return_value=lang):
                for code in ('scoped-git-agent-login-required','scoped-git-mac-claude-login-required',
                             'scoped-git-codex-login-required'):
                    self.assertIn('API',specific(code))
                for code in ('group-worker-claude-managed-policy-unverified',
                             'scoped-git-codex-managed-policy-unsupported','scoped-git-claude-managed-server-unverified'):
                    self.assertIn(policy,specific(code))

    def test_work_displays_a_safe_summary_and_retains_names(self):
        from colvia.presentation import human
        audit=feature_audit([{'future_default':True,'other':False}],lambda *_:dict(data=[],nextCursor=None))
        display=human(dict(kind='scoped-git-work',state='session',work='test',
                           session={'codex_feature_audit':audit}))
        self.assertIn('future_default',display)
        self.assertNotIn('other',display)

    def test_no_protected_codex_profile_is_publicly_qualified_on_mac(self):
        from colvia.managed_scoped_git import qualified_profile
        from colvia.release_protected_tools import MAC_CODEX_IMAGES, MAC_CODEX_PROFILE, SUPPLIES, ToolSupply
        from unittest.mock import patch
        key = ('macos','arm64','codex')
        for copy in (False, True):
            with self.assertRaisesRegex(RecordError,'release-unqualified'):
                qualified_profile(key,pseudonym=copy)
        with patch.dict(SUPPLIES,{(*key,True):ToolSupply((),())}):
            profile,pins=qualified_profile(key,pseudonym=True)
            self.assertEqual(profile, MAC_CODEX_PROFILE)
            self.assertEqual(pins['agent'], MAC_CODEX_IMAGES['codex']['sha256'])
