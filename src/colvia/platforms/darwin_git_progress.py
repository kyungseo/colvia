"""Advisory progress for local Mac Git scans and private candidate preparation."""
import ctypes as C
import time
from functools import lru_cache


def observes_objects(args):
    command = tuple(args)
    if command[:1] == ('--no-replace-objects',):
        command = command[1:]
    return (command[:1] in (('ls-files',), ('ls-tree',), ('diff-tree',), ('cat-file',)) or
            command[:2] == ('worktree', 'list'))


class _Usage(C.Structure):
    # RUSAGE_INFO_V0 from the macOS SDK's <sys/resource.h>.
    _fields_ = [('uuid', C.c_uint8 * 16),
                *[(name, C.c_uint64) for name in
                  ('user', 'system', 'package_wakeups', 'interrupt_wakeups', 'pageins',
                   'wired', 'resident', 'footprint', 'start', 'exit')]]


@lru_cache(maxsize=1)
def _usage_function():
    try:
        query = C.CDLL(None).proc_pid_rusage
    except (AttributeError, OSError):
        return None
    query.argtypes = (C.c_int, C.c_int, C.POINTER(_Usage))
    query.restype = C.c_int
    return query


def _cpu_time(pid):
    query = _usage_function()
    if query is None:
        return None
    usage = _Usage()
    if query(pid, 0, C.byref(usage)) != 0:
        return None
    return usage.user + usage.system


class LocalGitProgress:
    def __init__(self, idle_seconds, *, clock=None, cpu=None):
        self._clock = time.monotonic if clock is None else clock
        self._cpu = _cpu_time if cpu is None else cpu
        self._idle = idle_seconds
        now = self._clock()
        self._deadline = now + idle_seconds
        self._next_sample = now + 1
        self._cpu_time = 0
        self._output_bytes = 0

    def remaining(self, pid, output_bytes):
        now = self._clock()
        if now >= self._next_sample or now >= self._deadline:
            self._next_sample = now + 1
            current = self._cpu(pid)
            if current is not None and current > self._cpu_time:
                self._deadline = now + self._idle
                self._cpu_time = current
        if output_bytes > self._output_bytes:
            self._deadline = now + self._idle
            self._output_bytes = output_bytes
        return self._deadline - now
