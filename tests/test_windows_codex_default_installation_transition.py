"""Official default Programs/standalone layouts may rotate only for automatic plans."""
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from hashlib import sha256
import os
from pathlib import PureWindowsPath
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia.codec import RecordError, canonical_bytes
from colvia.platforms import windows_protected_tool_sources as sources
from colvia.platforms.windows_codex_recorded_review import verify_closed_session, verify_recorded_review
from colvia.platforms.windows_codex_scoped_startup import _policy, prepare_scope
from colvia.platforms.windows_codex_start_bridge import _approved_reservation
from colvia.platforms.windows_codex_versions import CodexBuild, WINDOWS_TARGETS
from colvia.platforms.windows_codex_sealed_check import sealed_input_digest
from colvia.protected_tools import ProtectedTools
from colvia.scoped_git_records import require_execution_agent
from test_windows_codex_execution_continuity import fixture, item, MANIFEST, ROOT

_OWNER = PureWindowsPath(r'C:\Users\SyntheticOwner')
_OTHER = PureWindowsPath(r'C:\Users\DifferentOwner')


def package_root(profile, style, arch, version):
    if style=='programs':
        return profile/'AppData'/'Local'/'Programs'/'OpenAI'/'Codex'/version
    return profile/'.codex'/'packages'/'standalone'/'releases'/(version+'-'+WINDOWS_TARGETS[arch])


def agent(arch, style, version, token, *, profile=_OWNER, root=None):
    if root is None:
        root = package_root(profile,style,arch,version)
    return {'path':str(root/'bin'/'codex.exe'),'sha256':token*64,'identity':[1,3,len(version)]}


@contextmanager
def owned_defaults(*, native_profile=_OWNER, native_appdata=None, environment=None):
    appdata = _OWNER/'AppData'/'Local'
    env = {'USERPROFILE':str(_OWNER),'LOCALAPPDATA':str(appdata)}
    env.update(environment or {})
    if native_appdata is None:
        native_appdata = native_profile/'AppData'/'Local'
    with (patch.dict(os.environ,env,clear=True),
          patch('colvia.platforms.windows_paths.user_profile',return_value=str(native_profile)),
          patch('colvia.platforms.windows_paths.local_appdata',return_value=str(native_appdata))):
        yield


def bind_image(chain, selected, version):
    chain['start'].payload['execution_agent'] = deepcopy(selected)
    session = chain['session'].payload['session']
    session['codex_execution']['agent'] = deepcopy(selected)
    session['codex_launch'].update(path=selected['path'],sha256=selected['sha256'],version=version)
    session['agent_version'] = version


