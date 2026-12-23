"""Bind an approved Work goal before the first provider input on Darwin."""
from uuid import UUID
from dataclasses import dataclass
from hashlib import sha256
from time import monotonic

from ..adapters.bounded_rpc import FrameSink
from ..codec import canonical_bytes, require
from ..execution import schema
from ..execution.guards import checked_payload, wire_bytes
from .codex_protected_features import (DENIED_FEATURES, MAC_LEGACY, METHOD, feature_audit,
                                       neutral, unavailable)
from .codex_managed_policy import UNCONFIRMED, confirm_requirements, read_requirements
from .darwin_scoped_git import _matches_provider
from .darwin_scoped_process import AppliedPolicy

_ERROR = 'scoped-git-approved-goal-unproven'
_READ_ERROR = 'scoped-git-claude-read-boundary-unproven'
_SNAPSHOT_ERROR = 'scoped-git-codex-shell-snapshot-unproven'
_UNREAD = object()


def digest(value):
    return sha256(canonical_bytes(value)).hexdigest()


@dataclass(frozen=True)
class ApprovedGoal:
    """Construct from the installed Work's approved plan or approved revision."""

    plan_sha256: str
    approval_sha256: str
    revision_sha256: str | None
    text: str

    def __post_init__(self):
        schema.sha(self.plan_sha256)
        schema.sha(self.approval_sha256)
        if self.revision_sha256 is not None:
            schema.sha(self.revision_sha256)
        require(type(self.text) is str and bool(self.text), _ERROR)

    def digest(self):
        checked_payload(self.text, limit=64 * 1024)
        return digest({'plan': self.plan_sha256, 'approval': self.approval_sha256, 'revision': self.revision_sha256, 'text': self.text})


def approved_work_goal_v1(plan_sha256, approval_sha256, revision_sha256, title, revision_statement):
    require((revision_sha256 is None)==(revision_statement is None), _ERROR)
    if revision_statement is not None:
        require(type(revision_statement) is str and bool(revision_statement), _ERROR)
        title = 'Owner revision request: '+revision_statement+'\nOriginal Work: '+title
    return ApprovedGoal(plan_sha256,approval_sha256,revision_sha256,title)


@dataclass(frozen=True)
class BoundGoal:
    launch: object
    goal: ApprovedGoal

    def digest(self):
        require(type(self.goal) is ApprovedGoal, _ERROR)
        return digest({'launch': self.launch.digest(), 'goal': self.goal.digest()})


def send_claude_user(channel, session, text, *, deadline, uuid=None):
    frame = {
        'type':'user', 'session_id':session, 'parent_tool_use_id':None,
        'message':{'role':'user','content':[{'type':'text','text':text}]},
    }
    if uuid is not None:
        frame['uuid'] = uuid
    _write_bytes(channel, wire_bytes(frame) + b'\n', deadline)


def _write_bytes(channel, raw, deadline):
    offset = 0
    while offset < len(raw):
        require(monotonic() < deadline, 'scoped-git-native-deadline')
        end = min(len(raw), offset + 16384)
        sent = channel.write(raw[offset:end])
        require(type(sent) is int and 0 < sent <= end - offset, 'protocol_refused')
        offset += sent


