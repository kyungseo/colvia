"""Owned Windows child/job handles for bounded subprocess closure.

This is process containment, NOT a filesystem/network sandbox or permission grant.
A child starts suspended, joins its own non-breakaway job, then resumes. Only the
three explicit stream handles inherit when streams are supplied. An interactive
console inherits none. Observer PID lookups are limited to this owned Job.
"""
import ctypes as C
import subprocess
from dataclasses import dataclass, field
from ntpath import normcase
from os.path import samefile
from hashlib import sha256
from ..codec import RecordError,require
from ..storage.windows import API,local_path


_JOB_MEMBER_LIMIT = 64
_QUERY_AND_WAIT = 0x101000  # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION
_OBSERVATION_ERROR = 'windows-job-observation-unproven'
_TOKEN_ERROR = 'windows-job-token-observation-unproven'


def command_line(args):
    require(type(args) in (list,tuple) and args and all(type(a) is str and '\0' not in a for a in args),'windows-child-arguments')
    executable=local_path(args[0]);require(executable.lower().endswith('.exe'),'windows-native-executable-required')
    value=subprocess.list2cmdline(args)
    require(len(value.encode('utf-16-le'))//2<32767,'windows-child-command-limit')
    return executable,value


def environment_block(env):
    require(type(env) is dict and len(env)<=4096,'windows-child-environment')
    require(all(type(k) is str and type(v) is str for k,v in env.items()),'windows-child-environment')
    seen=set();entries=[]
    for key,value in sorted(env.items(),key=lambda kv:kv[0].casefold()):
        require(type(key) is str and key and '=' not in key and '\0' not in key and type(value) is str and '\0' not in value,'windows-child-environment')
        require(key.casefold() not in seen,'windows-child-environment-alias');seen.add(key.casefold());entries.append(key+'='+value)
    raw='\0'.join(entries)+'\0\0'
    require(len(raw.encode('utf-16-le'))<=2*1024*1024,'windows-child-environment-limit')
    return raw


class JobAPI(API):
    def __init__(self):
        super().__init__();W=self.W
        class Startup(C.Structure):
            _fields_=[('cb',W.DWORD),('reserved',W.LPWSTR),('desktop',W.LPWSTR),('title',W.LPWSTR),
                ('x',W.DWORD),('y',W.DWORD),('xsize',W.DWORD),('ysize',W.DWORD),('xchars',W.DWORD),('ychars',W.DWORD),
                ('fill',W.DWORD),('flags',W.DWORD),('show',W.WORD),('reserved2size',W.WORD),('reserved2',C.c_void_p),
                ('stdin',W.HANDLE),('stdout',W.HANDLE),('stderr',W.HANDLE)]
        class ExtendedStartup(C.Structure):_fields_=[('startup',Startup),('attributes',C.c_void_p)]
        class Process(C.Structure):_fields_=[('process',W.HANDLE),('thread',W.HANDLE),('pid',W.DWORD),('tid',W.DWORD)]
        class BasicLimit(C.Structure):
            _fields_=[('process_time',C.c_longlong),('job_time',C.c_longlong),('flags',W.DWORD),('minimum',C.c_size_t),
                ('maximum',C.c_size_t),('active',W.DWORD),('affinity',C.c_size_t),('priority',W.DWORD),('scheduling',W.DWORD)]
        class IO(C.Structure):_fields_=[(name,C.c_ulonglong) for name in ('read_ops','write_ops','other_ops','read_bytes','write_bytes','other_bytes')]
        class Limits(C.Structure):
            _fields_=[('basic',BasicLimit),('io',IO),('process_memory',C.c_size_t),('job_memory',C.c_size_t),('peak_process',C.c_size_t),('peak_job',C.c_size_t)]
        class Accounting(C.Structure):
            _fields_=[('user',C.c_longlong),('kernel',C.c_longlong),('period_user',C.c_longlong),('period_kernel',C.c_longlong),
                      ('page_faults',W.DWORD),('total',W.DWORD),('active',W.DWORD),('terminated',W.DWORD)]
        self.Startup,self.ExtendedStartup,self.Process,self.Limits,self.Accounting=Startup,ExtendedStartup,Process,Limits,Accounting
        for name,result,args in (
            ('CreatePipe',W.BOOL,(C.POINTER(W.HANDLE),C.POINTER(W.HANDLE),C.c_void_p,W.DWORD)),
            ('CreateJobObjectW',W.HANDLE,(C.c_void_p,W.LPCWSTR)),
            ('CreateIoCompletionPort',W.HANDLE,(W.HANDLE,W.HANDLE,C.c_size_t,W.DWORD)),
            ('GetQueuedCompletionStatus',W.BOOL,(W.HANDLE,C.POINTER(W.DWORD),C.POINTER(C.c_size_t),
                                                C.POINTER(C.c_void_p),W.DWORD)),
            ('SetInformationJobObject',W.BOOL,(W.HANDLE,C.c_int,C.c_void_p,W.DWORD)),
            ('AssignProcessToJobObject',W.BOOL,(W.HANDLE,W.HANDLE)),
            ('GetProcessId',W.DWORD,(W.HANDLE,)),
            ('OpenProcess',W.HANDLE,(W.DWORD,W.BOOL,W.DWORD)),
            ('GetProcessTimes',W.BOOL,(W.HANDLE,*(C.POINTER(W.FILETIME),)*4)),
            ('QueryFullProcessImageNameW',W.BOOL,(W.HANDLE,W.DWORD,W.LPWSTR,C.POINTER(W.DWORD))),
            ('IsProcessInJob',W.BOOL,(W.HANDLE,W.HANDLE,C.POINTER(W.BOOL))),
            ('QueryInformationJobObject',W.BOOL,(W.HANDLE,C.c_int,C.c_void_p,W.DWORD,C.c_void_p)),
            ('TerminateJobObject',W.BOOL,(W.HANDLE,W.UINT)),('TerminateProcess',W.BOOL,(W.HANDLE,W.UINT)),
            ('InitializeProcThreadAttributeList',W.BOOL,(C.c_void_p,W.DWORD,W.DWORD,C.POINTER(C.c_size_t))),
            ('UpdateProcThreadAttribute',W.BOOL,(C.c_void_p,W.DWORD,C.c_size_t,C.c_void_p,C.c_size_t,C.c_void_p,C.c_void_p)),
            ('DeleteProcThreadAttributeList',None,(C.c_void_p,)),
            ('SetHandleInformation',W.BOOL,(W.HANDLE,W.DWORD,W.DWORD)),
            ('CreateProcessW',W.BOOL,(W.LPCWSTR,W.LPWSTR,C.c_void_p,C.c_void_p,W.BOOL,W.DWORD,C.c_void_p,W.LPCWSTR,C.c_void_p,C.POINTER(Process))),
            ('ResumeThread',W.DWORD,(W.HANDLE,)),('WaitForSingleObject',W.DWORD,(W.HANDLE,W.DWORD)),
            ('GetExitCodeProcess',W.BOOL,(W.HANDLE,C.POINTER(W.DWORD)))):
            self.bind(self.kernel,name,result,args)
        self.bind(self.adv, 'IsTokenRestricted', W.BOOL, (W.HANDLE,))

    def primary_token_observation(self, process):
        token = self.W.HANDLE()
        self.ok(self.OpenProcessToken(process, 0x0008, C.byref(token)))  # TOKEN_QUERY
        try:
            flags = []
            lengths = []
            for kind, allowed_lengths in ((20, (4,)), (21, (1, 4)), (29, (4,))):
                raw, length = self.W.DWORD(), self.W.DWORD()
                self.ok(self.GetTokenInformation(token, kind, C.byref(raw), C.sizeof(raw),
                                                 C.byref(length)))
                count = length.value
                require(count in allowed_lengths, _TOKEN_ERROR)
                # The one-byte form was observed only for TokenHasRestrictions.
                flags.append(bool(raw.value & 0xff if count == 1 else raw.value))
                lengths.append(count)
            C.set_last_error(0)
            restricted = bool(self.IsTokenRestricted(token))
            if not restricted:
                require(C.get_last_error() == 0, _TOKEN_ERROR)
            return PrimaryTokenObservation(*flags, restricted, tuple(lengths))
        finally:
            self.close(token.value)

    def pipe(self):
        read=self.W.HANDLE();write=self.W.HANDLE();self.ok(self.CreatePipe(C.byref(read),C.byref(write),None,0))
        return read.value,write.value

    def read_pipe(self,handle,limit):
        require(type(limit) is int and 0<limit<=65536,'windows-pipe-read-limit')
        raw=C.create_string_buffer(limit);count=self.W.DWORD()
        if not self.ReadFile(handle,raw,limit,C.byref(count),None):
            error=C.get_last_error()
            if error==109:return b''
            raise C.WinError(error)
        require(count.value<=limit,'windows-pipe-read-limit');return raw.raw[:count.value]

    def write_pipe(self,handle,raw):
        require(type(raw) is bytes and 0<len(raw)<=65536,'windows-pipe-write-limit')
        value=C.create_string_buffer(raw);count=self.W.DWORD();self.ok(self.WriteFile(handle,value,len(raw),C.byref(count),None))
        require(0<count.value<=len(raw),'windows-pipe-write-limit');return count.value

    def start(self,args,cwd,env,streams,*,created=lambda *_:None,before_resume=None,parent_job=None):
        executable,line=command_line(args);cwd=local_path(cwd);environment=C.create_unicode_buffer(environment_block(env))
        require(streams is None or len(streams)==3 and len(set(streams))==3,'windows-child-stream-handles')
        job=self.CreateJobObjectW(None,None);self.ok(job)
        info=self.Process();attributes=None;initialized=False;assigned=False;inherited=[];transferred=False
        try:
            limits=self.Limits();limits.basic.flags=0x2000 # KILL_ON_JOB_CLOSE; no breakaway.
            self.ok(self.SetInformationJobObject(job,9,C.byref(limits),C.sizeof(limits)))
            if streams is None:
                # An interactive console has no inherited stream handles and
                # uses the same suspended Job assignment as the pipe path.
                startup=self.Startup();startup.cb=C.sizeof(startup)
                self.ok(self.CreateProcessW(executable,C.create_unicode_buffer(line),None,None,False,0x414,
                                           environment,cwd,C.byref(startup),C.byref(info)))
            else:
                needed=C.c_size_t();self.InitializeProcThreadAttributeList(None,1,0,C.byref(needed))
                require(0<needed.value<=1024*1024,'windows-child-attribute-size')
                attributes=C.create_string_buffer(needed.value)
                self.ok(self.InitializeProcThreadAttributeList(attributes,1,0,C.byref(needed)));initialized=True
                handles=(self.W.HANDLE*3)(*streams)
                for h in streams:self.ok(self.SetHandleInformation(h,1,1));inherited.append(h)
                self.ok(self.UpdateProcThreadAttribute(attributes,0,0x20002,handles,C.sizeof(handles),None,None))
                startup=self.ExtendedStartup();startup.startup.cb=C.sizeof(startup);startup.startup.flags=0x100
                startup.startup.stdin,startup.startup.stdout,startup.startup.stderr=streams
                startup.attributes=C.cast(attributes,C.c_void_p)
                # CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT | EXTENDED_STARTUPINFO_PRESENT | CREATE_NO_WINDOW.
                self.ok(self.CreateProcessW(executable,C.create_unicode_buffer(line),None,None,True,0x08080404,
                                           environment,cwd,C.byref(startup),C.byref(info)))
            created(int(info.pid))
            # Remove temporary inheritable flags before any child instruction can
            # run; failure here is handled while the child remains suspended.
            for h in inherited:self.ok(self.SetHandleInformation(h,1,0))
            inherited=[]
            if initialized:self.DeleteProcThreadAttributeList(attributes);initialized=False
            if parent_job is not None:
                # Nested Jobs must be assigned from the root down. The inner
                # Job provides an independent completion and cancellation boundary.
                self.ok(self.AssignProcessToJobObject(parent_job,info.process))
            self.ok(self.AssignProcessToJobObject(job,info.process));assigned=True
            child=Child(self,job,info.process,int(info.pid))
            # Borrowed handles identify this exact assigned, still suspended child.
            # Ownership remains here until the launch succeeds.
            if before_resume is not None:
                before_resume(child)
            require(self.ResumeThread(info.thread)!=0xffffffff,'windows-child-resume-failed')
            self.close(info.thread);info.thread=None
            transferred=True
            return child
        except BaseException:
            if info.process:
                # This exact owned process may still be suspended if assignment
                # failed. Never leave a suspended orphan or guess another PID.
                result=self.TerminateJobObject(job,1) if assigned else self.TerminateProcess(info.process,1)
                if not result or self.WaitForSingleObject(info.process,5000)!=0:
                    raise RecordError('windows-child-spawn-closure-unknown') from None
            raise
        finally:
            cleanup=[]
            for h in inherited:cleanup.append(lambda h=h:self.ok(self.SetHandleInformation(h,1,0)))
            if initialized:cleanup.append(lambda:self.DeleteProcThreadAttributeList(attributes))
            if info.thread:cleanup.append(lambda:self.close(info.thread))
            if not transferred:
                if info.process:cleanup.append(lambda:self.close(info.process))
                cleanup.append(lambda:self.close(job))
            failure=None
            for action in cleanup:
                try:action()
                except BaseException as exc:failure=exc
            if failure is not None:raise RecordError('windows-child-cleanup-unknown') from failure



class Child:
    def __init__(self,api,job,process,pid):self.api,self.job,self.process,self.pid=api,job,process,pid
    def active(self):
        value=self.api.Accounting();self.api.ok(self.api.QueryInformationJobObject(self.job,1,C.byref(value),C.sizeof(value),None));return value.active
    def exited(self):
        result=self.api.WaitForSingleObject(self.process,0)
        require(result in (0,258),'windows-child-wait-failed');return result==0
    def code(self):
        require(self.exited() and self.active()==0,'windows-child-closure-unproven')
        code=self.api.W.DWORD();self.api.ok(self.api.GetExitCodeProcess(self.process,C.byref(code)));return int(code.value)
    def contains_process(self, pid, executable, *, architecture=None):
        """Verify the waiting process belongs to this exact job and image."""
        a = self.api
        require(type(pid) is int and 1 < pid <= 0xffffffff and pid != self.pid,
                'windows-child-identity-invalid')
        process = a.OpenProcess(_QUERY_AND_WAIT, False, pid)
        a.ok(process)
        try:
            member = a.W.BOOL()
            a.ok(a.IsProcessInJob(process, self.job, C.byref(member)))
            if not member.value or a.WaitForSingleObject(process, 0) != 258:
                return False
            if architecture is not None:
                from .windows_architecture import native_group_process

                if native_group_process(process) != architecture:
                    return False
            return self._has_image(process,executable)
        finally:
            a.close(process)

    def has_image(self, executable):
        """Verify the primary process image using its owned, already assigned Job handle."""
        return self._has_image(self.process,executable)

    def _has_image(self, process, executable):
        a = self.api
        path = C.create_unicode_buffer(32768)
        length = a.W.DWORD(len(path))
        a.ok(a.QueryFullProcessImageNameW(process, 0, path, C.byref(length)))
        image = path.value
        if image.startswith('\\\\?\\'):
            image = image[4:]
        with a.ancestors(image), a.ancestors(executable), a.opened(image, share=1) as live, a.opened(executable, share=1) as known:
            return a.state(live,image)['identity'] == a.state(known,executable)['identity']

    def duplicate_observation_handles(self):
        current = self.api.GetCurrentProcess()

        def duplicate(handle, access):
            result = self.api.W.HANDLE()
            self.api.ok(self.api.DuplicateHandle(current, handle, current, C.byref(result), access, False, 0))
            return result.value

        process = duplicate(self.process, _QUERY_AND_WAIT)
        try:
            job = duplicate(self.job, 0x0004)  # JOB_OBJECT_QUERY
        except BaseException:
            self.api.close(process)
            raise
        return ObservationHandles(self.api, process, job, self.pid)

    def stop(self):self.api.ok(self.api.TerminateJobObject(self.job,1))
    def close(self):
        try:self.api.close(self.process)
        finally:self.api.close(self.job)


class StartupProcessEvents:
    """Creation notifications for the exact Job while its root is suspended."""

    _KEY = 0x43564A
    _NEW_PROCESS = 6
    _ASSOCIATE_COMPLETION_PORT = 7

    def __init__(self, child):
        self.api = api = child.api
        self.port = api.ok(api.CreateIoCompletionPort(C.c_void_p(-1), None, 0, 1))

        class Association(C.Structure):
            _fields_ = [('key', C.c_void_p), ('port', api.W.HANDLE)]

        association = Association(self._KEY, self.port)
        try:
            api.ok(api.SetInformationJobObject(child.job, self._ASSOCIATE_COMPLETION_PORT,
                                                 C.byref(association), C.sizeof(association)))
        except BaseException:
            self.close()
            raise

    def next_process(self):
        kind, key, process = self.api.W.DWORD(), C.c_size_t(), C.c_void_p()
        ready = self.api.GetQueuedCompletionStatus(self.port, C.byref(kind), C.byref(key),
                                                        C.byref(process), 10)
        if not ready:
            error = C.get_last_error()
            if error == 258:  # WAIT_TIMEOUT
                return None
            raise C.WinError(error)
        require(key.value == self._KEY, _OBSERVATION_ERROR)
        if kind.value != self._NEW_PROCESS:
            return None
        require(type(process.value) is int and 1 < process.value <= 0xffffffff, _OBSERVATION_ERROR)
        return process.value

    def close(self):
        self.api.close(self.port)


@dataclass(frozen=True)
class JobSnapshot:
    total: int
    active: int
    root_exited: bool


def checked_os_call(check, call, *args, **kwargs):
    """Keep the original OS error and the first fixed diagnostic label."""
    try:
        return call(*args, **kwargs)
    except OSError as error:
        if getattr(error, 'colvia_observation_check', None) is None:
            error.colvia_observation_check = check
        raise


def _process_filetimes(api, handle):
    birth, exited, kernel, user = (api.W.FILETIME() for _ in range(4))
    checked_os_call('job.process-times',
                    lambda: api.ok(api.GetProcessTimes(handle, C.byref(birth), C.byref(exited),
                                                       C.byref(kernel), C.byref(user))))
    return (birth.dwLowDateTime | (birth.dwHighDateTime << 32),
            exited.dwLowDateTime | (exited.dwHighDateTime << 32))


def _same_handle_exit_status(api, handle, pid, creation, job_members, *, previous_exit=0):
    """Classify only the process already bound to this Job by open_member."""
    wait = api.WaitForSingleObject(handle, 0)
    if wait == 258:
        # A terminating process can have an exit timestamp before its handle
        # signals. Give the same held handle one bounded wait.
        wait = api.WaitForSingleObject(handle, 20)
    if wait == 258:
        return 'live'
    if wait != 0:
        return 'unproven'
    try:
        birth, ended = _process_filetimes(api, handle)
        if (birth == creation and ended >= creation > 0
                and previous_exit in (0, ended) and pid not in job_members()):
            return 'exited'
    except (OSError, RecordError):
        pass
    return 'unproven'


def _system_console_identity(image, expected):
    # Compare the OS path spelling first. Only the same System32 file can
    # substitute for its exact path digest in the startup-only allowlist.
    if expected is not None and image != expected and normcase(image) == normcase(expected) and samefile(image, expected):
        return sha256(expected.encode('utf-16-le')).hexdigest()
    return None


def _member_identity(api, handle, pid, *, job_members=None, expected_console=None):
    creation, previous_exit = _process_filetimes(api, handle)
    image = C.create_unicode_buffer(32768)
    length = api.W.DWORD(len(image))
    try:
        checked_os_call('job.process-image',
                        lambda: api.ok(api.QueryFullProcessImageNameW(handle, 0, image, C.byref(length))))
    except OSError as error:
        # Windows also returns ERROR_GEN_FAILURE for an image read racing
        # with exit. These codes alone say nothing about the member's identity.
        if (job_members is None or getattr(error, 'winerror', None) not in (5, 31)
                or creation <= 0):
            raise
        exit_status = _same_handle_exit_status(
            api, handle, pid, creation, job_members, previous_exit=previous_exit)
        if exit_status != 'exited':
            raise
        return None  # Closed process with no usable image identity.
    image_bytes = image.value.encode('utf-16-le')
    require(creation > 0 and 0 < length.value < len(image)
            and length.value * 2 == len(image_bytes), _OBSERVATION_ERROR)
    return JobMemberIdentity(pid, creation, sha256(image_bytes).hexdigest(),
                             _system_console_identity(image.value, expected_console))


class ObservationHandles:
    """Non-inheritable query handles for the exact owned process and Job."""

    def __init__(self, api, process, job, pid):
        self._api, self.process, self.job, self.pid = api, process, job, pid

    def matches_assigned_child(self):
        member = self._api.W.BOOL()
        self._api.ok(self._api.IsProcessInJob(self.process, self.job, C.byref(member)))
        return bool(member.value) and self._api.GetProcessId(self.process) == self.pid

    def members(self):
        api = self._api
        require(self.job is not None, 'windows-job-observation-closed')

        class ProcessList(C.Structure):
            _fields_ = [('assigned', api.W.DWORD), ('returned', api.W.DWORD),
                        ('pids', C.c_size_t * _JOB_MEMBER_LIMIT)]

        value = ProcessList()
        api.ok(api.QueryInformationJobObject(self.job, 3, C.byref(value), C.sizeof(value), None))
        require(value.assigned == value.returned and value.returned <= _JOB_MEMBER_LIMIT,
                _OBSERVATION_ERROR)
        pids = tuple(value.pids[:value.returned])
        require(len(set(pids)) == len(pids) and all(1 < pid <= 0xffffffff for pid in pids),
                _OBSERVATION_ERROR)
        return pids

    def open_member(self, pid, *, confirm_exited_image=False, expected_console=None):
        require(self.job is not None and self.process is not None, 'windows-job-observation-closed')
        require(type(pid) is int and 1 < pid <= 0xffffffff and pid != self.pid, _OBSERVATION_ERROR)
        # Bind the live process before another Job census can race with exit.
        api = self._api
        process = checked_os_call('job.open-process',
                                  lambda: api.ok(api.OpenProcess(_QUERY_AND_WAIT, False, pid)))
        try:
            match = api.W.BOOL()
            checked_os_call('job.process-membership',
                            lambda: api.ok(api.IsProcessInJob(process, self.job, C.byref(match))))
            require(bool(match.value) and api.GetProcessId(process) == pid
                    and api.WaitForSingleObject(process, 0) == 258, _OBSERVATION_ERROR)
            identity = _member_identity(
                api, process, pid, job_members=self.members if confirm_exited_image else None,
                expected_console=expected_console)
            if identity is not None:
                if pid not in self.members():
                    # An absent PID alone gives no evidence. Retain the
                    # identified process only if its held handle proves exit.
                    require(_same_handle_exit_status(api, process, pid, identity.creation_filetime,
                                                     self.members) == 'exited', _OBSERVATION_ERROR)
                return RetainedJobMember(self, process, identity)
        except BaseException:
            api.close(process)
            raise
        api.close(process)
        return None

    def creation_filetime(self):
        api = self._api
        birth, exited, kernel, user = (api.W.FILETIME() for _ in range(4))
        api.ok(api.GetProcessTimes(self.process, C.byref(birth), C.byref(exited), C.byref(kernel), C.byref(user)))
        created = birth.dwLowDateTime | (birth.dwHighDateTime << 32)
        require(created > 0, _OBSERVATION_ERROR)
        return created

    def snapshot(self):
        api = self._api
        require(self.process is not None and self.job is not None, 'windows-job-observation-closed')
        value = api.Accounting()
        api.ok(api.QueryInformationJobObject(self.job, 1, C.byref(value), C.sizeof(value), None))
        status = api.WaitForSingleObject(self.process, 0)
        require(status in (0, 258) and 0 < value.total and value.active <= value.total,
                'windows-job-observation-unproven')
        return JobSnapshot(value.total, value.active, status == 0)

    def close(self):
        process, job = self.process, self.job
        self.process = self.job = None
        try:
            if process is not None:
                self._api.close(process)
        finally:
            if job is not None:
                self._api.close(job)


@dataclass(frozen=True, order=True)
class JobMemberIdentity:
    pid: int
    creation_filetime: int
    image_path_sha256: str
    verified_console_sha256: str | None = field(default=None, compare=False, repr=False)

    def record(self):
        return {'pid': self.pid, 'creation_filetime': self.creation_filetime,
                'image_path_sha256': self.image_path_sha256}


@dataclass(frozen=True)
class PrimaryTokenObservation:
    elevated: bool
    has_restrictions: bool
    app_container: bool
    restricting_sids: bool
    return_lengths: tuple[int, int, int]

    def record(self):
        return {'elevated': self.elevated, 'has_restrictions': self.has_restrictions,
                'app_container': self.app_container, 'restricting_sids': self.restricting_sids,
                'return_lengths': list(self.return_lengths)}


class RetainedJobMember:
    def __init__(self, owner, handle, identity):
        self._owner, self._api = owner, owner._api
        self.handle, self.identity = handle, identity
        self._observed_token = None
        self._observed_command_sha256 = None

    def exited(self):
        status = self._api.WaitForSingleObject(self.handle, 0)
        require(status in (0, 258), _OBSERVATION_ERROR)
        return status == 0

    def exit_code(self):
        require(self.exited(), _OBSERVATION_ERROR)
        code = self._api.W.DWORD()
        self._api.ok(self._api.GetExitCodeProcess(self.handle, C.byref(code)))
        return int(code.value)

    def confirm_identity(self):
        self._require_live_member()
        identity = _member_identity(self._api, self.handle, self.identity.pid)
        self._require_live_member()
        require(identity == self.identity, _OBSERVATION_ERROR)
        return identity

    def exit_filetime(self):
        require(self.exited(), _OBSERVATION_ERROR)
        birth, ended = _process_filetimes(self._api, self.handle)
        require(birth == self.identity.creation_filetime and ended >= birth, _OBSERVATION_ERROR)
        return ended

    @property
    def observed_token(self):
        return self._observed_token

    @property
    def observed_command_sha256(self):
        return self._observed_command_sha256

    def observe_command_sha256(self, system_root, *, expected=None):
        # Read the complete UTF-16 command while the retained child is live.
        from .windows_codex_job_command import read_owned_command

        require(self._observed_command_sha256 is None, _OBSERVATION_ERROR)
        self._require_live_member()
        evidence = (read_owned_command(self.identity.pid, system_root) if expected is None else
                    read_owned_command(self.identity.pid, system_root, expected=expected))
        self._require_live_member()
        self._observed_command_sha256 = evidence
        return evidence

    def _read_primary_token(self):
        """Sample this retained live Job member, without claiming policy effects."""
        require(self._observed_token is None, _TOKEN_ERROR)
        self._require_live_member()
        observation = self._api.primary_token_observation(self.handle)
        self._require_live_member()
        self._observed_token = observation
        return observation

    def _require_live_member(self):
        require(self.handle is not None and self._owner.job is not None, _TOKEN_ERROR)
        api = self._api
        member = api.W.BOOL()
        api.ok(api.IsProcessInJob(self.handle, self._owner.job, C.byref(member)))
        require(bool(member.value) and api.GetProcessId(self.handle) == self.identity.pid
                and not self.exited(), _TOKEN_ERROR)

    def close(self):
        if self.handle is not None:
            handle, self.handle = self.handle, None
            self._api.close(handle)
