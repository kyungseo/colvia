"""Dispatch one owner-approved native check from a managed Windows Codex turn."""

from dataclasses import dataclass

from ..codec import require
from ..execution import schema
from .windows_codex_edit_calls import EDIT_TOOL, _READ_TOOL, _call_id, callback_fields
from .windows_codex_job_monitor import JobMonitor
from .windows_codex_native_observer import AppliedToolPolicy, NativeToolOutcome
from .windows_job import JobMemberIdentity, PrimaryTokenObservation

TOOL = 'colvia_run_approved_check'
from .windows_codex_startup_channel import mark_work, watch_work

_ERROR = 'scoped-git-codex-owned-check-unproven'


@dataclass(frozen=True)
class ApprovedCheck:
    check_id: str
    work_sha256: str
    manifest_sha256: str
    command_sha256: str
    policy_sha256: str
    execute: object
    preimage_sha256: str | None = None

    def validate(self, approval):
        _call_id(self.check_id)
        for digest in (self.work_sha256, self.manifest_sha256, self.command_sha256, self.policy_sha256):
            schema.sha(digest)
        if self.preimage_sha256 is not None:
            schema.sha(self.preimage_sha256)
        require(self.work_sha256 == approval.work_sha256 and
                self.manifest_sha256 == approval.manifest_sha256 and callable(self.execute), _ERROR)


class OwnedMxcCheckObservation:
    """Bind the MXC audit and the retained outer Job child before stdin admission."""

    def __init__(self, channel, audit, system_root, dispatch, scope, command_sha256, policy_sha256):
        for value in (dispatch, scope, command_sha256, policy_sha256):
            schema.sha(value)
        monitor = channel.job_monitor
        require(type(monitor) is JobMonitor and monitor.handles is audit.work_job, _ERROR)
        self.channel, self.audit, self.monitor = channel, audit, monitor
        self.system_root, self.dispatch, self.scope = system_root, dispatch, scope
        self.command_sha256, self.policy_sha256 = command_sha256, policy_sha256
        self.member = None

    def admit_input(self):
        require(self.member is None and self.audit.policy_sha256 == self.policy_sha256, _ERROR)
        if not self.audit.allow_file_input(self.channel._guard):
            return False
        audit_member = self.audit.work_child
        require(type(self.audit.identity) is JobMemberIdentity and audit_member.identity == self.audit.identity,
                _ERROR)
        member = self.monitor.observe_owned_check_member(self.audit.identity, self.system_root, self.command_sha256)
        token = self.audit.work_token
        require(type(token) is PrimaryTokenObservation and token == member.observed_token, _ERROR)
        self.channel._guard()
        require(audit_member.confirm_identity() == member.confirm_identity() == self.audit.identity, _ERROR)
        self.member = member
        return True

    def receipt(self, effect_sha256):
        schema.sha(effect_sha256)
        member = self.member
        audit = self.audit
        require(member is not None and member.identity == audit.identity and audit.node_exit == 0 and
                audit.final_job is not None and audit.final_job['active'] == 0 and
                audit.final_job['root_exited'] is True and member.exit_code() == 0, _ERROR)
        policy = AppliedToolPolicy(self.dispatch, member.identity, 'owned-shell', 'mxc', self.scope,
                                   self.policy_sha256, audit.policy_sha256, self.command_sha256)
        outcome = NativeToolOutcome(self.dispatch, member.identity, effect_sha256, True)
        return policy, outcome, member


def owned_check_spec(check):
    return {'type': 'function', 'name': TOOL, 'description': 'Run the approved Work check.',
            'inputSchema': {'type': 'object', 'additionalProperties': False, 'required': ['check_id'],
                            'properties': {'check_id': {'type': 'string', 'enum': [check.check_id]}}}}