class CodexPolicyReadback:
    """Confirm requirements and disabled snapshots on the owned App Server pipe."""

    def __init__(self, channel, *, cwd, observe, deadline):
        self.channel = channel
        self.cwd = str(cwd)
        self.observe = observe
        self.deadline = deadline
        self.initial = _UNREAD
        self.readbacks = []
        self.audit = None

    def before_thread(self):
        require(self.initial is _UNREAD, UNCONFIRMED)
        initial = read_requirements(lambda method, params: self._call(4, method, params))
        self._snapshot_disabled(6)
        self.initial = initial

    def before_goal(self):
        require(self.initial is not _UNREAD, UNCONFIRMED)
        confirm_requirements(lambda method, params: self._call(5, method, params), self.initial)
        self._snapshot_disabled(7)
        self.audit = feature_audit(self.readbacks, lambda i,params:self._call(8+i,METHOD,params),
                                   additional=MAC_LEGACY)

    def _snapshot_disabled(self, ident):
        reply = self._call(ident, 'config/read', {'cwd': self.cwd, 'includeLayers': False})
        require(type(reply) is dict and type(reply.get('config')) is dict, _SNAPSHOT_ERROR)
        config = reply['config']
        features = config.get('features')
        require(type(features) is dict and features.get('shell_snapshot') is False, _SNAPSHOT_ERROR)
        require(all(features.get(key) is False for key in DENIED_FEATURES)
                and features.get('codex_hooks',False) is False
                and features.get('skip_host_skill_discovery') is True and neutral(config)
                and config.get('project_doc_max_bytes')==0 and config.get('web_search')=='disabled'
                and config.get('forced_login_method')=='chatgpt' and config.get('mcp_servers')=={}
                and not any(config.get(k) for k in ('apps','plugins','hooks','notify')), UNCONFIRMED)
        self.readbacks.append(features)

    def _call(self, ident, method, params):
        self.observe()
        # The other Darwin startup and goal frames reserve ids 1 through 3.
        raw = wire_bytes({'id': ident, 'method': method, 'params': params}) + b'\n'
        _write_bytes(self.channel, raw, self.deadline)
        response = self.channel.read(self.deadline)
        if method==METHOD and unavailable(response,ident):
            self.observe()
            return {}
        require(type(response) is dict and set(response) in ({'id', 'result'}, {'jsonrpc', 'id', 'result'})
                and response.get('jsonrpc', '2.0') == '2.0'
                and type(response['id']) is int and response['id'] == ident, UNCONFIRMED)
        self.observe()
        return response['result']


@dataclass(frozen=True)
class ClaudeStartupEvidence:
    """Created by the controller after matching both tools' wire results."""

    applied: AppliedPolicy
    session: str
    sha256: str

    def __post_init__(self):
        schema.sha(self.sha256)


class GoalDelivery:
    """One attempt for an owned native process, without automatic resend."""

    def __init__(self, turn):
        require(type(turn) is BoundGoal, _ERROR)
        self.turn = turn
        self.attempted = False

    def send(self, channel, applied, startup, provider_session, *, observe, deadline, claude_startup=None, claude_request_uuid=None):
        require(not self.attempted, _ERROR)
        self.attempted = True
        launch, goal = self.turn.launch, self.turn.goal
        if claude_request_uuid is not None:
            try:
                valid_uuid = (type(claude_request_uuid) is str and len(claude_request_uuid) == 36
                              and str(UUID(claude_request_uuid)) == claude_request_uuid)
            except ValueError:
                valid_uuid = False
            require(launch.provider == 'claude-code' and valid_uuid, _ERROR)
        checked_payload(goal.text, limit=64 * 1024, deadline=deadline)
        require(type(applied) is AppliedPolicy and applied.policy.launch_sha256 == self.turn.digest()
                and _matches_provider(launch, startup, provider_session,
                                      image_sha256=applied.policy.image_sha256,
                                      seatbelt_memory_sha256=applied.seatbelt_memory_sha256), _ERROR)
        if launch.provider == 'codex':
            observe()
            FrameSink(channel.write, deadline=deadline).send({
                'id': 3, 'method': 'turn/start', 'params': {
                    'threadId': provider_session, 'input': [{'type': 'text', 'text': goal.text}],
                },
            })
        else:
            require(launch.provider == 'claude-code', _ERROR)
            require(type(claude_startup) is ClaudeStartupEvidence
                    and claude_startup.applied is applied and claude_startup.session == provider_session, _READ_ERROR)
            observe()
            send_claude_user(channel,provider_session,goal.text,deadline=deadline,uuid=claude_request_uuid)
        observe()
        return goal.digest()
