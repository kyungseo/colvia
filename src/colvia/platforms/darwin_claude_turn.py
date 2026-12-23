"""Consume one pinned Claude turn on the already admitted owned channel.

This controller does not create a process, qualify a policy, produce effect
probes, or attest to closure. Its terminal result is protocol evidence only.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from itertools import count
from time import monotonic
from uuid import uuid4

from ..codec import canonical_bytes, require
from .darwin_claude_startup import (
    DENIAL_FIELDS,
    CLAUDE_STREAM_IMAGE_SHA256, ClaudeJsonLines, ClaudeLifecycle, begin_claude,
)
from .darwin_claude_sdk_tools import ClaudeToolChannel, PSEUDONYM_READ_TOOLS, PSEUDONYM_TOOLS
from .darwin_scoped_goal import BoundGoal, GoalDelivery
from .darwin_scoped_git import Launch, _matches_provider, claude_builtin_tools
from .darwin_scoped_process import AppliedPolicy

_ERROR = 'scoped-git-claude-terminal-unproven'
# Other launch types retain their existing turn budget.
TURN_ROW_LIMIT = 1024


def _text_parts(content):
    # Host-served tool results arrive as text blocks; built-in tool results stay strings.
    return (type(content) is list and 0 < len(content) <= 16
            and all(type(part) is dict and set(part) == {'type', 'text'} and part['type'] == 'text'
                    and type(part['text']) is str for part in content))


@dataclass(frozen=True)
class ClaudeTerminal:
    session: str
    request_uuid: str
    goal_sha256: str
    subtype: str
    is_error: bool
    permission_denied: bool
    transcript_sha256: str


class ClaudeOwnedTurn:
    """One startup, one approved message, one terminal; failures are latched."""

    def __init__(self, bound, channel, applied, *, observe):
        require(type(bound) is BoundGoal and type(bound.launch) is Launch
                and bound.launch.provider == 'claude-code'
                and type(applied) is AppliedPolicy
                and applied.policy.launch_sha256 == bound.digest()
                and (not bound.launch.in_place and applied.policy.image_sha256 == CLAUDE_STREAM_IMAGE_SHA256 or
                     bound.launch.in_place and applied.policy.image_sha256 == bound.launch.in_place_image_sha256
                     and applied.seatbelt_memory_sha256 is not None), _ERROR)
        require(type(getattr(channel, 'lines', None)) is ClaudeJsonLines
                and channel.lines.rate_limit_session == bound.launch.session
                and callable(observe) and monotonic() < channel.deadline, _ERROR)
        self.bound, self.channel, self.applied = bound, channel, applied
        self.observe = observe
        self.state = 'new'
        self.startup = self.readback = self.request = self.goal_digest = None

    @property
    def deadline(self):
        return self.channel.deadline

    @contextmanager
    def _step(self, previous, following):
        try:
            require(self.state == previous and monotonic() < self.deadline, _ERROR)
            self.state = 'failed'
            yield
            self.state = following
        except BaseException:
            self.state = 'failed'
            self.channel.close()
            raise

    def begin(self, fixtures, *, progress=lambda _: None):
        with self._step('new', 'ready'):
            self.startup, self.readback = begin_claude(
                self.bound.launch, self.channel, self.applied, fixtures, self.observe, self.deadline,
                progress=progress)
        return self.startup, self.readback

    def send(self):
        with self._step('ready', 'sent'):
            self.request = str(uuid4())
            self.goal_digest = GoalDelivery(self.bound).send(
                self.channel, self.applied, self.startup, self.readback.session,
                observe=self.observe, deadline=self.deadline, claude_startup=self.readback,
                claude_request_uuid=self.request)
        return self.goal_digest

    def finish(self):
        with self._step('sent', 'terminal'):
            result = self._terminal()
        return result

    def _terminal(self):
        session = self.bound.launch.session
        extra = frozenset(self.bound.launch.tools)
        pseudonym = type(self.channel) is ClaudeToolChannel and extra == PSEUDONYM_TOOLS
        if pseudonym:
            self.channel.begin_pseudonym_turn()
        lifecycle = ClaudeLifecycle(session, self.request)
        lifecycle.read(self.channel, 'queued', self.deadline)
        lifecycle.read(self.channel, 'started', self.deadline)
        self.channel.record_progress()
        pending, seen, denied_tools = {}, set(), {}
        non_read_actions = 0
        reinit = False
        allowed = frozenset(claude_builtin_tools(extra)) | extra
        digest = sha256()
        for _ in (count() if pseudonym else range(TURN_ROW_LIMIT)):
            self.observe()
            require(monotonic() < self.deadline, _ERROR)
            row = self.channel.read(self.deadline)
            require(type(row) is dict and row.get('session_id') == session
                    and row.get('parent_tool_use_id') is None and row.get('agent_id') is None
                    and row.get('error') is None, _ERROR)
            digest.update(canonical_bytes(row))
            kind = row.get('type')
            if kind == 'result':
                subtype, error = row.get('subtype'), row.get('is_error')
                require(row.get('user_message_uuid') == self.request
                        and row.get('deferred_tool_use') is None
                        and ((subtype == 'success' and error is False)
                             or (subtype == 'error_during_execution' and error is True)), _ERROR)
                denials = row.get('permission_denials')
                require(type(denials) is list and all(type(item) is dict for item in denials), _ERROR)
                if denied_tools:
                    denial_ids = {item['tool_use_id'] for item in denials
                                  if type(item.get('tool_use_id')) is str}
                    require(len(denial_ids) == len(denials) and denied_tools.keys() <= denial_ids, _ERROR)
                    for item in denials:
                        identity = item['tool_use_id']
                        if identity in denied_tools:
                            require('tool_name' not in item or item['tool_name'] == denied_tools[identity],
                                    _ERROR)
                if error:
                    errors = row.get('errors')
                    require(type(errors) is list and all(type(item) is str for item in errors), _ERROR)
                else:
                    require(not pending and type(row.get('result')) is str, _ERROR)
                    self.channel.record_progress()
                    lifecycle.read(self.channel, 'completed', self.deadline)
                    self.channel.record_progress()
                self.observe()
                return ClaudeTerminal(session, self.request, self.goal_digest, subtype,
                                      error, bool(denials), digest.hexdigest())
            if kind == 'system' and row.get('subtype') == 'init' and not reinit and not seen:
                # The pinned image repeats init at the start of each streamed turn.
                require(_matches_provider(self.bound.launch, row, session,
                                          image_sha256=self.applied.policy.image_sha256,
                                          seatbelt_memory_sha256=self.applied.seatbelt_memory_sha256), _ERROR)
                reinit = True
                continue
            if kind == 'system' and row.get('subtype') == 'permission_denied':
                identity = row.get('tool_use_id')
                require(set(row) == DENIAL_FIELDS and type(identity) is str and identity in pending
                        and identity not in denied_tools and row.get('tool_name') == pending[identity], _ERROR)
                denied_tools[identity] = row['tool_name']
                continue
            require(kind in ('assistant', 'user') and row.get('isReplay') is not True, _ERROR)
            message = row.get('message')
            require(type(message) is dict and message.get('role') == kind
                    and type(message.get('content')) is list, _ERROR)
            made_progress = False
            for part in message['content']:
                require(type(part) is dict, _ERROR)
                block = part.get('type')
                if kind == 'assistant':
                    if block in ('text', 'thinking', 'redacted_thinking'):
                        field = {'text': 'text', 'thinking': 'thinking', 'redacted_thinking': 'data'}[block]
                        require(type(part.get(field)) is str, _ERROR)
                        made_progress |= bool(part[field].strip())
                        continue
                    identity = part.get('id')
                    require(block == 'tool_use' and part.get('name') in allowed
                            and type(part.get('input')) is dict and type(identity) is str
                            and 0 < len(identity) < 128 and identity not in seen, _ERROR)
                    if not pseudonym and part['name'] not in PSEUDONYM_READ_TOOLS:
                        require(non_read_actions < 256, _ERROR)
                        non_read_actions += 1
                    seen.add(identity)
                    pending[identity] = part['name']
                    made_progress = True
                else:
                    identity = part.get('tool_use_id')
                    content = part.get('content')
                    require(block == 'tool_result' and type(identity) is str and identity in pending
                            and type(part.get('is_error', False)) is bool
                            and (type(content) is str
                                 or (pending[identity] in extra and _text_parts(content))), _ERROR)
                    require(identity not in denied_tools or part.get('is_error') is True, _ERROR)
                    del pending[identity]
                    made_progress = True
            if made_progress and not pseudonym:
                self.channel.record_progress()
        require(False, _ERROR)
