"""Owned Windows Job transport with a public startup-only RPC method."""
from contextlib import contextmanager
import json
from queue import Empty, Full, Queue
import threading
import time

from ..adapters.bounded_rpc import JsonLines
from ..codec import RecordError, require
from .codex_protected_features import METHOD as FEATURE_LIST, feature_page, unavailable
from .codex_managed_policy import METHOD as REQUIREMENTS_READ
from .codex_moderation import has_moderation_restriction
from .windows_codex_notice import informational_notice, observe_information_fields
from .windows_architecture import native_windows_architecture
from .windows_codex_job_monitor import STARTUP_JOB_CHECKS, StartupMemberExitError
from .windows_job import JobAPI
from .provider_wait import ProviderWait

_STARTUP = frozenset((FEATURE_LIST,'initialize','config/read',REQUIREMENTS_READ,'account/read','windowsSandbox/readiness',
                      'mcpServerStatus/list','thread/start'))
_ERROR = 'scoped-git-codex-startup-transport-unproven'
_CLOSURE = 'scoped-git-codex-startup-closure-unknown'

_ROUTING_READY = 'account/updated'
_PIPE_SEND_SECONDS = 15
_APP_SERVER_STDERR_LIMIT = 65536
_STDERR_LIMIT_EXCEEDED = 'stderr-limit-exceeded'
_APPROVED_OPERATION_MAX_SECONDS = 60
_OPERATION_TIMEOUT = 'scoped-git-codex-approved-operation-timeout'
_CONNECTION_CLOSED = 'scoped-git-codex-connection-closed'
MODERATION_RESTRICTED = 'scoped-git-codex-moderation-restricted'


def _routing_ready_notice(frame):
    stamp, params = frame.get('emittedAtMs'), frame.get('params')
    return (set(frame) in ({'method','params','emittedAtMs'}, {'jsonrpc','method','params','emittedAtMs'})
            and frame.get('jsonrpc','2.0') == '2.0' and type(stamp) is int and 0 <= stamp < 2**63
            and type(params) is dict and set(params) <= {'authMode','planType','reason'}
            and params.get('authMode') == 'chatgpt' and params.get('reason') == 'workspaceRoutingReady'
            and (params.get('planType') is None or type(params['planType']) is str))


def mark_work(channel, **state):
    progress = getattr(channel, 'work_progress', None)
    if progress is not None:
        progress.update(state)


_HOST_FAILURE_CHECKS = frozenset(('host.accept', 'host.peer', 'host.response',
                                 'host.stderr', 'host.pending-peers'))

_SAFE_REFUSAL_CODES = frozenset((
    'scoped-git-pseudonym-copy-unproven',
    _ERROR, _CLOSURE, _OPERATION_TIMEOUT, _CONNECTION_CLOSED, MODERATION_RESTRICTED,
    'scoped-git-codex-work-unproven',
    'scoped-git-codex-owned-check-unproven', 'scoped-git-codex-file-callback-unproven',
    'scoped-git-codex-file-edit-unproven', 'scoped-git-codex-job-coverage-unproven',
    'scoped-git-codex-native-inputs-unproven', 'scoped-git-codex-managed-start-unproven',
    'scoped-git-codex-startup-unproven', 'scoped-git-codex-login-required',
    'scoped-git-session-closure-unproven', 'scoped-git-codex-closed-projection-unproven',
    'scoped-git-codex-native-startup-unproven', 'scoped-git-codex-protected-host-unproven',
    'scoped-git-codex-namespace-plan-unproven',
    'scoped-git-codex-search-path-unverified',
))


def record_work_refusal(progress, stage, error):
    if progress is None:
        return
    if isinstance(error, RecordError):
        code = error.code if type(error.code) is str and error.code in _SAFE_REFUSAL_CODES else 'record-refused'
    elif isinstance(error, OSError):
        code = 'os-error'
    elif isinstance(error, (ValueError, TypeError, KeyError)):
        code = 'invalid-data'
    elif isinstance(error, KeyboardInterrupt):
        code = 'interrupted'
    else:
        return
    refusal = {'stage': stage, 'code': code}
    check = getattr(error, 'check', None)
    if type(check) is str and (
        code == 'scoped-git-codex-job-coverage-unproven' and check in STARTUP_JOB_CHECKS
        or code == 'scoped-git-codex-protected-host-unproven' and check in _HOST_FAILURE_CHECKS
    ):
        refusal['check'] = check
        if isinstance(error, StartupMemberExitError):
            member = error.member_result()
            if member is not None:
                refusal['member'] = member
    progress.setdefault('first_refusal', refusal)


