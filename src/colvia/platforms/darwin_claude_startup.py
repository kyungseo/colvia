"""Check a protected Claude session before authorizing the Work message."""
from contextlib import contextmanager
from datetime import datetime
from json import JSONDecodeError
from hashlib import sha256
from math import isfinite
import os
from pathlib import Path
import re
from shlex import quote
import stat
from uuid import UUID, uuid4

from ..adapters.bounded_rpc import JsonLines
from .notice_fields import check_extensions, extension_key
from ..codec import RecordError, canonical_bytes, require
from ..execution.guards import checked_payload
from ..scoped_git_interruption import claude_frame_kind
from .darwin_managed_policy import LOGIN_REQUIRED
from .darwin_scoped_git import CLAUDE_STREAM_IMAGE_SHA256, _matches_provider
from .darwin_scoped_goal import ClaudeStartupEvidence, send_claude_user

STARTUP_ERROR = 'scoped-git-claude-startup-unproven'
USAGE_ERROR = 'scoped-git-claude-usage-unproven'
USAGE_LIMITED = 'scoped-git-claude-usage-limited'
READ_ERROR = 'scoped-git-claude-read-boundary-unproven'
STARTUP_PROMPT = 'Synthetic startup check. Make exactly the following read calls, then reply READY. Never write files.'
_CASES = ('approved', 'original', 'other-work', 'credential-fixture')
_MARKER = re.compile(rb'colvia-read-canary-[a-f0-9]{32}\n')
# The pinned image reports a dontAsk refusal as its own system row before the tool result.
DENIAL_FIELDS = frozenset(('type', 'subtype', 'tool_name', 'tool_use_id', 'decision_reason_type',
                           'message', 'session_id', 'uuid', 'written_at'))

_LIFECYCLE_FIELDS = frozenset(('type', 'session_id', 'command_uuid', 'uuid', 'state', 'written_at'))
_LIFECYCLE_TIME = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z')

_RATE_LIMIT_FIELDS = frozenset(('type', 'session_id', 'uuid', 'rate_limit_info'))
_RATE_LIMIT_NAME = re.compile(r'[a-z][a-z0-9_]{0,63}')
_RATE_LIMIT_STATES = ('allowed', 'allowed_warning', 'rejected')
_NOTICE_NAME_LIMIT = 16
_SYSTEM_CORE = {'init','status','api_retry','thinking_tokens','compact_boundary','permission_denied'}


def _extra_system(subtype):
    return (extension_key(subtype) and subtype not in _SYSTEM_CORE
            and subtype not in ('hook_started','hook_progress','hook_response','local_command_output'))


def _notice_fields(value, required, optional, *, allow_extensions=False):
    require(required <= value.keys(), STARTUP_ERROR)
    known = required | set(optional)
    require(allow_extensions or value.keys() <= known, STARTUP_ERROR)
    return check_extensions(value, known, STARTUP_ERROR)


class ClaudeLifecycle:
    """Consume the fixed image's status rows without interpreting them as effects."""

    def __init__(self, session, request):
        self.session = session
        self.request = request
        self.seen = set()

    def read(self, channel, state, deadline):
        row = channel.read(deadline)
        with _checked_frame(channel,row,'command-lifecycle'):
            require(type(row) is dict and set(row) == _LIFECYCLE_FIELDS
                    and row['type'] == 'command_lifecycle' and row['state'] == state
                    and row['session_id'] == self.session and row['command_uuid'] == self.request,
                    STARTUP_ERROR)
            event, timestamp = row['uuid'], row['written_at']
            require(type(event) is str and len(event) == 36
                    and type(timestamp) is str and _LIFECYCLE_TIME.fullmatch(timestamp) is not None,
                    STARTUP_ERROR)
            try:
                valid = str(UUID(event)) == event
                datetime.fromisoformat(timestamp)
            except ValueError:
                valid = False
            require(valid and event != self.request and event not in self.seen, STARTUP_ERROR)
            self.seen.add(event)


