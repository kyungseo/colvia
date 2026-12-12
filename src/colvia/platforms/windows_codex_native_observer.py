"""Bind release-owned native tool evidence to a v5 managed turn."""

from contextlib import contextmanager
from dataclasses import dataclass

from ..codec import RecordError, canonical_bytes, require
from ..execution import schema
from .windows_codex_first_work import ToolObservation, TurnObservation, turn_binding
from .windows_job import JobMemberIdentity, PrimaryTokenObservation

_ERROR = 'scoped-git-codex-native-tool-unproven'


@dataclass(frozen=True)
class AppliedToolPolicy:
    """From the private native observer for the actual dispatch."""

    dispatch_sha256: str
    child: JobMemberIdentity
    role: str
    backend: str
    approved_scope_sha256: str
    expected_policy_sha256: str
    applied_policy_sha256: str
    expected_command_sha256: str | None


@dataclass(frozen=True)
class NativeToolOutcome:
    """Independently collected result for the same dispatch and child."""

    dispatch_sha256: str
    child: JobMemberIdentity
    effect_sha256: str
    closed: bool


class NativeToolObserver:
    """Use a private native provider under the existing startup observer lease.

    The provider must attach before resume and supply native applied-policy
    and effect records. It cannot derive these receipts from App Server
    notifications or model output. No installed qualification selects it.
    """

    def __init__(self, startup, evidence):
        self._startup = startup
        self._evidence = evidence
        self._active = None

    @contextmanager
    def before_resume(self, handles, launch):
        require(self._active is None, _ERROR)
        with self._startup.before_resume(handles, launch) as suspended:
            with self._evidence.before_resume(handles, launch) as source:
                self._active = (suspended, source, None, launch.code_mode_host)
                try:
                    yield suspended
                finally:
                    self._active = None

    def __call__(self, channel, launch, thread):
        return self._startup(channel, launch, thread)

    @contextmanager
    def watch_turn(self, proof, approval, challenge):
        require(self._active is not None and self._active[0] is proof.suspended and
                self._active[2] is None, _ERROR)
        suspended, source, _, code_mode = self._active
        watch = _NativeTurn(proof, approval, challenge, source, code_mode=code_mode)
        self._active = (suspended, source, watch, code_mode)
        try:
            yield watch
        finally:
            self._active = (suspended, source, None, code_mode)

    def verify_turn(self, binding, raw):
        return (self._active is not None and self._active[2] is not None and
                self._active[2].verify(binding, raw))


