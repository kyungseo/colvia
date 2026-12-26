"""Synchronous SDK frames on three owned, bounded, cancellable Windows pipes."""
from contextlib import contextmanager
import json
from queue import Empty, Full, Queue
from threading import Event, Thread
from time import monotonic, sleep

from ..codec import RecordError, require
from ..execution.guards import reject_duplicate_keys, wire_bytes
from .provider_wait import ProviderWait
from .windows_architecture import require_group_child
from .windows_job import JobAPI

_ERROR = 'scoped-git-claude-mxc-stream-unproven'
_PIPE = 'windows-pipe-closure-unknown'
_JOB = 'windows-child-closure-unknown'
_FRAME = 1024 * 1024
_LIMIT = 128 * 1024 * 1024


def _decode(raw):
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=reject_duplicate_keys)
        # Re-encoding also rejects lone surrogates, NaN, infinities and exponent overflow.
        require(type(value) is dict and len(wire_bytes(value)) <= _FRAME, _ERROR)
        return value
    except (ValueError, UnicodeError, RecursionError, OverflowError):
        raise RecordError(_ERROR) from None


class _Pipes:
    def __init__(self, api):
        self.api = api
        self.owned, self.threads = set(), []
        self.failed, self.close_failed = Event(), Event()
        self.shutdown, self.written = Event(), Event()
        self.incoming, self.outgoing = Queue(64), Queue(1)

    def pair(self):
        handles = self.api.pipe()
        self.owned.update(handles)
        return handles

    def _worker(self, handle, target):
        def run():
            try:
                target(handle)
            except BaseException:
                self.failed.set()
            finally:
                try:
                    self.api.close(handle)
                except BaseException:
                    self.close_failed.set()

        thread = Thread(target=run, daemon=True)
        thread.start()
        self.owned.remove(handle)
        self.threads.append(thread)

    def connect(self, stdin, stdout, stderr):
        for handle in (stdin[0], stdout[1], stderr[1]):
            self.owned.remove(handle)
            try:
                self.api.close(handle)
            except OSError:
                self.close_failed.set()
                raise
        self._worker(stdout[0], self._reader)
        self._worker(stderr[0], self._error_reader)
        self._worker(stdin[1], self._writer)

    def _reader(self, handle):
        total = 0
        while not self.shutdown.is_set():
            chunk = self.api.read_pipe(handle, 65536)
            total += len(chunk)
            require(total <= _LIMIT, _ERROR)
            while not self.shutdown.is_set():
                try:
                    self.incoming.put(chunk, timeout=.05)
                    break
                except Full:
                    continue
            if not chunk:
                return

    def _error_reader(self, handle):
        # This protocol has no stderr messages. Never record provider diagnostics.
        require(not self.api.read_pipe(handle, 65536), _ERROR)

    def _writer(self, handle):
        while not self.shutdown.is_set():
            try:
                data = self.outgoing.get(timeout=.05)
            except Empty:
                continue
            if data is None:
                return
            offset = 0
            while offset < len(data):
                offset += self.api.write_pipe(handle, data[offset:offset+65536])
            self.written.set()

    def check(self):
        require(not self.close_failed.is_set(), _PIPE)
        require(not self.failed.is_set(), _ERROR)

    def release(self):
        self.shutdown.set()
        until = monotonic() + 5
        for thread in self.threads:
            thread.join(max(0, until - monotonic()))
        for handle in self.owned:
            try:
                self.api.close(handle)
            except OSError:
                self.close_failed.set()
        require(not self.close_failed.is_set() and not any(t.is_alive() for t in self.threads), _PIPE)