class OwnedCheckCalls:
    """Pair the check dispatch, native receipt, and file edits on one channel."""

    def __init__(self, channel, thread, approval, challenge, check, edits, watch, *, namespace=None):
        self.namespace = namespace
        check.validate(approval)
        self.channel, self.thread, self.approval, self.challenge = channel, thread, approval, challenge
        self.check, self.edits, self.watch = check, edits, watch
        self._active = self._claim = self._request = None
        self._complete = False
        # Until the check IDs are known, reserve IDs already bound by the read verifier.
        self._early_calls, self._early_requests = set(), set()

    @property
    def pending(self):
        return (self._active is not None and not self._complete) or bool(self.edits.pending)

    def notification(self, method, item):
        if item.get('tool') != TOOL:
            watch_work(self.channel, 'edit-before-check-confirmed')
            # The inner verifier binds each ordinary read to the approved projection
            # and its digest. Copy delivery, plan confirmation and writes still wait.
            ident = _call_id(item.get('id'))
            require((self._complete or item.get('tool') == _READ_TOOL) and ident != self._active, _ERROR)
            watch_work(self.channel, 'edit-announced' if method == 'item/started' else 'edit-confirmation')
            result = self.edits.notification(method, item)
            if self._active is None and method == 'item/started':
                self._early_calls.add(ident)
            return result
        watch_work(self.channel, 'check-announced' if method == 'item/started' else 'check-confirmation')
        ident = _call_id(item.get('id'))
        require(item.get('namespace') == self.namespace and item.get('arguments') == {'check_id': self.check.check_id},
                _ERROR)
        if method == 'item/started':
            require(self._active is None and ident not in self._early_calls and
                    self._claim is None and not self._complete and
                    item.get('status') == 'inProgress' and item.get('success') is None, _ERROR)
            self._active = ident
            self._early_calls.clear()
            return
        require(method == 'item/completed' and not self._complete and self._active == ident and
                self._claim is not None and item.get('status') == 'completed' and item.get('success') is True,
                _ERROR)
        self._complete = True
        mark_work(self.channel, stage='owned-check-confirmed')
        return True

    def request(self, frame, turn):
        params = frame.get('params')
        require(type(params) is dict, _ERROR)
        request = frame.get('id')
        if params.get('tool') != TOOL:
            watch_work(self.channel, 'edit-before-check-confirmed')
            require((self._complete or params.get('tool') == _READ_TOOL) and
                    request != self._request and params.get('callId') != self._active, _ERROR)
            watch_work(self.channel, 'edit-request')
            result = self.edits.request(frame, turn)
            if self._request is None:
                self._early_requests.add(request)
            if params.get("tool") == EDIT_TOOL and result is not False:
                mark_work(self.channel, stage="approved-edit-completed")
            return result
        watch_work(self.channel, 'check-request')
        require(self._request is None and not self._complete and self._active is not None and
                (type(request) is int and 0 <= request < 2**53 or
                 type(request) is str and request.isascii() and 0 < len(request) <= 128), _ERROR)
        require(request not in self._early_requests, _ERROR)
        require(frame.get('method') == 'item/tool/call' and (
                frame.keys() == {'id', 'method', 'params'} or
                frame.keys() == {'id', 'method', 'params', 'jsonrpc'} and frame['jsonrpc'] == '2.0'), _ERROR)
        require(callback_fields(params,self.namespace) and
                params['threadId'] == self.thread and params['turnId'] == turn and
                params['callId'] == self._active and params['arguments'] == {'check_id': self.check.check_id},
                _ERROR)
        self._request = request
        self._early_requests.clear()
        claim = schema.digest({'type': TOOL, 'id': self._active, 'check_id': self.check.check_id,
                               'policy': self.check.policy_sha256, 'command': self.check.command_sha256})
        dispatch = self.watch.owned_dispatch(self.thread, turn, claim)
        watch_work(self.channel, 'check-native-proof')
        policy, outcome, member = self.check.execute(self.channel, dispatch)
        require(type(policy) is AppliedToolPolicy and type(outcome) is NativeToolOutcome and
                policy.expected_policy_sha256 == self.check.policy_sha256 and
                policy.expected_command_sha256 == self.check.command_sha256, _ERROR)
        self.watch.bind_owned_check(self.thread, turn, self._active, claim, policy, outcome, member)
        message = 'Approved check completed.'
        if self.check.preimage_sha256 is not None:
            message += ' The approved file before_sha256 is ' + self.check.preimage_sha256 + '.'
        watch_work(self.channel, 'check-reply')
        self.channel._send({'jsonrpc': '2.0', 'id': request, 'result': {'success': True, 'contentItems': [
            {'type': 'inputText', 'text': message}]}})
        self._claim = claim
        mark_work(self.channel, stage="owned-check-completed")

    def claims(self):
        watch_work(self.channel, 'check-turn-incomplete')
        require(self._complete and self._claim is not None, _ERROR)
        watch_work(self.channel, 'approved-file-turn-pending')
        require(not self.pending, _ERROR)
        watch_work(self.channel, 'check-confirmed')
        return (('commandExecution', self._claim),)

    def postimages(self):
        self.claims()
        return self.edits.postimages()

    def closed_digest(self, members):
        self.claims()
        return self.edits.closed_digest(members)
