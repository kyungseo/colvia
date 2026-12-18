"""Bounded in-memory read-command transport using owned Windows Job/pipes.

No temporary files or global permissions. This transport alone does not prove
that a caller's command is read-only and is not an official-execution sandbox.
"""
import threading,time
from ..codec import require,RecordError
from .process import ProcessResult
from .provider_wait import ProviderWait
from .windows_job import JobAPI


DEFAULT_WINDOWS_PROCESS_SECONDS = 60
WINDOWS_MXC_SHUTDOWN_SECONDS = 5
PROTECTED_MXC_PROCESS_SECONDS = 215


PARALLEL_FRAME_LIMIT = 16 * 1024 * 1024


def parallel_lines(pending, chunk):
    """Bound one JSON frame, including an unfinished one. Never rescan old chunks."""
    start = 0
    while start < len(chunk):
        end = chunk.find(b'\n', start)
        stop = len(chunk) if end < 0 else end
        require(len(pending) + stop - start <= PARALLEL_FRAME_LIMIT, 'group-worker-output-limit')
        pending.extend(chunk[start:stop])
        if end < 0:
            break
        line = bytes(pending)
        pending.clear()
        yield line
        start = end + 1


def run(args,*,cwd,env,input_bytes=b'',seconds=10,output_limit=64*1024*1024,
        api=None,admit_input=None,started=None,cancelled=None,observation=None,parent_job=None,
        protected_mxc=False,health=None,architecture=None):
    limit = PROTECTED_MXC_PROCESS_SECONDS if protected_mxc else DEFAULT_WINDOWS_PROCESS_SECONDS
    require(type(protected_mxc) is bool and type(seconds) in (int,float) and 0 < seconds <= limit,
            'invalid-process-budget')
    return _run(args,cwd=cwd,env=env,input_bytes=input_bytes,seconds=seconds,output_limit=output_limit,
                api=api,admit_input=admit_input,started=started,cancelled=cancelled,observation=observation,
                parent_job=parent_job,health=health,architecture=architecture)


def run_provider(args,*,cwd,env,input_bytes,output_limit,progress,cancelled,started=None,api=None,
                 architecture=None,health=None,provider=('Codex 작업기','Codex worker'),retain_stdout=True,stderr_size=None):
    """An admitted provider turn has no elapsed/silence deadline."""
    require(callable(progress) and callable(cancelled),'invalid-process-budget')
    return _run(args,cwd=cwd,env=env,input_bytes=input_bytes,seconds=None,output_limit=output_limit,
                api=api,started=started,cancelled=cancelled,progress=progress,architecture=architecture,
                health=health,provider=provider,retain_stdout=retain_stdout,stderr_size=stderr_size)