class _Wire:
    def __init__(self, pipes, audit, checkpoint, seconds):
        self.pipes, self.audit, self.checkpoint = pipes, audit, checkpoint
        self.deadline = monotonic() + seconds
        self.pending = bytearray()
        self.terminal = False
        self.lines = self.sent = 0
        self._next_check = monotonic() + .25
        self.wait = ProviderWait('Windows Claude 보호 Work', 'Windows Claude protected Work')

    def _health(self, deadline=None):
        now = monotonic()
        require(now < self.deadline and (deadline is None or now < deadline), 'process-timeout')
        self.pipes.check()
        self.audit.poll()
        if now >= self._next_check:
            self.checkpoint()
            self._next_check = now + .25
            self.wait.poll()

    def _chunk(self, deadline):
        while True:
            self._health(deadline)
            try:
                return self.pipes.incoming.get(timeout=.02)
            except Empty:
                continue

    def admit(self, *, auth):
        until = monotonic() + 20
        while True:
            self._health(until)
            if self.audit.admitted:
                if not auth:
                    self.audit.live()
                return
            require(not self.audit.job.snapshot().root_exited, _ERROR)
            sleep(.001)

    def record_progress(self):
        self.wait.note()

    def write(self, value):
        require(type(value) is dict and not self.terminal, _ERROR)
        try:
            raw = wire_bytes(value) + b'\n'
        except (ValueError, TypeError, UnicodeError, RecursionError):
            raise RecordError(_ERROR) from None
        self.write_tool_response(raw, self.deadline)

    def write_tool_response(self, raw, deadline):
        require(type(raw) is bytes and 0 < len(raw) <= _FRAME and raw.endswith(b'\n')
                and raw.count(b'\n') == 1 and not self.terminal, _ERROR)
        _decode(raw)
        self.checkpoint()
        self._health(deadline)
        self.audit.live()
        self.pipes.written.clear()
        self.pipes.outgoing.put_nowait(raw)
        until = min(deadline, monotonic() + 15)
        while not self.pipes.written.wait(.02):
            self._health(until)
        self._health(until)
        self.sent += 1
        self.record_progress()

    def read(self, deadline=None):
        require(not self.terminal, _ERROR)
        while (end := self.pending.find(b'\n')) < 0:
            chunk = self._chunk(deadline)
            require(chunk and len(self.pending) + len(chunk) <= _FRAME + 65536, _ERROR)
            self.pending.extend(chunk)
        require(0 < end <= _FRAME, _ERROR)
        row = _decode(self.pending[:end])
        del self.pending[:end+1]
        self.lines += 1
        self.terminal = row.get('type') == 'result'
        return row

    def finish(self, child, *, auth):
        self.pipes.outgoing.put_nowait(None)
        until = self.deadline if auth else monotonic() + 10
        if auth:
            while (chunk := self._chunk(until)):
                require(len(self.pending) + len(chunk) <= 32768, _ERROR)
                self.pending.extend(chunk)
        else:
            require(self.terminal and self.sent and not self.pending and self._chunk(until) == b'', _ERROR)
        while not (child.exited() and child.active() == 0 and
                   all(not t.is_alive() for t in self.pipes.threads)):
            self._health(until)
            sleep(.005)
        self.pipes.check()
        code = child.code()
        self.audit.finish(code)
        return code, _decode(self.pending) if auth else None


@contextmanager
def _owned_job(api, args, cwd, env, architecture, audit):
    pipes = _Pipes(api)
    child = None
    closed = False
    try:
        stdin, stdout, stderr = pipes.pair(), pipes.pair(), pipes.pair()

        def attach(wrapper):
            require_group_child(wrapper, args[0], architecture)
            audit.attach(wrapper)

        child = api.start(args, str(cwd), env, (stdin[0], stdout[1], stderr[1]), before_resume=attach)
        # Observe even a fast, noninteractive status process before worker setup.
        audit.poll()
        pipes.connect(stdin, stdout, stderr)
        yield pipes, child
        closed = child.exited() and child.active() == 0
        require(closed, _JOB)
    finally:
        try:
            if child is not None:
                try:
                    if not closed and not (child.exited() and child.active() == 0):
                        child.stop()
                        until = monotonic() + 5
                        while not (child.exited() and child.active() == 0):
                            require(monotonic() < until, _JOB)
                            sleep(.01)
                finally:
                    child.close()
        except (OSError, RecordError):
            raise RecordError(_JOB) from None
        finally:
            pipes.release()


def exchange(args, cwd, env, architecture, audit, checkpoint, seconds, interact):
    with _owned_job(JobAPI(), args, cwd, env, architecture, audit) as (pipes, child):
        wire = _Wire(pipes, audit, checkpoint, seconds)
        wire.admit(auth=interact is None)
        result = None if interact is None else interact(wire)
        code, status = wire.finish(child, auth=interact is None)
        return code, status, result