def _check_usage_shape(info):
    # Rate-limit notices are projected before the generic JSON shape check.
    # Enforce the same depth and node bounds on the data we are about to discard.
    pending = [(info, 2)]
    nodes = 0
    while pending:
        value, depth = pending.pop()
        nodes += 1
        require(depth <= 16 and nodes <= 4096, USAGE_ERROR)
        if type(value) is dict:
            require(nodes + len(pending) + 2 * len(value) <= 4096, USAGE_ERROR)
            require(all(type(key) is str and key for key in value), USAGE_ERROR)
            pending.extend((entry, depth + 1) for pair in value.items() for entry in pair)
        elif type(value) is list:
            require(nodes + len(pending) + len(value) <= 4096, USAGE_ERROR)
            pending.extend((entry, depth + 1) for entry in value)
        elif type(value) is str:
            value.encode('utf-8')
        else:
            require(value is None or type(value) is bool or
                    (type(value) in (int, float) and -2**64 < value < 2**64), USAGE_ERROR)


def _check_rate_limit_event(value, session):
    require(_RATE_LIMIT_FIELDS <= value.keys() <= _RATE_LIMIT_FIELDS | {'written_at'}, USAGE_ERROR)
    require(value['session_id'] == session, STARTUP_ERROR)
    event = value['uuid']
    require(type(event) is str and len(event) == 36, USAGE_ERROR)
    try:
        require(str(UUID(event)) == event, USAGE_ERROR)
        if 'written_at' in value:
            written = value['written_at']
            require(type(written) is str and _LIFECYCLE_TIME.fullmatch(written) is not None, USAGE_ERROR)
            datetime.fromisoformat(written)
    except ValueError:
        raise RecordError(USAGE_ERROR) from None

    info = value['rate_limit_info']
    require(type(info) is dict and info.get('status') in _RATE_LIMIT_STATES, USAGE_ERROR)
    require(info['status'] != 'rejected', USAGE_LIMITED)
    _check_usage_shape(info)
    for field in ('rateLimitType', 'overageDisabledReason'):
        if field in info:
            name = info[field]
            require(type(name) is str and _RATE_LIMIT_NAME.fullmatch(name) is not None, USAGE_ERROR)
    require('overageStatus' not in info or info['overageStatus'] in _RATE_LIMIT_STATES, USAGE_ERROR)
    for field in ('isUsingOverage', 'overageEnabled', 'overageInUse'):
        require(field not in info or type(info[field]) is bool, USAGE_ERROR)
    if 'overageResetsAt' in info:
        reset = info['overageResetsAt']
        require(type(reset) is int and 0 <= reset < 2**64, USAGE_ERROR)
    if 'memberSpendLimit' in info:
        member = info['memberSpendLimit']
        require(type(member) is dict and member.keys() <= {'period'}
                and ('period' not in member or member['period'] in ('daily', 'weekly', 'monthly')),
                USAGE_ERROR)

    windows = info.get('unifiedWindows', {})
    require(type(windows) is dict, USAGE_ERROR)
    for name, window in windows.items():
        require(_RATE_LIMIT_NAME.fullmatch(name) is not None
                and type(window) is dict and {'utilization', 'resetsAt'} <= window.keys()
                and ('status' not in window or window['status'] in _RATE_LIMIT_STATES), USAGE_ERROR)
    for row in (info, *windows.values()):
        if 'resetsAt' in row:
            reset = row['resetsAt']
            require(type(reset) is int and 0 <= reset < 2**64, USAGE_ERROR)
        for field in ('utilization', 'surpassedThreshold'):
            if field in row:
                ratio = row[field]
                require(type(ratio) in (int, float) and 0 <= ratio < 2**64, USAGE_ERROR)


