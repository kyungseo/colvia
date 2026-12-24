"""Focused regressions using the actual packaged worker and callback code."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path, PureWindowsPath
import json
import shutil
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from colvia.codec import RecordError, canonical_bytes
from colvia.platforms import windows_codex_edit_calls as callbacks
from colvia.platforms import windows_codex_file_editor as worker
from colvia.platforms import windows_codex_mxc_check as audit
from colvia.platforms.windows_job import JobMemberIdentity, PrimaryTokenObservation
from colvia.platforms.windows_scoped_git import _CHECK_SECONDS, _CONTAINER, _MANAGED_CHECK_SECONDS

BEFORE, AFTER = b'export const total=41;\n', b'export const total = 42;\n'
TOKEN = PrimaryTokenObservation(False,True,True,True,(4,4,4))
MEMBER = JobMemberIdentity(41,200,'a'*64)
TARGET = PureWindowsPath(r'C:\work\editing\total.ts')
digest = lambda data: sha256(data).hexdigest()


class FileCallbackTests(TestCase):
    def setUp(self):
        self.contents = BEFORE
        self.channel = SimpleNamespace(_send=Mock())
        self.editor = SimpleNamespace(apply=Mock(side_effect=self.replace))
        self.calls = callbacks.FileEditCalls(self.channel,'thread',TARGET,
            lambda _target:self.contents,self.editor)
        self.args = {'file_id':'approved-file','before_sha256':digest(BEFORE),'new_text':AFTER.decode()}

    def replace(self, before, body):
        self.contents = body
        return worker.FileEditReceipt(before,digest(body),'b'*64,MEMBER,TOKEN)

    def notification(self, state, **updates):
        item = {'id':'call1','tool':worker.EDIT_TOOL,'type':'dynamicToolCall','arguments':self.args,
                'status':state,'success':True if state=='completed' else None}
        item.update(updates)
        self.calls.notification('item/completed' if state=='completed' else 'item/started',item)

    def frame(self, **updates):
        params = {'threadId':'thread','turnId':'turn','callId':'call1','tool':worker.EDIT_TOOL,
                  'arguments':self.args,'namespace':None}
        params.update(updates)
        return {'method':'item/tool/call','id':5,'params':params}

    def test_permission_to_reply_is_after_worker_receipt_and_independent_read(self):
        self.notification('inProgress')
        frame=self.frame()
        self.calls.request(frame,'turn')
        self.editor.apply.assert_called_once_with(digest(BEFORE),AFTER)
        response=self.channel._send.call_args.args[0]
        self.assertEqual((response['id'],response['result']['success']),(5,True))
        self.assertNotIn('new_text',json.dumps(response))
        self.notification('completed')
        self.assertEqual(self.calls.postimages(),{str(TARGET):digest(AFTER)})
        self.assertRegex(self.calls.closed_digest((MEMBER,)),r'^[a-f0-9]{64}$')
        with self.assertRaises(RecordError):
            self.calls.closed_digest(())
        self.contents=b'changed after receipt'
        with self.assertRaises(RecordError):
            self.calls.postimages()

    def test_invalid_callback_cannot_start_worker(self):
        self.notification('inProgress')
        for updates in ({'threadId':'different'},{'turnId':'different'},{'callId':'different'},
                        {'tool':'other'},{'namespace':'other'},
                        {'arguments':dict(self.args,file_id='outside')},
                        {'arguments':dict(self.args,new_text='forged')},
                        {'arguments':dict(self.args,path=r'C:\outside')}):
            with self.subTest(updates=updates),self.assertRaises(RecordError):
                self.calls.request(self.frame(**updates),'turn')
        self.contents=b'new file bytes before dispatch'
        with self.assertRaises(RecordError):
            self.calls.request(self.frame(),'turn')
        self.editor.apply.assert_not_called()
        self.channel._send.assert_not_called()

    def test_duplicate_unproven_result_and_missing_completion_refuse(self):
        with self.assertRaises(RecordError):
            self.calls.request(self.frame(),'turn')
        self.notification('inProgress')
        self.editor.apply.side_effect=None
        self.editor.apply.return_value=None
        with self.assertRaises(RecordError):
            self.calls.request(self.frame(),'turn')
        with self.assertRaises(RecordError):
            self.calls.request(self.frame(),'turn')
        with self.assertRaises(RecordError):
            self.calls.postimages()
        self.editor.apply.assert_called_once()
        self.channel._send.assert_not_called()

    def test_no_work_or_duplicated_results_from_only_rpc_events(self):
        with self.assertRaises(RecordError):
            self.calls.postimages()
        self.notification('inProgress')
        with self.assertRaises(RecordError):
            self.notification('completed')
        with self.assertRaises(RecordError):
            self.notification('inProgress')

    def test_format_and_generate_are_proposals_and_keep_one_file_scope(self):
        outputs = [b'export const total = 41;\n',b'export const total = 121;\n']
        for output in outputs:
            request = dict(self.args,before_sha256=digest(self.contents),new_text=output.decode())
            self.assertEqual(callbacks._edit_arguments(request, 'approved-file', channel=self.channel, stage='edit-arguments', partial=False),
                             (digest(self.contents), None, output))
            self.contents=output
        for data in ('', 'x\0y', '한'*4000, '\ud800'):
            with self.subTest(data=repr(data)[:20]),self.assertRaises(RecordError):
                callbacks._edit_arguments(dict(self.args, new_text=data), 'approved-file',
                                          channel=self.channel, stage='edit-arguments', partial=False)


class NativeEvidenceTests(TestCase):

    def test_installed_codex_editor_uses_held_runtime_instead_of_fixed_version(self):
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        from colvia.platforms.windows_codex_file_editor import WindowsFileEditor
        from colvia.platforms.windows_scoped_git import _ARM64_MXC
        from colvia.platforms.windows_codex_versions import build_for_engine
        from colvia.codec import RecordError

        # The official ARM64 0.175.0 engine passed startup but is outside
        # the independent fixed-download catalog.
        digest = 'db572c5dc7f3a45e53c6db7a88eabfde4190ca8af586e03e89ad99c484c5afa2'
        runtime = SimpleNamespace(architecture='arm64', engine_sha256=digest)
        launch = SimpleNamespace(architecture='arm64', home=r'C:\private', namespace_plan_sha256=None,
                                 portable_in_place=True, writes=[r'C:\trial\work.md'])
        with self.assertRaisesRegex(RecordError, 'scoped-git-codex-version-unqualified'):
            build_for_engine('arm64', digest)

        tools = {'agent': {'path': r'C:\official\codex.exe', 'sha256': digest},
                 'mxc': {'path': r'C:\Colvia\wxc-exec.exe', 'sha256': _ARM64_MXC},
                 'checker': {'path': r'C:\Colvia\node.exe', 'sha256': 'c'*64}}
        for pseudonym in (False, True):
            with self.subTest(pseudonym=pseudonym):
                launch.pseudonym = pseudonym
                with self.assertRaisesRegex(RecordError, 'scoped-git-codex-file-edit-unproven'):
                    WindowsFileEditor(object(), launch, tools, 'c'*64, None, lambda: None)
                editor = WindowsFileEditor(object(), launch, tools, 'c'*64, None, lambda: None,
                                           verified_runtime=runtime)
                with patch.object(editor.runner, 'architecture', return_value='arm64'), \
                     patch.object(editor.runner, '_inspected_paths', return_value=Path('verified')) as inspected:
                    self.assertEqual(Path('verified'), editor.runner.inspect_tools(tools))
                    inspected.assert_called_once_with(tools)
                    with self.assertRaises(RecordError):
                        editor.runner.inspect_tools(dict(tools, agent=dict(tools['agent'], sha256='d'*64)))

    def test_only_final_check_accepts_the_managed_check_budget(self):
        folder = PureWindowsPath(r'C:\work\private')
        node = r'C:\node\node.exe'
        inputs = str(folder/'inputs')
        policy = dict(_CONTAINER,
                      process={'commandLine': node, 'cwd': inputs, 'env': [], 'timeout': 0},
                      filesystem={'readonlyPaths': [inputs, node, r'C:\Windows\System32',
                                                    str(folder/'check-entry.cjs')],
                                  'readwritePaths': [str(folder/'scratch')],
                                  'deniedPaths': [r'C:\login\home']})
        request = folder/'request.json'
        cases = (
            (audit.observe_final_node, (_MANAGED_CHECK_SECONDS - 3) * 1000, True),
            (audit.observe_final_node, _MANAGED_CHECK_SECONDS * 1000, True),
            (audit.observe_final_node, _MANAGED_CHECK_SECONDS * 1000 + 1, False),
            (audit.observe_final_node, True, False),
            (audit.observe_final_node, 0, False),
            (audit.observe_seal_probe_node, _CHECK_SECONDS * 1000, True),
            (audit.observe_seal_probe_node, (_MANAGED_CHECK_SECONDS - 3) * 1000, False),
        )
        for observer, milliseconds, opens_log in cases:
            with self.subTest(observer=observer.__name__, milliseconds=milliseconds):
                policy['process']['timeout'] = milliseconds
                files = Mock(spec_set=['create'])
                files.create.side_effect = OSError('private log sentinel')
                with self.assertRaisesRegex(RecordError, 'scoped-git-codex-check-policy-unproven') as error:
                    with observer(files, request, canonical_bytes(policy), node):
                        self.fail('the test must stop before native execution')
                if opens_log:
                    files.create.assert_called_once()
                else:
                    files.create.assert_not_called()
                    self.assertEqual(error.exception.check, 'node.mxc-policy-request-timeout')

        unsafe = deepcopy(policy)
        unsafe['process']['timeout'] = _MANAGED_CHECK_SECONDS * 1000
        unsafe['network']['egress']['default'] = 'allow'
        files = Mock(spec_set=['create'])
        with self.assertRaisesRegex(RecordError, 'scoped-git-codex-check-policy-unproven'):
            with audit.observe_final_node(files, request, canonical_bytes(unsafe), node):
                self.fail('an unsafe network grant must be refused')
        files.create.assert_not_called()

    def test_effective_policy_only_allows_scratch_and_the_approved_edit_copy(self):
        editing = r'C:\work\editing'
        scratch = r'C:\work\scratch'
        node = r'C:\node\node.exe'
        log = r'C:\work\private\x.log'
        raw = dict(_CONTAINER,process={'commandLine':node,'cwd':editing,'env':[],'timeout':2000},
                   filesystem={'readonlyPaths':[editing,node,r'C:\Windows\System32'],
                               'readwritePaths':[scratch,str(TARGET)],'deniedPaths':[r'C:\login\home']})
        value=audit._effective_policy_sha256(canonical_bytes(raw),node,log,editable=TARGET)
        self.assertRegex(value,r'^[a-f0-9]{64}$')
        for fault in ('net','outside','extra-grant','log-exposed'):
            with self.subTest(fault=fault):
                candidate, log_location = deepcopy(raw), log
                if fault=='net':
                    candidate['network']['egress']['default']='allow'
                elif fault=='outside':
                    candidate['filesystem']['readwritePaths'][1]=r'C:\work\outside.ts'
                elif fault=='extra-grant':
                    candidate['filesystem']['readwritePaths'].append(r'C:\work')
                else:
                    log_location=r'C:\work\scratch\log'
                with self.assertRaises(RecordError):
                    audit._effective_policy_sha256(canonical_bytes(candidate),node,log_location,editable=TARGET)

    def test_no_write_input_before_policy_and_outer_job_token(self):
        observe=audit._InvocationAudit(BytesIO(),None,'a'*64,r'C:\node\node.exe',work_job=object())
        observe.job=object()
        healthy=Mock()
        self.assertFalse(observe.allow_file_input(healthy))
        observe.identity=MEMBER
        observe.work_child=SimpleNamespace(identity=MEMBER,exited=lambda:False,_read_primary_token=Mock(return_value=TOKEN))
        self.assertFalse(observe.allow_file_input(healthy))
        observe.work_child._read_primary_token.assert_not_called()
        observe.network_identity='CLI'
        self.assertTrue(observe.allow_file_input(healthy))
        self.assertEqual(observe.work_token,TOKEN)
        with self.assertRaises(RecordError):
            observe.allow_file_input(healthy)

    def test_rechecks_owner_authorization_after_native_observation_before_stdin(self):
        for fault in (None, 'revoked', 'changed-child'):
            with self.subTest(fault=fault):
                steps = []

                def checkpoint():
                    steps.append('checkpoint')
                    if fault == 'revoked':
                        raise RecordError('work-approval-changed')

                def read_token():
                    steps.append('token')
                    return TOKEN

                def confirm_identity():
                    steps.append('identity')
                    return None if fault == 'changed-child' else MEMBER

                def healthy():
                    steps.append('healthy')

                observe = audit._InvocationAudit(BytesIO(), None, 'a'*64, r'C:\node\node.exe',
                                                  work_job=object(), before_file_input=checkpoint)
                observe.job = object()
                observe.identity = MEMBER
                observe.work_child = SimpleNamespace(identity=MEMBER, exited=lambda:False,
                    _read_primary_token=read_token, confirm_identity=confirm_identity)
                self.assertFalse(observe.allow_file_input(healthy))
                self.assertEqual(steps,['healthy'])
                steps.clear()
                observe.network_identity = 'CLI'
                if fault:
                    with self.assertRaises(RecordError):
                        observe.allow_file_input(healthy)
                    self.assertIsNone(observe.work_token)
                    self.assertEqual(steps[:3],['healthy','token','checkpoint'])
                else:
                    self.assertTrue(observe.allow_file_input(healthy))
                    self.assertEqual(steps,['healthy','token','checkpoint','healthy','identity'])

    def test_fixed_node_worker_checks_preimage_and_requires_native_denial_before_write(self):
        node=shutil.which('node')
        if node is None:
            self.skipTest('local Node not available')
        with TemporaryDirectory() as directory:
            root=Path(directory)
            target=root/'approved.txt'
            target.write_bytes(BEFORE)
            probe=root/'outside.txt'
            probe.write_text('untouched')
            args=[node,'-e',worker._REPLACE,str(target),digest(BEFORE),str(probe)]
            # A writable canary cannot certify the Windows write path.
            result=subprocess.run(args,input=AFTER,capture_output=True,timeout=5)
            self.assertEqual(result.returncode,2)
            self.assertEqual(target.read_bytes(),BEFORE)
            # Deterministic emulation of the platform's access-denied result.
            # This test does not certify actual MXC enforcement on Mac.
            before_call="    try {\n        fs.writeFileSync(denied_probe, 'unexpected permission', {flag:'r+'});"
            injected="    try {\n        throw Object.assign(new Error('synthetic W32 access denied'), {code:'EACCES'});"
            script=worker._REPLACE.replace(before_call,injected)
            self.assertNotEqual(script,worker._REPLACE)
            args[2]=script
            args[4]='1'*64
            result=subprocess.run(args,input=AFTER,capture_output=True,timeout=5)
            self.assertEqual(result.returncode,2)
            self.assertEqual(target.read_bytes(),BEFORE)
            args[4]=digest(BEFORE)
            result=subprocess.run(args,input=AFTER,capture_output=True,timeout=5)
            self.assertEqual((result.returncode,result.stdout.strip()),(0,worker._ACK))
            self.assertEqual(target.read_bytes(),AFTER)


class NestedWorkJobTests(TestCase):
    def test_assign_root_then_worker_job_before_resume(self):
        from test_foundation_windows_job import APIStub
        args=([r'C:\tools\git.exe','status'],r'C:\project',{'SYSTEMROOT':r'C:\Windows'},(10,11,12))
        api=APIStub()
        def assign(job,process):
            api.calls.append(('assign',job,process))
            return 1
        api.AssignProcessToJobObject=assign
        child=api.start(*args,parent_job=900,before_resume=lambda c:api.calls.append(('observe',c.job)))
        self.assertLess(api.calls.index(('assign',900,2000)),api.calls.index(('assign',1000,2000)))
        self.assertLess(api.calls.index(('assign',1000,2000)),api.calls.index(('observe',1000)))
        self.assertLess(api.calls.index(('observe',1000)),api.calls.index('resume'))
        child.close()
        self.assertNotIn(('close',900),api.calls)
        for failing_job in (900,1000):
            with self.subTest(job=failing_job):
                api=APIStub()
                def fail(job,process):
                    api.calls.append(('assign',job,process))
                    return job!=failing_job
                api.AssignProcessToJobObject=fail
                with self.assertRaises(OSError):
                    api.start(*args,parent_job=900)
                self.assertIn('terminate-process',api.calls)
                self.assertNotIn('terminate-job',api.calls)
                self.assertNotIn('resume',api.calls)
                self.assertNotIn(('close',900),api.calls)

    def test_agent_grants_keep_scratch_writable_and_approval_target_read_only(self):
        from dataclasses import replace
        from test_protected_host_integration import configured_scope
        from colvia.platforms.windows_codex_scoped_startup import _policy
        initial=replace(configured_scope(),code_mode_host=True)
        controlled=replace(initial,file_worker=True)
        original=_policy(initial)
        updated=_policy(controlled)
        self.assertEqual(updated['network'],{'enabled':False})
        self.assertEqual(updated['filesystem'][str(controlled.edit)],'read')
        self.assertEqual(updated['filesystem'][str(controlled.scratch)],'write')
        self.assertEqual(updated['filesystem'][str(controlled.home)],'deny')
        self.assertEqual(set(original['filesystem'])-set(updated['filesystem']),{str(controlled.writes[0])})
        self.assertNotEqual(initial.digest(),controlled.digest())

