"""Proof-bound continuation after a Windows Codex provider update."""

from contextlib import nullcontext
from copy import deepcopy
from hashlib import sha256
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from colvia.codec import RecordError, canonical_bytes
from colvia.platforms import windows_codex_managed_runner as managed
from colvia.platforms import windows_codex_recorded_review as recorded
from colvia.platforms import windows_codex_sealed_check as sealed
from colvia.platforms.windows_codex_start_bridge import _approved_reservation
from colvia.platforms.windows_codex_versions import CodexBuild, WINDOWS_TARGETS
from colvia.recorded_review import _policy
from colvia.pseudonym_builtin_check import CHECK_BYTES, CHECK_ENV, CHECK_FILE

MANIFEST = 'a'*64
BASE = r'C:\Owner\Programs\OpenAI\Codex'
ROOT = PureWindowsPath(r'C:\Owner\Colvia')


def agent(version, digest):
    return {'path':str(PureWindowsPath(BASE)/version/'bin'/'codex.exe'),
            'sha256':digest, 'identity':[1,3,len(version)]}


def ref(kind, version, token):
    return NS(kind='scoped-git.'+kind, version=version, sha256=token*64)


def item(kind, version, token, payload, **links):
    return NS(ref=ref(kind,version,token),
              payload=dict(payload,links={name:[i] for i,name in enumerate(links)}),
              edges=[NS(ref=value.ref) for value in links.values()])


def fixture(arch, pseudonym, *, advanced=True):
    key = ('windows',arch,'codex')
    profile,pins = _policy('0.7.0',key)
    original, actual = agent('0.175.0','b'*64), agent('0.176.0','c'*64)
    if not advanced:
        actual = original
    tools = {'agent':original,
             'checker':{'path':str(ROOT/'node.exe'),'sha256':pins['checker'],'identity':[1,4,5]},
             'mxc':{'path':str(ROOT/'wxc-exec.exe'),'sha256':pins['mxc'],'identity':[1,4,6]}}
    admission = dict(agent='codex',os='windows',architecture=arch,profile=profile,
                     runtime_manifest_sha256=MANIFEST)
    target = 'requirements.md' if pseudonym else 'value.ts'
    fixed = {CHECK_FILE:CHECK_BYTES} if pseudonym else {'check.cjs':b'approved check'}
    inputs = {**fixed,target:b'approved edit'}
    payload = dict(work='synthetic',tools=tools,admission=admission,preimages={target:None},
                   inputs={} if pseudonym else {'check.cjs':None},
                   argv=[CHECK_FILE] if pseudonym else ['check.cjs'],
                   check_environment=CHECK_ENV if pseudonym else 'sealed-inputs/no-network/scratch-only/v1')
    if advanced:
        payload['agent_selection'] = 'installed'
    if pseudonym:
        payload['pseudonym_grant'] = 'd'*64
    plan = item('plan',6 if pseudonym else 4,'1',payload)
    approval = item('approval',1,'2',{},previous=plan)
    start = item('start',3 if advanced else 1,'3',{'execution_agent':actual} if advanced else {},previous=approval)
    launch = {'path':actual['path'],'sha256':actual['sha256'],'version':'0.176.0' if advanced else '0.175.0',
              'portable_sha256':'3'*64,'launch_sha256':'4'*64,'search_identity_sha256':'5'*64}
    session = dict(protected=True,closed=True,child='closed',profile=profile,agent_version=launch['version'],
                   provider_policy_status='confirmed',probe_sha256='6'*64,binding_sha256='7'*64,
                   turn_sha256='8'*64,scope_sha256='9'*64,policy_sha256='e'*64,
                   sealed_input_sha256=sealed.sealed_input_digest(inputs),codex_launch=launch,
                   codex_job={'observed_package_executables':['bin/codex.exe'],
                              'other_observed_children':0,'unobserved_children':0})
    if advanced:
        session['codex_execution'] = {'admission':deepcopy(admission),'agent':deepcopy(actual)}
    if pseudonym:
        session['pseudonym'] = {'grant_sha256':payload['pseudonym_grant'],'copy_sha256':'f'*64,
                                 'edit_sha256':sha256(inputs[target]).hexdigest()}
    done = item('session',1,'4',{'session':session},previous=start)
    chain = dict(plan=plan,approval=approval,start=start,session=done)
    service = NS(get=lambda _: (chain['session'],chain),store=object(),authority=NS(files=object()))
    entry = NS(home=NS(root=ROOT,os_name='windows'),pointer={'manifest_sha256':MANIFEST},lease=Mock())
    entry.lease.verified = NS(manifest_sha256=MANIFEST,release='0.7.0')
    entry.lease.hold.side_effect = nullcontext
    qualification = NS(architecture=arch,checker_sha256=pins['checker'],pseudonym_provider=object() if pseudonym else None)
    runner = managed.ManagedCodexRunner(entry,service,qualification,Mock(side_effect=AssertionError('retired image scope')))
    runner.home = ROOT/'codex-home'
    return key,profile,pins,entry,service,chain,runner,inputs,fixed,target


