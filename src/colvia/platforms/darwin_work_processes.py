"""Observe registered Work identities through Darwin's PID-scoped interfaces."""

from collections import deque
import ctypes
from datetime import UTC, datetime
import errno
from time import monotonic

from ..codec import RecordError, require
from .darwin_processes import DarwinProcesses

_LIMIT = 257
_PROC_PIDTBSDINFO = 3
_ERROR = 'execution-work-process-observation-unavailable'
_DAYS = 'Mon Tue Wed Thu Fri Sat Sun'.split()
_MONTHS = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()


class _BSDInfo(ctypes.Structure):
    # The public proc_bsdinfo layout in <sys/proc_info.h>. Only identity fields
    # are read by Colvia.
    _fields_ = [
        ('_prefix', ctypes.c_uint32 * 3),
        ('pid', ctypes.c_uint32),
        ('ppid', ctypes.c_uint32),
        ('_unused', ctypes.c_ubyte * 80),
        ('pgid', ctypes.c_uint32),
        ('_trailer', ctypes.c_uint32 * 4),
        ('start_sec', ctypes.c_uint64),
        ('start_usec', ctypes.c_uint64),
    ]


class _DarwinWorkInfo:
    def __init__(self):
        try:
            lib = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True)
            self._info = lib.proc_pidinfo
            self._children = lib.proc_listchildpids
        except (OSError, AttributeError) as error:
            raise RecordError(_ERROR) from error
        self._info.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_uint64,
                               ctypes.c_void_p, ctypes.c_int)
        self._children.argtypes = (ctypes.c_int, ctypes.c_void_p, ctypes.c_int)
        self._info.restype = self._children.restype = ctypes.c_int

    def identity(self, pid):
        info = _BSDInfo()
        ctypes.set_errno(0)
        received = self._info(pid, _PROC_PIDTBSDINFO, 0, ctypes.byref(info), ctypes.sizeof(info))
        if received == 0 and ctypes.get_errno() == errno.ESRCH:
            return None
        require(received == ctypes.sizeof(info) and info.pid == pid
                and info.pgid > 0 and info.start_sec > 0 and info.start_usec < 1_000_000, _ERROR)
        start = datetime.fromtimestamp(info.start_sec, UTC)
        day, month = _DAYS[start.weekday()], _MONTHS[start.month - 1]
        return {'ppid': info.ppid, 'pgid': info.pgid,
                'birth': f'{day} {month} {start.day:2d} {start:%H:%M:%S %Y}',
                'kernel_birth': (info.start_sec, info.start_usec)}

    def children(self, parent):
        buffer = (ctypes.c_int * (_LIMIT + 1))()
        count = self._children(parent, buffer, ctypes.sizeof(buffer))
        require(0 <= count < len(buffer), _ERROR)
        children = buffer[:count]
        require(len(set(children)) == count and all(pid > 1 for pid in children), _ERROR)
        return children


class DarwinWorkProcesses(DarwinProcesses):
    """Track the owned root and discover descendants through verified parent links.

    Registration survives reparenting once the kernel birth identity is held.
    These reads cannot attest to processes lost before their first observation.
    """

    def __init__(self, *, observer=None):
        super().__init__()
        self._observer = _DarwinWorkInfo() if observer is None else observer

    def scan(self, *, seconds=5):
        raise RecordError(_ERROR)

    def identity(self, process):
        row = self._observer.identity(process.pid)
        return {'pid': process.pid, 'birth': row['birth'] if row is not None else None}

    def observe(self, process, known, *, seconds=5):
        require(process.pid in known, _ERROR)
        deadline = monotonic() + seconds
        parents = dict.fromkeys(known)
        queue = deque(known)
        rows = {}
        while queue:
            require(len(parents) <= _LIMIT and monotonic() < deadline, _ERROR)
            pid = queue.popleft()
            row = self._observer.identity(pid)
            parent = parents[pid]
            if row is None:
                require(parent is None, _ERROR)
                continue
            if parent is not None:
                expected = rows[parent]['kernel_birth']
                current = self._observer.identity(parent)
                require(row['ppid'] == parent and current is not None
                        and current['kernel_birth'] == expected, _ERROR)
            else:
                previous = known[pid]
                require(previous['birth'] == row['birth']
                        and previous.get('kernel_birth', row['kernel_birth']) == row['kernel_birth'],
                        'execution-pid-reuse')
            known[pid] = rows[pid] = row
            children = self._observer.children(pid)
            for child in children:
                if child not in parents:
                    parents[child] = pid
                    queue.append(child)
        return rows

    def stop(self, process, known, *, seconds=10):
        outcome = super().stop(process, known, seconds=seconds)
        # Reaping the registered identities cannot certify Work-wide closure.
        return dict(outcome, final_scan_confirmed=False)



class DarwinCommandlessProcesses(DarwinWorkProcesses):
    """Certify closure for a provider started without a command tool.

    The model has no tool that starts a process, so the remaining processes
    are the pinned provider's own helpers. Closure needs the root reaped and
    every registered identity and the owned group gone. Any other launch
    keeps the base refusal.
    """

    _SHAPE = ('--tools', 'Read')

    def __init__(self, *, observer=None):
        super().__init__(observer=observer)
        self._commandless = {}
        self.checker_launch = None

    def launch(self, argv, *, cwd, env, register=None):
        argv = tuple(argv) if type(argv) in (list, tuple) else argv
        commandless = (type(argv) is tuple and argv.count('--tools') == 1
                       and '--strict-mcp-config' in argv
                       and argv[argv.index('--tools'):argv.index('--tools') + 2] == self._SHAPE)
        process = super().launch(argv, cwd=cwd, env=env, register=register)
        if commandless or argv == self.checker_launch:
            self._commandless[id(process)] = process
        return process

    def stop(self, process, known, *, seconds=10):
        outcome = super().stop(process, known, seconds=seconds)
        commandless = self._commandless.pop(id(process), None) is process
        return dict(outcome, final_scan_confirmed=commandless and outcome.get('group_absent') is True)