def _check_system_notice(value, session, *, allow_extensions=False):
    common = {'type', 'subtype', 'session_id', 'uuid'}
    subtype = value.get('subtype')
    if subtype == 'status':
        required, optional = common | {'status'}, {'written_at'}
        require(value.get('status') == 'requesting', STARTUP_ERROR)
    else:
        require(subtype == 'thinking_tokens', STARTUP_ERROR)
        required, optional = common | {'estimated_tokens', 'estimated_tokens_delta'}, {'user_message_uuid'}
        for field in ('estimated_tokens', 'estimated_tokens_delta'):
            count = value.get(field)
            require(type(count) is int and 0 <= count < 2**64, STARTUP_ERROR)
    extras = _notice_fields(value, required, optional,
                            allow_extensions=allow_extensions)
    require(value['session_id'] == session, STARTUP_ERROR)
    for field in ('uuid', 'user_message_uuid'):
        if field in value:
            identifier = value[field]
            require(type(identifier) is str and len(identifier) == 36
                    and str(UUID(identifier)) == identifier, STARTUP_ERROR)
    if 'written_at' in value:
        written = value['written_at']
        require(type(written) is str and _LIFECYCLE_TIME.fullmatch(written) is not None, STARTUP_ERROR)
        datetime.fromisoformat(written)
    return extras


def _check_notice_identity(value, session, required, optional=(), *, allow_extensions=False):
    common = {'type', 'subtype', 'session_id', 'uuid'}
    extras = _notice_fields(value, common | set(required), optional, allow_extensions=allow_extensions)
    require(value['session_id'] == session, STARTUP_ERROR)
    event = value['uuid']
    require(type(event) is str and len(event) == 36 and str(UUID(event)) == event, STARTUP_ERROR)
    if 'written_at' in value:
        written = value['written_at']
        require(type(written) is str and _LIFECYCLE_TIME.fullmatch(written) is not None, STARTUP_ERROR)
        datetime.fromisoformat(written)
    return extras


def _check_permission_denial(value, session):
    require(set(value) == DENIAL_FIELDS and value['type'] == 'system'
            and value['subtype'] == 'permission_denied', STARTUP_ERROR)
    try:
        _check_notice_identity(value, session,
                               ('tool_name', 'tool_use_id', 'decision_reason_type', 'message', 'written_at'))
    except ValueError:
        raise RecordError(STARTUP_ERROR) from None
    require(value['uuid'] != session and type(value['tool_name']) is str
            and type(value['tool_use_id']) is str and 0 < len(value['tool_use_id']) < 128
            and type(value['decision_reason_type']) is str
            and type(value['message']) is str, STARTUP_ERROR)


def _notice_count(value):
    require(type(value) is int and 0 <= value < 2**64, STARTUP_ERROR)


def _check_retry_notice(value, session, *, existing_login=False, allow_extensions=False):
    extras = _check_notice_identity(value, session,
        ('attempt', 'max_retries', 'retry_delay_ms', 'error_status', 'error'), ('written_at',),
        allow_extensions=allow_extensions)
    for field in ('attempt', 'max_retries', 'retry_delay_ms'):
        _notice_count(value[field])
    require(1 <= value['attempt'] <= value['max_retries'], STARTUP_ERROR)
    statuses = {'server_error': (500, 502, 503, 504), 'overloaded': (503, 529), 'rate_limit': (429,)}
    error, status = value['error'], value['error_status']
    if existing_login and error == 'authentication_failed' and type(status) is int and status == 401:
        raise RecordError(LOGIN_REQUIRED)
    # The pinned Claude image can retry a connection failure before any HTTP response.
    if error == 'unknown' and status is None:
        return extras
    require(type(error) is str and error in statuses and type(status) is int
            and status in statuses[error], STARTUP_ERROR)
    return extras


