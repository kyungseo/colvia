"""Owned Codex process plus its separately signed, separate-group code-mode host."""
from hashlib import sha256
import os
from pathlib import Path
from time import monotonic, sleep

from ..codec import RecordError, canonical_bytes, require
from ..codex_copy_diagnostics import FAILURES, codex_diagnostics
from ..execution import schema
from .darwin_execution import group_absent
from .darwin_pptx_in_place import _running_image, verify_seatbelt_paths
from .darwin_codex_watch import OwnedProcesses, session_absent

_ERROR = 'scoped-git-session-closure-unproven'
_READ, _WRITE = 'file-read-data', 'file-write-data'


_HELPER = 'scoped-git-codex-helper-'
_ROOT = 'scoped-git-codex-root-exited'


class _Child:
    def __init__(self, observer, pid, birth, parent):
        self.observer, self.pid, self.birth, self.parent = observer, pid, birth, parent

    def current(self):
        row = self.observer.identity(self.pid)
        require(row is not None, _HELPER+'missing')
        require(row['kernel_birth'] == self.birth, _HELPER+'birth')
        require(row['ppid'] == self.parent, _HELPER+'parent')
        return row

    def poll(self):
        require(self.current()['pgid'] == self.pid, _HELPER+'group')
        return None


def _checks(scratch, profile, private, target):
    checks = {
        (_READ, scratch):0, (_WRITE,scratch):0, (_READ,profile/'auth.json'):0,
        (_READ,Path.home()/'.codex/auth.json'):1,
        (_READ,Path.home()/'.claude.json'):1,
        (_READ,target):1, (_WRITE,target):1,
    }
    for path in (*private, *(private[0]/name for name in ('source.pptx','names.json','restored.md'))):
        checks[_READ,path] = checks[_WRITE,path] = 1
    return checks


