from contextlib import contextmanager

from ..codec import RecordError, require
from .windows_codex_first_work import LiveWorkObservation, SuspendedWorkObservation, observation_digests
from .windows_codex_native_observer import NativeToolObserver
from .windows_codex_protected_host import ProtectedHost
from .windows_codex_startup_channel import mark_work, watch_work
from .windows_job import JobSnapshot

_ERROR = 'scoped-git-codex-native-startup-unproven'


class _OwnedStartup:
    """Bind the OS broker and retained Job handles to the validated startup RPC."""

    def __init__(self, architecture, pseudonym):
        self.suspended = None
        self.architecture = architecture
        self.pseudonym = pseudonym

    @contextmanager
    def before_resume(self, handles, launch):
        require(self.suspended is None and launch.architecture == self.architecture and
                launch.code_mode_host and launch.file_worker and launch.pseudonym is self.pseudonym and
                handles.matches_assigned_child() and handles.snapshot() == JobSnapshot(1, 1, False),
                _ERROR)
        observation = SuspendedWorkObservation(handles, launch.digest())
        self.suspended = observation
        try:
            yield observation
        finally:
            self.suspended = None

    @contextmanager
    def __call__(self, channel, launch, thread):
        suspended = self.suspended
        reobserve = self._check_live_startup(channel, launch, thread, suspended)
        if reobserve is not None:
            mark_work(channel, startup_job_reobserved=True)
            self._check_live_startup(channel, launch, thread, suspended, retry_from=reobserve)
        configuration, scope = observation_digests(launch)
        yield LiveWorkObservation(channel, launch.digest(), thread, configuration, scope,
                                  True, suspended, True, True)

    def _check_live_startup(self, channel, launch, thread, suspended, *, retry_from=None):
        watch_work(channel,'native-startup-binding')
        require(suspended is not None and self.suspended is suspended and suspended.launch_sha256 == launch.digest() and
                channel.thread_id == thread and channel.job_monitor.handles is suspended.handles, _ERROR)
        channel._guard()
        broker = channel.protected_host
        require(type(broker) is ProtectedHost and broker.launch is launch and broker.app is channel.child,
                _ERROR)
        handles = suspended.handles
        require(handles.matches_assigned_child() and
                broker.expected_app == (handles.pid, handles.creation_filetime()), _ERROR)
        watch_work(channel,'native-startup-host-live')
        host_pid = broker.pair_is_live()
        watch_work(channel,'native-startup-host-policy')
        report = broker.report
        token = report.get('host_token_flags')
        require(type(token) is dict and token.get('app_container') is True and token.get('elevated') is False
                and report.get('host_capability_count') == 0
                and report.get('profile_sid_matches_host_token') is True
                and report.get('host_sid_has_loopback_exemption') is False
                and report.get('host_token_login_home_directory_open_winerror') == 5
                and report.get('host_token_projection_write_open_winerror') == 5, _ERROR)

        # All processes seen at startup must still be represented by held
        # handles. A short-lived, unobserved startup process cannot be assumed closed.
        watch_work(channel,'native-startup-job-members')
        monitor = channel.job_monitor
        monitor.sample(force=True)
        observed = monitor.startup_members()
        require(retry_from is None or observed == retry_from, _ERROR)
        live = {member.identity.pid: member for member in observed if not member.exited()}
        job = handles.snapshot()
        require(not job.root_exited and job.total == 1 + len(observed) and
                host_pid in live and live[host_pid].identity.creation_filetime == broker.host.original_identity[1],
                _ERROR)
        pids = set(handles.members())
        expected = {handles.pid, *live}
        if job.active == len(expected) and pids == expected:
            return None

        # The accounting read can precede an exit while the PID list follows
        # it. Only a disappearance explained by a held helper can be sampled again.
        require(retry_from is None and {handles.pid, host_pid} <= pids < expected and
                len(pids) <= job.active <= len(expected), _ERROR)
        for pid in expected - pids:
            member = live[pid]
            try:
                clean_exit = (member.exited() and member.exit_filetime() >= member.identity.creation_filetime
                              and member.exit_code() == 0)
            except (OSError, RecordError) as error:
                raise RecordError(_ERROR) from error
            require(clean_exit, _ERROR)
        return observed


class _OwnedEvidence:
    @contextmanager
    def before_resume(self, handles, launch):
        yield self

    def applied_tool_policy(self, dispatch, role, item, live):
        raise RecordError(_ERROR)

    def closed_tool_outcome(self, policy):
        raise RecordError(_ERROR)


def observer(*, pseudonym=False, architecture=None):
    if architecture is None:
        architecture = 'arm64' if pseudonym else 'x64'
    require(type(pseudonym) is bool and architecture in ('x64','arm64'), _ERROR)
    return NativeToolObserver(_OwnedStartup(architecture, pseudonym), _OwnedEvidence())