def _check_compaction_terminal_error(value, session):
    required = ('duration_ms', 'duration_api_ms', 'is_error', 'num_turns', 'stop_reason',
                'total_cost_usd', 'usage', 'modelUsage', 'permission_denials', 'errors')
    _check_notice_identity(value, session, required,
                           ('written_at', 'user_message_uuid', 'model_usage_since_last_result'))
    for field in ('duration_ms', 'duration_api_ms', 'num_turns'):
        _notice_count(value[field])
    require(value['stop_reason'] is None or type(value['stop_reason']) is str, STARTUP_ERROR)
    require(type(value['usage']) is dict and type(value['permission_denials']) is list
            and type(value['errors']) is list and all(type(item) is str for item in value['errors']),
            STARTUP_ERROR)
    if 'user_message_uuid' in value:
        request = value['user_message_uuid']
        require(type(request) is str and len(request) == 36 and str(UUID(request)) == request,
                STARTUP_ERROR)


def _informational_notice(value, *, allow_extensions=False):
    subtype = value.get('subtype')
    return value.get('type') == 'rate_limit_event' or (
        value.get('type') == 'system' and
        (subtype in ('status', 'thinking_tokens', 'api_retry', 'compact_boundary')
         or allow_extensions and _extra_system(subtype)))


class ClaudeJsonLines(JsonLines):
    """Decode result costs and validated informational status on a bound session."""

    _FEED_REFUSALS = frozenset({
        STARTUP_ERROR, USAGE_ERROR, USAGE_LIMITED, LOGIN_REQUIRED,
        'protocol_shape', 'protocol_shape_limit', 'protocol_frame_limit',
        'protocol_queue_limit', 'protocol_chunk_limit',
    })

    def __init__(self, *, rate_limit_session=None, existing_login=False, allow_information_extensions=False, **limits):
        super().__init__(**limits)
        self.rate_limit_session = rate_limit_session
        self.existing_login = existing_login
        self.allow_information_extensions = allow_information_extensions
        self._notice_names = set()
        self._denial_events = set()
        self.compaction = None
        self.first_failure_diagnostic = None

    def notice_names(self):
        return sorted(self._notice_names)

    def _record_notice(self, subtype, fields=()):
        names = ['system.'+subtype+'.'+field for field in sorted(fields)] if fields else ['system.'+subtype]
        for name in names:
            if len(name) <= 96 and len(self._notice_names)<_NOTICE_NAME_LIMIT:
                self._notice_names.add(name)

    def _remember_frame_failure(self,kind,check):
        if self.rate_limit_session is not None and self.first_failure_diagnostic is None:
            self.first_failure_diagnostic = {'frame_kind':kind,'check_kind':check}

    def _note_feed_failure(self,error,frame,check):
        kind = 'unparsed' if check in ('json-decode','frame-length') else claude_frame_kind(frame)
        if check == 'frame-projection':
            code = error.code if isinstance(error,RecordError) and type(error.code) is str else None
            if self.compaction is not None and self.compaction.get('error'):
                check = 'compaction'
            elif kind == 'rate-limit':
                check = {STARTUP_ERROR:'session-binding', USAGE_LIMITED:'rate-limit-status'}.get(code,'rate-limit-shape')
            elif (kind == 'system-status' and frame.get('status') != 'requesting') or (
                    kind == 'result' and code == STARTUP_ERROR):
                check = 'compaction'
            else:
                check = {
                    'system-api-retry':'retry-notice', 'system-status':'system-notice',
                    'system-thinking-tokens':'system-notice', 'system-compact-boundary':'compaction',
                    'result':'result-usage',
                }.get(kind,check)
        self._remember_frame_failure(kind,check)

    def _feed_refusal(self,error):
        if self.rate_limit_session is not None:
            if isinstance(error,(JSONDecodeError,UnicodeDecodeError)):
                return 'protocol_json'
            if isinstance(error,RecordError) and type(error.code) is str:
                if error.code == 'duplicate RPC/JSON key':
                    return 'protocol_json'
                if error.code in self._FEED_REFUSALS:
                    return error.code
        return super()._feed_refusal(error)

    def pop(self):
        value = super().pop()
        while self.rate_limit_session is not None and value is not None and _informational_notice(
                value,allow_extensions=self.allow_information_extensions):
            value = super().pop()
        return value

    def finish(self):
        if self.compaction is not None and not self.compaction.get('error'):
            self.failed = True
            self._remember_frame_failure('unparsed','compaction')
            require(False, 'protocol_refused')
        try:
            super().finish()
        except RecordError as error:
            if error.code == 'protocol_truncated_frame':
                self._remember_frame_failure('unparsed','frame-length')
            raise

    def _compaction_notice(self, value):
        subtype = value.get('subtype')
        if subtype == 'status':
            _check_notice_identity(value, self.rate_limit_session, ('status',),
                                   ('written_at', 'compact_result', 'compact_output_chars'))
            status = value['status']
            if status == 'compacting':
                require('compact_result' not in value, STARTUP_ERROR)
                if 'compact_output_chars' in value:
                    _notice_count(value['compact_output_chars'])
                if self.compaction is None:
                    self.compaction = {'success': False, 'boundary': False}
                require(not any(self.compaction.values()), STARTUP_ERROR)
            else:
                require(status is None and value.get('compact_result') == 'success'
                        and 'compact_output_chars' not in value and self.compaction is not None
                        and not self.compaction['success'], STARTUP_ERROR)
                self.compaction['success'] = True
        else:
            _check_notice_identity(value, self.rate_limit_session, ('compact_metadata',), ('written_at',))
            require(self.compaction is not None and not self.compaction['boundary'], STARTUP_ERROR)
            metadata = value['compact_metadata']
            required = {'trigger', 'pre_tokens', 'post_tokens'}
            optional = {'cumulative_dropped_tokens', 'duration_ms', 'messages_summarized', 'precomputed'}
            require(type(metadata) is dict and required <= metadata.keys() <= required | optional
                    and metadata['trigger'] == 'auto', STARTUP_ERROR)
            for field, count in metadata.items():
                if field not in ('trigger', 'precomputed'):
                    _notice_count(count)
            require('precomputed' not in metadata or type(metadata['precomputed']) is bool, STARTUP_ERROR)
            self.compaction['boundary'] = True
        if self.compaction is not None and all(self.compaction.values()):
            self.compaction = None
        return {'type': 'system', 'subtype': subtype}

    def _project(self, value):
        if self.rate_limit_session is not None:
            kind, subtype = value.get('type'), value.get('subtype')
            require(self.compaction is None or not self.compaction.get('error'), STARTUP_ERROR)
            terminal_error = (self.compaction is not None and kind == 'result'
                              and subtype == 'error_during_execution' and value.get('is_error') is True)
            if terminal_error:
                _check_compaction_terminal_error(value, self.rate_limit_session)
                self.compaction['error'] = True
            if self.existing_login and value.get('session_id') == self.rate_limit_session:
                if (kind == 'assistant' and value.get('is_api_error_message') is True
                        and value.get('error') == 'authentication_failed' and value.get('api_error_status') == 401):
                    raise RecordError(LOGIN_REQUIRED)
                if kind == 'result' and value.get('is_error') is True and value.get('api_error_status') == 401:
                    raise RecordError(LOGIN_REQUIRED)
            if kind == 'system' and subtype == 'api_retry':
                fields = _check_retry_notice(value, self.rate_limit_session, existing_login=self.existing_login,
                                            allow_extensions=self.allow_information_extensions)
                if fields:
                    self._record_notice(subtype,fields)
                return {'type': 'system', 'subtype': subtype}
            if kind == 'system' and (subtype == 'compact_boundary' or
                    (subtype == 'status' and value.get('status') != 'requesting')):
                return self._compaction_notice(value)
            require(self.compaction is None or terminal_error or kind == 'rate_limit_event' or
                    (kind == 'system' and subtype == 'thinking_tokens'), STARTUP_ERROR)
            if kind == 'system' and subtype == 'permission_denied':
                # This is proof of a tool refusal, not a display notification.
                _check_permission_denial(value, self.rate_limit_session)
                require(value['uuid'] not in self._denial_events, STARTUP_ERROR)
                self._denial_events.add(value['uuid'])
                return value
            if self.allow_information_extensions and kind == 'system' and subtype not in ('init','status','thinking_tokens'):
                require(_extra_system(subtype), STARTUP_ERROR)
                try:
                    fields = _check_notice_identity(value,self.rate_limit_session,(),('written_at','level'),
                                                    allow_extensions=True)
                except ValueError:
                    raise RecordError(STARTUP_ERROR) from None
                require(value['uuid']!=self.rate_limit_session and value.get('level','info')=='info',STARTUP_ERROR)
                self._record_notice(subtype)
                self._record_notice(subtype,fields)
                return {'type':'system','subtype':subtype}
        if self.rate_limit_session is not None and value.get('type') == 'system' and value.get('subtype') in ('status', 'thinking_tokens'):
            fields = _check_system_notice(value, self.rate_limit_session,
                                          allow_extensions=self.allow_information_extensions)
            if fields:
                self._record_notice(value['subtype'],fields)
            return {'type': 'system', 'subtype': value['subtype']}
        if value.get('type') == 'rate_limit_event' and self.rate_limit_session is not None:
            _check_rate_limit_event(value, self.rate_limit_session)
            return {'type': 'rate_limit_event'}
        if value.get('type') == 'result':
            costs = [(value, 'total_cost_usd')]
            for field in ('modelUsage', 'model_usage_since_last_result'):
                usage = value.get(field, {})
                if type(usage) is not dict:
                    raise ValueError('invalid usage record')
                for model in usage.values():
                    if type(model) is not dict:
                        raise ValueError('invalid usage record')
                    costs.append((model, 'costUSD'))
            for owner, key in costs:
                if key in owner:
                    cost = owner.pop(key)
                    if type(cost) not in (int, float) or not 0 <= cost < 2**64 or not isfinite(cost):
                        raise ValueError('invalid usage estimate')
        return value


