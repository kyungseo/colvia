"""One ephemeral Codex App Server turn with Colvia-owned copy tools on macOS."""
from contextlib import contextmanager
import errno
from hashlib import sha256
import json
import os
from pathlib import Path
import ssl
import stat

from ..codec import RecordError, canonical_bytes, require
from ..codex_copy_diagnostics import FAILURES, NOTICE_KINDS, UNEXPECTED_NOTICE, codex_diagnostics
from ..execution.guards import checked_payload
from ..release_protected_tools import MAC_CODEX_PROFILE as PROFILE
from .codex_managed_policy import (confirm_completed_turn_requirements,
                                   confirm_requirements, read_requirements)
from .codex_protected_features import DENIED_FEATURES, NEUTRAL, exact_feature, feature_audit, neutral
from .darwin_codex_moderation import NOTICE as MODERATION, ORDER as MODERATION_ORDER, TurnModeration, check_control
from .darwin_scoped_goal import _write_bytes
from .windows_codex_edit_calls import callback_fields

HOST_TOOLS = ('prepare_copy', 'read_result', 'edit_copy')
_PERMISSION = 'colvia_scoped'
_ERROR = 'scoped-git-codex-startup-unproven'
_CALLBACK = 'scoped-git-codex-file-callback-unproven'
_STRUCTURED = {
    'code_mode': {'enabled':False,'excluded_tool_namespaces':['functions']},
    'code_mode_host': {'enabled':True,'disable_in_process_fallback':True},
    'multi_agent_v2': {'enabled':False,'disable_native_tools':True},
}
_DISABLED = ('shell_tool','view_image','sleep_tool','shell_snapshot','incremental_tools')
_FLAGS = {**dict.fromkeys(DENIED_FEATURES + _DISABLED, False), **_STRUCTURED,
          'skip_host_skill_discovery':True}
_MODEL = 'gpt-6.2-sol'
_PERSONAL_PLANS = ('go', 'plus', 'pro', 'prolite', 'promax')
_LOGIN = 'scoped-git-codex-login-required'
_ACCOUNT = 'scoped-git-codex-account-unverified'
_ROUTING = 'scoped-git-codex-workspace-routing-failed'
_SUBSCRIPTION = 'scoped-git-codex-subscription-unsupported'
_ORDER = 'scoped-git-codex-event-order'
_TURN = 'scoped-git-codex-turn-failed'
_PARALLEL = 'scoped-git-codex-parallel-call'
_FINAL_READ = 'scoped-git-codex-final-read-required'
_RESULT = 'scoped-git-codex-result-unverified'
ACCOUNT_ISSUES = frozenset((_LOGIN, _ACCOUNT, _ROUTING, _SUBSCRIPTION))
_DESCRIPTORS = 'scoped-git-codex-descriptor-limit'
_PROTOCOL = 'scoped-git-codex-protocol-refused'
_CLOSURE = 'scoped-git-session-closure-unproven'
COPY_FAILURES = FAILURES | frozenset((
    _CLOSURE,
    'darwin-os-error', 'execution-pid-reuse', 'execution-work-process-observation-unavailable',
))


def copy_failure(error):
    if isinstance(error, OSError):
        return _DESCRIPTORS if error.errno in (errno.EMFILE,errno.ENFILE) else 'darwin-os-error'
    code = error.code if isinstance(error, RecordError) else None
    return code if type(code) is str and code in COPY_FAILURES else _PROTOCOL


def closure_failure(first=None, observation=None):
    # Cleanup can fail independently. Never use the preceding refusal as
    # evidence that all processes exited or copy an upstream message.
    error = RecordError(_CLOSURE)
    if type(first) is str and first in COPY_FAILURES:
        error._colvia_native_failure = (first, 'darwin-active')
        error._colvia_native_cleanup = _CLOSURE
    else:
        error._colvia_native_failure = (_CLOSURE, 'darwin-cleanup')
    diagnostic = codex_diagnostics(observation)
    if diagnostic:
        error._colvia_codex_diagnostics = diagnostic
    return error