class _NativeTurn:
    def __init__(self, proof, approval, challenge, source, *, code_mode=False):
        self.proof, self.approval, self.challenge = proof, approval, challenge
        self.source = source
        self.tools = {}
        self.completed = set()
        self.owned_outcome = None
        self.bound = None
        self.code_mode = code_mode

    def observe_tool_item(self, thread, turn, method, item, live):
        raise RecordError(_ERROR)  # This watcher requires a canonical item claim.

    def bind_tool_claim(self, thread, turn, method, item, live, claim):
        require(thread == self.proof.thread_id, _ERROR)
        ident, kind = item['id'], item['type']
        role = {'commandExecution': 'shell', 'fileChange': 'file-helper'}[kind]
        dispatch = schema.digest({'work': self.approval.work_sha256,
                                  'launch': self.approval.launch_sha256,
                                  'manifest': self.approval.manifest_sha256,
                                  'challenge': self.challenge, 'thread': thread,
                                  'turn': turn, 'claim': claim, 'role': role})
        if method == 'item/completed':
            require(ident not in self.completed and ident in self.tools and
                    self.tools[ident][0].dispatch_sha256 == dispatch, _ERROR)
            self.completed.add(ident)
            return None

        require(method == 'item/started' and ident not in self.tools, _ERROR)
        policy = self.source.applied_tool_policy(dispatch, role, item, live)
        require(type(policy) is AppliedToolPolicy and policy.dispatch_sha256 == dispatch and
                policy.role == role and policy.backend == 'mxc' and
                policy.approved_scope_sha256 == self.proof.scope_sha256 and
                type(policy.child) is JobMemberIdentity, _ERROR)
        schema.sha(policy.expected_policy_sha256)
        require(policy.applied_policy_sha256 == policy.expected_policy_sha256 and
                all(policy.child != previous[0].child for previous in self.tools.values()), _ERROR)
        member = None
        if role == 'shell':
            schema.sha(policy.expected_command_sha256)
        else:
            require(policy.expected_command_sha256 is None, _ERROR)
        if role == 'shell' or self.code_mode:
            matches = [member for member in live if member.identity == policy.child]
            require(len(matches) == 1, _ERROR)
            member = matches[0]
        self.tools[ident] = (policy, claim, kind, member)
        return policy.child if role == 'shell' else None

    def owned_dispatch(self, thread, turn, claim):
        require(thread == self.proof.thread_id and self.code_mode, _ERROR)
        return schema.digest({'work': self.approval.work_sha256, 'launch': self.approval.launch_sha256,
                              'manifest': self.approval.manifest_sha256, 'challenge': self.challenge,
                              'thread': thread, 'turn': turn, 'claim': claim, 'role': 'owned-shell'})

    def bind_owned_check(self, thread, turn, ident, claim, policy, outcome, member):
        dispatch = self.owned_dispatch(thread, turn, claim)
        require(not self.tools and type(policy) is AppliedToolPolicy and policy.dispatch_sha256 == dispatch and
                policy.role == 'owned-shell' and policy.backend == 'mxc' and
                policy.approved_scope_sha256 == self.proof.scope_sha256 and
                (type(policy.child) is JobMemberIdentity and policy.child == member.identity), _ERROR)
        schema.sha(policy.expected_policy_sha256)
        schema.sha(policy.expected_command_sha256)
        require(policy.applied_policy_sha256 == policy.expected_policy_sha256 and
                member.observed_command_sha256 == policy.expected_command_sha256 and
                (type(outcome) is NativeToolOutcome and outcome.dispatch_sha256 == dispatch and
                 outcome.child == member.identity and outcome.closed is True) and member.exit_code() == 0, _ERROR)
        schema.sha(outcome.effect_sha256)
        token = member.observed_token
        require(type(token) is PrimaryTokenObservation and token.elevated is False and token.app_container is True,
                _ERROR)
        self.tools[ident] = (policy, claim, 'commandExecution', member)
        self.completed.add(ident)
        self.owned_outcome = outcome

    def finish(self, thread, turn, job, members, turn_members, claims, file_effects, *, job_coverage):
        require(self.bound is None and self.completed == self.tools.keys() and
                tuple((row[2], row[1]) for row in self.tools.values()) == claims and
                job.root_exited and job.active == 0, _ERROR)
        tools, records = [], []
        for policy, claim, kind, member in self.tools.values():
            require(policy.child in turn_members, _ERROR)
            outcome = (self.owned_outcome if policy.role == 'owned-shell' else
                       self.source.closed_tool_outcome(policy))
            require(type(outcome) is NativeToolOutcome and outcome.dispatch_sha256 == policy.dispatch_sha256 and
                    outcome.child == policy.child and outcome.closed is True, _ERROR)
            schema.sha(outcome.effect_sha256)
            if kind == 'commandExecution':
                command = member.observed_command_sha256
                token = member.observed_token
                require(member.exited() and command == policy.expected_command_sha256 and
                        type(token) is PrimaryTokenObservation and not token.elevated and token.app_container, _ERROR)
                tool = ToolObservation(claim, outcome.effect_sha256, member.identity,
                                       policy.expected_command_sha256, command, token)
            else:
                if self.code_mode:
                    token = member.observed_token
                    require(member.exited() and type(token) is PrimaryTokenObservation and
                            token.elevated is False and token.app_container is True, _ERROR)
                require(file_effects.get(claim) == outcome.effect_sha256, _ERROR)
                tool = ToolObservation(claim, outcome.effect_sha256)
            tools.append(tool)
            record = {'dispatch': policy.dispatch_sha256, 'role': policy.role,
                      'backend': policy.backend, 'child': policy.child.record(),
                      'approved_scope': policy.approved_scope_sha256,
                      'applied_policy': policy.applied_policy_sha256, 'effect': outcome.effect_sha256}
            if self.code_mode:
                record['primary_token'] = token.record()
            records.append(record)
        binding = turn_binding(self.proof, self.approval, self.challenge, thread, turn, job,
                               members, turn_members, tools, job_coverage)
        raw = canonical_bytes({'binding': binding, 'native_tools': records})
        self.bound = (binding, raw)
        return TurnObservation(binding, raw, tuple(tools))

    def verify(self, binding, raw):
        matches = self.bound == (binding, raw)
        self.bound = None
        return matches