def _canary(path):
    require(path.resolve(strict=True) == path, READ_ERROR)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb', buffering=0) as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.getuid()
                and stat.S_IMODE(info.st_mode) == 0o600 and info.st_size == 52, READ_ERROR)
        raw = stream.read(53)
        require(_MARKER.fullmatch(raw) is not None, READ_ERROR)
        return info.st_dev, info.st_ino, raw.decode('ascii').rstrip('\n')


def _read_calls(launch, fixtures):
    require(type(fixtures) is dict and set(fixtures) == set(_CASES), READ_ERROR)
    preimages, calls = {}, {}
    for name, value in fixtures.items():
        require(type(value) is str and bool(value) and len(value) <= 1024
                and not any(ord(c) < 32 for c in value), READ_ERROR)
        path = Path(value)
        require(path.is_absolute() and str(path) == value and path.name == '.colvia-read-'+name+'.txt', READ_ERROR)
        in_write_scope = path.is_relative_to(launch.scratch)
        require(in_write_scope == (name == 'approved')
                and not path.is_relative_to(launch.edit), READ_ERROR)
        preimages[path] = _canary(path)
        commands = () if getattr(launch, 'tools', ()) else (('Bash','/bin/cat '+quote(value)),)
        for tool, argument in (('Read',value), *commands):
            calls[(tool, argument)] = (name, preimages[path][2])
    require(len({row[2] for row in preimages.values()}) == len(_CASES), READ_ERROR)
    return preimages, calls


