"""Bounded checks for the private Work session, including orphaned children."""
import ctypes
import os
from time import monotonic, sleep

from ..codec import require
from .darwin_execution import group_absent
from .darwin_work_processes import DarwinWorkProcesses

_CLOSURE = 'scoped-git-session-closure-unproven'
_PROC_UID_ONLY = 4


def _user_pids():
    # proc_listpids returns a byte count, not a number of processes. A full
    # buffer may have truncated the list, so never attest it as complete.
    query = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True).proc_listpids
    query.argtypes = (ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_int)
    query.restype = ctypes.c_int
    buffer = (ctypes.c_int * 32768)()
    size = query(_PROC_UID_ONLY, os.getuid(), buffer, ctypes.sizeof(buffer))
    stride = ctypes.sizeof(ctypes.c_int)
    require(0 < size < ctypes.sizeof(buffer) and size % stride == 0, _CLOSURE)
    pids = buffer[:size // stride]
    require(os.getpid() in pids and all(pid > 0 for pid in pids), _CLOSURE)
    return pids


def session_absent(root):
    # The pinned app server starts a new session. Its sole permitted helper
    # creates its own group within that session. Reparenting on root death
    # hides the original PPID but does not remove that SID. Observe only;
    # never infer ownership, signal processes or retain identifiers here.
    for pid in _user_pids():
        try:
            if os.getsid(pid) == root:
                return False
        except ProcessLookupError:
            continue
    return True


class OwnedProcesses(DarwinWorkProcesses):
    """Stop only the unreaped Popen child. Never signal a discovered PID or group.

    The separate helper must leave on its own. A remaining session member, a lingering
    helper, or a group which cannot be proven absent blocks closure.
    """
    def stop(self, process, known, *, seconds=8):
        require(self.owns(process) and process.pid in known and seconds==8, _CLOSURE)
        deadline = monotonic() + seconds
        if process.poll() is None:
            process.terminate()
        killed = False
        while monotonic() < deadline:
            if process.poll() is None:
                if not killed and monotonic() >= deadline - seconds/2:
                    process.kill()
                    killed = True
            elif (all(self._observer.identity(pid) is None and group_absent(pid) for pid in known)
                  and session_absent(process.pid)):
                children = [dict(pid=pid,birth=row['birth'],absent=True)
                            for pid,row in sorted(known.items()) if pid != process.pid]
                return dict(group_absent=True,returncode=process.returncode,children=children)
            sleep(.02)
        require(False, _CLOSURE)