class WindowsDefaultInstallationTransition(TestCase):
    def scenario(self, arch, pseudo, style, previous_style=None, *, planned='0.172.0', previous='0.176.0'):
        key,profile,pins,entry,service,chain,runner,inputs,fixed,target = fixture(arch,pseudo)
        original = agent(arch,style,planned,'b')
        chain['plan'].payload['tools']['agent'] = original
        bind_image(chain,agent(arch,previous_style or style,previous,'c'),previous)
        return key,profile,pins,entry,service,chain,runner,inputs,fixed,target

    @contextmanager
    def selector(self, runner, expected, version):
        with (patch('colvia.protected_tools.ProtectedTools') as provision,
              patch('colvia.platforms.windows_protected_tool_sources.installed_codex_version',
                    return_value='0.172.0'),
              patch('colvia.scoped_git.tool_identity',return_value=expected) as identity,
              patch.object(runner,'inspect_tools') as inspect):
            supply = provision.return_value
            supply.uses_installed_codex.return_value = True
            supply.current_verified_codex.return_value = dict(expected,version=version)
            yield supply,identity,inspect

    def revision(self, service, chain, selected, version, arch):
        plan,approval,first_start,first_done = (chain[name] for name in ('plan','approval','start','session'))
        first_submission = item('submission',4,'5',{},previous=first_done)
        revision = item('revision',1,'6',{'number':2},approval=approval,previous=first_submission)
        service.revision_predecessor = lambda *_:(first_submission,None)
        service.obj = lambda ref:first_done if ref==first_done.ref else first_start
        start = item('start',4,'7',{'execution_agent':deepcopy(selected)},previous=revision)
        session = deepcopy(first_done.payload['session'])
        done = item('session',1,'8',{'session':session},previous=start)
        updated = dict(chain,revision=revision,start=start,session=done)
        bind_image(updated,selected,version)
        service.get = lambda _:(start,updated)
        runtime = CodexBuild(arch,version,WINDOWS_TARGETS[arch],(('bin/codex.exe',3,selected['sha256']),))
        arguments = dict(inspection_manifest_sha256=MANIFEST,verified_runtime=runtime,architecture=arch,
                         allow_revision=True,execution_tools=dict(plan.payload['tools'],agent=selected))
        return updated,arguments

    def test_bidirectional_equal_higher_and_later_revision_bound_through_records(self):
        for arch in ('arm64','x64'):
            for pseudo in (False,True):
                for initial,previous,chosen,version in (
                    ('programs','programs','standalone','0.179.0'),
                    ('standalone','standalone','programs','0.179.0'),
                    ('programs','programs','standalone','0.176.0'),
                    ('programs','standalone','standalone','0.179.0'),
                    ('programs','standalone','programs','0.179.0'),
                    ('standalone','programs','standalone','0.179.0'),
                ):
                    with self.subTest(arch=arch,pseudo=pseudo,initial=initial,previous=previous,chosen=chosen,version=version):
                        key,profile,pins,entry,service,chain,runner,inputs,fixed,target = self.scenario(
                            arch,pseudo,initial,previous)
                        plan = chain['plan']
                        prior = chain['session'].payload['session']
                        selected = agent(arch,chosen,version,'d')
                        with patch('colvia.platforms.windows_paths.user_profile',side_effect=AssertionError('live profile')):
                            self.assertIs(verify_closed_session(entry,service,chain,key=key,profile=profile,pins=pins),prior)
                        with owned_defaults(), self.selector(runner,selected,version) as (_,identity,inspect):
                            tools = runner.inspect_start_tools(plan.payload['tools'],previous_session=prior,
                                                               installed_selection=True)
                            self.assertEqual(tools,dict(plan.payload['tools'],agent=selected))
                            identity.assert_called_once_with(selected['path'],role='agent')
                            inspect.assert_called_once_with(tools)
                            revised,arguments = self.revision(service,chain,selected,version,arch)
                            start = revised['start']
                            self.assertIs(_approved_reservation(service,'synthetic',start.ref.sha256,**arguments)[0],start)
                        # Acceptance and historical verification must work even
                        # when the live tools and current Windows profile are gone.
                        output = canonical_bytes({'stdout':'sealed','stderr':''})
                        ref_output = NS(ref=NS(sha256='0'*64))
                        result = NS(ref=NS(sha256='1'*64))
                        revised['submission'] = item('submission',4,'9',{'check':{
                            'exit':0,'output':sha256(output).hexdigest(),'input':sealed_input_digest(inputs)}},
                            previous=revised['session'],output=ref_output)
                        service.reviewed_refs = lambda *_:{target:result.ref}
                        service.projection_bytes = lambda _:{target:b'prior'}
                        service.raw = lambda ref:inputs[target] if ref==result.ref else output
                        service.input_bytes = lambda _:fixed
                        with (patch('colvia.platforms.windows_paths.user_profile',side_effect=AssertionError('live profile')),
                              patch('colvia.platforms.windows_paths.local_appdata',side_effect=AssertionError('live appdata')),
                              patch.dict(os.environ,{'USERPROFILE':str(_OTHER),'CODEX_HOME':r'D:\Custom'},clear=True)):
                            self.assertIs(verify_closed_session(entry,service,revised,key=key,profile=profile,pins=pins),
                                          revised['session'].payload['session'])
                            verify_recorded_review(entry,service,revised,key=key,profile=profile,pins=pins)

    def test_cross_layout_requires_current_default_owner_marker_and_version(self):
        for arch in ('arm64','x64'):
            _,_,_,_,_,chain,runner,*_ = self.scenario(arch,False,'programs')
            tools = chain['plan'].payload['tools']
            prior = chain['session'].payload['session']
            default_candidate = agent(arch,'standalone','0.179.0','d')
            root = package_root(_OWNER,'standalone',arch,'0.179.0')
            other_arch = 'arm64' if arch=='x64' else 'x64'
            cases = (
                ('no-marker',default_candidate,'0.179.0',False,{}),
                ('other-user',agent(arch,'standalone','0.179.0','d',profile=_OTHER),'0.179.0',True,{}),
                ('custom-home',default_candidate,'0.179.0',True,{'environment':{'CODEX_HOME':r'D:\Custom'}}),
                ('other-native-user',default_candidate,'0.179.0',True,{'native_profile':_OTHER}),
                ('other-env-user',default_candidate,'0.179.0',True,{'environment':{'USERPROFILE':str(_OTHER)}}),
                ('redirected-appdata',default_candidate,'0.179.0',True,{'native_appdata':PureWindowsPath(r'D:\Redirected')}),
                ('other-env-appdata',default_candidate,'0.179.0',True,{'environment':{'LOCALAPPDATA':r'D:\Custom'}}),
                ('fake-release-root',agent(arch,'standalone','0.179.0','d',root=_OWNER/'releases'/root.name),
                 '0.179.0',True,{}),
                ('custom-same-style',agent(arch,'programs','0.179.0','d',root=_OWNER/'Other'/'0.179.0'),
                 '0.179.0',True,{}),
                ('wrong-architecture',agent(other_arch,'standalone','0.179.0','d'),'0.179.0',True,{}),
                ('below-prior',agent(arch,'standalone','0.175.0','d'),'0.175.0',True,{}),
                ('below-plan',agent(arch,'standalone','0.171.0','d'),'0.171.0',True,{}),
                ('wrong-version',default_candidate,'0.180.0',True,{}),
            )
            for name,selected,version,marker,options in cases:
                with self.subTest(arch=arch,case=name), owned_defaults(**options), self.selector(
                        runner,selected,version) as (_,identity,inspect):
                    with self.assertRaises(RecordError):
                        runner.inspect_start_tools(tools,previous_session=prior,installed_selection=marker)
                    identity.assert_not_called()
                    inspect.assert_not_called()
            # The approval floor is independent of a prior closed session.
            _,_,_,_,_,floor_chain,floor_runner,*_ = self.scenario(arch,False,'programs',planned='0.178.0')
            below_plan = agent(arch,'standalone','0.177.0','d')
            with owned_defaults(), self.selector(floor_runner,below_plan,'0.177.0') as (_,identity,inspect):
                with self.assertRaises(RecordError):
                    floor_runner.inspect_start_tools(floor_chain['plan'].payload['tools'],installed_selection=True)
                identity.assert_not_called()
                inspect.assert_not_called()
            with owned_defaults(environment={'CODEX_HOME':str(_OWNER/'.codex')}), self.selector(
                    runner,default_candidate,'0.179.0'):
                self.assertEqual(runner.inspect_start_tools(tools,previous_session=prior,
                    installed_selection=True)['agent'],default_candidate)
            with owned_defaults(), self.selector(runner,default_candidate,'0.179.0'), patch(
                    'colvia.platforms.windows_paths.user_profile',side_effect=RecordError('unavailable')):
                with self.assertRaises(RecordError):
                    runner.inspect_start_tools(tools,previous_session=prior,installed_selection=True)
            # Even in the reverse direction, leaving the previous default
            # standalone family requires proof of the live owner.
            _,_,_,_,_,chain,runner,*_ = self.scenario(arch,False,'programs','standalone')
            same_as_plan = agent(arch,'programs','0.179.0','d')
            with owned_defaults(native_profile=_OTHER), self.selector(runner,same_as_plan,'0.179.0'):
                with self.assertRaises(RecordError):
                    runner.inspect_start_tools(chain['plan'].payload['tools'],
                        previous_session=chain['session'].payload['session'],installed_selection=True)

    def test_bridge_and_recorded_refuse_unapproved_or_damaged_transition(self):
        for arch in ('arm64','x64'):
            for pseudo in (False,True):
                key,profile,pins,entry,service,chain,_,*_=self.scenario(arch,pseudo,'programs')
                for selected,version in (
                    (agent(arch,'standalone','0.179.0','d',profile=_OTHER),'0.179.0'),
                    (agent(arch,'standalone','0.175.0','d'),'0.175.0'),
                    (agent(arch,'standalone','0.179.0','d',root=_OWNER/'Other'/
                         ('0.179.0-'+WINDOWS_TARGETS[arch])),'0.179.0'),
                ):
                    with self.subTest(arch=arch,pseudo=pseudo,selected=selected['path']):
                        revised,args=self.revision(service,chain,selected,version,arch)
                        with owned_defaults(), self.assertRaises(RecordError):
                            _approved_reservation(service,'synthetic',revised['start'].ref.sha256,**args)
                        with self.assertRaises(RecordError):
                            verify_closed_session(entry,service,revised,key=key,profile=profile,pins=pins)
                selected=agent(arch,'standalone','0.179.0','d')
                revised,args=self.revision(service,chain,selected,'0.179.0',arch)
                with owned_defaults(native_profile=_OTHER), self.assertRaises(RecordError):
                    _approved_reservation(service,'synthetic',revised['start'].ref.sha256,**args)
                # A recorded valid transition cannot depend on the current OS.
                verify_closed_session(entry,service,revised,key=key,profile=profile,pins=pins)
                plan=chain['plan']
                for fixed in (False,True):
                    with self.subTest(arch=arch,pseudo=pseudo,fixed=fixed):
                        plan.payload.pop('agent_selection',None)
                        if fixed:
                            plan.payload['fixed_agent']=True
                        with owned_defaults(), self.assertRaises(RecordError):
                            _approved_reservation(service,'synthetic',revised['start'].ref.sha256,**args)
                        with self.assertRaises(RecordError):
                            verify_closed_session(entry,service,revised,key=key,profile=profile,pins=pins)
                        with self.assertRaises(RecordError):
                            require_execution_agent(plan,revised['start'],revised['session'].payload['session'])
                        plan.payload.pop('fixed_agent',None)

    def test_coexisting_installations_verify_only_selected_inventory_and_search(self):
        for arch in ('arm64','x64'):
            programs = package_root(_OWNER,'programs',arch,'0.172.0')
            standalone = package_root(_OWNER,'standalone',arch,'0.179.0')
            supply = object.__new__(ProtectedTools)
            supply.key=('windows',arch,'codex',False)
            supply.files=NS(api=NS(ancestors=Mock(return_value=nullcontext())))
            supply.entry=NS(lease=Mock())
            runtime = CodexBuild(arch,'0.179.0',WINDOWS_TARGETS[arch],
                         tuple((name,128,'a'*64) for name in sources._CODEX_EXECUTABLES))
            search=(33,'b'*64)
            inventory=(*runtime.core,(sources._CODEX_SEARCH,*search))

            def observed(_files,root,version,architecture,verify):
                self.assertEqual((root,version,architecture),(standalone,'0.179.0',arch))
                for relative,_,_ in runtime.core:
                    verify(root/relative)
                return nullcontext(inventory)

            with (self.subTest(arch=arch),
                  patch.object(sources,'_codex_standalone_roots',return_value=(standalone.parent.parent,)),
                  patch.object(sources,'_codex_current',return_value=standalone),
                  patch.object(sources,'_codex_programs_root',return_value=programs.parent),
                  patch.object(PureWindowsPath,'iterdir',create=True,return_value=iter((programs,))),
                  patch.object(PureWindowsPath,'is_dir',create=True,return_value=True),
                  patch.object(sources,'observe_installed_codex',side_effect=observed) as observe,
                  patch('colvia.protected_tools._windows_sign_details') as signer,
                  patch.object(supply,'_known_codex_search',return_value=True) as known,
                  patch('colvia.platforms.windows_codex_native_inputs.hold_package_search_path',
                        return_value=nullcontext()) as search_path):
                selected=supply.current_verified_codex()
                self.assertEqual(selected['path'],str(standalone/'bin'/'codex.exe'))
                self.assertEqual(selected['version'],'0.179.0')
                known.assert_called_once_with(search)
                search_path.assert_called_once_with(supply.files,standalone/'codex-path',
                    search_member=search,architecture=arch)
                self.assertEqual([call.args[0] for call in signer.call_args_list],
                                 [standalone/name for name,_,_ in runtime.core])
                observe.assert_called_once()
                launch=prepare_scope(work_sha256='1'*64,executable=selected['path'],
                    edit=str(ROOT/'work'/'editing'),scratch=str(ROOT/'work'/'scratch'),
                    home=str(ROOT/'codex-home'),writes=[str(ROOT/'work'/'editing'/'target.md')],
                    protected=[r'C:\Original'],native_inventory_sha256=runtime.inventory_sha256(),
                    host_environment={'SYSTEMROOT':r'C:\Windows','USERPROFILE':str(_OWNER)},
                    architecture=arch,runtime_version=runtime.version,verified_runtime=runtime)
                grants=_policy(launch)['filesystem']
                self.assertNotIn(str(_OWNER/'.codex'),grants)
                self.assertNotIn(str(standalone.parent.parent),grants)
                self.assertEqual(dict(launch.environment)['CODEX_HOME'],str(ROOT/'codex-home'))
                self.assertEqual(grants[str(ROOT/'codex-home')],'deny')
                # Missing rg origin must not silently fall back to the old install.
                known.return_value=False
                with self.assertRaisesRegex(RecordError,'protected-tool-codex-rg-verification-required'):
                    supply.current_verified_codex()