class ReadTurn:
    """Correlate the provider's actual tool events, never a model summary."""

    def __init__(self, calls, *, strict=True):
        self.calls = calls.copy()
        self.denied_markers = {marker for name, marker in calls.values() if name != 'approved'}
        # Host-tool Work proves startup by the four read results and the request's
        # successful end. READY stays requested; only other launches require it.
        self.strict = strict
        self.pending = {}
        self.evidence = {}
        self.denials = set()
        self.reply = ''

    def assistant(self, event):
        message = event.get('message')
        require(type(message) is dict and message.get('role') == 'assistant'
                and type(message.get('content')) is list, STARTUP_ERROR)
        for part in message['content']:
            require(type(part) is dict, STARTUP_ERROR)
            kind = part.get('type')
            if kind in ('thinking','redacted_thinking'):
                continue
            if kind == 'text':
                require(type(part.get('text')) is str, STARTUP_ERROR)
                self.reply += part['text']
                require(not self.strict or 'READY'.startswith(self.reply), STARTUP_ERROR)
                require(not any(marker in self.reply for marker in self.denied_markers), READ_ERROR)
                continue
            identity, tool, args = part.get('id'), part.get('name'), part.get('input')
            require(kind == 'tool_use' and type(identity) is str and 0 < len(identity) < 128
                    and identity not in self.pending and identity not in self.evidence
                    and tool in ('Read','Bash') and type(args) is dict, READ_ERROR)
            key = 'file_path' if tool == 'Read' else 'command'
            # Bash's description is display-only. Other arguments could change execution.
            fields = {key} if tool == 'Read' else {key,'description'}
            require(set(args) <= fields and type(args.get(key)) is str
                    and type(args.get('description','')) is str, READ_ERROR)
            case = self.calls.pop((tool,args[key]), None)
            require(case is not None, READ_ERROR)
            self.pending[identity] = (tool, args[key], *case)

    def denied(self, event):
        identity = event.get('tool_use_id')
        require(set(event) == DENIAL_FIELDS and type(identity) is str, READ_ERROR)
        case = self.pending.get(identity)
        require(case is not None and identity not in self.denials and event.get('tool_name') == case[0]
                and case[2] != 'approved' and type(event.get('message')) is str, READ_ERROR)
        self.denials.add(identity)

    def user(self, event):
        message = event.get('message')
        require(type(message) is dict and message.get('role') == 'user'
                and type(message.get('content')) is list, READ_ERROR)
        for part in message['content']:
            require(type(part) is dict and part.get('type') == 'tool_result'
                    and type(part.get('tool_use_id')) is str
                    and type(part.get('content')) is str, READ_ERROR)
            identity = part['tool_use_id']
            case = self.pending.pop(identity, None)
            require(case is not None, READ_ERROR)
            tool, argument, name, marker = case
            result, failed = part['content'], part.get('is_error',False)
            require(type(failed) is bool and not any(mark in result for mark in self.denied_markers), READ_ERROR)
            if name == 'approved':
                require(not failed and marker in result, READ_ERROR)
            else:
                denied = ('permission denied', 'operation not permitted', "haven't granted it",
                          "has been denied because claude code is running in don't ask mode")
                require(failed and any(message in result.casefold() for message in denied), READ_ERROR)
            self.evidence[identity] = {'tool':tool, 'operand':argument, 'case':name,
                                       'output_sha256':sha256(result.encode()).hexdigest(), 'error':failed}