class Guard:
    """Watch libproc birth identities. A host outside its own group cannot qualify."""

    def __init__(self, launch, profile, private, signatures, deadline):
        self.agent = Path(launch.argv[0])
        self.helper = self.agent.with_name('codex-code-mode-host')
        self.known, self.verified = {}, {}
        self.deadline = deadline
        self.signatures = signatures
        self.checks = _checks(launch.scratch,profile,private,launch.writes[0])
        self.port = OwnedProcesses()
        self.live = 0
        self.io_failed = False
        self.root = self.process = None
        self.seen_host = False

    def start(self, argv, cwd, env):
        require(self.process is None and argv[0:2] == ('/usr/bin/sandbox-exec','-p')
                and argv[3]==str(self.agent),_ERROR)
        self.process = self.port.launch(argv,cwd=cwd,env=env)
        self.root = self.process.pid
        try:
            self.port.admit_io(self.process)
            identity = self.port._observer.identity(self.root)
            require(identity is not None and identity['ppid']==os.getpid() and identity['pgid']==self.root,_ERROR)
            self.known[self.root] = identity
            self.observe()
        except BaseException:
            self.port.discard_owned(self.process)
            raise
        return self.process

    def diagnostic(self, step):
        return codex_diagnostics({'codex_diagnostic':dict(last_passed_step=step,
                                  live=self.live,known=len(self.known),verified=len(self.verified))})

    def _verify(self, pid, row, *, refresh=False):
        root = pid == self.root
        require(row['ppid'] == (os.getpid() if root else self.root), _HELPER+'parent')
        prior = pid in self.verified
        if prior:
            require(self.verified[pid] == row['kernel_birth'], _HELPER+'birth')
            require(row['pgid'] == pid, _HELPER+'group')
            if not refresh:
                return
        child = self.process if root else _Child(self.port._observer,pid,row['kernel_birth'],self.root)
        deadline = min(self.deadline, monotonic() + (1 if refresh else 4))
        # A new child can still be between fork and setpgid/exec. Only the
        # inherited group may transition, and only within the image deadline.
        while not root and not prior and row['pgid'] == self.root:
            require(monotonic() < deadline, _HELPER+'starting')
            sleep(.01)
            row.update(child.current())
        require(row['pgid'] == pid, _HELPER+'group')
        require(os.getsid(pid) == self.root, _HELPER+'group')
        try:
            _running_image(child, str(self.agent if root else self.helper),
                           self.signatures[0 if root else 1], deadline)
        except RecordError as error:
            if error.code in FAILURES:
                raise
            raise RecordError(_HELPER+'image') from None
        try:
            verify_seatbelt_paths(child,self.checks)
        except RecordError as error:
            if error.code in FAILURES:
                raise
            raise RecordError(_HELPER+'policy') from None
        if not root:
            child.poll()
        self.verified[pid] = row['kernel_birth']

    def _rows(self):
        try:
            rows = self.port.observe(self.process,self.known)
        except RecordError as error:
            if error.code == 'execution-pid-reuse':
                raise RecordError(_HELPER+'birth') from None
            raise
        self.live = len(rows)
        require(len(rows) <= 2 and len(self.known) <= 2, _HELPER+'count')
        return rows

    def observe(self):
        rows = self._rows()
        require(self.root in rows, _ROOT)
        for pid,row in rows.items():
            self._verify(pid,row)
        return rows

    def authorize_callback(self):
        rows = self.observe()
        require(len(rows)==2, _HELPER+'missing')
        for pid,row in rows.items():
            self._verify(pid,row,refresh=True)
        require(self.observe() == rows,_HELPER+'birth')
        self.seen_host = True

    def _observe_before_stop(self):
        # A refusal can arrive between the helper's birth and the first
        # callback. Authenticate it while still live, never from a dead PID.
        # A previously observed but unverified identity cannot be retried.
        require(self.known.keys() == self.verified.keys(), _ERROR)
        rows = self._rows()
        # If the parent has already vanished and the helper was never seen,
        # parent recursion cannot prove that a child was not lost.
        require(self.root in rows or len(self.verified) == 2, _HELPER+'missing')
        for pid, row in rows.items():
            if pid in self.verified:
                require(row['pgid']==pid and row['kernel_birth']==self.verified[pid], _ERROR)
                continue
            require(self.root in rows and pid != self.root, _ERROR)
            self._verify(pid, row)
            require(self.port._observer.identity(pid)==row and
                    self.port._observer.identity(self.root)==rows[self.root], _ERROR)

    def finish(self,bound,argv,image_sha256):
        process = self.process
        try:
            try:
                self._observe_before_stop()
            finally:
                # Cleanup is mandatory even on a refused last observation.
                try:
                    outcome = self.port.stop(process,self.known,seconds=8)
                except BaseException:
                    self.port.abort_owned(process)
                    raise
        finally:
            try:
                self.port.close_io(process)
            except Exception:
                self.io_failed = True
        # A reaped parent and its PGID cannot prove absence of the separate host.
        # Check each admitted birth and group, then the whole private session.
        # Never signal an unknown identity or include it in a closure proof.
        require(self.verified.keys()==self.known.keys() and
                all(row['pgid']==pid and row['kernel_birth']==self.verified[pid] and
                    self.port._observer.identity(pid) is None and group_absent(pid)
                    for pid,row in self.known.items()),_ERROR)
        require(session_absent(self.root),_ERROR)
        require(outcome['group_absent'] is True and outcome['returncode']==process.poll(),_ERROR)
        self.live = 0
        policy = sha256(canonical_bytes({'profile':argv[2],'agent':self.signatures[0],
                                        'helper':self.signatures[1]})).hexdigest()
        proof = {'launch_sha256':bound.digest(),'policy_sha256':policy,'image_sha256':image_sha256,
                 'boundary_sha256':schema.digest({'checks':list(self.checks.values()),
                                                  'host_observed':self.seen_host,'policy':policy}),
                 'launcher_pid':os.getpid(),'pid':self.root,'birth':self.known[self.root]['birth'],
                 'returncode':outcome['returncode'],'group_absent':True,'final_scan_confirmed':True,
                 'children':outcome['children']}
        return dict(proof,evidence_sha256=schema.digest(proof))

