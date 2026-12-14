"""Bounded POSIX pipe channel for an already admitted runtime process.

This adapter does not launch, terminate or qualify a runtime. The Host retains
process identity, cancellation, closure and the external-effect journal. No raw
stderr is retained or forwarded; protocol frames pass through bounded JsonLines.
"""
import os,selectors,time
from ..codec import RecordError,require
from ..adapters.bounded_rpc import JsonLines

class RuntimeChannel:
    def __init__(self,process,*,deadline,diagnostic_limit=1048576,json_lines=None,stderr_evidence=None):
        require(os.name=='posix','runtime-channel-unavailable')
        require(type(deadline) in (int,float) and deadline>time.monotonic(),'deadline')
        require(type(diagnostic_limit) is int and 0<diagnostic_limit<=1048576,'protocol_limit')
        self.process=process;self.deadline=deadline;self.limit=diagnostic_limit
        self._idle_seconds = self._observe = None
        self._next_observation = 0
        self.lines=JsonLines() if json_lines is None else json_lines
        self.stderr_evidence=stderr_evidence
        self.diagnostic_bytes=0;self.failed=False;self.closed=False
        self.output_eof=False;self.selector=selectors.DefaultSelector()
        try:
            for stream,label in ((process.stdout,'out'),(process.stderr,'err')):
                os.set_blocking(stream.fileno(),False);self.selector.register(stream,selectors.EVENT_READ,label)
            os.set_blocking(process.stdin.fileno(),False)
        except BaseException:self.selector.close();raise
    def begin_idle_phase(self, seconds, *, observe):
        """Start a renewable deadline only after the caller admits a protocol turn."""
        require(self._idle_seconds is None and type(seconds) in (int,float) and seconds > 0
                and callable(observe),'deadline')
        self._idle_seconds, self._observe = seconds, observe
        self.record_progress()

    def record_progress(self):
        """The protocol controller calls this after validating a progress event."""
        self._guard()
        if self._idle_seconds is not None:
            self.deadline = time.monotonic() + self._idle_seconds

    def _guard(self):
        require(not self.closed and not self.failed,'protocol_refused')
        require(time.monotonic()<self.deadline,'deadline')
    def _pump(self,timeout,*,writable=False):
        self._guard()
        if self._observe is not None and time.monotonic() >= self._next_observation:
            self._observe()
            self._next_observation = time.monotonic() + .25
        if writable:self.selector.register(self.process.stdin,selectors.EVENT_WRITE,'in')
        ready=False
        try:
            events=self.selector.select(timeout)
            if self.stderr_evidence is not None:
                events.sort(key=lambda event:event[0].data!='err')
            for key,_ in events:
                if key.data=='in':ready=True;continue
                try:raw=os.read(key.fd,65536)
                except BlockingIOError:continue
                if not raw:
                    self.selector.unregister(key.fileobj)
                    if key.data=='out':self.output_eof=True;self.lines.finish()
                    elif self.stderr_evidence is not None:self.stderr_evidence.finish()
                elif key.data=='out':self.lines.feed(raw)
                else:
                    if self.stderr_evidence is None:
                        self.diagnostic_bytes+=len(raw)
                        require(self.diagnostic_bytes<=self.limit,'protocol_diagnostic_limit')
                        raise RecordError('protocol_diagnostic')
                    remaining=max(0,self.limit-self.diagnostic_bytes)
                    self.diagnostic_bytes=min(self.limit+1,self.diagnostic_bytes+len(raw))
                    self.stderr_evidence.feed(raw[:remaining])
                    if len(raw)>remaining:self.stderr_evidence.truncate()
        except BaseException:self.failed=True;raise
        finally:
            if writable:self.selector.unregister(self.process.stdin)
        return ready
    def check(self):
        self._pump(0)
    def write(self,raw):
        self._guard();require(type(raw) is bytes and 0<len(raw)<=16384,'protocol_chunk_limit')
        try:
            while True:
                self.check()
                try:
                    count=os.write(self.process.stdin.fileno(),raw)
                    require(count>0,'protocol_write_incomplete');return count
                except BlockingIOError:
                    self._pump(min(.1,max(0,self.deadline-time.monotonic())),writable=True)
        except BaseException:self.failed=True;raise
    def read(self,deadline):
        require(type(deadline) in (int,float),'deadline')
        limit=min(deadline,self.deadline)
        try:
            while True:
                self.check()
                value=self.lines.pop()
                if value is not None:return value
                require(not self.output_eof,'protocol_eof')
                require(time.monotonic()<limit,'deadline')
                self._pump(min(.1,max(0,limit-time.monotonic())))
        except BaseException:self.failed=True;raise
    def complete(self, deadline):
        """Drain the terminal's pipes and require a clean provider exit."""
        limit=min(deadline,self.deadline)
        if not self.process.stdin.closed:
            self.process.stdin.close()
        while True:
            self.check()
            require(self.lines.pop() is None,'protocol_unexpected_after_terminal')
            status=self.process.poll()
            require(status in (None,0),'protocol_provider_exit')
            if status==0 and not self.selector.get_map():
                return
            require(time.monotonic()<limit,'protocol_shutdown_incomplete')
            self._pump(min(.05,max(0,limit-time.monotonic())))
    def close(self):
        if not self.closed:self.selector.close();self.closed=True