class WindowsCodexExecutionContinuity(TestCase):
    def test_selected_version_preserves_family_floor_and_concrete_identity(self):
        for arch in ('x64','arm64'):
            for pseudonym in (False,True):
                with self.subTest(arch=arch,pseudonym=pseudonym):
                    _,_,_,_,_,chain,runner,*_ = fixture(arch,pseudonym)
                    tools = chain['plan'].payload['tools']
                    previous = chain['session'].payload['session']
                    selected = agent('0.177.0','f'*64)
                    with (patch('colvia.protected_tools.ProtectedTools') as provision,
                          patch('colvia.platforms.windows_protected_tool_sources.installed_codex_version',
                                return_value='0.175.0'),
                          patch('colvia.scoped_git.tool_identity',return_value=selected) as identity,
                          patch.object(runner,'inspect_tools') as inspect):
                        supply = provision.return_value
                        supply.uses_installed_codex.return_value = True
                        supply.current_verified_codex.return_value = dict(selected,version='0.177.0')
                        supply.current_verified_codex.side_effect = RecordError('protected-tool-codex-rg-verification-required')
                        with self.assertRaisesRegex(RecordError,'protected-tool-codex-rg-verification-required'):
                            runner.inspect_start_tools(tools,previous_session=previous)
                        inspect.assert_not_called()
                        # The owner-side protected tool preparation can establish this origin.
                        # This test supplies that observation, without a download or execution.
                        supply.current_verified_codex.side_effect = None
                        actual = runner.inspect_start_tools(tools,previous_session=previous)
                        self.assertEqual(actual,dict(tools,agent=selected))
                        self.assertEqual(tools['agent'],agent('0.175.0','b'*64))
                        inspect.assert_called_once_with(actual)
                        for invalid in (dict(agent('0.175.0','b'*64),version='0.175.0'),
                                        dict(selected,path=selected['path'].replace('OpenAI','Other'),version='0.177.0'),
                                        None):
                            supply.current_verified_codex.return_value = invalid
                            with self.assertRaises(RecordError):
                                runner.inspect_start_tools(tools,previous_session=previous)
                        supply.current_verified_codex.return_value = dict(selected,version='0.177.0')
                        identity.return_value = dict(selected,sha256='9'*64)
                        with self.assertRaisesRegex(RecordError,'scoped-git-codex-runtime-changed'):
                            runner.inspect_start_tools(tools)
                        supply.uses_installed_codex.return_value = False
                        self.assertIsNone(runner.inspect_start_tools(tools))

    def test_closed_proof_and_seal_reject_missing_or_altered_evidence(self):
        for arch in ('x64','arm64'):
            for pseudonym in (False,True):
                with self.subTest(arch=arch,pseudonym=pseudonym):
                    key,profile,pins,entry,service,chain,runner,inputs,*_ = fixture(arch,pseudonym)
                    session = chain['session'].payload['session']
                    self.assertIs(recorded.verify_closed_session(entry,service,chain,key=key,profile=profile,pins=pins),session)
                    changes = (
                        lambda c: c['plan'].payload.update(fixed_agent=True),
                        lambda c: c['plan'].payload.pop('agent_selection'),
                        lambda c: c['session'].payload['session'].pop('codex_execution'),
                        lambda c: c['start'].payload.pop('execution_agent'),
                        lambda c: c['session'].payload['session']['codex_execution']['agent'].update(identity=[9]),
                        lambda c: c['session'].payload['session']['codex_execution']['admission'].update(runtime_manifest_sha256='0'*64),
                        lambda c: c['session'].payload['session']['codex_launch'].update(sha256='0'*64),
                        lambda c: c['session'].payload['session']['codex_job'].update(unobserved_children=1),
                        lambda c: c['session'].payload['session']['codex_launch'].pop('search_identity_sha256'),
                        lambda c: c['session'].payload['session'].update(closed=False),
                        lambda c: c['session'].edges[0].ref.__setattr__('sha256','0'*64),
                        lambda c: c['plan'].payload['tools']['mxc'].update(sha256='0'*64),
                    )
                    for change in changes:
                        damaged = deepcopy(chain)
                        # Keep independent refs and payload values as in authenticated record loading.
                        damaged['session'].edges[0].ref = deepcopy(damaged['session'].edges[0].ref)
                        change(damaged)
                        with self.assertRaises(RecordError):
                            recorded.verify_closed_session(entry,service,damaged,key=key,profile=profile,pins=pins)

                    def probe(_files,_sealed,_scratch,plan,bodies,*,qualify):
                        with qualify(plan['admission'],plan['tools']) as binding:
                            self.assertIs(type(binding),sealed.RecordedCodexCheckBinding)
                            self.assertEqual((binding.node_sha256,binding.mxc_sha256),(pins['checker'],pins['mxc']))
                            self.assertEqual(bodies,inputs)
                            return {'exit':0}

                    with (patch.object(managed,'guard'),
                          patch.object(managed,'WindowsCodexNativeStartup') as native,
                          patch.object(managed,'check_codex',side_effect=probe),
                          patch('colvia.recorded_review.require_submit_release',return_value=None),
                          patch('colvia.protected_tools.ProtectedTools') as provision):
                        native.return_value.hold_home.side_effect = lambda _: nullcontext()
                        self.assertEqual(runner.check(None,None,chain['plan'].payload,inputs),{'exit':0})
                        native.return_value.hold_runtime.assert_not_called()
                        provision.return_value.verify_foundation.assert_called()
                        with self.assertRaisesRegex(RecordError,'scoped-git-check-input-changed'):
                            runner.check(None,None,chain['plan'].payload,{**inputs,'new':b'changed'})
                        provision.return_value.verify_foundation.side_effect = RecordError('protected-tool-release-pins-changed')
                        with self.assertRaisesRegex(RecordError,'protected-tool-release-pins-changed'):
                            runner.check(None,None,chain['plan'].payload,inputs)
                        runner.scope.assert_not_called()

    def test_provider_identity_rechecked_before_start_and_alias_not_reopened(self):
        from colvia.platforms import windows_codex_managed_start as startup

        for arch in ('x64','arm64'):
            for pseudonym in (False,True):
                with self.subTest(arch=arch,pseudonym=pseudonym):
                    _,profile,_,entry,service,chain,_,_,_,_=fixture(arch,pseudonym)
                    plan=chain['plan'].payload
                    actual=chain['start'].payload['execution_agent']
                    selected=dict(plan['tools'],agent=actual)
                    runtime=CodexBuild(arch,'0.176.0',WINDOWS_TARGETS[arch],
                                       (('bin/codex.exe',3,actual['sha256']),))
                    release={'platform':'windows','architecture':arch,'profile':profile,
                             'runtime_manifest_sha256':MANIFEST}
                    events=[]
                    def pin(role,tool):
                        events.append((role,tool))
                        if role=='agent':
                            raise RecordError('scoped-git-tool-changed')
                        return nullcontext()
                    with (patch.object(startup,'qualified_scope',return_value=nullcontext(release)),
                          patch('colvia.protected_tools.ProtectedTools') as supply,
                          patch('colvia.platforms.windows_scoped_git.ScopedRunner') as native,
                          patch('colvia.platforms.windows_scoped_git._host_env',return_value={}),
                          patch('colvia.platforms.windows_codex_mxc_check.probe_process_container'),
                          patch.object(startup,'_approved_reservation') as reservation,
                          patch.object(startup,'run_approved_first_work') as turn):
                        supply.return_value.uses_installed_codex.return_value=True
                        supply.return_value.hold_verified_codex.return_value=nullcontext((runtime,(3,'f'*64)))
                        supply.return_value.current_verified_codex.side_effect=AssertionError('active alias reopened')
                        native.return_value._pin.side_effect=pin
                        outcome=startup.start_reserved_codex(entry,service,ROOT/'work',plan,selected,release,
                                    home=str(ROOT/'codex-home'),host_environment={},observe=lambda *_:None)
                        self.assertEqual(outcome['child'],'not-launched')
                        self.assertFalse(outcome['protected'])
                        self.assertEqual(events,[('mxc',selected['mxc']),('agent',actual)])
                        reservation.assert_not_called()
                        turn.assert_not_called()
                        supply.return_value.hold_verified_codex.assert_called_once_with(actual)
                        supply.return_value.current_verified_codex.assert_not_called()

    def test_closed_check_uses_verified_recovery_slot_and_rechecks_after_node(self):
        recovery_root=Path('/synthetic/runtime/slots/recovery')
        for arch in ('x64','arm64'):
            for pseudonym in (False,True):
                for advanced in (False,True):
                    with self.subTest(arch=arch,pseudonym=pseudonym,advanced=advanced):
                        _,_,pins,entry,_,chain,runner,inputs,*_=fixture(arch,pseudonym,advanced=advanced)
                        plan=chain['plan'].payload
                        entry.pointer['manifest_sha256']='e'*64
                        entry.lease.verified=NS(manifest_sha256='e'*64,release='0.7.0')
                        recovery={'slot':'recovery','manifest_sha256':MANIFEST}
                        entry.home.slots=Mock()
                        entry.home.slots.selection.return_value=(b'pointer',{'recovery':recovery})
                        entry.home.slots.verify.return_value=NS(manifest_sha256=MANIFEST,release='0.7.0')
                        def probe(_files,_sealed,_scratch,payload,bodies,*,qualify):
                            with qualify(payload['admission'],payload['tools']) as binding:
                                self.assertIs(type(binding),sealed.RecordedCodexCheckBinding)
                                self.assertEqual(binding.runtime_manifest_sha256,MANIFEST)
                                self.assertEqual((binding.node_sha256,binding.mxc_sha256),(pins['checker'],pins['mxc']))
                                self.assertEqual(bodies,inputs)
                                return {'exit':0}
                        with (patch.object(managed,'guard'),
                              patch.object(managed,'WindowsCodexNativeStartup') as native,
                              patch.object(managed,'check_codex',side_effect=probe) as checker,
                              patch('colvia.recorded_review.require_submit_release') as gate,
                              patch('colvia.protected_tools.ProtectedTools') as provision):
                            gate.side_effect=[recovery_root,recovery_root]
                            native.return_value.hold_home.side_effect=lambda _:nullcontext()
                            self.assertEqual(runner.check(None,None,plan,inputs),{'exit':0})
                            provision.assert_called_once_with(entry,'codex',pseudonym,slot_override=recovery_root)
                            self.assertEqual(gate.call_count,2)
                            self.assertEqual(provision.return_value.verify_foundation.call_count,2)
                            entry.home.slots.verify.assert_called_with(recovery)
                            native.return_value.hold_runtime.assert_not_called()
                            runner.scope.assert_not_called()

                            gate.reset_mock()
                            checker.reset_mock()
                            provision.reset_mock()
                            gate.side_effect=RecordError('scoped-git-recorded-review-unproven')
                            with self.assertRaises(RecordError):
                                runner.check(None,None,plan,inputs)
                            provision.assert_not_called()
                            checker.assert_not_called()

                            gate.side_effect=[recovery_root,recovery_root.with_name('changed')]
                            with self.assertRaises(RecordError):
                                runner.check(None,None,plan,inputs)
                            self.assertEqual(checker.call_count,1)

    def test_real_submit_release_gate_rejects_wrong_or_unavailable_recovery(self):
        from colvia.release_protected_tools import BUNDLED_MXC_PATH, BUNDLED_NODE_PATH, INVENTORY_PATH
        from colvia.recorded_review import require_submit_release

        root=Path('/synthetic/runtime')
        old_root=root/'slots'/'old'
        active_root=root/'slots'/'active'
        for arch in ('x64','arm64'):
            for pseudonym in (False,True):
                for mode in ('legacy','installed','fixed'):
                    with self.subTest(arch=arch,pseudonym=pseudonym,mode=mode):
                        advanced=mode=='installed'
                        _,_,pins,entry,_,chain,runner,inputs,*_=fixture(arch,pseudonym,advanced=advanced)
                        plan=chain['plan'].payload
                        if mode=='fixed':
                            plan['fixed_agent']=True
                        roles={'checker':BUNDLED_NODE_PATH,'mxc':BUNDLED_MXC_PATH}
                        rows=[{'path':path,'sha256':pins[role]} for role,path in roles.items()]
                        rows.append({'path':INVENTORY_PATH,'sha256':'7'*64})
                        from colvia.recorded_review import _WINDOWS_CHECK_COMPAT
                        for name in (*_WINDOWS_CHECK_COMPAT, 'windows_codex_mxc_check.py',
                                     'windows_codex_seal_observation.py'):
                            rows.append({'path':'lib/colvia/platforms/'+name,
                                         'sha256':_WINDOWS_CHECK_COMPAT.get(name, ('8'*64,))[0]})
                        old_raw=canonical_bytes({'sequence':1,'inventory':rows})
                        if advanced:
                            for row in rows:
                                if pair := _WINDOWS_CHECK_COMPAT.get(row['path'].split('/')[-1]):
                                    row['sha256'] = pair[1]
                        active_raw=canonical_bytes({'sequence':2,'inventory':rows})
                        old_digest=sha256(old_raw).hexdigest()
                        active_digest=sha256(active_raw).hexdigest()
                        previous={'slot':'old','manifest_sha256':old_digest}
                        active={'slot':'active','manifest_sha256':active_digest}
                        old_slot=NS(**previous,release='0.7.0',sequence=1)
                        active_slot=NS(**active,release='0.7.0',sequence=2)
                        plan['admission']['runtime_manifest_sha256']=old_digest
                        if advanced:
                            chain['session'].payload['session']['codex_execution']['admission']=deepcopy(plan['admission'])
                        for role,path in roles.items():
                            plan['tools'][role]['path']=str(old_root/path)
                        entry.home.architecture=arch
                        entry.home.slots=Mock()
                        entry.home.slots.root=root
                        entry.home.slots.verify.return_value=old_slot
                        state={'selected':active,'recovery':previous}
                        entry.home.slots.selection.return_value=(b'pointer',state)
                        entry.home.files=Mock()
                        manifests={old_root/'manifest.json':old_raw,active_root/'manifest.json':active_raw}
                        entry.home.files.read.side_effect=lambda path,*_a,**_k:manifests[path]
                        entry.pointer=active
                        entry.lease.verified=active_slot
                        def probe(_files,_sealed,_scratch,payload,bodies,*,qualify):
                            with qualify(payload['admission'],payload['tools']) as binding:
                                self.assertEqual(binding.runtime_manifest_sha256,old_digest)
                                self.assertEqual(bodies,inputs)
                                return {'exit':0}
                        with (patch.object(managed,'guard'),
                              patch.object(managed,'WindowsCodexNativeStartup') as native,
                              patch.object(managed,'check_codex',side_effect=probe) as checker,
                              patch('colvia.protected_tools.ProtectedTools') as provision):
                            native.return_value.hold_home.side_effect=lambda _:nullcontext()
                            self.assertEqual(require_submit_release(entry,plan),old_root)
                            self.assertEqual(runner.check(None,None,plan,inputs),{'exit':0})
                            provision.assert_called_once_with(entry,'codex',pseudonym,slot_override=old_root)
                            native.return_value.hold_runtime.assert_not_called()
                            checker.reset_mock()
                            provision.reset_mock()
                            state['recovery']=None
                            with self.assertRaises(RecordError):
                                runner.check(None,None,plan,inputs)
                            state['recovery']=previous
                            entry.home.slots.verify.side_effect=FileNotFoundError(old_root)
                            with self.assertRaises((RecordError,FileNotFoundError)):
                                runner.check(None,None,plan,inputs)
                            entry.home.slots.verify.side_effect=None
                            manifests[old_root/'manifest.json']=b'changed'
                            with self.assertRaises(RecordError):
                                runner.check(None,None,plan,inputs)
                            manifests[old_root/'manifest.json']=old_raw
                            old_slot.sequence=2
                            with self.assertRaises(RecordError):
                                runner.check(None,None,plan,inputs)
                            old_slot.sequence=1
                            plan['tools']['checker']['path']=str(active_root/BUNDLED_NODE_PATH)
                            with self.assertRaises(RecordError):
                                runner.check(None,None,plan,inputs)
                            plan['tools']['checker']['path']=str(old_root/BUNDLED_NODE_PATH)
                            for row in rows:
                                changed=deepcopy(rows)
                                next(row_ for row_ in changed if row_['path']==row['path'])['sha256']='0'*64
                                changed_raw=canonical_bytes({'sequence':2,'inventory':changed})
                                changed_active=dict(active,manifest_sha256=sha256(changed_raw).hexdigest())
                                state['selected']=changed_active
                                entry.pointer=changed_active
                                entry.lease.verified=NS(**changed_active,release='0.7.0',sequence=2)
                                manifests[active_root/'manifest.json']=changed_raw
                                with self.assertRaises(RecordError):
                                    runner.check(None,None,plan,inputs)
                            checker.assert_not_called()
                            provision.assert_not_called()

    def test_sealed_checker_pins_two_tools_and_reuses_existing_check(self):
        for arch in ('x64','arm64'):
            for pseudonym in (False,True):
                with self.subTest(arch=arch,pseudonym=pseudonym):
                    _,_,pins,_,_,chain,_,inputs,_,_ = fixture(arch,pseudonym)
                    plan = chain['plan'].payload
                    binding = sealed.RecordedCodexCheckBinding(MANIFEST,pins['checker'],pins['mxc'],str(ROOT/'codex-home'))
                    expected = {role:plan['tools'][role] for role in ('checker','mxc')}
                    def run(checker,_sealed,_scratch,payload,bodies):
                        self.assertEqual(payload['tools'],expected)
                        self.assertEqual(bodies,inputs)
                        self.assertEqual(checker.inspect_tools(payload['tools']),expected)
                        return {'exit':0}
                    with (patch.object(sealed.ScopedRunner,'architecture',return_value=arch),
                          patch.object(sealed.ScopedRunner,'_require_tool_runtime') as native,
                          patch.object(sealed.ScopedRunner,'_pinned_tool_paths',return_value=expected) as pin,
                          patch.object(sealed.ScopedRunner,'check',autospec=True,side_effect=run),
                          patch.object(sealed,'build',side_effect=AssertionError('retired Codex lookup'))):
                        result = sealed.check_codex(None,ROOT/'work'/'sealed',ROOT/'work'/'scratch',plan,inputs,
                                                   qualify=lambda *_:nullcontext(binding))
                        self.assertEqual(result,{'exit':0})
                        native.assert_called_once_with(expected,roles=('mxc','checker'))
                        pin.assert_called_once_with(expected)
                        broken = dict(plan,tools=dict(plan['tools'],mxc=dict(expected['mxc'],sha256='0'*64)))
                        with self.assertRaises(RecordError):
                            sealed.check_codex(None,ROOT/'work'/'sealed',ROOT/'work'/'scratch',broken,inputs,
                                               qualify=lambda *_:nullcontext(binding))

    def test_new_start_binds_selected_identity_and_legacy_remains_exact(self):
        for arch in ('x64','arm64'):
            key,_,_,_,_,chain,_,*_=fixture(arch,False)
            start,plan=chain['start'],chain['plan']
            actual = start.payload['execution_agent']
            tools = dict(plan.payload['tools'],agent=actual)
            runtime = CodexBuild(arch,'0.176.0',WINDOWS_TARGETS[arch],
                                 (('bin/codex.exe',3,actual['sha256']),))
            service = NS(get=lambda _: (start,chain))
            args = dict(inspection_manifest_sha256=MANIFEST,verified_runtime=runtime,
                        architecture=arch,allow_revision=True,execution_tools=tools)
            self.assertEqual(_approved_reservation(service,'synthetic',start.ref.sha256,**args)[0],start)
            with self.assertRaises(RecordError):
                _approved_reservation(service,'synthetic',start.ref.sha256,
                                      **dict(args,execution_tools=plan.payload['tools']))
            for role in ('checker', 'mxc'):
                wrong = dict(tools, **{role: dict(tools[role], identity=[9])})
                with self.assertRaises(RecordError):
                    _approved_reservation(service,'synthetic',start.ref.sha256,**dict(args,execution_tools=wrong))
            with self.assertRaises(RecordError):
                _approved_reservation(service,'synthetic',start.ref.sha256,**dict(args,verified_runtime=None))

            key,profile,pins,entry,service,chain,*_=fixture(arch,False,advanced=False)
            self.assertIs(recorded.verify_closed_session(entry,service,chain,key=key,profile=profile,pins=pins),
                          chain['session'].payload['session'])

    def test_old_plan_only_keeps_exact_agent_and_new_plan_requires_selected_start(self):
        for arch in ('x64','arm64'):
            for pseudonym in (False,True):
                with self.subTest(arch=arch,pseudonym=pseudonym):
                    key,profile,pins,entry,service,chain,*_=fixture(arch,pseudonym,advanced=False)
                    plan,approval,current=chain['plan'],chain['approval'],chain['session']
                    original=plan.payload['tools']['agent']
                    unchanged=item('start',3,'a',{'execution_agent':deepcopy(original)},previous=approval)
                    same=deepcopy(current.payload['session'])
                    same['codex_execution']={'admission':deepcopy(plan.payload['admission']),'agent':deepcopy(original)}
                    done=item('session',1,'b',{'session':same},previous=unchanged)
                    new_chain=dict(chain,start=unchanged,session=done)
                    self.assertIs(recorded.verify_closed_session(entry,service,new_chain,key=key,profile=profile,pins=pins),same)
                    service.get=lambda _: (unchanged,new_chain)
                    runtime=CodexBuild(arch,'0.175.0',WINDOWS_TARGETS[arch],(('bin/codex.exe',3,original['sha256']),))
                    self.assertEqual(_approved_reservation(service,'synthetic',unchanged.ref.sha256,
                        architecture=arch,inspection_manifest_sha256=MANIFEST,verified_runtime=runtime,
                        execution_tools=plan.payload['tools'])[0],unchanged)

                    replacement=agent('0.176.0','c'*64)
                    same['codex_execution']['agent']=deepcopy(replacement)
                    unchanged.payload['execution_agent']=deepcopy(replacement)
                    same['codex_launch'].update(path=replacement['path'],sha256=replacement['sha256'],version='0.176.0')
                    same['agent_version']='0.176.0'
                    with self.assertRaises(RecordError):
                        recorded.verify_closed_session(entry,service,new_chain,key=key,profile=profile,pins=pins)
                    upgraded=CodexBuild(arch,'0.176.0',WINDOWS_TARGETS[arch],
                                        (('bin/codex.exe',3,replacement['sha256']),))
                    with self.assertRaises(RecordError):
                        _approved_reservation(service,'synthetic',unchanged.ref.sha256,
                            architecture=arch,inspection_manifest_sha256=MANIFEST,verified_runtime=upgraded,
                            execution_tools=dict(plan.payload['tools'],agent=replacement))

                    plan.payload['agent_selection']='installed'
                    with self.assertRaises(RecordError):
                        recorded.verify_closed_session(entry,service,chain,key=key,profile=profile,pins=pins)
                    service.get=lambda _: (chain['start'],chain)
                    with self.assertRaises(RecordError):
                        _approved_reservation(service,'synthetic',chain['start'].ref.sha256,
                            architecture=arch,inspection_manifest_sha256=MANIFEST,verified_runtime=runtime,
                            execution_tools=plan.payload['tools'])

    def test_explicit_fixed_plan_accepts_only_its_closed_original_launch(self):
        for arch in ('x64','arm64'):
            for pseudonym in (False,True):
                with self.subTest(arch=arch,pseudonym=pseudonym):
                    key,profile,pins,entry,service,chain,*_=fixture(arch,pseudonym,advanced=False)
                    plan,approval,start=chain['plan'],chain['approval'],chain['start']
                    plan.payload['fixed_agent']=True
                    original=plan.payload['tools']['agent']
                    runtime=CodexBuild(arch,'0.175.0',WINDOWS_TARGETS[arch],(('bin/codex.exe',3,original['sha256']),))
                    service.get=lambda _: (start,chain)
                    self.assertEqual(_approved_reservation(service,'synthetic',start.ref.sha256,
                        architecture=arch,inspection_manifest_sha256=MANIFEST,verified_runtime=runtime)[0],start)
                    session=chain['session'].payload['session']
                    self.assertIs(recorded.verify_closed_session(entry,service,chain,key=key,profile=profile,pins=pins),session)
                    forged=item('start',3,'a',{'execution_agent':deepcopy(original)},previous=approval)
                    reported=deepcopy(session)
                    reported['codex_execution']={'admission':deepcopy(plan.payload['admission']),'agent':deepcopy(original)}
                    done=item('session',1,'b',{'session':reported},previous=forged)
                    new_chain=dict(chain,start=forged,session=done)
                    service.get=lambda _: (forged,new_chain)
                    with self.assertRaises(RecordError):
                        _approved_reservation(service,'synthetic',forged.ref.sha256,
                            architecture=arch,inspection_manifest_sha256=MANIFEST,verified_runtime=runtime,
                            execution_tools=plan.payload['tools'])
                    with self.assertRaises(RecordError):
                        recorded.verify_closed_session(entry,service,new_chain,key=key,profile=profile,pins=pins)

    def test_revision_requires_preceding_verified_version(self):
        for arch in ('x64','arm64'):
            for pseudonym in (False,True):
                with self.subTest(arch=arch,pseudonym=pseudonym):
                    key,profile,pins,entry,service,chain,_,_,_,_=fixture(arch,pseudonym)
                    plan,approval,first_start,first_done=(chain[name] for name in ('plan','approval','start','session'))
                    first_submission=item('submission',4,'5',{},previous=first_done)
                    revision=item('revision',1,'6',{'number':2},approval=approval,previous=first_submission)
                    service.revision_predecessor=lambda *_: (first_submission,None)
                    service.obj=lambda ref: first_done if ref==first_done.ref else first_start
                    for version,accepted in (('0.177.0',True),('0.175.0',False)):
                        actual=agent(version,'a'*64)
                        start=item('start',4,'7',{'execution_agent':actual},previous=revision)
                        session=deepcopy(first_done.payload['session'])
                        session['codex_execution']['agent']=deepcopy(actual)
                        session['codex_launch'].update(path=actual['path'],sha256=actual['sha256'],version=version)
                        session['agent_version']=version
                        done=item('session',1,'8',{'session':session},previous=start)
                        updated=dict(chain,revision=revision,start=start,session=done)
                        service.get=lambda _: (start,updated)
                        runtime=CodexBuild(arch,version,WINDOWS_TARGETS[arch],
                                           (('bin/codex.exe',3,actual['sha256']),))
                        options=dict(inspection_manifest_sha256=MANIFEST,verified_runtime=runtime,
                                     architecture=arch,allow_revision=True,
                                     execution_tools=dict(plan.payload['tools'],agent=actual))
                        if accepted:
                            self.assertEqual(_approved_reservation(service,'synthetic',start.ref.sha256,**options)[0],start)
                            self.assertIs(recorded.verify_closed_session(entry,service,updated,key=key,
                                                                         profile=profile,pins=pins),session)
                        else:
                            with self.assertRaises(RecordError):
                                _approved_reservation(service,'synthetic',start.ref.sha256,**options)
                            with self.assertRaises(RecordError):
                                recorded.verify_closed_session(entry,service,updated,key=key,profile=profile,pins=pins)

    def test_independent_recorded_review_reconstructs_exact_output(self):
        for arch in ('x64','arm64'):
            for pseudonym in (False,True):
                key,profile,pins,entry,service,chain,_,inputs,fixed,target=fixture(arch,pseudonym)
                output=canonical_bytes({'stdout':'sealed','stderr':''})
                ref_output=NS(ref=NS(sha256='0'*64))
                result=NS(ref=NS(sha256='1'*64))
                submission=item('submission',4,'5',{'check':{'exit':0,'output':sha256(output).hexdigest(),
                                                             'input':sealed.sealed_input_digest(inputs)}},
                                previous=chain['session'],output=ref_output)
                chain['submission']=submission
                service.reviewed_refs=lambda *_: {target:result.ref}
                service.projection_bytes=lambda _: {target:b'prior'}
                service.raw=lambda ref: inputs[target] if ref==result.ref else output
                service.input_bytes=lambda _: fixed
                recorded.verify_recorded_review(entry,service,chain,key=key,profile=profile,pins=pins)
                submission.payload['check']['input']='0'*64
                with self.assertRaises(RecordError):
                    recorded.verify_recorded_review(entry,service,chain,key=key,profile=profile,pins=pins)