def verify_account(reply):
    account = reply.get('account')
    require('account' in reply and (account is None or type(account) is dict), _ACCOUNT)
    require(account is not None and account.get('type')=='chatgpt', _LOGIN)
    require(account.get('planType') in _PERSONAL_PLANS, _SUBSCRIPTION)


def _account_refusal(frame, ident):
    # Only a reply to this specific read can identify a routing failure.
    # Never propagate provider text, account identifiers or error data.
    error = frame.get('error')
    if (set(frame) in ({'id','error'}, {'jsonrpc','id','error'}) and
            frame.get('jsonrpc','2.0')=='2.0' and type(frame['id']) is int and frame['id']==ident and
            type(error) is dict and type(error.get('code')) is int and error['code']==-32603 and
            error.get('message') in ('workspace routing discovery failed', 'workspace routing discovery timed out')):
        return _ROUTING
    return _ACCOUNT


def _toml(value):
    if type(value) is dict:
        return '{' + ','.join(json.dumps(k)+'='+_toml(v) for k,v in value.items()) + '}'
    return json.dumps(value, ensure_ascii=False, separators=(',',':'))


def _permissions(scratch):
    return {'filesystem':{':minimal':'read',str(scratch):'read'},'network':{'enabled':False}}


def command(agent, scratch):
    config = {
        **dict(NEUTRAL), 'model':_MODEL, 'approval_policy':'never',
        'permissions.'+_PERMISSION:_permissions(scratch), 'default_permissions':_PERMISSION,
        'forced_login_method':'chatgpt','cli_auth_credentials_store':'file',
        'mcp_servers':{}, 'notify':[], 'web_search':'disabled', 'project_doc_max_bytes':0,
        'include_environment_context':False, 'analytics.enabled':False,
        'skills.include_instructions':False, 'check_for_update_on_startup':False,
        'suppress_unstable_features_warning':True, 'tools.experimental_request_user_input':{'enabled':False},
        **{'features.'+key:value for key,value in _FLAGS.items()},
    }
    return (str(agent), *(arg for key,value in config.items() for arg in ('-c',key+'='+_toml(value))),
            'app-server','--strict-config','--listen','stdio://')


def thread_frame(scratch, host):
    tools = [dict(spec, type='function', deferLoading=False) for spec in host.tools()]
    require(tuple(t['name'] for t in tools) == HOST_TOOLS, _ERROR)
    namespace = {'type':'namespace','name':'colvia','description':'Use only the approved Colvia copy.',
                 'tools':tools}
    params = {'cwd':str(scratch),'permissions':_PERMISSION,'approvalPolicy':'never',
              'runtimeWorkspaceRoots':[str(scratch)], 'ephemeral':True,'dynamicTools':[namespace]}
    return canonical_bytes({'id':2,'method':'thread/start','params':params})


_SYSTEM_CA = Path('/private/etc/ssl/cert.pem')
_CA_LIMIT = 4 * 1024 * 1024


def _ca_path_identity():
    # Check the real system path, including / itself. Never resolve a symlink
    # or use a caller-supplied alternative if a component is unsafe.
    chain = []
    for parent in reversed(_SYSTEM_CA.parents):
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022, _ERROR)
        chain.append((info.st_dev, info.st_ino, info.st_mode, info.st_gid))
    info = _SYSTEM_CA.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022
            and info.st_nlink == 1 and 512 <= info.st_size <= _CA_LIMIT, _ERROR)
    return tuple(chain), info