def watch_work(channel, stage):
    if getattr(channel, 'work_progress', None) is not None:
        channel.work_check = stage


def check_moderation_fields(channel, *records, error, unclassified_notice=False):
    if has_moderation_restriction(*records, error=error, unclassified_notice=unclassified_notice):
        watch_work(channel, 'turn-moderation-restricted')
        raise RecordError(MODERATION_RESTRICTED)


def record_channel_refusal(channel, error):
    record_work_refusal(getattr(channel, 'work_progress', None),
                        getattr(channel, 'work_check', 'managed-start'), error)


class StartupChannel:
    def __init__(self,api,child,stdin,stdout,stderr,deadline):
        self.api,self.child,self.stdin=api,child,stdin
        self._deadline = deadline
        self._quiet_deadline = 0
        self.frames=Queue(maxsize=32)
        self.failed=threading.Event()
        self.stdout_eof=threading.Event()
        self._stderr_seen = False
        self._wait = None
        self.readers=[]
        self.writer=None
        self.request_id=0
        self.thread_start_sent=False
        self.thread_notification=None
        self.thread_id=None
        self.work_turn_finished=False
        self.work_turn_started=False
        self.work_turn_permission=None
        self.remote_disabled_seen=False
        self.routing_ready_seen=None
        self.finished=False
        self.owned_closure_proven=False
        self.job_monitor=None
        self.protected_host=None
        self.unstarted=[(stdout,False),(stderr,True)]
        self.close_errors=[]

    def start_readers(self):
        while self.unstarted:
            pipe,diagnostic=self.unstarted[-1]
            runner=threading.Thread(target=self._read,args=(pipe,diagnostic),daemon=True)
            runner.start()
            self.readers.append(runner)
            self.unstarted.pop()

    def _read(self,pipe,diagnostic):
        lines = None if diagnostic else JsonLines(limit=65536,queue_limit=32)
        stderr_bytes = 0
        try:
            while raw:=self.api.read_pipe(pipe,65536):
                if diagnostic:
                    # The diagnostic pipe cannot answer RPCs or satisfy a policy check.
                    self._stderr_seen = True
                    stderr_bytes += len(raw)
                    require(stderr_bytes <= _APP_SERVER_STDERR_LIMIT, _STDERR_LIMIT_EXCEEDED)
                    continue
                lines.feed(raw)
                while (frame:=lines.pop()) is not None:
                    self.frames.put_nowait(frame)
            if lines is not None:
                lines.finish()
                self.stdout_eof.set()
        except (Full,OSError,RecordError) as error:
            if not self.finished or diagnostic:
                if isinstance(error, Full):
                    code = 'frame-queue-full'
                elif isinstance(error, OSError):
                    code = 'pipe-read-os-error'
                elif diagnostic:
                    code = _STDERR_LIMIT_EXCEEDED if error.code == _STDERR_LIMIT_EXCEEDED else 'pipe-read-refused'
                else:
                    code = 'invalid-rpc-frame'
                self._transport_refusal('receive-transport', code)
            else:
                self.failed.set()
        finally:
            try:
                self.api.close(pipe)
            except (OSError,RecordError) as error:
                self.close_errors.append(error)
                self.failed.set()

    def _transport_refusal(self, stage, code):
        progress = getattr(self, 'work_progress', None)
        if progress is not None:
            progress.setdefault('first_refusal', {'stage': stage, 'code': code})
        self.failed.set()

    @property
    def deadline(self):
        return min(self._deadline, self._quiet_deadline or float('inf'))

    def _guard(self):
        require(not self.finished and not self.failed.is_set(), _ERROR)
        if self.protected_host is not None:
            self.protected_host.check()
        if self.job_monitor is not None:
            self.job_monitor.sample()
        if time.monotonic() >= self.deadline:
            code = _OPERATION_TIMEOUT if self._quiet_deadline else _ERROR
            if not self.work_turn_started:
                progress = getattr(self, 'work_progress', None)
                if progress is not None:
                    progress.setdefault('first_refusal', {
                        'stage':getattr(self, 'work_check', 'transport-guard'), 'code':'deadline-expired'})
            raise RecordError(code)

    def check_turn_wait(self):
        # Called only after the queue is empty. A terminal frame already in
        # the queue must still have its protocol and Job evidence checked.
        self._guard()
        require(not self.stdout_eof.is_set(), _CONNECTION_CLOSED)
        if self.protected_host is not None:
            self.protected_host.check_connected()
        if self._wait is not None:
            self._wait.poll()

    def begin_work_turn(self):
        self._guard()
        require(self.thread_id is not None and not self.work_turn_started, _ERROR)
        if self.protected_host is not None:
            self.protected_host.begin_work_turn()
        self._deadline = float('inf')
        self.work_turn_started = True
        self._wait = ProviderWait('Codex 보호 Work', 'Protected Codex Work', clock=time.monotonic)

    def note_work_progress(self):
        if self._wait is not None:
            self._wait.note()

    @contextmanager
    def quiet_work(self, seconds):
        # This deadline covers only a bounded, already-authorized native
        # operation. It never applies to waiting for a provider response.
        self._guard()
        require(type(seconds) is int and 0 < seconds <= _APPROVED_OPERATION_MAX_SECONDS
                and not self._quiet_deadline, _ERROR)
        self._quiet_deadline = time.monotonic() + seconds
        try:
            yield
            self._guard()
        finally:
            self._quiet_deadline = 0

    def _send(self,frame):
        # Only startup and Work requests can reach the App Server pipe.
        # History search can start a host process outside the Work sandbox.
        require(type(frame) is dict and frame.get('jsonrpc') == '2.0', _ERROR)
        if 'method' in frame:
            method = frame['method']
            require(type(method) is str and type(frame.get('params')) is dict, _ERROR)
            if frame.keys() == {'jsonrpc', 'id', 'method', 'params'}:
                require(method in _STARTUP or method == 'turn/start', _ERROR)
                if method==FEATURE_LIST:
                    require(not self.thread_start_sent and feature_page(frame['params']),_ERROR)
            else:
                require(frame.keys() == {'jsonrpc', 'method', 'params'} and method == 'initialized', _ERROR)
        else:
            require(frame.keys() == {'jsonrpc', 'id', 'result'} and type(frame['result']) is dict, _ERROR)
            ident = frame['id']
            require((type(ident) is int and 0 <= ident < 2**53) or
                    (type(ident) is str and ident.isascii() and 0 < len(ident) <= 128), _ERROR)
        raw=(json.dumps(frame,ensure_ascii=False,separators=(',',':'))+'\n').encode('utf-8')
        work_request = frame.get("method") == "turn/start"
        require(len(raw)<=16384,'scoped-git-codex-turn-input-too-large' if work_request else _ERROR)
        self._guard()
        done=threading.Event()
        written=threading.Event()

        def send():
            try:
                offset=0
                while offset<len(raw):
                    count=self.api.write_pipe(self.stdin,raw[offset:])
                    require(type(count) is int and 0<count<=len(raw)-offset,_ERROR)
                    offset+=count
                    if work_request:
                        mark_work(self, turn_request="written" if offset == len(raw) else "partial")
                written.set()
            except (OSError,RecordError):
                self.failed.set()
            finally:
                done.set()

        self.writer=threading.Thread(target=send,daemon=True)
        self.writer.start()
        send_deadline = time.monotonic() + _PIPE_SEND_SECONDS
        while not done.wait(min(.05,max(0,min(self.deadline, send_deadline)-time.monotonic()))):
            self._guard()
            require(time.monotonic() < send_deadline, _OPERATION_TIMEOUT)
        require(written.is_set(),_ERROR)
        self._guard()

    def _notification(self,frame):
        method = frame.get('method')
        params = frame.get('params')
        if type(params) is dict:
            check_moderation_fields(self, frame, params, params.get('status'), params.get('thread'), error=_ERROR)
        if informational_notice(self,frame,thread=self.thread_id,turn=getattr(self,'notice_turn_id',None),
                                error=_ERROR):
            return
        if method == 'account/rateLimits/updated':
            observe_information_fields(self,frame,thread=self.thread_id,turn=getattr(self,'notice_turn_id',None),
                                       error=_ERROR,new_phase=not self.work_turn_finished,
                                       completed=self.work_turn_finished is True)
            return
        if self.work_turn_finished and method == 'thread/tokenUsage/updated':
            params = frame.get('params')
            require(type(params) is dict and {'threadId','turnId'} <= params.keys(),_ERROR)
            observe_information_fields(self,frame,thread=self.thread_id,turn=getattr(self,'notice_turn_id',None),
                                       error=_ERROR,new_phase=True)
            return
        if self.work_turn_finished and method == 'thread/status/changed':
            params = frame.get('params')
            require('id' not in frame and type(params) is dict and params.get('threadId') == self.thread_id,_ERROR)
            status = params.get('status')
            require(type(status) is dict and status.get('type') in ('notLoaded','idle','active'), _ERROR)
            return

        if method == _ROUTING_READY and self.protected_host is not None and self.routing_ready_seen is not None:
            require(self.thread_id is None and not self.routing_ready_seen and
                    _routing_ready_notice(frame), _ERROR)
            self.routing_ready_seen = True
            return
        if method=='remoteControl/status/changed':
            params=frame.get('params')
            require('id' not in frame and not self.remote_disabled_seen and type(params) is dict and
                    params.get('status')=='disabled' and params.get('environmentId') is None,_ERROR)
            self.remote_disabled_seen=True
            return
        require(method=='thread/started' and 'id' not in frame and
                self.thread_start_sent and self.thread_notification is None,_ERROR)
        params=frame.get('params')
        require(type(params) is dict and type(params.get('thread')) is dict,_ERROR)
        thread=params['thread'].get('id')
        require(type(thread) is str and bool(thread) and
                (self.thread_id is None or thread==self.thread_id),_ERROR)
        self.thread_notification=thread

    def call(self,method,params):
        try:
            return self._call(method,params)
        except BaseException:
            self.failed.set()
            raise

    def _call(self,method,params):
        require(method in _STARTUP and type(params) is dict,_ERROR)
        self.request_id+=1
        ident=self.request_id
        require(1<=ident<=16,_ERROR)
        if method=='thread/start':
            require(not self.thread_start_sent,_ERROR)
            self.thread_start_sent=True
        mark_work(self, startup_rpc=method)
        self._send({'jsonrpc':'2.0','id':ident,'method':method,'params':params})
        while True:
            self._guard()
            try:
                frame=self.frames.get(timeout=min(.05,max(0,self.deadline-time.monotonic())))
            except Empty:
                continue
            if 'method' in frame:
                self._notification(frame)
                continue
            if method==FEATURE_LIST and unavailable(frame,ident):
                return {}
            require(type(frame.get('id')) is int and frame['id']==ident and
                    type(frame.get('result')) is dict and 'error' not in frame,_ERROR)
            result=frame['result']
            if method=='thread/start':
                thread=result.get('thread')
                require(type(thread) is dict and type(thread.get('id')) is str and thread['id'] and
                        (self.thread_notification is None or self.thread_notification==thread['id']),_ERROR)
                self.thread_id=thread['id']
            return result

    def notify(self,method,params):
        require(method=='initialized' and params=={} and self.request_id==1,_ERROR)
        self._send({'jsonrpc':'2.0','method':method,'params':params})

    def check_owned_work_tail(self):
        watch_work(self, 'closed-turn-tail')
        require(self.work_turn_finished, _ERROR)
        while True:
            try:
                frame = self.frames.get_nowait()
            except Empty:
                return
            if informational_notice(self,frame,thread=self.thread_id,turn=getattr(self,'notice_turn_id',None),
                                    error=_ERROR):
                continue
            method = frame.get('method')
            require(method in ('thread/status/changed','account/rateLimits/updated','thread/tokenUsage/updated'),_ERROR)
            self._notification(frame)

    def finish(self):
        self.finished=True
        if self.writer is not None:
            self.writer.join(timeout=.1)
        worker_active=self.writer is not None and self.writer.is_alive()
        if not worker_active:
            self._close(self.stdin)
            self.stdin=None
        exited_before_stop = self.child.exited()
        if not exited_before_stop or self.child.active()!=0:
            self.child.stop()
        until=time.monotonic()+5
        while not (self.child.exited() and self.child.active()==0):
            require(time.monotonic()<until,_CLOSURE)
            time.sleep(.01)
        for worker in (*self.readers,*(() if self.writer is None else (self.writer,))):
            worker.join(timeout=max(0,until-time.monotonic()))
            require(not worker.is_alive(),_CLOSURE)
        for pipe,_ in self.unstarted:
            self._close(pipe)
        if self.stdin is not None and (self.writer is None or not self.writer.is_alive()):
            self._close(self.stdin)
            self.stdin=None
        if self._stderr_seen:
            mark_work(self, app_server_diagnostic='stderr-present')
        require(not self.close_errors,_CLOSURE)
        try:
            exit_code = self.child.code()
        except (OSError, RecordError):
            self._transport_refusal('app-server-closure', 'app-server-exit-status-unavailable')
        else:
            # TerminateJobObject sets status 1 for a root that was still running.
            # A different nonzero status may have raced the stop request.
            stopped_status = not exited_before_stop and exit_code == 1
            if exit_code != 0 and not stopped_status:
                self._transport_refusal('app-server-closure', 'app-server-nonzero-exit')

    def _close(self,pipe):
        try:
            self.api.close(pipe)
        except (OSError,RecordError) as error:
            self.close_errors.append(error)


