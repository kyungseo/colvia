"""Own process observations for an independently qualified Darwin launcher.

The release composition selects the launcher and its policy, image and boundary
pins. Neither the provider nor the editing directory can supply those values.
DarwinProcesses observes processes at bounded intervals. Its snapshots cannot
establish containment, so positive closure also needs the separately qualified
native process boundary and the trusted launcher's applied-policy receipt.
"""
from dataclasses import dataclass

from colvia.codec import RecordError, require
from colvia.execution import schema

_MAX_PID = (1 << 31) - 1


@dataclass(frozen=True)
class ProcessPolicy:
    launch_sha256: str
    policy_sha256: str
    image_sha256: str
    boundary_sha256: str
    launcher_pid: int

    def __post_init__(self):
        for digest in (self.launch_sha256,self.policy_sha256,self.image_sha256,self.boundary_sha256):
            schema.sha(digest)
        schema.integer(self.launcher_pid,1,_MAX_PID)


@dataclass(frozen=True)
class AppliedPolicy:
    """Returned directly by the release-owned launcher once policy is applied."""
    policy: ProcessPolicy
    pid: int
    birth: str
    seatbelt_memory_sha256: str | None = None


class _ObservedGroup(dict):
    """Keep the first group violation even if a later stop scan replaces the row."""

    def __init__(self, leader):
        super().__init__()
        self.leader = leader
        self.mismatch = False

    def __setitem__(self, pid, row):
        # Only the first leader seed comes from a handle before a process scan.
        seed = not self and pid==self.leader and set(row)=={'birth'}
        if not seed and row.get('pgid') != self.leader:
            self.mismatch = True
        super().__setitem__(pid, row)

    def update(self, *args, **kwargs):
        for pid, row in dict(*args, **kwargs).items():
            self[pid] = row

    def setdefault(self, pid, default=None):
        if pid not in self:
            self[pid] = default
        return self[pid]

    def __ior__(self, rows):
        self.update(rows)
        return self


class DarwinScopedProcess:
    def __init__(self, processes, process, policy):
        require(type(policy) is ProcessPolicy,'scoped-git-launch-policy-unproven')
        schema.integer(process.pid,1,_MAX_PID)
        self._processes = processes
        self._process = process
        self._policy = policy
        self._known = _ObservedGroup(process.pid)
        self._owned = False
        self._bound = False
        self._observations_ok = True
        self._group_check_failed = False
        self._finished = False

    def _check_group(self):
        root_pid = self._process.pid
        if (self._group_check_failed or self._known.mismatch
                or any(row.get('pgid') != root_pid for row in self._known.values())):
            self._group_check_failed = True
            raise RecordError('scoped-git-process-group-mismatch')

    def observe(self):
        require(self._bound and self._observations_ok and not self._finished,
                'scoped-git-process-observation-unavailable')
        try:
            rows = self._processes.observe(self._process,self._known)
            self._check_group()
            if self._process.poll() is None:
                require(self._process.pid in rows,'scoped-git-process-identity-unavailable')
        except BaseException:
            self._observations_ok = False
            raise

    def attach(self, applied):
        """Attach before opening provider I/O. Use finish even if this refuses."""
        require(not self._owned and not self._finished,
                'scoped-git-process-observation-unavailable')
        self._processes.admit_io(self._process)
        self._owned = True
        pid = self._process.pid
        identity = self._processes.identity(self._process)
        schema.exact(identity,'pid birth','scoped-git-process-identity-unavailable')
        schema.birth(identity['birth'])
        require(type(identity['pid']) is int and identity['pid']==pid,'scoped-git-process-identity-unavailable')
        # Seed from the owned handle, never from receipt fields. Retain this
        # identity for cleanup even when the applied-policy receipt disagrees.
        self._known[pid] = {'birth':identity['birth']}
        rows = self._processes.observe(self._process,self._known)
        root = rows.get(pid)
        require(root is not None and root['ppid']==self._policy.launcher_pid and
                root['birth']==identity['birth'],'scoped-git-process-identity-unavailable')
        self._check_group()
        require(type(applied) is AppliedPolicy and applied.policy==self._policy and
                type(applied.pid) is int and applied.pid==pid and applied.birth==identity['birth'],
                'scoped-git-launch-policy-unproven')
        self._bound = True

    def finish(self, *, seconds=8):
        """Reap owned processes and produce closure only for an intact binding."""
        require(not self._finished,'scoped-git-process-observation-unavailable')
        self._finished = True
        if not self._owned:
            require(self._processes.owns(self._process),'scoped-git-process-observation-unavailable')
            try:
                self._processes.discard_owned(self._process)
            except Exception as error:
                raise RecordError('scoped-git-session-closure-unproven') from error
            raise RecordError('scoped-git-session-closure-unproven')
        pid = self._process.pid
        try:
            try:
                require(pid in self._known,'scoped-git-process-identity-unavailable')
                outcome = self._processes.stop(self._process,self._known,seconds=seconds)
            except BaseException as stop_error:
                # Reap the owned child if possible. This never certifies group
                # or descendant closure when scan-based cleanup failed.
                try:
                    self._processes.abort_owned(self._process,seconds=2)
                except Exception as abort_error:
                    raise stop_error from abort_error
                raise
        finally:
            self._processes.close_io(self._process)
        # A known group violation still allows validating the registered-process
        # stop report. Other observation failures leave that report unconfirmed.
        require(self._bound and (self._observations_ok or self._group_check_failed),
                'scoped-git-process-observation-unavailable')
        expected = [
            {'pid':child,'birth':row['birth'],'absent':True}
            for child,row in sorted(self._known.items()) if child!=pid
        ]
        require(type(outcome) is dict and outcome.get('group_absent') is True and
                outcome.get('final_scan_confirmed') is True and
                type(outcome.get('returncode')) is int and
                outcome.get('returncode')==self._process.poll() and
                type(outcome.get('children')) is list and outcome['children']==expected and
                all(type(row['pid']) is int and row['absent'] is True for row in outcome['children']),
                'scoped-git-session-closure-unproven')
        # A complete stop receipt for registered processes is useful for
        # diagnosis, but it cannot repair an earlier group violation.
        try:
            self._check_group()
        except RecordError as error:
            error._colvia_registered_reaped = True
            raise
        evidence = {
            'launch_sha256':self._policy.launch_sha256,
            'policy_sha256':self._policy.policy_sha256,
            'image_sha256':self._policy.image_sha256,
            'boundary_sha256':self._policy.boundary_sha256,
            'launcher_pid':self._policy.launcher_pid,
            'pid':pid,
            'birth':self._known[pid]['birth'],
            'returncode':outcome['returncode'],
            'group_absent':True,
            'final_scan_confirmed':True,
            'children':expected,
        }
        return dict(evidence,evidence_sha256=schema.digest(evidence))
