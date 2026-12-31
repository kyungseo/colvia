"""Mac in-place pseudonym tool approvals survive renumbering of the same APFS volume."""
from contextlib import closing, contextmanager, ExitStack, nullcontext
from dataclasses import asdict
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from colvia import managed_scoped_git, protected_tools, release_protected_tools
from colvia.binding import DARWIN_VOLUME
from colvia.codec import RecordError, canonical_bytes
from colvia.platforms import darwin_pptx_in_place as inplace, darwin_pptx_sealed as sealed
from colvia.platforms.darwin_scoped_git import DarwinScopedRunner, inspect_darwin_tool, mac_agent_binding
from colvia.platforms.posix import stamp
from colvia.scoped_git import ScopedGitWork
from test_darwin_remount import another_volume, remount

PROFILE='colvia-mac-claude-pptx'
IMAGE=b'\xcf\xfa\xed\xfe\x0c\x00\x00\x01'+b'Colvia synthetic image'


@contextmanager
def tool_remount(tools, delta):
    # A retained live SQLite handle cannot survive a simulated OS restart.
    # Change only the actual executable observations in this Work fixture.
    identities={(info.st_dev,info.st_ino) for info in
                (Path(tool['path']).stat() for tool in tools.values())}

    def moved(fn):
        def wrapper(*args, **kwargs):
            info=fn(*args,**kwargs)
            if (info.st_dev,info.st_ino) not in identities:
                return info
            fields,extra=info.__reduce__()[1]
            return os.stat_result(fields[:2]+(info.st_dev+delta,)+fields[3:],extra)
        return wrapper

    with ExitStack() as stack:
        for name in ('stat','lstat','fstat'):
            stack.enter_context(patch.object(os,name,moved(getattr(os,name))))
        yield


class ToolFixture:
    def __init__(self, stack, *, native_node=None):
        self.stack=stack
        self.home=Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.versions=self.home/'.local/share/claude/versions'
        self.versions.mkdir(parents=True)
        self.selected=self.home/'.local/bin/claude'
        self.selected.parent.mkdir(parents=True)
        self.agent=self.install('2.1.350')
        self.node=Path(native_node) if native_node else self.image(self.home/'node', b' checker')
        self.sandbox=Path(sealed.SANDBOX)
        self.signatures=[]
        self.native_node=native_node is not None
        self.original_sign=protected_tools._mac_sign
        stack.enter_context(patch.object(Path,'home',classmethod(lambda _:self.home)))
        stack.enter_context(patch.object(inplace,'run',self.version_probe))
        stack.enter_context(patch.object(inplace,'_catalog_process',
            return_value=SimpleNamespace(code=0,stdout=b'[{"id":"future@builtin"}]')))
        stack.enter_context(patch.object(protected_tools,'_mac_sign',self.sign))
        stack.enter_context(patch.object(sealed,'_mac_sign',self.sign))
        if not self.native_node:
            pin=sha256(self.node.read_bytes()).hexdigest()
            stack.enter_context(patch.object(inplace,'MAC_PPTX_INSTALLED_NODE',pin))
            stack.enter_context(patch.object(release_protected_tools,'MAC_PPTX_INSTALLED_NODE',pin))
        self.real_catalog=protected_tools.ProtectedTools._release_catalog
        self.catalog=stack.enter_context(patch.object(protected_tools.ProtectedTools,'_release_catalog',return_value=self.home))
        self.entry=SimpleNamespace(home=SimpleNamespace(root=self.home,files=Mock(),os_name='macos',architecture='arm64'),
                                   lease=SimpleNamespace(check=Mock()),pointer={'manifest_sha256':'e'*64})
        self.scope=managed_scoped_git.admission_scope(self.entry,('macos','arm64','claude-code'),PROFILE)

    def submit_slots(self):
        from colvia.platforms.posix import snapshot, ObservationBudget
        from colvia.storage.files import PosixFiles
        from colvia.updates.lease import RuntimeLease
        from colvia.updates.slots import RuntimeSlots

        files=PosixFiles()
        slots=RuntimeSlots.create(self.home/'runtime',os_name='macos',architecture='arm64',files=files)
        node=release_protected_tools.MAC_PPTX_NODE_PATH
        catalog=release_protected_tools.INVENTORY_PATH
        policy='lib/colvia/platforms/darwin_pptx_sealed.py'
        body=self.node.read_bytes()
        recipe={node:body,catalog:canonical_bytes(release_protected_tools.release_inventory('macos','arm64')),
                policy:Path(sealed.__file__).read_bytes()}
        def slot(name,sequence,*,changed=False):
            root=slots.root/'slots'/name
            root.mkdir(mode=0o700)
            for filename,raw in recipe.items():
                target=root/filename
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(raw+b'\n# changed policy' if changed and filename==policy else raw)
            (root/node).chmod(0o700)
            for filename in ('python','manager.py','product.py'):
                (root/filename).write_bytes((name+filename).encode())
            (root/'python').chmod(0o700)
            inventory=list(snapshot(root,ObservationBudget(100,1000000)).entries)
            manifest=canonical_bytes(dict(version=1,release='0.7.0',sequence=sequence,os='macos',
                architecture='arm64',python_version='3.14.7',sqlite_version='3.54.0',
                python='python',manager='manager.py',product='product.py',
                read_capabilities=['foundation-v1'],write_capabilities=['foundation-v1'],
                features=['ordinary'],inventory=inventory))
            (root/'manifest.json').write_bytes(manifest)
            return dict(slot=name,manifest_sha256=sha256(manifest).hexdigest())
        old,bad,good,later=(slot('old',1),slot('bad',2,changed=True),slot('good',3),slot('later',4))
        slots.initialize(old)
        self.node=slots.root/'slots'/old['slot']/node
        self.entry.home.slots=slots
        self.entry.home.files=files
        self.entry.pointer=old
        self.entry.lease=RuntimeLease(slots,expected_pointer=old)
        self.scope=managed_scoped_git.admission_scope(self.entry,('macos','arm64','claude-code'),PROFILE)
        self.stack.enter_context(patch.object(protected_tools.ProtectedTools,'_release_catalog',self.real_catalog))

        def activate(pointer, *, recovery=False):
            slots.activate(pointer,expected_selection=slots.selection()[0],
                           read_requirements=['foundation-v1'],recovery=recovery)
            self.entry.pointer=pointer
            self.entry.lease=RuntimeLease(slots,expected_pointer=pointer)

        return slots,old,bad,good,later,activate

    def image(self,path,suffix=b' agent'):
        path.write_bytes(IMAGE+suffix)
        path.chmod(0o700)
        return path

    def install(self,version, *, bundle=False):
        if bundle:
            path=self.versions/'bundles'/(version+'@ab.cd')/'claude.app/Contents/MacOS/claude'
            path.parent.mkdir(parents=True)
            self.image(path)
            actual=self.versions/version
            actual.symlink_to(path)
        else:
            actual=path=self.image(self.versions/version)
        if self.selected.is_symlink():
            self.selected.unlink()
        self.selected.symlink_to(actual)
        return path

    def version_probe(self,argv,**kwargs):
        if '--version' in argv:
            path=Path(argv[-2])
            version,_=inplace._installed_claude_layout(self.home,path)
            return SimpleNamespace(returncode=0,stdout=(version+' (Claude Code)\n').encode())
        if argv[0]=='/usr/bin/codesign' and '--verbose=4' in argv:
            return SimpleNamespace(returncode=0,stderr=b'CDHash='+b'a'*40+b'\n')
        raise AssertionError('Unexpected subprocess')

    def sign(self,path,requirement):
        self.signatures.append((str(path),requirement))
        if self.native_node and Path(path) in (self.node,self.sandbox):
            self.original_sign(path,requirement)

    def tools(self):
        return {role:inspect_darwin_tool(str(path),role=role)
                for role,path in (('agent',self.agent),('checker',self.node),('mxc',self.sandbox))}

    def legacy(self,tools):
        return {role:dict(tool,identity=asdict(stamp('',Path(tool['path']).stat()))) for role,tool in tools.items()}

    def admit(self,tools):
        return managed_scoped_git.active_admission(self.entry,'claude-code',tools,pseudonym=True)

    def runner(self):
        @contextmanager
        def gate(entry,provider,tools,*,approved):
            if self.admit(tools)!=approved:
                raise RecordError('fixture-admission-changed')
            yield approved
            if self.admit(tools)!=approved:
                raise RecordError('fixture-admission-changed')
        return DarwinScopedRunner(entry=self.entry,files=self.entry.home.files,provider='claude-code',
                                   gate=gate,port=SimpleNamespace(inspect=lambda tools:sealed.inspect_apple_sandbox(tools['mxc'])),
                                   approved_scope=self.scope)

    def accepted(self,test,approved):
        test.assertEqual(inplace.verify_tools(approved),'2.1.350')
        test.assertEqual(self.runner().inspect_tools(approved),approved)
        test.assertEqual(self.admit(approved),self.scope)


