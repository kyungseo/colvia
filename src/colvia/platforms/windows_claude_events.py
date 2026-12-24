"""Validate known Claude notices without treating telemetry as Work effects."""

from hashlib import sha256
import json
from pathlib import Path
import time

from ..codec import RecordError, require


def same_session(event, session):
    identity = [event[key] for key in ('session_id', 'sessionId') if key in event]
    return bool(identity) and all(value == session for value in identity)


def check_rate_notice(event, session, error, *, transcript=False):
    require(same_session(event, session), error)
    if transcript and 'rate_limit_info' not in event:
        # The persisted status-only row can carry just a utilization sample.
        utilization = event.get('utilization')
        require(type(utilization) in (int, float) and 0 <= utilization < 2**64
                and 'status' not in event, error)
        return

    info = event.get('rate_limit_info')
    require(type(info) is dict and info.get('status') in ('allowed', 'allowed_warning'), error)
    for field in ('utilization', 'surpassedThreshold'):
        if field in info:
            ratio = info[field]
            require(type(ratio) in (int, float) and 0 <= ratio < 2**64, error)
    # A separate overage state can be rejected while included usage is allowed.
    require('overageStatus' not in info or
            info['overageStatus'] in ('allowed', 'allowed_warning', 'rejected'), error)


_INIT_PREFIX = 'scoped-git-windows-claude-init-'
INIT_ERRORS = frozenset(_INIT_PREFIX+kind for kind in
    ('plugins-missing','plugins-invalid','plugins-active','skills-missing','skills-invalid',
     'skills-active','cwd','tools','permission','mcp'))


def verify_init(event, *, cwd_matches, tools, permissions, error):
    # An omitted or malformed field is different from a reported active extension.
    # All three cases still fail closed, and no untrusted value becomes an error message.
    require(type(event) is dict,error)
    for field in ('plugins','skills'):
        require(field in event,_INIT_PREFIX+field+'-missing')
        require(type(event[field]) is list,_INIT_PREFIX+field+'-invalid')
        require(not event[field],_INIT_PREFIX+field+'-active')
    require(cwd_matches,_INIT_PREFIX+'cwd')
    inventory = event.get('tools')
    require(type(inventory) is list and all(type(tool) is str for tool in inventory)
            and len(inventory)==len(tools) and set(inventory)==tools,_INIT_PREFIX+'tools')
    require(event.get('permissionMode') in permissions,_INIT_PREFIX+'permission')
    require(event.get('mcp_servers')==[],_INIT_PREFIX+'mcp')


def failed_turn(event):
    kind = event.get('type')
    return (kind=='assistant' and (event.get('isApiErrorMessage') is True or
                                  event.get('is_api_error_message') is True) or
            kind=='result' and event.get('is_error') is True)


PRINT_RESULT_ERROR = 'scoped-git-windows-claude-print-result-unproven'
PRINT_EXTENSIONS_ERROR = 'scoped-git-claude-extensions-active'
PRINT_START_ERROR = 'scoped-git-windows-claude-print-start-unproven'
PRINT_LOGIN_ERROR = 'scoped-git-windows-claude-login-expired'
PRINT_EXIT_TIMEOUT = 'scoped-git-windows-claude-print-exit-timeout'
PRINT_OUTPUT_LIMIT = 'scoped-git-windows-claude-print-output-limit'
PRINT_FRAME_LIMIT = 16 * 1024 * 1024


class ProtectedPrint:
    """Interpret one owned CLI turn. File and shell effects are proven separately."""

    def __init__(self, session, directory, tools, *, clock=time.monotonic):
        self.session = session
        self.directory = directory
        self.tools = set(tools)
        self.clock = clock
        self.start_deadline = None
        self.exit_deadline = None
        self.started = False
        self.result_sha256 = None
        self.pending = bytearray()

    def launched(self, _pid):
        self.start_deadline = self.clock()+90

    def receive(self, data):
        self.pending.extend(data)
        consumed = 0
        progress = False
        while (end := self.pending.find(b'\n', consumed)) != -1:
            require(end-consumed<=PRINT_FRAME_LIMIT,PRINT_OUTPUT_LIMIT)
            raw = bytes(self.pending[consumed:end]).removesuffix(b'\r')
            consumed = end+1
            if raw.strip():
                progress = self.event(raw) or progress
        del self.pending[:consumed]
        require(len(self.pending)<=PRINT_FRAME_LIMIT,PRINT_OUTPUT_LIMIT)
        return progress

    def event(self, raw):
        try:
            event = json.loads(raw)
        except (ValueError, RecursionError) as error:
            raise RecordError(PRINT_RESULT_ERROR) from error
        require(type(event) is dict,PRINT_RESULT_ERROR)
        kind = event.get('type')
        require(same_session(event,self.session),PRINT_RESULT_ERROR)
        if kind=='rate_limit_event':
            check_rate_notice(event,self.session,PRINT_RESULT_ERROR)
            return False
        require(self.result_sha256 is None,PRINT_RESULT_ERROR)
        if kind=='system' and event.get('subtype')=='init':
            require(not self.started and event.get('apiKeySource') in (None,'none','oauth'),PRINT_START_ERROR)
            verify_init(event,cwd_matches=type(event.get('cwd')) is str and Path(event['cwd'])==self.directory,
                        tools=self.tools,permissions=('dontAsk',),error=PRINT_START_ERROR)
            self.started = True
            return True
        if failed_turn(event):
            error = event.get('error')
            require(not (event.get('api_error_status')==401 or error=='authentication_failed'),PRINT_LOGIN_ERROR)
            raise RecordError(PRINT_RESULT_ERROR)
        require(self.started or kind=='system',PRINT_START_ERROR)
        require(kind!='control_request',PRINT_RESULT_ERROR)
        if kind=='result':
            require(self.started and event.get('subtype')=='success' and event.get('is_error') is False
                    and event.get('stop_reason') in (None,'end_turn')
                    and event.get('permission_denials',[])==[],PRINT_RESULT_ERROR)
            self.exit_deadline = self.clock()+5
            self.result_sha256 = sha256(raw).hexdigest()
            return True
        # Provider notifications and message text cannot prove that tools ran.
        return False

    def health(self):
        now = self.clock()
        require(self.started or (self.start_deadline is not None and now<self.start_deadline),PRINT_START_ERROR)
        require(self.exit_deadline is None or now<self.exit_deadline,PRINT_EXIT_TIMEOUT)

    def completed(self):
        require(self.started and self.result_sha256 is not None and not self.pending.strip(),PRINT_RESULT_ERROR)
        return self.result_sha256
