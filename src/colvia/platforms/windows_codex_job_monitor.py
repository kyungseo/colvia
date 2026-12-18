"""Collect native process identities from one owned Codex Job."""

from dataclasses import dataclass
from hashlib import sha256
from threading import Event, RLock, Thread
from time import monotonic

from ..codec import RecordError, require
from ..execution import schema
from .codex_managed_policy import ResponseCheckError, require_response
from .windows_job import JobMemberIdentity, PrimaryTokenObservation, _JOB_MEMBER_LIMIT, checked_os_call

_ERROR = 'scoped-git-codex-job-coverage-unproven'
STARTUP_JOB_OS_CHECKS = frozenset((
    'job.startup-completion-port', 'job.retain-member', 'job.open-process',
    'job.process-membership', 'job.process-times', 'job.process-image',
    'job.member-list',
))
STARTUP_JOB_CHECKS = STARTUP_JOB_OS_CHECKS | {
    'job.startup-member-observation', 'job.startup-unapproved-image',
    'job.startup-exit-time', 'job.startup-nonzero-exit',
}
_STARTUP_EXIT_ROLES = frozenset(('codex-cli', 'system-console', 'approved-startup-image'))


class StartupMemberExitError(ResponseCheckError):
    def __init__(self, role, exit_code):
        super().__init__(_ERROR, 'job.startup-nonzero-exit')
        self.role = role
        self.exit_code = exit_code

    def member_result(self):
        if (type(self.role) is str and self.role in _STARTUP_EXIT_ROLES
                and type(self.exit_code) is int and 0 < self.exit_code <= 0xffffffff):
            return {'role': self.role, 'exit_code': self.exit_code}
        return None


@dataclass(frozen=True)
class JobCoverage:
    total: int
    active: int
    retained: int

    def record(self):
        return {'total': self.total, 'active': self.active, 'retained': self.retained,
                'unobserved': self.total - self.retained}