def _run(args,*,cwd,env,input_bytes,seconds,output_limit,api=None,admit_input=None,started=None,
         cancelled=None,observation=None,parent_job=None,progress=None,health=None,architecture=None,
         provider=('Codex 작업기','Codex worker'),retain_stdout=True,stderr_size=None):
    require(type(input_bytes) is bytes and len(input_bytes)<=4*1024*1024,'process-input-limit')
    require(health is None or callable(health),'invalid-process-budget')
    require(stderr_size is None or (not retain_stdout and callable(stderr_size)), 'invalid-process-budget')
    require(retain_stdout or (progress is not None and admit_input is None),'invalid-process-budget')
    require(type(output_limit) is int and 0 < output_limit <= 128*1024*1024, 'invalid-process-budget')
    a=api or JobAPI();child=None;owned=set();threads=[];errors=[];lock=threading.Lock();changed=threading.Event()
    output=[bytearray(),bytearray()];count=[0];closed=False
    started_at = time.monotonic()
    deadline = None if seconds is None else started_at + seconds
    wait = None if progress is None else ProviderWait(*provider, clock=time.monotonic)
    stdout_eof = threading.Event()
    exit_deadline = None
    def report(error):
        with lock:errors.append(error)
        changed.set()
    def reader(handle,index):
        try:
            while raw:=a.read_pipe(handle,65536):
                with lock:
                    if index == 1 and stderr_size is not None:
                        stderr_size(len(raw))
                    elif index!=0 or retain_stdout:
                        require(count[0]+len(raw)<=output_limit,'process-output-limit')
                        count[0]+=len(raw);output[index].extend(raw)
                    if index == 0 and progress is not None and progress(raw):
                        wait.note()
                        changed.set()
            if index == 0:
                stdout_eof.set()
        except BaseException as error:report(error)
        finally:
            try:a.close(handle)
            except BaseException as error:report(error)
            finally:changed.set()
    def writer(handle):
        try:
            offset=0
            while offset<len(input_bytes):offset+=a.write_pipe(handle,input_bytes[offset:offset+65536])
        except BaseException as error:report(error)
        finally:
            try:a.close(handle)
            except BaseException as error:report(error)
            finally:changed.set()
    def worker(target,*args):
        thread=threading.Thread(target=target,args=args,daemon=True);thread.start();threads.append(thread);owned.remove(args[0])
    try:
        stdin=a.pipe();owned.update(stdin)
        stdout=a.pipe();owned.update(stdout)
        stderr=a.pipe();owned.update(stderr)
        streams=(stdin[0],stdout[1],stderr[1])
        attached = {}
        if architecture is not None or observation is not None:
            def attest(child):
                if architecture is not None:
                    from .windows_architecture import require_group_child

                    require_group_child(child, args[0], architecture)
                if observation is not None:
                    observation.attach(child)
            attached['before_resume'] = attest
        if parent_job is not None:
            require(observation is not None,'windows-child-observer-required')
            attached['parent_job']=parent_job
        child=a.start(args,str(cwd),env,streams,**attached)
        if started is not None:started(child.pid)
        for h in (stdin[0],stdout[1],stderr[1]):a.close(h);owned.remove(h)
        worker(reader,stdout[0],0);worker(reader,stderr[0],1)
        pending_input=admit_input is not None
        if not pending_input:
            worker(writer,stdin[1])
        while True:
            # Recheck the owned Job even when no stream activity is visible.
            # Clearing before observing state avoids losing a concurrent EOF.
            changed.clear()
            with lock:
                if errors:raise errors[0]
            if pending_input:
                with lock:
                    transcript=bytes(output[0])
                if admit_input(child,transcript):
                    worker(writer,stdin[1]);pending_input=False
            if health is not None:
                health()
            if observation is not None:
                observation.poll()
            exited = child.exited()
            if exited and child.active()==0 and all(not t.is_alive() for t in threads):
                with lock:
                    if errors:raise errors[0]
                closed=True
                require(not pending_input,'windows-child-input-not-admitted')
                break
            require(cancelled is None or not cancelled(),'process-cancelled')
            now = time.monotonic()
            if deadline is not None:
                require(now < deadline, 'process-timeout')
                changed.wait(min(.01, deadline - now))
            else:
                if (exited or stdout_eof.is_set()) and exit_deadline is None:
                    exit_deadline = now + WINDOWS_MXC_SHUTDOWN_SECONDS
                if exit_deadline is not None:
                    require(now < exit_deadline, 'windows-provider-shutdown-timeout' if exited
                            else 'windows-provider-output-closed')
                if exit_deadline is None:
                    wait.poll()
                changed.wait(.05)
        return ProcessResult(child.code(),bytes(output[0]),bytes(output[1]))
    finally:
        closure_error=None
        if child is not None:
            try:
                if not closed:
                    child.stop();end=time.monotonic()+5
                    while not (child.exited() and child.active()==0):
                        require(time.monotonic()<end,'windows-child-closure-unknown');time.sleep(.01)
            except BaseException as error:closure_error=error
            finally:
                try:child.close()
                except BaseException as error:closure_error=error
        # Job closure releases child pipe ends. Worker threads own parent ends;
        # never close an in-flight synchronous IO handle from another thread.
        end=time.monotonic()+5
        for thread in threads:thread.join(max(0,end-time.monotonic()))
        for handle in owned:
            try:a.close(handle)
            except BaseException as error:closure_error=error
        if any(t.is_alive() for t in threads):raise RecordError('windows-pipe-closure-unknown')
        if closure_error is not None:raise RecordError('windows-child-closure-unknown') from closure_error
