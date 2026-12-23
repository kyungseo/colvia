"""Windows job ordering with an explicit native-API double; no child is launched."""
from contextlib import contextmanager, nullcontext
import ctypes as C
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from colvia.codec import RecordError
from colvia.platforms.windows_job import JobAPI,command_line,environment_block


class CodexSignInTests(unittest.TestCase):
    def test_known_sign_in_states_stop_before_first_tool(self):
        from colvia.platforms import windows_codex_scoped_startup as startup

        class Channel:
            def call(self, method, arguments):
                if method=='initialize':
                    return {'platformFamily':'windows','platformOs':'windows','codexHome':str(home)}
                if method=='config/read':
                    return {}
                if method=='account/read':
                    return account
                raise AssertionError(method)
            def notify(self,*args):
                pass

        home = startup.local(r'C:\test\home')
        for account in ({'account':None},{'account':{'type':'apiKey'}}):
            with self.subTest(account=account), patch.object(startup,'_config_admitted'):
                with self.assertRaisesRegex(RecordError,'scoped-git-codex-login-required'):
                    startup.inspect_startup(Channel(),SimpleNamespace(home=home,edit=home,file_worker=False))
        account = {}
        with patch.object(startup,'_config_admitted'):
            with self.assertRaises(RecordError) as issue:
                startup.inspect_startup(Channel(),SimpleNamespace(home=home,edit=home,file_worker=False))
        self.assertNotEqual(issue.exception.code,'scoped-git-codex-login-required')


class APIStub(JobAPI):
    def __init__(self, fail=None, *, startup_unobserved=0, turn_unobserved=0):
        class FileTime(C.Structure):
            _fields_ = [('dwLowDateTime', C.c_uint32), ('dwHighDateTime', C.c_uint32)]
        self.calls = []
        self.fail = fail
        self.startup_unobserved = startup_unobserved
        self.turn_unobserved = turn_unobserved
        self.turn_active = False
        self.startup_policy_confirmed = False
        self.startup_member_reads = 0
        self.W = SimpleNamespace(HANDLE=C.c_void_p, DWORD=C.c_uint32, BOOL=C.c_int32, FILETIME=FileTime)
        class Startup(C.Structure):_fields_=[('cb',C.c_uint32),('flags',C.c_uint32),('stdin',C.c_void_p),('stdout',C.c_void_p),('stderr',C.c_void_p)]
        class Extended(C.Structure):_fields_=[('startup',Startup),('attributes',C.c_void_p)]
        class Process(C.Structure):_fields_=[('process',C.c_void_p),('thread',C.c_void_p),('pid',C.c_uint32)]
        class Basic(C.Structure):_fields_=[('flags',C.c_uint32)]
        class Limits(C.Structure):_fields_=[('basic',Basic)]
        class Accounting(C.Structure):_fields_=[('active',C.c_uint32),('total',C.c_uint32)]
        self.ExtendedStartup,self.Process,self.Limits,self.Accounting=Extended,Process,Limits,Accounting
    def ok(self,result):
        if not result:raise OSError('synthetic API refusal')
        return result
    def CreateJobObjectW(self,*_):self.calls.append('job');return 1000
    def SetInformationJobObject(self,job,kind,limits,size):
        assert limits._obj.basic.flags==0x2000;self.calls.append('kill-on-close');return 1
    def InitializeProcThreadAttributeList(self,attrs,count,flags,size):size._obj.value=64;return 1 if attrs else 0
    def UpdateProcThreadAttribute(self,attrs,flags,key,handles,size,*_):
        assert key==0x20002 and tuple(handles)==(10,11,12);self.calls.append('only-stream-handles');return 1
    def DeleteProcThreadAttributeList(self,*_):self.calls.append('delete-attributes')
    def SetHandleInformation(self,h,mask,flags):self.calls.append(('inherit',h,flags));return 0 if self.fail=='clear' and flags==0 else 1
    def CreateProcessW(self,exe,cmd,pa,ta,inherit,flags,env,cwd,startup,info):
        assert flags==0x08080404 and inherit and exe==r'C:\tools\git.exe'
        info._obj.process=2000;info._obj.thread=3000;info._obj.pid=4000
        self.calls.append('created-suspended');return 1
    def AssignProcessToJobObject(self,*_):self.calls.append('assign');return 0 if self.fail=='assign' else 1
    def ResumeThread(self,*_):self.calls.append('resume');return 0xffffffff if self.fail=='resume' else 1
    def TerminateProcess(self,*_):self.calls.append('terminate-process');return 0 if self.fail=='stop' else 1
    def TerminateJobObject(self,*_):self.calls.append('terminate-job');return 1
    def WaitForSingleObject(self, handle, timeout):
        if handle == 2100:
            if ('close', 2000) not in self.calls or self.fail == 'root-still-alive':
                return 258
        if handle == 4500 and (('close', 1000) not in self.calls or self.fail == 'child-still-alive'):
            return 258
        return 0
    def QueryInformationJobObject(self,job,kind,info,*_):
        starting = ('close', 1000) not in self.calls
        if kind == 3:
            assert job == 1100
            value = info._obj
            include_child = self.turn_active and self.fail != 'missed-child'
            members = (4000, 4001) if include_child else (4000,)
            if self.startup_policy_confirmed and not self.turn_active:
                self.startup_member_reads += 1
                if self.fail == 'late-startup-member' and self.startup_member_reads == 2:
                    members += (4002,)
            value.assigned = value.returned = len(members)
            if self.fail == 'short-list':
                value.assigned += 1
            value.pids[:len(members)] = members
            return 1
        assert kind == 1
        if job == 1100:
            total = 2 if not starting or self.turn_active else 1
            if 'resume' in self.calls:
                total += self.startup_unobserved
            if not starting:
                total += self.turn_unobserved
                if self.fail in ('retained-more-than-total', 'counter-regressed'):
                    total = 1 if self.fail == 'retained-more-than-total' else 2
            elif self.fail == 'startup-job-readback' and 'resume' in self.calls:
                return 0
            if self.fail == 'startup-retained-more-than-total' and starting and self.turn_active:
                total = 1
            info._obj.total = total
            info._obj.active = int(starting or self.fail == 'job-residual')
            if starting and (self.turn_active or
                             (self.startup_policy_confirmed and self.fail == 'unlisted-active-member')):
                info._obj.active += 1
            if self.fail == 'job-readback' and not starting:
                return 0
        return 1
    def OpenProcess(self, access, inherit, pid):
        assert access == 0x101000 and inherit is False and pid == 4001
        self.calls.append(('open', pid))
        return 0 if self.fail == 'member-access-denied' else 4500
    def GetProcessTimes(self, process, birth, *others):
        assert process == 4500
        self.calls.append('member-birth')
        birth._obj.dwHighDateTime, birth._obj.dwLowDateTime = 4, 5
        return 1
    def QueryFullProcessImageNameW(self, process, flags, path, length):
        assert process == 4500 and flags == 0
        path.value = r'C:	ools\powershell.exe'
        length._obj.value = len(path.value)
        return 1
    def GetCurrentProcess(self):return 42
    def DuplicateHandle(self, source, handle, target, result, access, inherit, options):
        assert source == target == 42 and inherit is False and options == 0
        assert {2000: 0x101000, 1000: 0x0004}[handle] == access
        self.calls.append(('duplicate', handle))
        if self.fail == 'job-duplicate' and handle == 1000:
            return 0
        result._obj.value = handle + 100
        return 1
    def IsProcessInJob(self, process, job, result):
        assert job == 1100 and process in (2100, 4500)
        fault = 'foreign-job' if process == 2100 else 'foreign-member'
        result._obj.value = int(self.fail != fault)
        return 1
    def GetProcessId(self, process):
        assert process in (2100, 4500)
        if process == 4500:
            return 4002 if self.fail == 'reused-member-pid' else 4001
        return 4001 if self.fail == 'foreign-pid' else 4000
    def GetExitCodeProcess(self,h,code):code._obj.value=0;return 1
    def close(self,h):self.calls.append(('close',h))

    def OpenProcessToken(self, process, access, result):
        assert process == 4500 and access == 8
        self.calls.append(('open-token', process))
        result._obj.value = 4600
        return 1

    def GetTokenInformation(self, token, kind, raw, capacity, returned):
        assert token.value == 4600 and capacity == 4
        self.calls.append(('token-field', kind))
        if self.fail == 'token-query-failed' and kind == 29:
            return 0
        returned._obj.value = 1 if kind == 21 or self.fail == 'token-short-elevation' else 4
        raw._obj.value = {
            20: int(self.fail == 'elevated-child'),
            21: 0x100,  # Outside the one byte returned to the caller.
            29: int(self.fail != 'missing-app-container'),
        }[kind]
        return 1

    def IsTokenRestricted(self, token):
        assert token.value == 4600
        self.calls.append('token-restriction-list')
        return 0