class JobMonitor:
    """Retain query handles for observed children until Job cleanup.

    Watch Job notifications from startup through closure. The active list
    can corroborate process handles but can miss short-lived children.
    """

    def __init__(self, handles, *, confirm_exited_image=False, retain_closed_evidence=False):
        self.handles = handles
        self._confirm_exited_image = confirm_exited_image
        self._members = {}
        self._member_lock = RLock()
        self._retain_closed_evidence = retain_closed_evidence
        self._archived = {}
        self._pinned = set()
        self._next_sample = 0
        self._before_turn = None
        self._startup_events = None
        self._startup_reader = None
        self._startup_stop = Event()
        self._startup_failure = None
        self._startup_images = frozenset()
        self._system_console = None

    def start_before_resume(self, events, image_paths, *, system_console=None):
        self._startup_events = events
        self._startup_images = image_paths
        self._system_console = system_console
        self._startup_reader = Thread(target=self._capture_members, daemon=True)
        try:
            self._startup_reader.start()
        except BaseException:
            self._startup_reader = self._startup_events = None
            events.close()
            raise

    def _capture_members(self):
        try:
            while not self._startup_stop.is_set():
                pid = checked_os_call('job.startup-completion-port',
                                      self._startup_events.next_process)
                if pid is not None and pid != self.handles.pid:
                    # Notifications are hints. Only a verified handle counts.
                    self._retain(pid, confirm_exited_image=True)
        except (OSError, RecordError) as error:
            with self._member_lock:
                self._startup_failure = error

    def _stop_capture(self):
        if self._startup_reader is None:
            return
        self._startup_stop.set()
        self._startup_reader.join(1)
        require(not self._startup_reader.is_alive(), _ERROR)
        self._startup_events.close()
        self._startup_events = self._startup_reader = None

    def _verify_exited_startup_members(self, members):
        for member in members:
            if member.exited():
                identity = member.identity
                require_response(identity.image_path_sha256 in self._startup_images or
                                 identity.verified_console_sha256 in self._startup_images,
                                 _ERROR, 'job.startup-unapproved-image')
                require_response(member.exit_filetime() >= identity.creation_filetime,
                                 _ERROR, 'job.startup-exit-time')
                exit_code = member.exit_code()
                if exit_code != 0:
                    role = 'approved-startup-image'
                    if self._system_console is not None:
                        console = sha256(self._system_console.encode('utf-16-le')).hexdigest()
                        is_console = console in (identity.image_path_sha256,
                                                     identity.verified_console_sha256)
                        role = 'system-console' if is_console else 'codex-cli'
                    raise StartupMemberExitError(role, exit_code)

    def _check_capture(self):
        if self._startup_failure is not None:
            check = getattr(self._startup_failure, 'colvia_observation_check', None)
            if check not in STARTUP_JOB_OS_CHECKS:
                check = 'job.startup-member-observation'
            raise ResponseCheckError(_ERROR, check) from self._startup_failure
    def sample(self, *, force=False):
        with self._member_lock:
            self._check_capture()
            if self._before_turn is None:
                if force and self._startup_images:
                    self._verify_exited_startup_members(self.startup_members())
                if self._startup_reader is not None:
                    return
            self._sample_active(force=force)

    def _sample_active(self, *, force):
        now = monotonic()
        if not force and now < self._next_sample:
            return
        self._next_sample = now + .01
        self._archive_exited()
        for pid in checked_os_call('job.member-list', self.handles.members):
            if pid == self.handles.pid or pid in self._members:
                continue
            member = self._retain(
                pid, confirm_exited_image=self._confirm_exited_image
                and self._before_turn is not None and not force)
            if member is not None and self._before_turn is not None:
                try:
                    member._read_primary_token()
                except (OSError, RecordError):
                    # Keep the handle for closure even when a live token cannot
                    # be read. This member cannot satisfy a command claim.
                    pass

    def _archive_exited(self):
        if not self._retain_closed_evidence or self._before_turn is None:
            return
        for pid, member in tuple(self._members.items()):
            if member.identity not in self._pinned and member.exited():
                # Query the same signaled handle to bind the exit to its birth.
                require(member.exit_filetime() >= member.identity.creation_filetime, _ERROR)
                self._archived[member.identity] = member.observed_token, member.observed_command_sha256
                member.close()
                del self._members[pid]

    def release_edit_worker(self, member):
        with self._member_lock:
            require(self._members.get(member.identity.pid) is member and member.identity in self._pinned, _ERROR)
            self._pinned.remove(member.identity)
            self._archive_exited()

    def _retain(self, pid, *, confirm_exited_image=False):
        with self._member_lock:
            self._archive_exited()
            if pid in self._members:
                return self._members[pid]
            require(len(self._members) < _JOB_MEMBER_LIMIT - 1, _ERROR)
            options = {'confirm_exited_image': True} if confirm_exited_image else {}
            if confirm_exited_image and self._system_console is not None:
                options['expected_console'] = self._system_console
            member = checked_os_call('job.retain-member', self.handles.open_member, pid, **options)
            if member is None and confirm_exited_image:
                # Do not register an image-less member or use it for a tool claim.
                # The kernel lifetime count still includes it.
                return None
            require(member is not None, _ERROR)
            if member.identity in self._archived:
                member.close()
                require(confirm_exited_image, _ERROR)
                return None
            self._members[pid] = member
            return member

    def _coverage(self, snapshot):
        retained = 1 + len(self._members) + len(self._archived)  # Includes the held App Server root.
        require(snapshot.total >= retained and 0 <= snapshot.active <= snapshot.total, _ERROR)
        return JobCoverage(snapshot.total, snapshot.active, retained)

    def startup_members(self):
        with self._member_lock:
            require(self._before_turn is None, _ERROR)
            return tuple(self._members.values())

    def before_turn(self):
        with self._member_lock:
            self._check_capture()
            startup = self.startup_members()
            if self._startup_images:
                self._verify_exited_startup_members(startup)
            self._sample_active(force=True)
            live_pids = {self.handles.pid}
            for member in self.live_members():
                member._require_live_member()
                live_pids.add(member.identity.pid)
            require(self.handles.matches_assigned_child(), _ERROR)
            snapshot = self.handles.snapshot()
            current_pids = set(self.handles.members())
            require(not snapshot.root_exited and snapshot.active == len(live_pids) and
                    current_pids == live_pids and
                    (not self._startup_images or snapshot.total == 1 + len(self._members)), _ERROR)
            self._before_turn = self._coverage(snapshot)
            return frozenset(member.identity for member in self._members.values())

    def observe_owned_check_member(self, identity, system_root, command_sha256):
        """Keep the same outer Job handle from native admission through turn finalization."""
        schema.sha(command_sha256)
        require(type(identity) is JobMemberIdentity and self._before_turn is not None and
                identity.pid != self.handles.pid, _ERROR)
        with self._member_lock:
            member = self._retain(identity.pid)
            require(member.identity == identity and member.confirm_identity() == identity, _ERROR)
            self._pinned.add(identity)
        token = member.observed_token
        if token is None:
            token = member._read_primary_token()
        require(type(token) is PrimaryTokenObservation and not token.elevated and token.app_container, _ERROR)
        observed = member.observed_command_sha256
        if observed is None:
            observed = member.observe_command_sha256(system_root)
        require(observed == command_sha256 and member.confirm_identity() == identity, _ERROR)
        return member

    def retain_edit_worker(self, audit_member):
        """Retain the native edit worker on the same Work's observed Job before stdin."""
        identity = audit_member.identity
        require(type(identity) is JobMemberIdentity and self._before_turn is not None and
                identity.pid != self.handles.pid and self.handles.matches_assigned_child(), _ERROR)
        with self._member_lock:
            retained = self._retain(identity.pid)
            require(retained.identity == identity and identity not in self._pinned and
                    audit_member.confirm_identity() == retained.confirm_identity() == identity, _ERROR)
            self._pinned.add(identity)
        audited_token = audit_member.observed_token
        require(type(audited_token) is PrimaryTokenObservation, _ERROR)
        token = retained.observed_token
        if token is None:
            token = retained._read_primary_token()
        require(type(token) is PrimaryTokenObservation and not token.elevated and token.app_container and
                token == audited_token and not retained.exited(), _ERROR)
        return retained

    def live_members(self):
        with self._member_lock:
            return tuple(member for member in self._members.values() if not member.exited())

    def observed_tokens(self):
        observed = {identity:token for identity,(token,_) in self._archived.items() if token is not None}
        observed.update({member.identity:member.observed_token for member in self._members.values()
                         if member.observed_token is not None})
        return observed

    def observed_commands(self):
        observed = {identity:command for identity,(_,command) in self._archived.items() if command is not None}
        observed.update({member.identity:member.observed_command_sha256 for member in self._members.values()
                         if member.observed_command_sha256 is not None})
        return observed

    def finish(self, snapshot):
        self._stop_capture()
        self._check_capture()
        self._archive_exited()
        final = self._coverage(snapshot)
        require(self._before_turn is not None and final.total >= self._before_turn.total and
                snapshot.root_exited and snapshot.active == 0 and
                all(member.exited() for member in self._members.values()), _ERROR)
        members = (*self._archived,*(member.identity for member in self._members.values()))
        return (tuple(sorted(members)),{'before_turn':self._before_turn,'after_cleanup':final})

    def close(self):
        try:
            self._stop_capture()
        finally:
            # Attempt every current handle even when a single close reports an error.
            from contextlib import ExitStack

            with ExitStack() as closing:
                for member in self._members.values():
                    closing.callback(member.close)
                self._members.clear()