@contextmanager
def open_windows_startup_job(argv,cwd,environment,*,seconds=30,api=None,before_resume=None,architecture='x64',
                             protected_host=None):
    """Use the native Job and pipe path, or an explicit in-memory test port."""
    require(architecture in ('x64','arm64') and
            (api is not None or native_windows_architecture()==architecture),_ERROR)
    require(type(seconds) in (int,float) and 0<seconds<=60,_ERROR)
    require(protected_host is None or (callable(before_resume) and
            (architecture=='x64' or (protected_host.launch.architecture==architecture and
                                     protected_host.launch.file_worker))),_ERROR)
    engine=api if api is not None else JobAPI()
    handles=set()
    child=channel=None
    completed = False

    def pair():
        endpoints=engine.pipe()
        handles.update(endpoints)
        return endpoints

    def release(handle):
        engine.close(handle)
        handles.remove(handle)

    def assign_with_host(owned):
        before_resume(owned)
        protected_host.attach(owned,deadline)

    try:
        deadline=time.monotonic()+seconds
        read_stdin,write_stdin=pair()
        read_stdout,write_stdout=pair()
        read_stderr,write_stderr=pair()
        streams=(read_stdin,write_stdout,write_stderr)
        if before_resume is None:
            child=engine.start(argv,cwd,environment,streams)
        else:
            attach=before_resume if protected_host is None else assign_with_host
            child=engine.start(argv,cwd,environment,streams,before_resume=attach)
        for native_handle in (read_stdin,write_stdout,write_stderr):
            release(native_handle)
        channel=StartupChannel(engine,child,write_stdin,read_stdout,read_stderr,deadline)
        handles.difference_update((write_stdin,read_stdout,read_stderr))
        channel.protected_host=protected_host
        channel.start_readers()
        yield channel
        completed = True
    finally:
        error=None
        if protected_host is not None:
            try:
                protected_host.stop_transport()
            except (OSError,RecordError) as failure:
                error=failure
        if child is not None:
            try:
                if channel is not None:
                    channel.finish()
                else:
                    child.stop()
                    until=time.monotonic()+5
                    while not (child.exited() and child.active()==0):
                        require(time.monotonic()<until,_CLOSURE)
                        time.sleep(.01)
            except (OSError,RecordError) as failure:
                error=error or failure
            finally:
                try:
                    child.close()
                except (OSError,RecordError) as failure:
                    error=error or failure
        for handle in handles:
            try:
                engine.close(handle)
            except (OSError,RecordError) as failure:
                error=error or failure
        if protected_host is not None:
            try:
                protected_host.confirm_closed()
            except (OSError,RecordError) as failure:
                error=error or failure
        if error is not None:
            raise RecordError(_CLOSURE) from error
        if channel is not None:
            channel.owned_closure_proven=True
            if completed:
                require(not channel.failed.is_set(), _ERROR)