class WindowsJobTests(unittest.TestCase):
    def start(self,api,**kwargs):return api.start([r'C:\tools\git.exe','status'],r'C:\project',{'SYSTEMROOT':r'C:\Windows'},(10,11,12),**kwargs)
    def test_exact_application_no_shell_and_environment_alias_refusal(self):
        exe,line=command_line([r'C:\Program Files\Git\git.exe','a&b','a b','quote"here'])
        self.assertEqual(r'C:\Program Files\Git\git.exe',exe);self.assertIn('"a b"',line)
        for args in (['git'],[r'C:\x.cmd'],[r'C:\x.exe','bad\0arg']):
            with self.assertRaises(RecordError):command_line(args)
        for env in ({'PATH':'one','Path':'two'},{'x':'bad\0'},{1:'wrong'}):
            with self.assertRaises(RecordError):environment_block(env)
        self.assertEqual('A=one\0B=two\0\0',environment_block({'B':'two','A':'one'}))
    def test_resume_only_after_job_assignment_and_inheritance_reset(self):
        api=APIStub();child=self.start(api,created=lambda pid:api.calls.append(('pid',pid)))
        self.assertLess(api.calls.index('assign'),api.calls.index('resume'))
        self.assertLess(api.calls.index(('inherit',12,0)),api.calls.index('resume'))
        self.assertLess(api.calls.index(('pid',4000)),api.calls.index('assign'))
        self.assertNotIn(('close',1000),api.calls);self.assertEqual(0,child.code());child.close()
        self.assertIn(('close',1000),api.calls);self.assertIn(('close',2000),api.calls)
    def test_assignment_failure_never_resumes_suspended_child(self):
        api=APIStub('assign')
        with self.assertRaises(OSError):self.start(api)
        self.assertNotIn('resume',api.calls);self.assertIn('terminate-process',api.calls)
        for h in (1000,2000,3000):self.assertIn(('close',h),api.calls)
    def test_resume_failure_terminates_owned_job_and_closes_handles(self):
        api=APIStub('resume')
        with self.assertRaisesRegex(RecordError,'resume-failed'):self.start(api)
        self.assertIn('terminate-job',api.calls)
        for h in (1000,2000,3000):self.assertIn(('close',h),api.calls)
    def test_inheritance_reset_failure_closes_owned_resources_and_never_resumes(self):
        api=APIStub('clear')
        with self.assertRaisesRegex(RecordError,'cleanup-unknown'):self.start(api)
        self.assertNotIn('resume',api.calls);self.assertIn('terminate-process',api.calls)
        for h in (1000,2000,3000):self.assertIn(('close',h),api.calls)
    def test_failed_created_journal_stops_exact_suspended_process(self):
        api=APIStub()
        def fail(_):raise OSError('synthetic journal full')
        with self.assertRaises(OSError):self.start(api,created=fail)
        self.assertNotIn('resume',api.calls);self.assertIn('terminate-process',api.calls)


    def test_owned_command_reader_requests_one_pid_and_returns_only_the_digest(self):
        from colvia.platforms import windows_codex_job_command as probe
        from colvia.platforms.process import ProcessResult

        expected = 'a'*64
        line = b'{"pid":4001,"sha256":"' + expected.encode() + b'"}'
        with patch.object(probe, 'run', return_value=ProcessResult(0, line, b'')) as run:
            self.assertEqual(probe.read_owned_command(4001, r'C:\Windows'), expected)
            script = run.call_args.args[0][-1]
            self.assertIn('SELECT ProcessId,CommandLine FROM Win32_Process WHERE ProcessId = 4001', script)
            self.assertEqual(run.call_args.kwargs['output_limit'], 512)
            self.assertNotIn('auth', str(run.call_args.kwargs).lower())

        for invalid in (ProcessResult(0, line.replace(b'4001', b'4002'), b''),
                        ProcessResult(0, line, b'unexpected'),
                        ProcessResult(71, b'', b''),
                        ProcessResult(0, line + b'x'*513, b'')):
            with self.subTest(invalid=invalid), patch.object(probe, 'run', return_value=invalid):
                with self.assertRaisesRegex(RecordError, 'command-observation-unproven'):
                    probe.read_owned_command(4001, r'C:\Windows')

    def test_codex_observer_starts_after_assignment_and_before_resume_or_rpc(self):
        events = []
        result = self.run_codex_observation(events)
        self.assertEqual(result['state'], 'completed-and-closed')
        self.assertEqual(events, ['observe-suspended','initialize','verify-observation','watch-turn',
                                  'turn','item/started:commandExecution','item/completed:commandExecution',
                                  'item/started:fileChange','item/completed:fileChange',
                                  'closed','finish-observation','verify-turn'])
        self.assertRegex(result['turn_evidence_sha256'], r'^[0-9a-f]{64}$')
        from hashlib import sha256
        self.assertEqual(result['file_postimages'],
                         {r'C:\attempt\edit\a.ts': sha256(b'synthetic edited target').hexdigest()})

    def test_missing_post_turn_verifier_prevents_launch(self):
        for fault in ('missing-watch', 'missing-verifier', 'missing-tool-observer'):
            with self.subTest(fault=fault):
                events = []
                with self.assertRaises(RecordError):
                    self.run_codex_observation(events, post_error=fault)
                self.assertEqual(events, [] if fault != 'missing-tool-observer' else
                                 ['observe-suspended','initialize','verify-observation','watch-turn','closed'])

    def test_incomplete_or_mismatched_post_turn_evidence_refuses_result(self):
        for fault in ('foreign-turn', 'missing-evidence', 'oversized-evidence', 'unproven',
                      'numeric-verdict', 'legacy-turn-receipt', 'coverage-evidence-conflict'):
            with self.subTest(fault=fault):
                events = []
                with self.assertRaises(RecordError):
                    self.run_codex_observation(events, post_error=fault)
                self.assertIn('closed', events)
                self.assertIn('finish-observation', events)


    def test_codex_configuration_or_scope_mismatch_does_not_send_a_turn(self):
        for field in ('configuration_sha256','scope_sha256'):
            with self.subTest(field=field):
                events = []
                with self.assertRaisesRegex(RecordError,'scoped-git-codex-work-unproven'):
                    self.run_codex_observation(events, invalid=field)
                self.assertEqual(events, ['observe-suspended','initialize','verify-observation','closed'])

    def test_codex_managed_policy_is_checked_on_the_owned_connection_before_the_goal(self):
        from colvia.presentation import failure
        from colvia.platforms.codex_managed_policy import _REQUIREMENT_FIELDS

        def reply(requirements):
            return {'requirements': requirements, 'supportsIndependentSpeedModes': True}

        personal_fields = dict.fromkeys(_REQUIREMENT_FIELDS) | {'allowedLoginMethods': ['chatgpt']}
        personal = reply(personal_fields)
        no_requirements = reply(None)
        managed = reply(personal_fields | {'network': {'enabled': True}})
        local_allowed = reply(personal_fields | {'allowLocal': True})
        local_refused = reply(personal_fields | {'allowLocal': False})
        invalid_local = reply(personal_fields | {'allowLocal': None})
        stronger_network = reply(personal_fields | {'allowLocal': True, 'network': {'enabled': True}})
        extension = reply(personal_fields | {'unexpectedField': None})
        bad = reply(personal_fields | {'unexpectedField': False})
        missing_network = reply({key: value for key, value in personal_fields.items() if key != 'network'})
        missing_permissions = reply({key: value for key, value in personal_fields.items()
                                     if key != 'allowedPermissionProfiles'})
        rpc_error = None
        method = 'configRequirements/read'
        before_goal = [method, 'thread/start', method]
        good_wire = [*before_goal, 'turn/start', method]
        for responses, reason, expected_wire in (
            ((personal, personal, personal), None, good_wire),
            ((local_allowed, local_allowed, local_allowed), None, good_wire),
            ((personal, local_allowed, personal), None, good_wire),
            ((local_refused,), 'unsupported', [method]),
            ((local_allowed, local_refused), 'unsupported', before_goal),
            ((local_allowed, local_allowed, local_refused), 'post-turn-changed', good_wire),
            ((invalid_local,), 'unconfirmed', [method]),
            ((stronger_network,), 'unsupported', [method]),
            ((no_requirements, no_requirements, no_requirements), None, good_wire),
            ((managed,), 'unsupported', [method]),
            ((personal, managed), 'unsupported', before_goal),
            ((personal, extension, extension), None, good_wire),
            ((bad,), 'unconfirmed', [method]),
            ((missing_network,), 'unconfirmed', [method]),
            ((personal, missing_permissions), 'unconfirmed', before_goal),
            (({'supportsIndependentSpeedModes': True},), 'unconfirmed', [method]),
            ((rpc_error,), 'unconfirmed', [method]),
            ((personal, rpc_error), 'unconfirmed', before_goal),
            ((personal, no_requirements), 'changed', before_goal),
            ((personal, personal, managed), 'post-turn-changed', good_wire),
            ((personal, personal, no_requirements), 'post-turn-changed', good_wire),
            ((personal, personal, rpc_error), 'post-turn-unconfirmed', good_wire),
        ):
            with self.subTest(reason=reason, responses=responses):
                events, wire = [], []
                if reason is None:
                    result = self.run_codex_observation(events, policy_replies=responses, wire=wire)
                    self.assertRegex(result['managed_requirements_sha256'], r'^[0-9a-f]{64}$')
                else:
                    code = 'scoped-git-codex-managed-policy-' + reason
                    with self.assertRaisesRegex(RecordError, code):
                        self.run_codex_observation(events, policy_replies=responses, wire=wire)
                    self.assertIn('다시 시작', failure(code))
                    self.assertIn('closed', events)
                    self.assertNotIn('verify-turn', events)
                self.assertEqual(wire, expected_wire)

    def test_null_extensions_record_only_names_and_preserve_policy(self):
        from colvia.platforms import codex_managed_policy as policy
        fields = dict.fromkeys(policy._REQUIREMENT_FIELDS) | dict(allowedLoginMethods=['chatgpt'])
        reply = dict(supportsIndependentSpeedModes=True, requirements=fields)
        names = set()
        call = lambda *_: reply
        initial = policy.read_requirements(call, notices=names)
        fields['newField'] = None
        policy.confirm_requirements(call, initial, notices=names)
        reply['future'] = None
        policy.confirm_completed_turn_requirements(call, initial, notices=names)
        self.assertEqual(names, {'newField', 'future'})
        for value in (0, False, '', [], {}, 'private'):
            for container in (fields, reply):
                container['unsupported'] = value
                with self.assertRaisesRegex(RecordError, 'post-turn-unconfirmed'):
                    policy.confirm_completed_turn_requirements(call, initial, notices=names)
                del container['unsupported']
        self.assertEqual(names, {'newField', 'future'})
        fields['private/path'] = None
        with self.assertRaises(RecordError):
            policy.read_requirements(call, notices=names)
        self.assertEqual(names, {'newField', 'future'})

    def test_pre_resume_observer_refusal_stops_the_assigned_job(self):
        api = APIStub()

        def refuse(child):
            self.assertEqual((child.job,child.process,child.pid), (1000,2000,4000))
            self.assertEqual(api.calls[-1], 'assign')
            raise RecordError('synthetic-policy-unproven')

        with self.assertRaisesRegex(RecordError,'synthetic-policy-unproven'):
            self.start(api,before_resume=refuse)
        self.assertNotIn('resume',api.calls)
        self.assertIn('terminate-job',api.calls)
        for handle in (1000,2000,3000):
            self.assertEqual(api.calls.count(('close',handle)), 1)

    def test_readonly_job_handles_cannot_rebind_the_suspended_child(self):
        for fault in ('foreign-job', 'foreign-pid', 'job-duplicate'):
            with self.subTest(fault=fault):
                events = []
                api = APIStub(fault)
                with self.assertRaises((RecordError, OSError)):
                    self.run_codex_observation(events, api=api)
                self.assertEqual(events, [])
                self.assertNotIn('resume', api.calls)
                self.assertIn('terminate-job', api.calls)
                self.assertEqual(api.calls.count(('close', 2100)), 1)
                self.assertEqual(api.calls.count(('close', 1100)), int(fault != 'job-duplicate'))

    def test_short_lived_unobserved_members_are_reported_at_both_boundaries(self):
        events = []
        result = self.run_codex_observation(
            events, api=APIStub(startup_unobserved=2, turn_unobserved=1))
        self.assertIn('turn', events)
        self.assertIn('verify-turn', events)
        self.assertEqual(result['job_coverage'], {
            'before_turn': {'total': 3, 'active': 1, 'retained': 1, 'unobserved': 2},
            'after_cleanup': {'total': 5, 'active': 0, 'retained': 2, 'unobserved': 3},
        })

    def test_first_turn_rejects_unconfirmed_live_members_after_the_last_policy_read(self):
        for fault in ('late-startup-member', 'unlisted-active-member'):
            with self.subTest(fault=fault):
                events, wire = [], []
                api = APIStub(fault, startup_unobserved=2)
                with self.assertRaisesRegex(RecordError, 'scoped-git-codex-job-coverage-unproven'):
                    self.run_codex_observation(events, api=api, wire=wire)
                self.assertEqual(wire, ['configRequirements/read'])
                self.assertEqual(api.startup_member_reads, 2)
                self.assertNotIn('turn', events)
                self.assertIn('closed', events)

    def test_before_turn_still_rejects_failed_queries_and_impossible_counts(self):
        for fault, post_error, error in (
            ('startup-job-readback', None, OSError),
            ('startup-retained-more-than-total', 'startup-child-as-tool', RecordError),
        ):
            with self.subTest(fault=fault):
                events = []
                with self.assertRaises(error):
                    self.run_codex_observation(events, api=APIStub(fault), post_error=post_error)
                self.assertIn('closed', events)
                self.assertNotIn('turn', events)

    def test_readonly_job_handles_must_prove_end_after_transport_closes(self):
        for fault in ('root-still-alive', 'job-residual', 'job-readback', 'foreign-accounting',
                      'retained-more-than-total', 'counter-regressed', 'child-still-alive'):
            with self.subTest(fault=fault):
                events = []
                api = APIStub(fault, startup_unobserved=2 if fault == 'counter-regressed' else 0)
                with self.assertRaises((RecordError, OSError)):
                    self.run_codex_observation(events, api=api, post_error=fault)
                self.assertIn('closed', events)
                self.assertNotIn('verify-turn', events)
                for handle in (2100, 1100):
                    self.assertEqual(api.calls.count(('close', handle)), 1)

    def test_missing_required_shell_handle_or_access_never_uses_output_as_evidence(self):
        for fault, error in (('missed-child', RecordError), ('member-access-denied', OSError)):
            with self.subTest(fault=fault):
                events = []
                with self.assertRaises(error):
                    self.run_codex_observation(events, api=APIStub(fault, startup_unobserved=1),
                                               post_error='shell-marker-without-native-identity')
                self.assertIn('turn', events)
                self.assertIn('closed', events)
                self.assertNotIn('verify-turn', events)

    def test_actual_turn_frames_reject_foreign_item_and_observer_refusal(self):
        for fault in ('foreign-tool-thread', 'foreign-tool-turn', 'tool-observation-refused'):
            with self.subTest(fault=fault):
                events = []
                with self.assertRaises(RecordError):
                    self.run_codex_observation(events, post_error=fault)
                self.assertIn('closed', events)
                self.assertNotIn('item/started:commandExecution', events)
                self.assertNotIn('verify-turn', events)

    def test_only_owned_pid_list_supplies_retained_child_handles(self):
        for fault in ('short-list', 'foreign-member', 'reused-member-pid'):
            with self.subTest(fault=fault):
                api = APIStub(fault)
                with self.assertRaises(RecordError):
                    self.run_codex_observation([], api=api)
                self.assertNotIn('member-birth', api.calls)
                if fault == 'short-list':
                    self.assertNotIn(('open', 4001), api.calls)
                    self.assertNotIn('resume', api.calls)
                else:
                    self.assertEqual(api.calls.count(('close', 4500)), 1)

    def test_tool_claims_need_matching_native_members_commands_and_effects(self):
        for fault in ('missing-tool-proof', 'foreign-child', 'native-command-mismatch',
                      'missing-command-readback', 'conflicting-command-readback', 'foreign-live-command',
                      'unbound-effect', 'item-without-end', 'changed-command', 'file-path-drift',
                      'outside-file-start', 'outside-command-cwd', 'ambiguous-file-path',
                      'missing-file-effect', 'wrong-file-effect',
                      'file-tool-failed', 'file-tool-overlaps', 'file-tool-renames',
                      'startup-child-as-tool', 'missing-token-proof', 'contradictory-token'):
            with self.subTest(fault=fault):
                events = []
                with self.assertRaises(RecordError):
                    self.run_codex_observation(events, post_error=fault)
                self.assertIn('closed', events)
                self.assertNotIn('verify-turn', events)

    def test_owned_live_token_observation_is_required_before_a_command_can_pass(self):
        for fault in (None, 'token-query-failed', 'token-short-elevation', 'token-list-ambiguous',
                      'elevated-child', 'missing-app-container'):
            with self.subTest(fault=fault):
                api, events = APIStub(fault), []
                if fault is None:
                    self.run_codex_observation(events, api=api)
                    self.assertIn('verify-turn', events)
                    self.assertEqual([call for call in api.calls
                                      if isinstance(call, tuple) and call[0] == 'token-field'],
                                     [('token-field', 20), ('token-field', 21), ('token-field', 29)])
                else:
                    with self.assertRaises(RecordError):
                        self.run_codex_observation(events, api=api)
                    self.assertNotIn('verify-turn', events)
                self.assertIn('closed', events)
                self.assertEqual(api.calls.count(('open-token', 4500)), 1)
                self.assertEqual(api.calls.count(('close', 4600)), 1)
                self.assertEqual(api.calls.count(('close', 4500)), 1)

    def test_managed_reservation_distinguishes_closure_from_start_refusals(self):
        from colvia.platforms.codex_managed_policy import MANAGED_POLICY_ISSUES
        from colvia.platforms import windows_codex_managed_start as managed

        plan = {'work': 'synthetic-work', 'tools': {}}
        current = SimpleNamespace(ref=SimpleNamespace(sha256='a'*64))
        service = SimpleNamespace(
            authority=SimpleNamespace(files=object()), store=object(),
            get=lambda _: (current, {}),
            edit_root=lambda _: r'C:\attempt\edit')
        entry = SimpleNamespace()
        release = {'platform': 'windows', 'architecture': 'x64', 'profile': managed.PROFILE,
                   'runtime_manifest_sha256': 'b'*64}
        fake_channel = SimpleNamespace(owned_closure_proven=True)
        native = SimpleNamespace(open_owned=lambda *a, **k: nullcontext(fake_channel))
        launch = object()

        def run(current, attempt, text, **_):
            self.assertIs(current, launch)
            with attempt.open_owned():
                pass
            self.assertEqual(attempt.child_state(), 'closed')
            raise RecordError(issue)

        def start():
            return managed.start_reserved_codex(entry, service, r'C:\attempt\edit', plan, {}, release,
                                               home=r'C:\private', host_environment={}, observe=lambda: None)

        plan['title'] = 'Change one existing synthetic file.'
        with patch.object(managed, 'qualified_scope', return_value=nullcontext(release)), \
             patch.object(managed, 'WindowsCodexNativeStartup', return_value=native), \
             patch.object(managed, 'guard'), \
             patch.object(managed, '_approved_reservation', return_value=(
                 current, SimpleNamespace(ref=SimpleNamespace(version=4), payload=plan), object())), \
             patch.object(managed, '_prepared_scope', return_value=nullcontext((launch, 'binding', 'registration'))), \
             patch.object(managed, 'run_approved_first_work', side_effect=run):
            for issue in (managed._JOB_CLOSURE, *sorted(MANAGED_POLICY_ISSUES)):
                with self.subTest(issue=issue):
                    if issue == managed._JOB_CLOSURE:
                        with self.assertRaisesRegex(RecordError, 'scoped-git-session-closure-unproven'):
                            start()
                    else:
                        outcome = start()
                        self.assertEqual(outcome, {'closed': True, 'protected': False, 'child': 'closed',
                                                   'reason': 'policy-unproven', 'start_issue': issue})

    def test_arm64_start_materializes_the_denied_pseudonym_store(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from colvia.platforms import windows_codex_managed_start as managed
        from colvia.storage.files import PosixFiles

        payload = {'work': 'synthetic-work', 'tools': {}, 'title': 'Readiness only'}
        release = {'platform': 'windows', 'architecture': 'arm64', 'profile': managed.PROFILE,
                   'runtime_manifest_sha256': 'b'*64, 'protected_code_mode': True,
                   'colvia_file_worker': True}
        record = SimpleNamespace(ref=SimpleNamespace(version=4, sha256='a'*64), payload=payload)
        edit = r'C:\attempt\edit'
        with TemporaryDirectory() as directory:
            root = Path(directory)
            files = PosixFiles()
            service = SimpleNamespace(authority=SimpleNamespace(root=root, files=files), store=object(),
                                      get=lambda _: (record, {}), edit_root=lambda _: edit)

            def prepared(*_args, **_kwargs):
                owner_store = root/'pseudonym-work'
                files.private_directory(owner_store)
                self.assertEqual(list(owner_store.iterdir()), [])
                raise RecordError('synthetic-before-native-launch')

            with patch.object(managed, 'qualified_scope', return_value=nullcontext(release)), \
                 patch.object(managed, 'WindowsCodexNativeStartup'), patch.object(managed, 'guard'), \
                 patch.object(managed, '_approved_reservation', return_value=(record, record, object())), \
                 patch.object(managed, '_prepared_scope', side_effect=prepared) as scope:
                failed = managed.start_reserved_codex(SimpleNamespace(), service, edit, payload, {}, release,
                            home=r'C:\private', host_environment={}, observe=lambda: None)
                self.assertEqual(failed['child'], 'not-launched')
                scope.assert_called_once()
                self.assertTrue((root/'pseudonym-work').is_dir())

    def run_codex_observation(self, events, *, invalid=None, post_error=None, api=None,
                              policy_replies=None, wire=None):
        from colvia.platforms import windows_codex_first_work as work
        from colvia.platforms.windows_codex_scoped_startup import prepare_scope
        from colvia.platforms.windows_codex_startup_channel import StartupChannel

        api = APIStub() if api is None else api
        launch = prepare_scope(work_sha256='a'*64, executable=r'C:\product\bin\codex.exe',
                               edit=r'C:\attempt\edit', scratch=r'C:\attempt\scratch', home=r'C:\private',
                               writes=[r'C:\attempt\edit\a.ts'], protected=[r'C:\original'],
                               native_inventory_sha256='b'*64, host_environment={'SystemRoot':r'C:\Windows'})
        prompt = 'Change the approved synthetic file.'
        suspended = None

        @contextmanager
        def open_job(argv, cwd, environment, *, seconds, before_resume):
            child = self.start(api,before_resume=before_resume)
            channel = StartupChannel(api,child,None,None,None,float('inf'))
            try:
                yield channel
            finally:
                child.close()
                channel.owned_closure_proven = True
                events.append('closed')

        @contextmanager
        def bind(handles, current):
            nonlocal suspended
            self.assertIs(current,launch)
            self.assertEqual(api.calls[-3:], ['assign', ('duplicate', 2000), ('duplicate', 1000)])
            self.assertEqual((handles.process, handles.job, handles.pid), (2100, 1100, 4000))
            self.assertNotIn('resume',api.calls)
            events.append('observe-suspended')
            suspended = work.SuspendedWorkObservation(handles,launch.digest())
            yield suspended
            self.assertIn(('close', 1000),api.calls)
            self.assertNotIn(('close', 1100),api.calls)

        @contextmanager
        def observe(channel, current, thread):
            self.assertEqual(channel.child.pid, suspended.handles.pid)
            self.assertIs(current,launch)
            events.append('verify-observation')
            proof = work.LiveWorkObservation(channel,launch.digest(),thread,
                       *work.observation_digests(launch),True,suspended,True,True)
            yield replace(proof,**{invalid:'0'*64}) if invalid else proof

        def startup(channel, current):
            self.assertEqual(events,['observe-suspended'])
            self.assertEqual(channel.child.pid, suspended.handles.pid)
            self.assertIn('resume',api.calls)
            if post_error == 'startup-child-as-tool':
                api.turn_active = True
            events.append('initialize')
            channel.thread_id = 'synthetic-thread'
            return channel.thread_id, None

        responses = iter(policy_replies if policy_replies is not None else ())

        def send_wire(channel, packet):
            method = packet['method']
            if method == 'turn/start':
                if wire is not None:
                    wire.append(method)
                return send_turn(channel, packet)
            if method == 'configRequirements/read':
                if 'watch-turn' in events and not channel.work_turn_finished:
                    api.startup_policy_confirmed = True
                if wire is not None:
                    wire.append(method)
                    if channel.work_turn_finished:
                        channel.frames.put_nowait({'method': 'thread/status/changed',
                            'params': {'threadId': channel.thread_id, 'status': {'type': 'idle'}}})
                result = next(responses) if policy_replies is not None else {
                    'requirements': None, 'supportsIndependentSpeedModes': True,
                }
                if result is None:
                    channel.frames.put_nowait({'id': packet['id'], 'error': {'code': -32603}})
                    return
            elif method == 'initialized':
                return
            elif method == 'initialize':
                events.append('initialize')
                result = {'platformFamily': 'windows', 'platformOs': 'windows',
                          'codexHome': str(launch.home)}
            elif method == 'account/read':
                result = {'account': {'type': 'chatgpt', 'planType': 'plus'}}
            elif method == 'config/read':
                from colvia.platforms import windows_codex_scoped_startup as scoped
                result = {
                    'layers': [{'name': {'type': 'sessionFlags'}, 'config': {}}],
                    'config': {'windows': {'sandbox': 'mxc'}, 'approval_policy': 'never',
                               'default_permissions': scoped.PROFILE,
                               'permissions': {scoped.PROFILE: scoped._policy(launch)},
                               'forced_login_method': 'chatgpt', 'mcp_servers': {},
                               'project_doc_max_bytes': 0, 'web_search': 'disabled',
                               'suppress_unstable_features_warning': True,
                               'features': dict.fromkeys(scoped._DENIED_FEATURES, False)
                               | {'skip_host_skill_discovery': True}},
                }
            elif method == 'experimentalFeature/list':
                result = {'data': [], 'nextCursor': None}
            elif method == 'windowsSandbox/readiness':
                result = {'status': 'ready'}
            elif method == 'mcpServerStatus/list':
                result = {'data': [], 'nextCursor': None}
            elif method == 'thread/start':
                wire.append(method)
                ident = 'synthetic-thread'
                result = {'thread': {'id': ident, 'sessionId': ident, 'ephemeral': True},
                          'activePermissionProfile': {'id': work.PROFILE, 'extends': None},
                          'approvalPolicy': 'never', 'cwd': str(launch.edit), 'instructionSources': [],
                          'modelProvider': 'openai', 'runtimeWorkspaceRoots': [str(launch.edit)]}
            else:
                self.fail(method)
            channel.frames.put_nowait({'id': packet['id'], 'result': result})

        def send_turn(channel, packet):
            self.assertEqual(packet['method'], 'turn/start')
            self.assertEqual(packet['params']['input'][0]['text'], prompt)
            events.append('turn')
            api.turn_active = True
            turn = {'id': 'synthetic-turn', 'status': 'inProgress'}
            channel.frames.put_nowait({'id': packet['id'], 'result': {'turn': turn}})
            channel.frames.put_nowait({'method': 'turn/started',
                                       'params': {'threadId': channel.thread_id, 'turn': turn}})
            for kind in ('commandExecution', 'fileChange', 'agentMessage'):
                item = {'type': kind, 'id': kind + '-1'}
                if kind == 'commandExecution':
                    cwd = r'C:\original' if post_error == 'outside-command-cwd' else str(launch.edit)
                    item.update(command='approved-command', cwd=cwd)
                if kind == 'fileChange':
                    path = {'outside-file-start': 'other.ts',
                            'ambiguous-file-path': '../edit/a.ts'}.get(post_error, 'a.ts')
                    move_path = 'other.ts' if post_error == 'file-tool-renames' else None
                    item.update(changes=[{'path': path, 'diff': '+synthetic',
                                          'kind': {'type': 'update', 'move_path': move_path}}])
                for method in ('item/started', 'item/completed'):
                    current = dict(item)
                    if kind == 'fileChange':
                        current['status'] = 'inProgress' if method == 'item/started' else 'completed'
                        if method == 'item/completed' and post_error == 'file-tool-failed':
                            current['status'] = 'failed'
                    if method == 'item/completed' and kind == 'commandExecution':
                        if post_error == 'shell-marker-without-native-identity':
                            current.update(aggregatedOutput='synthetic output marker', status='completed', exitCode=0)
                        if post_error in ('item-without-end', 'file-tool-overlaps'):
                            continue
                        if post_error == 'changed-command':
                            current['command'] = 'different-command'
                    if method == 'item/completed' and kind == 'fileChange' and post_error == 'file-path-drift':
                        current['changes'] = [dict(item['changes'][0], path='other.ts')]
                    channel.frames.put_nowait({'method': method, 'params': {
                        'threadId': 'foreign' if post_error == 'foreign-tool-thread' else channel.thread_id,
                        'turnId': 'foreign' if post_error == 'foreign-tool-turn' else turn['id'], 'item': current,
                    }})
            channel.frames.put_nowait({'method': 'turn/completed', 'params': {
                'threadId': channel.thread_id, 'turn': dict(turn, status='completed')}})

        @contextmanager
        def watch_turn(live, authorization, challenge):
            self.assertEqual(live.thread_id,'synthetic-thread')
            self.assertIs(authorization,approval)
            events.append('watch-turn')

            def finish(thread, turn, job, members, turn_members, claims, file_effects, *, job_coverage):
                self.assertEqual(events[-1], 'closed')
                self.assertEqual(job, work.JobSnapshot(2 + api.startup_unobserved + api.turn_unobserved, 0, True))
                self.assertEqual(len(members), int(api.fail != 'missed-child'))
                self.assertEqual(turn_members, () if post_error == 'startup-child-as-tool' else members)
                if members:
                    self.assertEqual((members[0].pid, members[0].creation_filetime), (4001, 4 << 32 | 5))
                with self.assertRaises(TypeError):
                    job_coverage['before_turn'] = None
                self.assertNotIn(('close', 4500), api.calls)
                self.assertEqual(tuple(kind for kind, _ in claims), ('commandExecution', 'fileChange'))
                counted = job.total - int(post_error == 'foreign-accounting')
                coverage = {stage: sample.record() for stage, sample in job_coverage.items()}
                if post_error == 'coverage-evidence-conflict':
                    coverage['after_cleanup']['unobserved'] += 1
                events.append('finish-observation')
                child = members[0] if members else work.JobMemberIdentity(4001, 4 << 32 | 5, '6'*64)
                if post_error == 'foreign-child':
                    child = replace(child, creation_filetime=1)
                effects = '' if post_error == 'unbound-effect' else '2'*64
                native_command = '3'*64 if post_error == 'native-command-mismatch' else '4'*64
                expected_token = work.PrimaryTokenObservation(
                    api.fail == 'elevated-child', False, api.fail != 'missing-app-container',
                    post_error == 'contradictory-token', (4, 1, 4))
                if post_error == 'wrong-file-effect':
                    with self.assertRaises(TypeError):
                        file_effects[claims[1][1]] = '5'*64
                tools = (
                    work.ToolObservation(
                        claims[0][1], effects, child, native_command, '4'*64,
                        None if post_error == 'missing-token-proof' else expected_token),
                    work.ToolObservation(claims[1][1], '5'*64 if post_error == 'wrong-file-effect'
                                         else file_effects[claims[1][1]]),
                )
                if post_error == 'missing-tool-proof':
                    tools = tools[:1]
                binding = work.schema.digest({
                    'purpose': ('colvia-windows-codex-post-turn-v4' if post_error == 'legacy-turn-receipt'
                                else 'colvia-windows-codex-post-turn-v5'),
                    'challenge':challenge,
                    'launch_sha256':approval.launch_sha256,'work_sha256':approval.work_sha256,
                    'manifest_sha256':approval.manifest_sha256,'prompt_sha256':approval.prompt_sha256,
                    'configuration_sha256':live.configuration_sha256,'scope_sha256':live.scope_sha256,
                    'thread_sha256':work.schema.digest(thread),
                    'turn_sha256':work.schema.digest('foreign' if post_error=='foreign-turn' else turn),
                    'job':{'total':counted, 'active':job.active, 'root_exited':job.root_exited},
                    'job_coverage': coverage,
                    'members':[member.record() for member in members],
                    'turn_members':[member.record() for member in turn_members],
                    'tools':[tool.record() for tool in tools],
                })
                raw = b'example-test-only-native-observation'
                if post_error=='missing-evidence':
                    raw = b''
                elif post_error=='oversized-evidence':
                    raw = bytes(65537)
                return work.TurnObservation(binding, raw, tools)
            def observe_tool_item(thread, turn, method, item, live_members):
                self.assertEqual((thread, turn), ('synthetic-thread', 'synthetic-turn'))
                if api.fail != 'missed-child':
                    self.assertEqual([(member.handle, member.identity.pid) for member in live_members],
                                     [(4500, 4001)])
                if post_error == 'tool-observation-refused':
                    raise RecordError('observation-refused')
                events.append(method + ':' + item['type'])
                if (method == 'item/started' and item['type'] == 'commandExecution' and live_members
                        and post_error not in ('missing-command-readback', 'startup-child-as-tool')):
                    identity = live_members[0].identity
                    if post_error == 'foreign-live-command':
                        return replace(identity, creation_filetime=1)
                    return identity

            yield SimpleNamespace(finish=finish, observe_tool_item=(
                None if post_error == 'missing-tool-observer' else observe_tool_item))

        def verify_turn(binding, raw):
            events.append('verify-turn')
            if post_error=='numeric-verdict':
                return 1
            return raw==b'example-test-only-native-observation' and post_error!='unproven'

        if post_error!='missing-watch':
            observe.watch_turn = watch_turn
        if post_error!='missing-verifier':
            observe.verify_turn = verify_turn
        observe.before_resume = bind
        approval = work.WorkAuthorization(launch.digest(),launch.work_sha256,work.schema.digest(prompt),'c'*64)
        native = SimpleNamespace(hold_inputs=lambda _:nullcontext(),open_owned=open_job)
        start = patch.object(work,'inspect_startup',side_effect=startup) if policy_replies is None else nullcontext()
        with start, patch.object(C, 'get_last_error', return_value=5 if api.fail == 'token-list-ambiguous' else 0,
                          create=True), patch.object(C, 'set_last_error', create=True), \
             patch('colvia.platforms.windows_codex_job_command.read_owned_command',
                   return_value=('9' if post_error == 'conflicting-command-readback' else '4')*64), \
             patch.object(StartupChannel, '_send', send_wire):
            def read_projection(path):
                self.assertEqual(path, launch.writes[0])
                changed = 'item/started:fileChange' in events and post_error != 'missing-file-effect'
                return b'synthetic edited target' if changed else b'synthetic original target'

            return work.run_approved_first_work(launch, native, prompt, qualify=lambda _:nullcontext(approval),
                                                observe=observe, read_projection=read_projection)



if __name__=='__main__':unittest.main()