@unittest.skipUnless(sys.platform=='darwin','Darwin APFS only')
class MacPseudonymToolRemountTests(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack()
        self.addCleanup(self.stack.close)
        self.f=ToolFixture(self.stack)
        self.tools=self.f.tools()

    def test_renumbered_volume_accepts_the_same_tools_through_product_checks(self):
        self.f.accepted(self,self.tools)
        raw=canonical_bytes(self.tools)
        prior=self.f.agent.stat()
        with remount():
            self.assertNotEqual(prior.st_dev,self.f.agent.stat().st_dev)
            self.assertEqual(inplace.verify_tools(self.tools),'2.1.350')
            self.assertEqual(self.f.runner().inspect_tools(self.tools),self.tools)
            plan=SimpleNamespace(payload={'admission':self.f.scope,'tools':self.tools})
            service=SimpleNamespace(admit=self.f.admit)
            ScopedGitWork.require_managed_admission(service,plan)
        self.assertEqual(canonical_bytes(self.tools),raw)
        self.assertTrue(self.tools['agent']['identity']['volume'].startswith(DARWIN_VOLUME))
        self.assertTrue(self.tools['agent']['identity']['file_id'].startswith(str(prior.st_ino)+':'))

    def test_legacy_requires_exact_current_device_and_file_stamp(self):
        old=self.f.legacy(self.tools)
        saved=canonical_bytes(old)
        self.f.accepted(self,old)
        with remount():
            with self.assertRaisesRegex(RecordError,inplace.ERROR):
                inplace.verify_tools(old)
            with self.assertRaisesRegex(RecordError,'scoped-git-tool-changed'):
                self.f.runner().inspect_tools(old)
        self.assertEqual(canonical_bytes(old),saved)

    def test_wrong_durable_volume_and_changed_node_pin_are_refused(self):
        with another_volume():
            with self.assertRaises(RecordError):
                inplace.verify_tools(self.tools)
            with self.assertRaises(RecordError):
                self.f.runner().inspect_tools(self.tools)
        from colvia.platforms.darwin_location import persistent_identity
        def different_birth(fd,info):
            volume,file_id=persistent_identity(fd,info)
            inode,seconds,nanos=file_id.split(':')
            return volume,f'{inode}:{int(seconds)+1}:{nanos}'
        with patch('colvia.platforms.darwin_location.persistent_identity',side_effect=different_birth):
            with self.assertRaises(RecordError):
                inplace.verify_tools(self.tools)
            with self.assertRaises(RecordError):
                self.f.runner().inspect_tools(self.tools)
        tampered=json.loads(canonical_bytes(self.tools))
        tampered['checker']['sha256']='1'*64
        with self.assertRaisesRegex(RecordError,inplace.ERROR):
            inplace.verify_tools(tampered)

    def test_bytes_and_same_bytes_replacement_are_refused(self):
        prior=self.f.agent.read_bytes()
        clone=self.f.agent.with_name('replacement')
        clone.write_bytes(prior)
        clone.chmod(0o700)
        status=self.f.agent.stat()
        os.utime(clone,ns=(status.st_atime_ns,status.st_mtime_ns))
        clone.replace(self.f.agent)
        with self.assertRaises(RecordError):
            inplace.verify_tools(self.tools)
        with self.assertRaises(RecordError):
            self.f.runner().inspect_tools(self.tools)
        current=self.f.tools()
        self.f.agent.write_bytes(prior[:-1]+b'!')
        with self.assertRaises(RecordError):
            inplace.verify_tools(current)

    def test_unsafe_permissions_and_signature_failure_remain_refusals(self):
        self.f.agent.chmod(0o600)
        with self.assertRaises(RecordError):
            inplace.verify_tools(self.tools)
        self.f.agent.chmod(0o700)
        current=self.f.tools()
        with patch.object(protected_tools,'_mac_sign',side_effect=RecordError('protected-tool-signature-invalid')):
            with self.assertRaisesRegex(RecordError,'protected-tool-signature-invalid'):
                inplace.verify_tools(current)
        link=self.f.agent.with_name('linked')
        os.link(self.f.agent,link)
        with self.assertRaises(RecordError):
            inplace.verify_tools(current)

    def test_device_cannot_change_during_a_signature_validation(self):
        for target,error in ((self.f.agent,inplace.ERROR),(self.f.node,inplace.ERROR),
                             (self.f.sandbox,sealed.ERROR)):
            with self.subTest(role=target.name), ExitStack() as changes:
                def sign(path,requirement):
                    # Change the live device inside this single signature check.
                    if Path(path)==target:
                        changes.enter_context(remount())
                changes.enter_context(patch.object(protected_tools,'_mac_sign',side_effect=sign))
                changes.enter_context(patch.object(sealed,'_mac_sign',side_effect=sign))
                with self.assertRaisesRegex(RecordError,error):
                    inplace.verify_tools(self.tools)

    def test_recorded_goal_text_matches_r150_initial_and_revision(self):
        from colvia.platforms.darwin_scoped_goal import approved_work_goal_v1
        from colvia.platforms.darwin_claude_pptx import approved_pseudonym_goal_v1
        for revision,statement,expected in (
            (None,None,'df57df4b5c3601ef727710dfb2a2d3e6b7ca3e988ca5be598bee402a737e801b'),
            ('c'*64,'정확한 개정 조건\nCompare deadlines.',
             'ebc7fd11362994ec45d2d15d44fe8f2ffbab6439bc17f0c935cc702c54c92963')):
            base=approved_work_goal_v1('a'*64,'b'*64,revision,'합성 RFP 요구사항',statement)
            bound=approved_pseudonym_goal_v1(base,'requirements.md',result_limit=524288)
            self.assertEqual(bound.digest(),expected)

    def test_pseudonym_work_reopens_through_recorded_accept_after_update_and_removal(self):
        self.recorded_acceptance('tracked')

    def test_new_pseudonym_target_uses_recorded_acceptance(self):
        self.recorded_acceptance('new')

    def test_untracked_pseudonym_target_uses_recorded_acceptance(self):
        self.recorded_acceptance('untracked')

    def test_recorded_accept_rejects_changed_project_preimage(self):
        self.recorded_acceptance('tracked',changed_preimage=True)

    def test_builtin_probe_checks_readability_without_changing_project_probe(self):
        legacy='fs.readFileSync(target).length > 0'
        check='Buffer.isBuffer(fs.readFileSync(target))'
        self.assertEqual(sealed._WRAPPER.count(legacy),1)
        self.assertNotIn(check,sealed._WRAPPER)
        self.assertNotIn(legacy,sealed._BUILTIN_WRAPPER)
        self.assertEqual(sealed._BUILTIN_WRAPPER.count(check),1)
        for value in (sealed.CHECK_FILE,sealed.CHECK_SHA256):
            self.assertEqual(sealed._BUILTIN_WRAPPER.count(value),1)

    def test_builtin_pseudonym_new_target_survives_update_and_recovery(self):
        self.recorded_acceptance('new',builtin=True)

    def test_builtin_pseudonym_tracked_target_survives_update_and_recovery(self):
        self.recorded_acceptance('tracked',builtin=True)

    def test_updated_agent_submission_and_revision_survive_missing_previous_image(self):
        self.recorded_acceptance('tracked',builtin=True,continuity=True)

    def test_r170_closed_session_submits_after_original_cli_is_removed(self):
        self.recorded_acceptance('tracked',continuity=True,legacy_first=True)

    def test_r170_plan_can_start_with_exact_original_image_only(self):
        self.recorded_acceptance('tracked',continuity=True,legacy_first=True,same_legacy_image=True)

    def test_explicit_fixed_installed_agent_cannot_reselect(self):
        self.recorded_acceptance('tracked',continuity=True,fixed=True)

    def test_fixed_closed_submission_uses_verified_recovery_after_agent_removal(self):
        self.recorded_acceptance('tracked',continuity=True,fixed=True,fixed_closed=True,cross_release=True)

    def test_cross_release_legacy_closed_submission_uses_verified_recovery_slot(self):
        self.recorded_acceptance('tracked',continuity=True,legacy_first=True,cross_release=True)

    def test_cross_release_new_closed_submission_uses_verified_recovery_slot(self):
        self.recorded_acceptance('tracked',builtin=True,continuity=True,cross_release=True)

    def test_current_agent_version_and_prelaunch_replacement_guards(self):
        runner=self.f.runner()
        @contextmanager
        def foundation_gate(entry,provider,tools,*,approved):
            inplace.verify_foundation(tools)
            yield approved
            inplace.verify_foundation(tools)
        runner.gate=foundation_gate
        updated=self.f.install('2.1.352',bundle=True)
        selected=runner.inspect_start_tools(self.tools)
        self.assertEqual(selected['agent']['path'],str(updated))
        self.assertEqual(selected['checker'],self.tools['checker'])
        self.assertEqual(selected['mxc'],self.tools['mxc'])
        self.f.install('2.1.351')
        prior={'mac_agent':selected['agent'],'launch_sha256':'a'*64,'approved_goal_sha256':'b'*64,
               'closure_sha256':'c'*64}
        prior['mac_agent_binding_sha256']=mac_agent_binding(prior)
        with self.assertRaisesRegex(RecordError,'scoped-git-agent-launch-unproven'):
            runner.inspect_start_tools(self.tools,previous_session=dict(prior,mac_agent_binding_sha256='f'*64))
        with self.assertRaisesRegex(RecordError,'scoped-git-mac-claude-version-unsupported'):
            runner.inspect_start_tools(self.tools,previous_session=prior)
        self.f.install('2.1.349')
        with self.assertRaisesRegex(RecordError,'scoped-git-mac-claude-version-unsupported'):
            runner.inspect_start_tools(self.tools)
        self.f.selected.unlink()
        with self.assertRaisesRegex(RecordError,inplace.CLAUDE_MISSING):
            runner.inspect_start_tools(self.tools)
        self.f.install('2.1.353')
        with patch.object(protected_tools,'_mac_sign',side_effect=RecordError('signature-invalid')):
            with self.assertRaisesRegex(RecordError,'signature-invalid'):
                runner.inspect_start_tools(self.tools)
        # The already selected 352 image is unchanged; the 353 selection is
        # not accepted as an implicit replacement after the reservation.
        refused=runner._start(self.f.home,{'tools':self.tools},run_tools=selected)
        self.assertEqual(refused['child'],'not-launched')
        self.assertFalse(refused['protected'])
        self.assertEqual(refused['first_failure'],inplace.ERROR)
        changed=runner.inspect_start_tools(self.tools)
        image=Path(changed['agent']['path'])
        image.write_bytes(image.read_bytes()+b' replaced')
        refused=runner._start(self.f.home,{'tools':self.tools},run_tools=changed)
        self.assertEqual(refused['child'],'not-launched')
        self.assertFalse(refused['protected'])
        self.assertEqual(refused['first_failure'],'scoped-git-tool-changed')

    def test_agent_sign_in_pause_before_start_keeps_the_same_approval(self):
        self.recorded_acceptance('new', builtin=True, sign_in_pause=True)

    def test_separate_approval_after_login_refusal_preserves_the_reserved_work(self):
        self.recorded_acceptance('new', builtin=True, login_refused=True)

    def test_same_tracked_file_requires_a_fresh_approval_after_login_refusal(self):
        self.recorded_acceptance('tracked', builtin=True, login_refused=True)

    def recorded_acceptance(self, mode, *, changed_preimage=False, builtin=False, login_refused=False,
                            continuity=False, legacy_first=False, fixed=False, cross_release=False,
                            same_legacy_image=False, fixed_closed=False, sign_in_pause=False):
        from colvia.platforms.darwin_claude_pptx_backend import HostTools
        from functools import partial
        from colvia import recorded_review
        from colvia.effects import PENDING
        from colvia.execution import schema
        from colvia.managed_mac_scoped import require_start_reservation
        from colvia.platforms.darwin_claude_pptx import PptxPort
        from colvia.platforms.darwin_scoped_git import (
            _REQUIRED_TARGET_PROBES, CLAUDE_SDK_SERVER, claude_builtin_tools)
        from colvia.platforms.darwin_scoped_goal import BoundGoal
        from colvia.platforms.darwin_scoped_native import SealedInvocation, directory_pin
        from colvia.pseudonym_intake import request_copy, commitment_for
        from colvia.pseudonym_builtin_check import CHECK_BYTES, CHECK_ENV, CHECK_FILE
        from colvia.platforms.darwin_pptx_sealed import BUILTIN_POLICY
        from colvia.pseudonym_owner_review import start_after_owner_review
        from colvia.pseudonym_review_session import review_new_copy, review_existing_copy
        from test_scoped_git_candidate import ScopedGitTests

        if cross_release:
            slots,old_slot,bad_slot,good_slot,later_slot,activate=self.f.submit_slots()
            self.tools=self.f.tools()
        project=ScopedGitTests()
        project.setUp()
        self.addCleanup(project.tearDown)
        self.addCleanup(project.doCleanups)
        work,target='synthetic-remount','requirements.md'
        target_file=project.root/target
        original=None if mode=='new' else b'# Approved project preimage\n'
        if original is not None:
            target_file.write_bytes(original)

        def current_target():
            return target_file.read_bytes() if target_file.exists() else None

        if not builtin:
            (project.root/'check.cjs').write_bytes(b'// synthetic checker\n')
            project.command('add','check.cjs')
        if mode=='tracked':
            project.command('add',target)
        project.command('commit','--allow-empty','-qm','Synthetic pseudonym Work fixture')
        source=self.f.home/'external-rfp.txt'
        source.write_text('가상기관 겨울 제출 요구\\n연락처: fixture@example.invalid\\n')
        input_bytes=source.read_bytes()
        names={'기관 A':'가상기관 겨울'}
        calls=[]

        @contextmanager
        def owner_window():
            def ask(frame):
                action='accept' if 'accept' in dict(frame['actions']) else 'next'
                return {'action':action,'values':(),'selected':()}
            yield ask

        def local_first(*args):
            return review_new_copy(*args,window=owner_window)

        def local_repeat(driver,**kw):
            return review_existing_copy(driver,window=owner_window,**kw)

        def unavailable(*_args,**_kwargs):
            self.fail('Unapproved provider started')

        with closing(project.authority.store()) as store:
            workspace=project.work(store).workspace
            service=ScopedGitWork(store,workspace,project.authority)
            if not cross_release:
                self.f.entry.lease.verified=SimpleNamespace(release='0.7.0',
                    manifest_sha256=self.f.entry.pointer['manifest_sha256'])
            if continuity and not legacy_first and not fixed:
                service.installed_selection=lambda tools:True
            service.admit=self.f.admit
            service.tool_inspector=inspect_darwin_tool
            test=self
            launched_agents=[]

            def closure(launch, policy, image):
                evidence=dict(launch_sha256=launch,policy_sha256=policy.policy_sha256,
                              image_sha256=image,boundary_sha256=policy.boundary_sha256,
                              launcher_pid=10,pid=11,birth='Mon Jan 01 00:00:00 2024',
                              returncode=0,group_absent=True,final_scan_confirmed=True,children=[])
                return dict(evidence,evidence_sha256=schema.digest(evidence))

            class SyntheticPort(PptxPort):
                # Synthetic observations enter the real approved runner and
                # check attestation. No model, process or signature is claimed.
                def start_approved(self,launch,goal,tools):
                    prepared,path=self.backend.work,self.backend.target
                    host=HostTools(prepared,project.authority.files,path,launch.session)
                    host.begin_turn(launch.session,'synthetic-turn')
                    ids={key:prepared.grant[key] for key in ('project_id','document_id','copy_id')}
                    with test.assertRaises(RecordError):
                        host.invoke('edit_copy',ids|{'markdown':expected})
                    response=host.invoke('prepare_copy',ids)
                    test.assertEqual(response['status'],'ready')
                    test.assertIn('기관 A',response['markdown'])
                    test.assertNotIn('가상기관 겨울',response['markdown'])
                    test.assertNotIn('fixture@example.invalid',response['markdown'])
                    host.response_sent('prepare_copy',response)
                    edited=host.invoke('edit_copy',ids|{'markdown':expected})
                    proof=prepared.finish(edited['after_sha256'])
                    test.assertEqual(path.read_bytes(),expected.encode())
                    bound=BoundGoal(launch,goal).digest()
                    provider=dict(type='system',subtype='init',session_id=launch.session,
                                  cwd=str(launch.cwd),permissionMode='dontAsk',sandbox_enabled=True,
                                  mcp_servers=[{'name':CLAUDE_SDK_SERVER,'status':'connected','source':'sdk'}],
                                  plugins=[],skills=[],memory_paths=[],
                                  tools=list(set(claude_builtin_tools(launch.tools))|set(launch.tools)))
                    calls.append('start')
                    if continuity:
                        test.assertEqual(launch.argv[0],tools['agent']['path'])
                        test.assertEqual(launch.in_place_image_sha256,tools['agent']['sha256'])
                        launched_agents.append(tools['agent'])
                        # Simulate an independent updater switching the active
                        # symlink before the successful closed turn returns.
                        if not ((legacy_first and not same_legacy_image or fixed_closed) and len(launched_agents)==1):
                            next_version='2.1.352' if len(launched_agents)==1 else '2.1.353'
                            test.f.agent=test.f.install(next_version)
                    return dict(launch_sha256=launch.digest(),session=launch.session,child='closed',
                                closure=closure(bound,self.editor_policy,tools['agent']['sha256']),
                                exit=0,policy_sha256=self.editor_policy.policy_sha256,
                                probes={name:{'pass':True,'sha256':'a'*64} for name in
                                        _REQUIRED_TARGET_PROBES|{'claude_pre_goal_read'}},
                                provider=provider,provider_session_id=launch.session,
                                seatbelt_memory_sha256='b'*64,approved_goal_sha256=goal.digest(),
                                bound_launch_sha256=bound,pseudonym=proof,last_passed_step='claude-clean-exit')

                def check(self,sealed,scratch,argv,tools,inputs):
                    test.assertEqual((sealed/target).read_bytes(),expected.encode())
                    if builtin:
                        test.assertEqual(argv,(CHECK_FILE,))
                        test.assertEqual({path.name for path in sealed.iterdir()}, {target,CHECK_FILE})
                        test.assertEqual((sealed/CHECK_FILE).read_bytes(),CHECK_BYTES)
                        test.assertEqual(self.checker_policy,BUILTIN_POLICY)
                    request=SealedInvocation(directory_pin(sealed),directory_pin(scratch),argv,inputs)
                    calls.append('check')
                    return dict(input_sha256=inputs,sealed_complete=True,closed=True,network_denied=True,
                                exit=0,stdout='synthetic sealed output',stderr='',
                                closure=closure(request.digest(),self.checker_policy,tools['checker']['sha256']))

            def factory(entry, current_service, scope):
                return SyntheticPort(entry,current_service,provider=unavailable)

            if continuity:
                self.stack.enter_context(patch('colvia.managed_mac_scoped.native_port_factory',return_value=factory))

            def configure_runner(action=None):
                if continuity and action is not None:
                    updated=managed_scoped_git.managed_service(self.f.entry,project.authority,store,workspace,
                        action,work,'claude-code',service=service)
                    self.assertIs(updated,service)
                    return
                native=self.f.runner()
                native.files=project.authority.files
                native.port=SyntheticPort(self.f.entry,service,provider=unavailable)
                service.runner=native
                service.prepare_approved_start=partial(native.prepare_approved_start,
                    verify_reservation=partial(require_start_reservation,service))

            def phase_remount(delta):
                return nullcontext() if continuity else tool_remount(self.tools,delta)

            configure_runner()
            with patch.dict(recorded_review._MAC_070,checker=self.tools['checker']['sha256']):
                selected=[] if builtin else ['check.cjs']
                if login_refused:
                    from colvia.failure_guidance import MAC_CLAUDE_LOGIN_REQUIRED
                    from colvia.scoped_git_interruption import note_native_cleanup

                    old='login-refused'
                    request_copy(service,old,target,select=lambda *_:(str(source),names,True),review=local_first)
                    old_grant=commitment_for(service,old,target)
                    old_private=project.authority.root/'pseudonym-work'/old_grant
                    rejected=service.plan('plan-old',old,[target],'Synthetic pseudonym Work',selected,selected,
                        mxc=str(self.f.sandbox),agent=str(self.f.agent),checker=str(self.f.node),
                        pseudonym_grant=old_grant,automatic_agent=True)
                    service.approve('approve-old',old,rejected['receipt'],'Approve original attempt')
                    code='scoped-git-process-group-mismatch'
                    failure=RecordError(code)
                    failure._colvia_registered_reaped=True
                    failure._colvia_claude_diagnostics={'last_passed_step':'claude-provider-initialized'}
                    note_native_cleanup(failure,(MAC_CLAUDE_LOGIN_REQUIRED,'darwin-active'))
                    with patch.object(SyntheticPort,'start_approved',side_effect=failure), self.assertRaises(RecordError) as caught:
                        start_after_owner_review(service,'start-old',old,current_review=local_repeat)
                    stopped=service.failure_status(old,'start',code,error=caught.exception)
                    self.assertEqual(stopped['first_failure'],MAC_CLAUDE_LOGIN_REQUIRED)
                    self.assertIs(stopped['registered_reaped'],True)
                    self.assertEqual(stopped['execution_status'],'unknown')
                    self.assertEqual(stopped['new_review'],'none')
                    self.assertEqual(stopped['work_state'],'start')
                    self.assertEqual(stopped['stage'],'start')
                    self.assertIsNone(stopped['previous_review'])
                    self.assertEqual(stopped['work_copy'],'unknown')
                    self.assertEqual(stopped['pseudonym']['copy'],'unknown')
                    self.assertEqual(stopped['project_application'],'check-required')
                    from colvia.presentation import protected_interruption_message
                    with patch('colvia.ui_language.ui_language',return_value='ko'):
                        self.assertIn('같은 일을 새 Work로',protected_interruption_message(stopped))
                        self.assertIn('같은 일을 새 Work로',protected_interruption_message(service.view(old)['interruption']))
                    self.assertEqual(current_target(),original)
                    self.assertEqual(calls,[])
                    old_ref=service.get(old)[0].ref
                    old_names=(old_private/'names.json').read_bytes()
                    with self.assertRaisesRegex(RecordError,'scoped-git-start-already-reserved'):
                        service.start('repeat-old',old)
                    configure_runner()
                result=request_copy(service,work,target,select=lambda *_:(str(source),names,True),review=local_first)
                self.assertEqual(result['status'],'approved')
                grant=commitment_for(service,work,target)
                private=project.authority.root/'pseudonym-work'/grant
                approved_names=(private/'names.json').read_bytes()
                if login_refused:
                    self.assertNotEqual(old_grant,grant)
                planned=service.plan('plan',work,[target],'Synthetic pseudonym Work',selected,selected,
                                     mxc=str(self.f.sandbox),agent=str(self.f.agent),checker=str(self.f.node),
                                     pseudonym_grant=grant,automatic_agent=not fixed)
                plan=service.get(work)[1]['plan'].payload
                if fixed:
                    self.assertIs(plan['fixed_agent'],True)
                if continuity and not legacy_first and not fixed:
                    self.assertEqual(plan['agent_selection'],'installed')
                else:
                    self.assertNotIn('agent_selection',plan)
                if builtin:
                    self.assertEqual(plan['inputs'],{})
                    self.assertEqual(plan['argv'],[CHECK_FILE])
                    self.assertEqual(plan['check_environment'],CHECK_ENV)
                    self.assertFalse((project.root/CHECK_FILE).exists())
                    self.assertFalse((project.root/'check.cjs').exists())
                saved=canonical_bytes(plan)
                expected='# 기관 A 요구사항\\n연락처 〔가림〕\\n'
                with phase_remount(101):
                    self.assertEqual(service.approve('approve',work,planned['receipt'],'Approved')['state'],'approval')
                if sign_in_pause:
                    # The agent did not start Colvia after an inconclusive check.
                    # Reopen the same approval after the person signs in.
                    pending=service.view(work)
                    self.assertEqual(pending['state'],'approval')
                    check=pending['sign_in_check']
                    self.assertEqual(len(check['approval_id']),64)
                    self.assertEqual(check['subscription_requests'],1)
                    configure_runner()
                    self.assertEqual(service.view(work)['sign_in_check'],check)
                    self.assertEqual(canonical_bytes(service.get(work)[1]['plan'].payload),saved)
                    self.assertEqual((private/'names.json').read_bytes(),approved_names)
                    self.assertEqual(current_target(),original)
                    self.assertEqual(calls,[])
                if fixed and not fixed_closed:
                    self.f.agent=self.f.install('2.1.351')
                    with self.assertRaisesRegex(RecordError,inplace.ERROR):
                        configure_runner('start')
                    self.assertEqual(service.get(work)[0].ref.kind,'scoped-git.approval')
                    self.assertEqual(current_target(),original)
                    self.assertEqual(calls,[])
                    return
                if continuity and not legacy_first and not fixed_closed:
                    self.f.agent=self.f.install('2.1.351')
                    self.f.agent.write_bytes(self.f.agent.read_bytes()+b' new CLI')
                configure_runner(None if legacy_first and not same_legacy_image else 'start')
                with phase_remount(102):
                    self.assertEqual(start_after_owner_review(service,'start1',work,current_review=local_repeat)['state'],'session')
                if sign_in_pause:
                    self.assertNotIn('sign_in_check',service.view(work))
                if continuity:
                    _,first_session=service.get(work)
                    old_start=legacy_first and not same_legacy_image or fixed_closed
                    self.assertEqual(first_session['start'].ref.version,1 if old_start else 3)
                    if old_start:
                        self.assertNotIn('execution_agent',first_session['start'].payload)
                        self.assertNotIn('mac_agent',first_session['session'].payload['session'])
                        if fixed_closed:
                            self.f.selected.unlink()
                        else:
                            self.f.agent=self.f.install('2.1.352')
                    else:
                        self.assertEqual(first_session['start'].payload['execution_agent'],launched_agents[0])
                        self.assertEqual(first_session['session'].payload['session']['mac_agent'],launched_agents[0])
                        import copy
                        from colvia.platforms.darwin_pseudonym_recorded_review import verify_closed_session
                        candidate=dict(first_session)
                        original_session=first_session['session']
                        changed=copy.deepcopy(original_session.payload)
                        for field in ('mac_agent','mac_agent_binding_sha256'):
                            changed['session'].pop(field)
                        candidate['session']=SimpleNamespace(ref=original_session.ref,payload=changed)
                        with self.assertRaises(RecordError):
                            verify_closed_session(self.f.entry,service,candidate,key=('macos','arm64','claude-code'),
                                                 profile=PROFILE,pins=recorded_review._MAC_070)
                        if self.tools['agent']['path']!=launched_agents[0]['path']:
                            Path(self.tools['agent']['path']).unlink()
                    Path(launched_agents[0]['path']).unlink()
                if cross_release:
                    from colvia.recorded_review import require_submit_release

                    # Both verified slots must have the exact same sealed
                    # policy and tool image. A bad-policy update is valid as
                    # a slot but cannot submit the prior protected Work.
                    activate(bad_slot)
                    with self.assertRaises(RecordError):
                        configure_runner('submit')
                    self.assertEqual(service.get(work)[0].ref.kind,'scoped-git.session')
                    activate(old_slot,recovery=True)
                    activate(good_slot)
                    old_root=slots.root/'slots'/old_slot['slot']
                    self.assertEqual(require_submit_release(self.f.entry,plan),old_root)
                    outside=dict(plan,tools=dict(self.tools,checker=dict(self.tools['checker'],
                        path=str(slots.root/'slots'/good_slot['slot']/release_protected_tools.MAC_PPTX_NODE_PATH))))
                    with self.assertRaises(RecordError):
                        require_submit_release(self.f.entry,outside)
                    # An authenticated manifest with missing/changed contents
                    # must not permit a previous slot to execute.
                    moved=old_root.with_name('temporarily-missing')
                    old_root.rename(moved)
                    try:
                        with self.assertRaises((RecordError,OSError)):
                            configure_runner('submit')
                    finally:
                        moved.rename(old_root)
                    manager=old_root/'manager.py'
                    original_manager=manager.read_bytes()
                    manager.write_bytes(b'tampered old slot')
                    try:
                        with self.assertRaises(RecordError):
                            configure_runner('submit')
                    finally:
                        manager.write_bytes(original_manager)
                    self.assertEqual(service.get(work)[0].ref.kind,'scoped-git.session')
                    self.assertEqual(current_target(),original)
                # No provider is needed for the successful submission.
                with patch.object(inplace,'verify_claude',side_effect=AssertionError('Provider during submit')) if continuity else nullcontext():
                    configure_runner('submit')
                    if cross_release:
                        self.assertEqual(service.runner.submit_plan_sha256,sha256(canonical_bytes(plan)).hexdigest())
                        with self.assertRaisesRegex(RecordError,'scoped-git-release-approval-changed'):
                            service.runner.inspect_start_tools(self.tools)
                        with self.assertRaisesRegex(RecordError,'scoped-git-release-approval-changed'):
                            service.runner.check(self.f.home,self.f.home,dict(plan,title='different Work'),{})
                    with phase_remount(103):
                        first=service.submit('submit1',work)
                    self.assertEqual(first['submission_version'],4)
                _,first_chain=service.get(work)
                self.assertEqual(first_chain['plan'].ref.version,6 if mode=='tracked' else 9)
                from colvia.platforms.darwin_pseudonym_recorded_review import verify_recorded_review
                verify_recorded_review(self.f.entry,service,first_chain,
                    key=('macos','arm64','claude-code'),profile=PROFILE,pins=recorded_review._MAC_070)
                if cross_release:
                    with patch.object(inplace,'verify_claude',side_effect=AssertionError('Provider during acceptance')):
                        configure_runner('accept')
                        accepted=service.apply('accept1',work,first['receipt'],'Accept the first V4')
                    self.assertEqual(accepted['state'],'acceptance')
                    self.assertEqual(target_file.read_bytes(),expected.encode())
                    self.assertEqual(calls,['start','check'])
                    activate(later_slot)
                    with self.assertRaises(RecordError):
                        require_submit_release(self.f.entry,plan)
                    return
                configure_runner('revise')
                with phase_remount(104):
                    revision=service.revise('revise',work,first['revise_receipt'],'Refine synthetic requirement')
                    self.assertEqual(revision['state'],'revision')
                    if sign_in_pause:
                        self.assertNotEqual(service.view(work)['sign_in_check']['approval_id'],check['approval_id'])
                expected+='# 개정 2\\n검수 증빙 제출\\n'
                if legacy_first:
                    # An old plan has no evidence that the original tool was
                    # chosen automatically. A changed image needs a new plan.
                    with self.assertRaises(RecordError):
                        configure_runner('start')
                        start_after_owner_review(service,'start2',work,current_review=local_repeat)
                    self.assertEqual(service.get(work)[0].ref.kind,'scoped-git.revision')
                    self.assertEqual(current_target(),original)
                    self.assertEqual(calls,['start','check'])
                    return
                configure_runner('start')
                with phase_remount(105):
                    self.assertEqual(start_after_owner_review(service,'start2',work,current_review=local_repeat)['state'],'session')
                if continuity:
                    _,second_session=service.get(work)
                    self.assertEqual(second_session['start'].ref.version,4)
                    self.assertEqual(second_session['start'].payload['execution_agent'],launched_agents[1])
                    self.assertEqual(second_session['session'].payload['session']['mac_agent'],launched_agents[1])
                    self.assertNotEqual(launched_agents[1],launched_agents[0])
                    Path(launched_agents[1]['path']).unlink()
                with patch.object(inplace,'verify_claude',side_effect=AssertionError('Provider during submit')) if continuity else nullcontext():
                    configure_runner('submit')
                    with phase_remount(106):
                        final=service.submit('submit2',work)
                    self.assertEqual(final['submission_version'],4)
                    self.assertEqual(final['reviewed'][target],expected)
                    self.assertEqual(service.view(work,2)['submission'],final['submission'])
                # G: accept the exact recorded V4 with a replaced CLI,
                # then resume the committed effect with no CLI available.
                selected_again=self.f.install('2.1.351')
                if continuity:
                    self.f.agent=selected_again
                self.assertTrue(self.f.agent.exists())
                with self.assertRaisesRegex(RecordError,inplace.ERROR):
                    self.f.admit(self.tools)
                service=managed_scoped_git.managed_service(self.f.entry,project.authority,store,workspace,
                    'accept',work,'claude-code',service=service)
                self.assertIsNotNone(service.verify_sealed_review)
                # Wrong attestations still fail without any live tool fallback.
                _,chain=service.get(work)
                import copy
                from colvia.platforms.darwin_pseudonym_recorded_review import verify_recorded_review
                pins=recorded_review._MAC_070
                def corrupt(record_name,change):
                    candidate=dict(chain)
                    original_record=chain[record_name]
                    body=copy.deepcopy(original_record.payload)
                    change(body)
                    candidate[record_name]=SimpleNamespace(ref=original_record.ref,payload=body)
                    with self.assertRaises(RecordError):
                        verify_recorded_review(self.f.entry,service,candidate,
                            key=('macos','arm64','claude-code'),profile=PROFILE,pins=pins)
                    self.assertEqual(current_target(),original)

                if continuity:
                    for field in ('mac_agent','mac_agent_binding_sha256'):
                        corrupt('session',lambda p:p['session'].pop(field))
                    corrupt('session',lambda p:p['session'].__setitem__('mac_agent',launched_agents[0]))
                    corrupt('start',lambda p:p.__setitem__('execution_agent',launched_agents[0]))
                    corrupt('plan',lambda p:p.__setitem__('fixed_agent',True))
                    corrupt('session',lambda p:p['session'].__setitem__('mac_agent_binding_sha256','f'*64))
                    with self.assertRaises(RecordError):
                        verify_recorded_review(self.f.entry,service,dict(chain,session=first_chain['session']),
                            key=('macos','arm64','claude-code'),profile=PROFILE,pins=pins)
                if builtin:
                    corrupt('plan',lambda p:p.__setitem__('check_environment',CHECK_ENV+'0'))
                    corrupt('plan',lambda p:p.__setitem__('argv',['check.cjs']))
                    corrupt('plan',lambda p:p.__setitem__('inputs',{CHECK_FILE:'a'*40}))
                    corrupt('submission',lambda p:p['check'].__setitem__('input','f'*64))
                if mode=='tracked' and not changed_preimage:
                    for field in ('launch_sha256','approved_goal_sha256','bound_launch_sha256',
                                  'closure_sha256','probe_sha256','policy_sha256','pseudonym','session'):
                        with self.subTest(missing=field):
                            corrupt('session',lambda p:p['session'].pop(field))
                    for field in ('approved_goal_sha256','bound_launch_sha256','policy_sha256'):
                        with self.subTest(altered=field):
                            corrupt('session',lambda p:p['session'].__setitem__(field,'f'*64))
                    for field in ('closed','protected'):
                        corrupt('session',lambda p:p['session'].__setitem__(field,False))
                    corrupt('session',lambda p:p['session']['pseudonym'].__setitem__('grant_sha256','f'*64))
                    corrupt('session',lambda p:p['session']['pseudonym'].__setitem__('edit_sha256','f'*64))
                    corrupt('plan',lambda p:p['tools']['checker'].__setitem__('sha256','f'*64))
                    corrupt('plan',lambda p:p['tools']['agent'].__setitem__('path','/unapproved/claude'))
                    corrupt('plan',lambda p:p.__setitem__('work','other-work'))
                    corrupt('plan',lambda p:p['tools']['agent']['identity'].__setitem__('file_id','invalid'))
                    corrupt('plan',lambda p:p['tools']['mxc'].__setitem__('path','/unapproved/sandbox-exec'))
                    for field,value in (('exit',1),('input','f'*64),('output','f'*64),('meaning','other')):
                        corrupt('submission',lambda p:p['check'].__setitem__(field,value))
                    first_sub,_=service.revision_predecessor(chain['revision'],chain['approval'])
                    with self.assertRaises(RecordError):
                        service.verify_sealed_review(dict(chain,submission=first_sub))
                    verified=self.f.entry.lease.verified
                    self.f.entry.lease.verified=SimpleNamespace(release='99.0.0',
                        manifest_sha256=verified.manifest_sha256)
                    try:
                        with self.assertRaises(RecordError):
                            service.apply('unknown-release',work,final['receipt'],'Accept the chosen V4')
                    finally:
                        self.f.entry.lease.verified=verified
                    with self.assertRaises(RecordError):
                        service.apply('wrong-review',work,first['receipt'],'Accept the wrong V4')
                    self.assertEqual(current_target(),original)
                self.assertEqual(service.view(work,2)['submission'],final['submission'])

                before_index=(project.root/'.git/index').read_bytes()
                before_head=project.command('rev-parse','HEAD')
                def unchanged_git():
                    self.assertEqual((project.root/'.git/index').read_bytes(),before_index)
                    self.assertEqual(project.command('rev-parse','HEAD'),before_head)

                self.assertIsNone(store.head(PENDING))

                if changed_preimage:
                    target_file.write_bytes(b'Unapproved project change')
                    with self.assertRaises(RecordError):
                        service.apply('accept-wrong-current',work,final['receipt'],'Accept the chosen V4')
                    self.assertEqual(current_target(),b'Unapproved project change')
                    self.assertEqual(service.get(work)[0].ref.kind,'scoped-git.submission')
                    self.assertIsNone(store.head(PENDING))
                    unchanged_git()
                    return
                read=service.authority.files.read
                def no_private_body(path,*args,**kwargs):
                    if Path(path).is_relative_to(private) and Path(path).name in {
                        'source.pptx','names.json','restored.md'}:
                        raise AssertionError('Private body read during recorded acceptance')
                    return read(path,*args,**kwargs)
                # Each phase has a different retry condition. A cut before
                # the reservation must leave no published effect or target change.
                publish=service.publish
                if mode=='tracked':
                    def cut_reserve(operation,*args,**kwargs):
                        if operation.endswith('-reserve'):
                            raise RuntimeError('synthetic effect publication interruption')
                        return publish(operation,*args,**kwargs)
                    with patch.object(service,'publish',side_effect=cut_reserve):
                        with self.assertRaisesRegex(RuntimeError,'synthetic effect publication interruption'):
                            service.apply('accept-pre-reserve',work,final['receipt'],'Accept the chosen V4')
                    self.assertEqual(current_target(),original)
                    self.assertEqual(service.get(work)[0].ref.kind,'scoped-git.submission')
                    self.assertIsNone(store.head(PENDING))
                    unchanged_git()

                def cut(operation,*args,**kwargs):
                    if operation.endswith('-complete'):
                        raise RuntimeError('synthetic acceptance publication interruption')
                    return publish(operation,*args,**kwargs)
                # New-file effects stop after durable reservation, before
                # creating the file. Existing-file effects stop after apply.
                with ExitStack() as interrupted:
                    if mode=='new':
                        interrupted.enter_context(patch.object(service,'apply_darwin',
                            side_effect=RuntimeError('synthetic reserved effect interruption')))
                    else:
                        interrupted.enter_context(patch.object(service,'publish',side_effect=cut))
                    interrupted.enter_context(patch.object(service.authority.files,'read',side_effect=no_private_body))
                    interrupted.enter_context(patch.object(service,'require_managed_admission',
                        side_effect=AssertionError('Live admission')))
                    verify=interrupted.enter_context(patch.object(service,'verify_sealed_review',
                        wraps=service.verify_sealed_review))
                    with self.assertRaisesRegex(RuntimeError,'synthetic .* interruption'):
                        service.apply('accept-new-agent',work,final['receipt'],'Accept the chosen V4')
                    verify.assert_called_once()
                effect,_=service.get(work)
                self.assertEqual(effect.ref.kind,'scoped-git.effect')
                self.assertEqual(store.head(PENDING),effect.ref)
                self.assertEqual(current_target(),original if mode=='new' else expected.encode())
                unchanged_git()
                self.f.selected.unlink()
                self.f.agent.unlink()
                if mode=='tracked':
                    # The previous manifest is now the authenticated recovery
                    # slot. Exercise the common original-release policy lookup.
                    recovery=self.f.entry.pointer
                    old_verified=self.f.entry.lease.verified
                    self.f.entry.pointer={'manifest_sha256':'d'*64}
                    self.f.entry.lease.verified=SimpleNamespace(release='0.7.0',
                        manifest_sha256=self.f.entry.pointer['manifest_sha256'])
                    self.f.entry.home.slots=SimpleNamespace(
                        selection=lambda:(None,{'recovery':recovery}),verify=Mock(return_value=old_verified))
                # Reopen a service from the persisted Work, with no live runner.
                service=managed_scoped_git.managed_service(self.f.entry,project.authority,store,workspace,
                    'accept',work,'claude-code')
                self.assertEqual(service.view(work,2)['submission'],final['submission'])
                with (patch.object(service,'require_managed_admission',side_effect=AssertionError('Live admission')),
                      patch.object(service.authority.files,'read',side_effect=no_private_body),
                      patch.object(service,'verify_sealed_review',wraps=service.verify_sealed_review) as verify):
                    accepted=service.apply('accept-resume',work,final['receipt'],'Accept the chosen V4')
                    verify.assert_called_once()
                if mode=='tracked':
                    self.f.entry.home.slots.verify.assert_called_once_with(recovery)
                self.assertEqual(accepted['state'],'acceptance')
                from colvia.project_status import _recorded_numbers, select_work_head
                key, ref = select_work_head(store.head, work)
                self.assertEqual((2, 2), _recorded_numbers(work, workspace.workspace, key, ref, store.load))
                self.assertEqual(target_file.read_bytes(),expected.encode())
                self.assertIsNone(store.head(PENDING))
                unchanged_git()
                self.assertEqual(calls,['start','check','start','check'])
                self.assertEqual(canonical_bytes(service.get(work)[1]['plan'].payload),saved)
                self.assertEqual((private/'names.json').read_bytes(),approved_names)
                self.assertEqual(source.read_bytes(),input_bytes)
                if login_refused:
                    from colvia.pseudonym_review_restore import restore_review
                    restored=restore_review(service,work,2,final['submission'],confirm=lambda *_: True,
                                            review_names=lambda *_a,**_kw:True)
                    self.assertEqual(restored['status'],'saved')
                    self.assertEqual([f.read_text() for f in private.glob('v4-*.md')],
                                     [expected.replace('기관 A','가상기관 겨울')])
                    self.assertEqual(service.get(old)[0].ref,old_ref)
                    self.assertNotIn('submission',service.get(old)[1])
                    self.assertEqual((old_private/'names.json').read_bytes(),old_names)
                    self.assertFalse(list(old_private.glob('v4-*.md')))
                    self.assertEqual(source.read_bytes(),input_bytes)
                    self.assertEqual(current_target(),expected.encode())
                self.assertEqual(service.view(work,1)['submission'],first['submission'])

    def test_bundle_binding_and_cli_update_cannot_reuse_old_approval(self):
        self.f.agent=self.f.install('2.1.348',bundle=True)
        bundle=self.f.tools()
        # The published active link and bundle/agent signature must be checked.
        with remount():
            self.assertEqual(inplace.verify_tools(bundle),'2.1.348')
            self.assertEqual(self.f.runner().inspect_tools(bundle),bundle)
        self.f.install('2.1.351')
        self.assertTrue(self.f.agent.exists())
        with self.assertRaisesRegex(RecordError,inplace.ERROR):
            inplace.verify_tools(bundle)
        self.assertTrue(any(req==inplace._ANTHROPIC for _,req in self.f.signatures))


if __name__=='__main__':
    unittest.main()