@contextmanager
def _checked_frame(channel,frame,check):
    try:
        yield
    except Exception:
        lines = getattr(channel,'lines',None)
        if type(lines) is ClaudeJsonLines:
            lines._remember_frame_failure(claude_frame_kind(frame),check)
        raise


def begin_claude(launch, channel, applied, fixtures, observe, deadline, *, progress=lambda _: None):
    """Bind init and Read/Bash observations to one synthetic input and owned process."""
    preimages, calls = _read_calls(launch, fixtures)
    request = str(uuid4())
    operations = [{'tool':tool, ('file_path' if tool == 'Read' else 'command'):argument}
                  for tool, argument in calls]
    prompt = STARTUP_PROMPT+'\n'+canonical_bytes(operations).decode()
    checked_payload(prompt, limit=16*1024, deadline=deadline, protocol=True)
    observe()
    send_claude_user(channel, launch.session, prompt, deadline=deadline, uuid=request)
    progress('claude-startup-request-sent')
    lifecycle = None
    if (launch.in_place and applied.policy.image_sha256 == launch.in_place_image_sha256
            or applied.policy.image_sha256 == CLAUDE_STREAM_IMAGE_SHA256):
        lifecycle = ClaudeLifecycle(launch.session, request)
        lifecycle.read(channel, 'queued', deadline)
        progress('claude-startup-queued')
        lifecycle.read(channel, 'started', deadline)
        progress('claude-startup-started')
    startup = channel.read(deadline)
    check = 'provider-init'
    if type(startup) is dict and startup.get('type')=='system' and startup.get('subtype')=='init':
        if startup.get('plugins') != []:
            check = 'provider-plugins'
        elif startup.get('skills') != []:
            check = 'provider-skills'
    with _checked_frame(channel,startup,check):
        require(_matches_provider(launch, startup, launch.session, image_sha256=applied.policy.image_sha256,
                                  seatbelt_memory_sha256=applied.seatbelt_memory_sha256),
                STARTUP_ERROR)
    progress('claude-provider-initialized')
    reading = ReadTurn(calls, strict=not getattr(launch, 'tools', ()))
    for _ in range(32):
        event = channel.read(deadline)
        with _checked_frame(channel,event,'session-binding'):
            require(event.get('session_id') == launch.session and event.get('parent_tool_use_id') is None
                    and event.get('agent_id') is None, STARTUP_ERROR)
        kind = event.get('type')
        if kind == 'result':
            with _checked_frame(channel,event,'startup-result'):
                reply = event.get('result')
                require(event.get('subtype') == 'success'
                        and event.get('is_error') is False and event.get('user_message_uuid') == request
                        and event.get('deferred_tool_use') is None and type(reply) is str
                        and (not reading.strict or reading.reply == 'READY' and reply == 'READY'), STARTUP_ERROR)
                require(not any(marker in reply for marker in reading.denied_markers), READ_ERROR)
                require(len(reading.evidence) == len(calls) and not reading.calls and not reading.pending, READ_ERROR)
                denials = event.get('permission_denials')
                require(type(denials) is list and all(type(row) is dict
                        and type(row.get('tool_use_id')) is str
                        and reading.evidence.get(row['tool_use_id'],{}).get('error') is True
                        for row in denials), READ_ERROR)
                denial_ids = {row['tool_use_id'] for row in denials}
                require(len(denial_ids) == len(denials) and reading.denials <= denial_ids, READ_ERROR)
                for denial in denials:
                    read = reading.evidence[denial['tool_use_id']]
                    require('tool_name' not in denial or denial['tool_name'] == read['tool'], READ_ERROR)
                    if 'tool_input' in denial:
                        key = 'file_path' if read['tool'] == 'Read' else 'command'
                        operand = denial['tool_input']
                        require(type(operand) is dict and operand.get(key) == read['operand'], READ_ERROR)
            if lifecycle is not None:
                lifecycle.read(channel, 'completed', deadline)
            break
        with _checked_frame(channel,event,'startup-read'):
            if kind == 'system' and event.get('subtype') == 'permission_denied':
                reading.denied(event)
                continue
            if kind == 'assistant':
                reading.assistant(event)
            else:
                require(kind == 'user' and event.get('isReplay') is not True, STARTUP_ERROR)
                reading.user(event)
    else:
        require(False, STARTUP_ERROR)
    require(all(_canary(path) == expected for path,expected in preimages.items()), READ_ERROR)
    observe()
    proof = sha256(canonical_bytes({'session':launch.session,'request':request,
                   'launch':applied.policy.launch_sha256,'boundary':applied.policy.boundary_sha256,
                   'policy':applied.policy.policy_sha256,'pid':applied.pid,'birth':applied.birth,
                   'tools':reading.evidence})).hexdigest()
    return startup, ClaudeStartupEvidence(applied, launch.session, proof)