def _ca_identity():
    try:
        chain, info = _ca_path_identity()
        fd = os.open(_SYSTEM_CA, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            require(os.path.samestat(info, os.fstat(fd)), _ERROR)
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                raw = stream.read(_CA_LIMIT + 1)
            end_chain, end = _ca_path_identity()
            require(chain == end_chain and os.path.samestat(info, end)
                    and info.st_ctime_ns == end.st_ctime_ns and len(raw) == info.st_size == end.st_size, _ERROR)
        finally:
            os.close(fd)
        count = raw.count(b'-----BEGIN CERTIFICATE-----')
        require(0 < count <= 4096 and count == raw.count(b'-----END CERTIFICATE-----')
                == raw.count(b'-----BEGIN ') == raw.count(b'-----END ') and b'\0' not in raw, _ERROR)
        # An empty TLS client context parses only this PEM. No default
        # trust lookup, user credential store or network access is needed.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cadata=raw.decode('ascii'))
        require(context.cert_store_stats() == {'x509':count, 'x509_ca':count, 'crl':0}, _ERROR)
        return chain, info.st_dev, info.st_ino, info.st_ctime_ns, info.st_mtime_ns, sha256(raw).digest()
    except (OSError, UnicodeError):
        raise RecordError(_ERROR) from None


def environment(scratch, profile):
    return {'HOME':str(scratch),'CODEX_HOME':str(profile),'TMPDIR':str(scratch),
            'PATH':'/usr/bin:/bin','LANG':'en_US.UTF-8','NO_COLOR':'1',
            'SSL_CERT_FILE':str(_SYSTEM_CA)}


@contextmanager
def checked_environment(scratch, profile):
    # Bind a single launch to the current OS bundle, allowing an OS update
    # between launches but never consuming the previous process environment.
    before = _ca_identity()
    # Never mask an exception from the launched process or its teardown.
    yield environment(scratch, profile)
    require(_ca_identity() == before, _ERROR)


def sandbox(argv, profile, scratch, private):
    """No provider path to project, originals, name table, edit target or user tools."""
    agent = Path(argv[0])
    companion = agent.with_name('codex-code-mode-host')
    for path in (scratch,profile,agent,companion,*private):
        require(path.is_absolute() and path.resolve(strict=True)==path, _ERROR)
    require(not scratch.is_relative_to(profile) and not profile.is_relative_to(scratch)
            and all(not path.is_relative_to(base) and not base.is_relative_to(path)
                    for path in (scratch,profile,agent,companion) for base in private), _ERROR)

    def rules(paths, kind='subpath'):
        return ' '.join('('+kind+' '+json.dumps(str(p),ensure_ascii=False)+')' for p in paths)

    policy = (
        '(version 1)', '(allow default)', '(deny process-exec)',
        '(allow process-exec '+rules((agent,companion),'literal')+')',
        '(deny file-write*)', '(allow file-write* '+rules((scratch,profile))+')',
        '(allow file-write-data (literal "/dev/null"))',
        '(deny file-read-data (subpath "/Users") (subpath "/Volumes"))',
        '(allow file-read-data '+rules((scratch,profile))+' '+rules((agent,companion),'literal')+')',
        '(deny file-read* '+rules(private)+')',
        '(deny file-read* (subpath "/Library/Keychains") (subpath "/System/Library/Keychains"))',
        '(deny mach-lookup (global-name "com.apple.SecurityServer") (global-name "com.apple.securityd")'
        ' (global-name "com.apple.securityd.xpc") (global-name "com.apple.secd"))',
    )
    return ('/usr/bin/sandbox-exec','-p','\n'.join(policy),*argv)


def _without_nulls(value):
    if type(value) is dict:
        return {k:_without_nulls(v) for k,v in value.items() if v is not None}
    return value


def verify_config(reply, scratch, profile):
    layers, config = reply.get('layers'), reply.get('config')
    require(type(config) is dict and type(layers) is list and 1 <= len(layers) <= 8, _ERROR)
    flags = 0
    for layer in layers:
        require(type(layer) is dict and type(layer.get('name')) is dict
                and type(layer.get('config')) is dict, _ERROR)
        name = layer['name']
        if name.get('type') == 'sessionFlags':
            flags += 1
        else:
            require(layer['config'] == {} and (name.get('type') in ('system','packagedDefaults') or
                    name == {'type':'user','file':str(profile/'config.toml'),'profile':None}), _ERROR)
    features = config.get('features')
    require(flags == 1 and type(features) is dict and
            all(exact_feature(features.get(k),v) for k,v in _FLAGS.items()) and
            features.get('codex_hooks',False) is False and neutral(config) and
            config.get('default_permissions') == _PERMISSION and
            _without_nulls(config.get('permissions')) == {_PERMISSION:_permissions(scratch)} and
            config.get('model') == _MODEL and config.get('approval_policy') == 'never' and
            config.get('forced_login_method') == 'chatgpt' and
            config.get('cli_auth_credentials_store') == 'file' and config.get('mcp_servers') == {} and
            config.get('web_search') == 'disabled' and config.get('project_doc_max_bytes') == 0 and
            config.get('include_environment_context') is False and
            config.get('skills',{}).get('include_instructions') is False and
            config.get('chatgpt_base_url') in (None,'https://chatgpt.com/backend-api/') and
            not any(config.get(k) for k in ('apps','plugins','hooks','notify')), _ERROR)
    return features


def _ident(value):
    require(type(value) is str and 0 < len(value) <= 128 and value.isascii() and
            all(c.isalnum() or c in '-_' for c in value), _CALLBACK)
    return value


def verify_thread(reply, scratch):
    thread = reply.get('thread')
    require(type(thread) is dict and thread.get('ephemeral') is True and thread.get('path') is None
            and thread.get('cwd') == str(scratch) and thread.get('turns') == []
            and reply.get('modelProvider') == 'openai' and reply.get('model') == _MODEL
            and reply.get('runtimeWorkspaceRoots') == [str(scratch)]
            and reply.get('instructionSources') == [] and reply.get('approvalPolicy') == 'never'
            and reply.get('cwd') == str(scratch)
            and reply.get('sandbox') == {'type':'readOnly','networkAccess':False}
            and _without_nulls(reply.get('activePermissionProfile')) == {'id':_PERMISSION}, _ERROR)
    return _ident(thread.get('id'))


class Calls:
    """Bind each owned read or write to started → request → matched completion."""
    def __init__(self, host, thread, turn):
        self.host, self.thread, self.turn = host, thread, turn
        self.active = self.items = self.readback = None
        self.seen, self.requests = set(), set()
        self.previous_read = False

    def item(self, method, item):
        tool = item.get('tool')
        signature = (_ident(item.get('id')), tool, item.get('arguments'))
        require(item.get('namespace')=='colvia' and tool in HOST_TOOLS and
                type(signature[2]) is dict, _CALLBACK)
        if method == 'item/started':
            require(self.active is None, _PARALLEL)
            require(signature[0] not in self.seen, _ORDER)
            require(item.get('status')=='inProgress' and item.get('success') is None and
                    item.get('contentItems') is None, _CALLBACK)
            self.active = signature
            self.seen.add(signature[0])
            return
        require(method == 'item/completed' and self.active == signature and self.items is not None, _ORDER)
        require(item.get('status') == 'completed' and item.get('success') is True
                and item.get('contentItems') == self.items, _CALLBACK)
        self.active = self.items = None

    def request(self, frame, send, guard):
        params, request = frame.get('params'), frame.get('id')
        require(self.active is not None and self.items is None, _ORDER)
        require(frame.get('method') == 'item/tool/call' and
                set(frame) in ({'method','id','params'}, {'jsonrpc','method','id','params'}) and
                frame.get('jsonrpc','2.0') == '2.0' and
                (type(request) is int and 0 <= request < 2**53 or
                 type(request) is str and 0 < len(request) <= 128 and request.isascii()) and
                request not in self.requests and callback_fields(params,'colvia') and
                (params['threadId'],params['turnId']) == (self.thread,self.turn) and
                self.active == (params['callId'],params['tool'],params['arguments']), _CALLBACK)
        self.requests.add(request)
        _, tool, args = self.active
        if tool == 'edit_copy':
            require(self.previous_read or self.host.work.previous_result_sha256 is None, _CALLBACK)
        guard()
        response = self.host.invoke(tool,args)
        guard()
        if tool == 'read_result':
            # A rejected read can legitimately omit sha256. It is neither
            # a completed read nor a response that may be sent as successful.
            expected = self.host.edited or self.host.work.previous_result_sha256
            require(type(response) is dict and response.get('status') == 'result' and
                    type(expected) is str and response.get('sha256') == args.get('sha256') == expected,
                    _RESULT)
        checked_payload(response,limit=65536)
        self.items = [{'type':'inputText','text':canonical_bytes(response).decode('utf-8')}]
        send({'id':request,'result':{'success':True,'contentItems':self.items}})
        self.host.response_sent(tool,response)
        if tool == 'edit_copy' and response.get('status') == 'edited':
            self.readback = None
        if tool == 'read_result':
            self.readback = response['sha256']
            if self.host.edited is None:
                self.previous_read = True

    def complete(self):
        require(self.active is None, _ORDER)
        require(not self.host.retry_pending, _CALLBACK)
        if self.host.edited is not None:
            require(self.readback == self.host.edited, _FINAL_READ)
        else:
            require(self.host.pending_seen and self.host.work.delivered is None, _CALLBACK)


_ERROR_TYPES = {
    'contextWindowExceeded':'context', 'unauthorized':'auth', 'modelNotFound':'model',
    'internalServerError':'internal', 'badRequest':'request', 'threadRollbackFailed':'request',
    'serverOverloaded':'capacity', 'flexUnavailable':'capacity', 'policyCapacityUnavailable':'capacity',
    'cyberPolicy':'policy', 'bioPolicy':'policy', 'misalignmentPolicyViolation':'policy',
    'tooManyDenials':'policy', 'sandboxError':'policy',
    'usageLimitExceeded':'quota', 'sessionBudgetExceeded':'quota', 'rateLimitExceeded':'quota',
    'apiKeySpendLimitExceeded':'quota', 'projectSpendLimitExceeded':'quota',
    'organizationSpendLimitExceeded':'quota', 'gatewaySpendLimitExceeded':'quota',
}
_TRANSPORT_ERRORS = ('httpConnectionFailed','responseStreamConnectionFailed',
                     'responseStreamDisconnected','responseTooManyFailedAttempts')


def _error_kind(params, thread, turn):
    # Never infer a category from the provider's message, HTTP status or
    # retry hint. Only correlate a typed error to this exact active turn.
    if (not thread or not turn or set(params) != {'threadId','turnId','willRetry','error'}
            or params['threadId'] != thread or params['turnId'] != turn
            or type(params['willRetry']) is not bool):
        return 'other'
    error = params['error']
    if (type(error) is not dict or type(error.get('message')) is not str or
            not error.keys() <= {'message','additionalDetails','misalignment','codexErrorInfo'}):
        return 'other'
    info = error.get('codexErrorInfo')
    if type(info) is str:
        return _ERROR_TYPES.get(info,'other')
    if type(info) is dict and len(info)==1:
        key, detail = next(iter(info.items()))
        if key in _TRANSPORT_ERRORS and type(detail) is dict and detail.keys() <= {'httpStatusCode'}:
            status = detail.get('httpStatusCode')
            if status is None or type(status) is int and 0 <= status <= 65535:
                return 'transport'
    return 'other'


def _refused_notice(frame, thread, turn):
    # The wire decision has already been made. A known name is not permission
    # to accept, skip or retry any notification.
    method = frame.get('method')
    kind = method if type(method) is str and method in NOTICE_KINDS else 'other'
    category = {'notice_kind':kind}
    if kind == 'error':
        category['error_kind'] = _error_kind(frame['params'],thread,turn)
    error = RecordError(UNEXPECTED_NOTICE)
    error._colvia_codex_notice = category
    return error


def _notification(frame, thread, turn):
    require(set(frame) <= {'method','params','jsonrpc','emittedAtMs'}
            and frame.get('jsonrpc','2.0')=='2.0' and type(frame.get('params')) is dict, _ERROR)
    method, params = frame.get('method'), frame['params']
    if method == 'remoteControl/status/changed':
        require(params.get('status') == 'disabled', _ERROR)
    elif method == 'account/updated':
        require(params.get('reason')=='workspaceRoutingReady' and params.get('authMode')=='chatgpt', _ERROR)
    elif method == 'thread/started':
        require(thread is not None and params.get('thread',{}).get('id') == thread, _ERROR)
    elif method == 'thread/status/changed':
        require(thread is not None and params.get('threadId') == thread and
                params.get('status',{}).get('type') in ('idle','active'), _ERROR)
    elif method in ('account/rateLimits/updated','thread/tokenUsage/updated'):
        require(('threadId' not in params or params['threadId']==thread) and
                ('turnId' not in params or params['turnId']==turn), _ERROR)
    else:
        return False
    return True


class Protocol:
    """Startup control never includes a goal or any document content."""
    def __init__(self, channel, guard, deadline):
        self.channel, self.guard, self.deadline = channel, guard, deadline
        self.next_id, self.thread, self.turn = 10, None, None
        self.issued = False
        self._misplaced_notice = False
        self.provider_policy_status = None
        self.last_passed_step = 'root-verified'

    def send(self, frame):
        self.guard()
        payload = checked_payload(frame, limit=1048575, deadline=self.deadline, protocol=True)
        _write_bytes(self.channel,payload+b'\n',self.deadline)

    def call(self, method, params, *, ident=None):
        if ident is None:
            self.next_id += 1
            ident = self.next_id
        self.send({'id':ident,'method':method,'params':params})
        for _ in range(64):
            frame = self.channel.read(self.deadline)
            if frame.get('method') == MODERATION:
                self._misplaced_notice = True
                raise RecordError(MODERATION_ORDER)
            if 'id' not in frame or method in ('thread/start','turn/start'):
                check_control(frame)
            if 'id' not in frame:
                if not _notification(frame,self.thread,self.turn):
                    if frame.get('method') in ('turn/started','turn/completed','item/started','item/completed'):
                        raise RecordError(_ORDER)
                    raise _refused_notice(frame,self.thread,self.turn)
                continue
            if method == 'turn/start' and 'error' in frame:
                require(frame.get('id') == ident, _ORDER)
                raise RecordError(_TURN)
            if method == 'account/read' and 'error' in frame:
                require(False, _account_refusal(frame, ident))
            require(set(frame) in ({'id','result'},{'jsonrpc','id','result'}) and
                    frame.get('jsonrpc','2.0')=='2.0' and type(frame['id']) is int and
                    frame['id']==ident and type(frame['result']) is dict,
                    _ACCOUNT if method == 'account/read' else _ERROR)
            return frame['result']
        require(False,_ERROR)

    def _requirements(self, check, *args):
        # Shared requirements checks normalize wire errors. Preserve an
        # out-of-turn policy notice as the first refusal, never its contents.
        try:
            return check(self.call,*args)
        except RecordError:
            if self._misplaced_notice:
                raise RecordError(MODERATION_ORDER) from None
            raise

    def startup(self, launch, profile, host):
        hello = self.call('initialize',{'clientInfo':{'name':'colvia','version':'1'},
                          'capabilities':{'experimentalApi':True,
                                          'optOutNotificationMethods':['thread/readState/changed']}},ident=1)
        require(hello.get('platformFamily') == 'unix' and hello.get('platformOs')=='macos' and
                hello.get('codexHome')==str(profile),_ERROR)
        self.send({'method':'initialized','params':{}})
        self.last_passed_step = 'initialized'
        verify_account(self.call('account/read',{'refreshToken':False}))
        self.last_passed_step = 'account-verified'
        self.initial = self._requirements(read_requirements)
        query = {'cwd':str(launch.scratch),'includeLayers':True}
        before = verify_config(self.call('config/read',query),launch.scratch,profile)
        require(self.call('mcpServerStatus/list',{'limit':20,'detail':'toolsAndAuthOnly'})
                == {'data':[],'nextCursor':None},_ERROR)
        self.last_passed_step = 'config-verified'
        require(launch.initial_frame == thread_frame(launch.scratch,host),_ERROR)
        self.response = self.call('thread/start',json.loads(launch.initial_frame)['params'],ident=2)
        self.thread = verify_thread(self.response, launch.scratch)
        self._requirements(confirm_requirements,self.initial)
        after = verify_config(self.call('config/read',query),launch.scratch,profile)
        require(before==after,_ERROR)
        self.audit = feature_audit([before,after],lambda _,q:self.call('experimentalFeature/list',q),
                                   additional=_DISABLED)
        self.last_passed_step = 'thread-verified'

    def run(self, host, goal, check_helper):
        require(not self.issued and self.thread is not None,_ERROR)
        self.issued = True
        checked_payload(goal.text)
        self.guard()
        params = {'threadId':self.thread, 'input':[{'type':'text','text':goal.text}]}
        self.last_passed_step = 'turn-requested'
        turn = self.call('turn/start',params,ident=3).get('turn')
        require(type(turn) is dict and turn.get('status')=='inProgress' and turn.get('error') is None,_TURN)
        self.turn = _ident(turn.get('id'))
        host.begin_turn(host.session,self.turn)
        calls = Calls(host,self.thread,self.turn)
        moderation = TurnModeration()
        started = False
        for _ in range(16384):
            frame = self.channel.read(self.deadline)
            # Renew only for validated turn transitions or bound tool
            # progress. Repeated display updates cannot keep a turn alive.
            if frame.get('method') == MODERATION:
                moderation.notice(frame,self.thread,self.turn,started=started,tool_active=calls.active is not None)
                continue
            check_control(frame)
            if 'id' in frame:
                require(started,_ORDER)
                moderation.allow_work()
                calls.request(frame,self.send,check_helper)
                self.channel.record_progress()
                if calls.active[1] == 'read_result':
                    self.last_passed_step = 'result-read'
                elif calls.active[1] == 'edit_copy' and host.edited is not None and not host.retry_pending:
                    self.last_passed_step = 'edit-verified'
                elif calls.active[1] == 'prepare_copy' and host.work.delivered is not None:
                    self.last_passed_step = 'copy-delivered'
                continue
            if _notification(frame,self.thread,self.turn):
                continue
            method,p = frame['method'],frame['params']
            if method not in ('turn/started','turn/completed','item/started','item/completed',
                              'item/agentMessage/delta','item/reasoning/textDelta',
                              'item/reasoning/summaryTextDelta','item/reasoning/summaryPartAdded',
                              'item/plan/delta','turn/plan/updated'):
                raise _refused_notice(frame,self.thread,self.turn)
            require(p.get('threadId')==self.thread,_ORDER)
            if method in ('turn/started','turn/completed'):
                observed = p.get('turn')
                require(type(observed) is dict and observed.get('id')==self.turn,_ORDER)
                require(observed.get('error') is None,_TURN)
                if method=='turn/started':
                    require(not started,_ORDER)
                    require(observed.get('status')=='inProgress',_TURN)
                    started = True
                    self.channel.record_progress()
                    self.last_passed_step = 'turn-started'
                    continue
                require(started,_ORDER)
                require(observed.get('status')=='completed',_TURN)
                calls.complete()
                status = moderation.complete(frame)
                self.channel.record_progress()
                self._requirements(confirm_completed_turn_requirements,self.initial)
                self.provider_policy_status = status
                self.last_passed_step = 'turn-completed'
                return
            require(started and p.get('turnId')==self.turn,_ORDER)
            if method in ('item/agentMessage/delta','item/reasoning/textDelta',
                          'item/reasoning/summaryTextDelta','item/reasoning/summaryPartAdded',
                          'item/plan/delta','turn/plan/updated'):
                continue
            item = p.get('item')
            require(method in ('item/started','item/completed') and type(item) is dict,_CALLBACK)
            moderation.item(frame)
            if item.get('type') == 'dynamicToolCall':
                calls.item(method,item)
                if method == 'item/completed':
                    self.channel.record_progress()
            else:
                require(item.get('type') in ('userMessage','agentMessage','reasoning','plan'),_CALLBACK)
        require(False,_CALLBACK)
