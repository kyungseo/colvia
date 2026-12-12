"""Bounded in-memory read-command transport using owned Windows Job/pipes.

No temporary files or global permissions. This transport alone does not prove
that a caller's command is read-only and is not an official-execution sandbox.
"""
import threading,time
from ..codec import require,RecordError
from .process import ProcessResult
from .windows_job import JobAPI


PROTECTED_MXC_PROCESS_SECONDS = 215


def run(args,*,cwd,env,input_bytes=b'',seconds=10,output_limit=64*1024*1024,
        api=None,admit_input=None,started=None,cancelled=None,observation=None,parent_job=None,protected_mxc=False):
    require(type(input_bytes) is bytes and len(input_bytes)<=4*1024*1024,'process-input-limit')
    require(type(protected_mxc) is bool,'invalid-process-budget')
    limit = PROTECTED_MXC_PROCESS_SECONDS if protected_mxc else 60
    require(type(seconds) in (int,float) and 0<seconds<=limit and type(output_limit) is int and 0<output_limit<=128*1024*1024,'invalid-process-budget')
    a=api or JobAPI();child=None;owned=set();threads=[];errors=[];lock=threading.Lock();changed=threading.Event()
    output=[bytearray(),bytearray()];count=[0];closed=False;deadline=time.monotonic()+seconds
    def report(error):
        with lock:errors.append(error)
        changed.set()
    def reader(handle,index):
        try:
            while raw:=a.read_pipe(handle,65536):
                with lock:
                    require(count[0]+len(raw)<=output_limit,'process-output-limit')
                    count[0]+=len(raw);output[index].extend(raw)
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
        attached = {} if observation is None else {'before_resume':observation.attach}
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
            if observation is not None:
                observation.poll()
            if child.exited() and child.active()==0 and all(not t.is_alive() for t in threads):
                with lock:
                    if errors:raise errors[0]
                closed=True
                require(not pending_input,'windows-child-input-not-admitted')
                break
            require(cancelled is None or not cancelled(),'process-cancelled')
            require(time.monotonic()<deadline,'process-timeout');changed.wait(min(.01,max(0,deadline-time.monotonic())))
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
