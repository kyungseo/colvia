"""Restricted Claude file tools over a bounded, owned Windows pipe session."""
from hashlib import sha256
import json
import os
from queue import Empty, Full, Queue
import threading
import time

from ..codec import RecordError, require
from .windows_claude_events import check_rate_notice, failed_turn, same_session, verify_init
from .provider_wait import ProviderWait


TOOLS = frozenset({'Read','Edit','Write'})
PERMISSION = {'disableAllHooks':True,'autoMemoryEnabled':False,'permissions':{
    'ask':['Read','Edit','Write'],'blockReadsOutsideWorkingDirectories':True,'blockWritesOutsideWorkingDirectories':True}}
OPTIONS = ('-p','--safe-mode','--restricted','--tools','Read,Edit,Write','--permission-mode','manual',
           '--permission-prompts','host','--permission-prompt-tool','stdio','--setting-sources','',
           '--strict-mcp-config','--mcp-config','{"mcpServers":{}}','--no-session-persistence','--no-chrome',
           '--disable-slash-commands','--input-format','stream-json','--output-format','stream-json','--verbose')


LOGIN_REQUIRED = 'group-worker-claude-login-required'
PROVIDER_ERROR = 'group-worker-claude-provider-error'
RESPONSE_INCOMPLETE = 'group-worker-claude-response-incomplete'
NO_EDITS = 'group-worker-result-unavailable'
_CATEGORIES = {LOGIN_REQUIRED: 'authentication-failed', PROVIDER_ERROR: 'provider-error',
               RESPONSE_INCOMPLETE: 'response-incomplete', NO_EDITS: 'no-edit-result',
               'process-idle-timeout': 'response-incomplete', 'process-timeout': 'response-incomplete',
    'windows-provider-output-closed': 'response-incomplete',
    'windows-provider-shutdown-timeout': 'response-incomplete'}
_STAGES = ('executable-check', 'login-check', 'job-start', 'initialize', 'goal-delivery',
           'extension-inventory', 'tool-inventory', 'provider-response', 'job-exit', 'edit-proof', 'cleanup')


def verify_claude_diagnostics(value):
    require(type(value) is dict and value.keys() == {'category','last_passed','first_failed','execution'}
            and value['category'] in (*_CATEGORIES.values(),'unconfirmed')
            and value['last_passed'] in (*_STAGES,None) and value['first_failed'] in _STAGES
            and value['execution'] in ('not-started','closed','unknown'),
            'group-worker-claude-diagnostics-invalid')


class ClaudeWorkerFailure(RecordError):
    def __init__(self, code, last_passed, first_failed, execution):
        self.diagnostics = dict(category=_CATEGORIES.get(code,'unconfirmed'), last_passed=last_passed,
                                first_failed=first_failed, execution=execution)
        verify_claude_diagnostics(self.diagnostics)
        super().__init__(code)


def provider_failure(event, session):
    if not same_session(event,session):
        return None
    if not failed_turn(event):
        return None
    kind = event.get('type')
    status = event.get('api_error_status')
    if type(status) is int and status==401 and (kind=='result' or event.get('error')=='authentication_failed'):
        return LOGIN_REQUIRED
    return PROVIDER_ERROR


def path_key(path):
    require(type(path) is str and 0<len(path)<=1024 and os.path.isabs(path),'group-worker-path-invalid')
    return os.path.normcase(os.path.normpath(path))


def _correlation(value):
    require(type(value) is str and bool(value), 'group-worker-turn-incomplete')
    return sha256(value.encode('utf-8')).digest()


class Conversation:
    def __init__(self, root, allowed, session, prompt):
        self.root=path_key(str(root))
        self.allowed={path_key(str(path)):path for path in allowed}
        self.session=session
        self.prompt=prompt
        self.expected_control='startup'
        self.started=False
        self.result=False
        self.prompt_sent=False
        self.calls={}
        self.edits=set()

    @staticmethod
    def request(request_id, subtype):
        return dict(type='control_request',request_id=request_id,request=dict(subtype=subtype))

    def receive(self, event):
        require(type(event) is dict,'group-worker-turn-incomplete')
        kind=event.get('type')
        if kind=='rate_limit_event':
            check_rate_notice(event,self.session,'group-worker-turn-incomplete')
            return None
        if any(key in event for key in ('session_id','sessionId')):
            require(same_session(event,self.session),'group-worker-turn-incomplete')
        if self.prompt_sent and (code:=provider_failure(event,self.session)):
            raise RecordError(code)
        if kind=='control_response':
            response=event.get('response')
            require(type(response) is dict and response.get('subtype')=='success'
                    and self.expected_control is not None
                    and response.get('request_id')==self.expected_control
                    and type(response.get('response')) is dict,'group-worker-initialization-refused')
            body=response['response']
            if response['request_id']=='startup':
                require(body.get('current_permission_mode') in ('default','manual'),'group-worker-permission-mode-unverified')
                self.expected_control='mcp'
                return self.request('mcp','mcp_status')
            require(response['request_id']=='mcp' and body.get('mcpServers')==[],
                    'group-worker-mcp-unverified')
            self.expected_control=None
            return dict(type='user',session_id=self.session,parent_tool_use_id=None,
                        message=dict(role='user',content=self.prompt))
        if kind=='system' and event.get('subtype')=='init':
            error = 'group-worker-claude-inventory-mismatch'
            require(self.prompt_sent and not self.started and event.get('session_id')==self.session,error)
            verify_init(event,cwd_matches=path_key(event.get('cwd'))==self.root,tools=TOOLS,
                        permissions=('manual','default'),error=error)
            self.started=True
        elif kind=='control_request':
            req=event['request']; payload=req.get('input')
            require(self.started and req.get('subtype')=='can_use_tool','group-worker-unknown-permission-request')
            name=req.get('tool_name')
            path=payload.get('file_path') if type(payload) is dict else None
            key=path_key(path) if type(path) is str and os.path.isabs(path) else None
            allowed=name in TOOLS and key in self.allowed and self.allowed[key].resolve(strict=True)==self.allowed[key]
            if allowed and name in {'Edit','Write'}:
                require(self.allowed[key].stat().st_nlink==1,'group-worker-scope-unqualified')
            reply=dict(behavior='allow',updatedInput=payload) if allowed else dict(behavior='deny',message='Outside the exact approved Work scope.')
            return dict(type='control_response',response=dict(subtype='success',request_id=event['request_id'],response=reply))
        elif kind in ('assistant','user'):
            require(event.get('isApiErrorMessage',False) is False,'group-worker-turn-incomplete')
            content=event.get('message',{}).get('content',())
            if not isinstance(content,list):
                return None
            for part in content:
                if self.result and part.get('type') in ('tool_use', 'tool_result'):
                    raise RecordError('group-worker-output-after-completion')
                if part.get('type')=='tool_use':
                    require(self.started and part.get('name') in TOOLS,'group-worker-claude-inventory-mismatch')
                    payload=part.get('input',{})
                    name=part['name']
                    given=payload.get('file_path')
                    key=path_key(given) if type(given) is str and os.path.isabs(given) else None
                    self.calls[_correlation(part['id'])]=(name,key if key in self.allowed else None)
                elif part.get('type')=='tool_result' and not part.get('is_error'):
                    call_id=part.get('tool_use_id')
                    require(type(call_id) is str and bool(call_id),'group-worker-tool-result-outside-scope')
                    name,key=self.calls.get(_correlation(call_id),(None,None))
                    require(self.started and key in self.allowed,'group-worker-tool-result-outside-scope')
                    if name in {'Edit','Write'}:
                        self.edits.add(key)
        elif kind=='result':
            require(self.started and not self.result and event.get('session_id')==self.session
                    and event.get('subtype')=='success' and event.get('is_error') is False,
                    'group-worker-turn-incomplete')
            self.result=True
        return None


def run(cli, root, paths, session, env, prompt, *, cancelled, startup_seconds, architecture=None):
    from .windows_job import JobAPI
    from .windows_process import parallel_lines
    convo=Conversation(root,paths,session,prompt)
    from .claude_extensions import disabled_plugins, windows_inventory
    try:
        extensions=windows_inventory(cli,env.get('TEMP'),cancelled=cancelled.is_set,architecture=architecture)
    except (OSError,RecordError) as exc:
        code=getattr(exc,'code','scoped-git-windows-claude-catalog-unavailable')
        execution='unknown' if code.endswith('-unknown') else 'not-started'
        raise ClaudeWorkerFailure(code,'login-check','extension-inventory',execution) from exc
    settings=dict(PERMISSION,disableClaudeAiConnectors=True,syncClaudeAiPlugins=False,
                  syncClaudeAiSkills=False,enabledPlugins=disabled_plugins(extensions))
    argv=[str(cli),*OPTIONS,'--settings',json.dumps(settings,separators=(',',':')),
          '--session-id',session]
    a=JobAPI(); handles=set(); threads=[]; queue=Queue(maxsize=1); job=None; complete=False
    stopping=threading.Event()
    close_failed=threading.Event()
    def pipe():
        pair=a.pipe(); handles.update(pair); return pair
    def close(handle):
        handles.remove(handle)
        try:
            a.close(handle)
        except OSError as exc:
            close_failed.set()
            raise RecordError('windows-pipe-closure-unknown') from exc
    def publish(item):
        while not stopping.is_set():
            try:
                queue.put(item, timeout=.05)
                return True
            except Full:
                continue
        return False

    def drain(handle, label):
        pending=bytearray()
        try:
            while not stopping.is_set() and (piece:=a.read_pipe(handle,16384)):
                if label=='stdout':
                    for line in parallel_lines(pending, piece):
                        if not publish(('line',line)):
                            return
                        del line
                # Diagnostic bytes on stderr are never retained or counted as progress.
            require(not pending.strip(),'group-worker-output-truncated')
        except (OSError,ValueError) as exc:
            publish(('error',exc))
        finally:
            try:
                a.close(handle)
            except OSError:
                # Cancellation can stop queue consumption before this close.
                close_failed.set()
                publish(('error',RecordError('windows-pipe-closure-unknown')))
            finally:
                publish(('eof',label))

    def send(handle,event):
        raw=json.dumps(event,ensure_ascii=True,separators=(',',':')).encode()+b'\n'
        require(len(raw)<=32768,'group-worker-input-limit')
        while raw:
            raw=raw[a.write_pipe(handle,raw):]
    last_passed,stage = 'login-check','job-start'
    first_failure = None
    execution = 'not-started'
    try:
        inp=pipe(); out=pipe(); err=pipe()
        execution = 'unknown'
        checks = {}
        if architecture is not None:
            from .windows_architecture import require_group_child

            checks['before_resume'] = lambda child: require_group_child(child, cli, architecture)
        job=a.start(argv,str(root),env,(inp[0],out[1],err[1]), **checks)
        started=time.monotonic_ns()
        last_passed,stage = 'job-start','initialize'
        for handle in (inp[0],out[1],err[1]):
            close(handle)
        for handle,label in ((out[0],'stdout'),(err[0],'stderr')):
            thread=threading.Thread(target=drain,args=(handle,label),daemon=True)
            # Only the reader closes its pipe after a successful transfer.
            handles.remove(handle)
            try:
                thread.start()
            except RuntimeError as error:
                handles.add(handle)
                raise RecordError('windows-pipe-closure-unknown') from error
            threads.append(thread)
        send(inp[1],convo.request('startup','initialize'))
        startup_deadline = time.monotonic() + startup_seconds
        exit_deadline = None
        waiting = ProviderWait('Claude 작업기', 'Claude worker', clock=time.monotonic)
        seen_messages = set()
        seen_requests = set()
        eof=set()
        while len(eof)<2 or not (job.exited() and job.active()==0):
            require(not cancelled.is_set(),'process-cancelled')
            now = time.monotonic()
            if not convo.prompt_sent:
                require(now < startup_deadline, 'process-timeout')
            if (job.exited() or 'stdout' in eof or convo.result) and exit_deadline is None:
                exit_deadline = now + 5
            if exit_deadline is not None:
                require(now < exit_deadline, 'windows-provider-shutdown-timeout' if job.exited() or convo.result
                        else 'windows-provider-output-closed')
            elif convo.prompt_sent:
                waiting.poll()
            try:
                kind,value=queue.get(timeout=.03)
            except Empty:
                continue
            if kind=='error':
                raise value
            if kind=='eof':
                eof.add(value)
            if kind=='line' and value.strip():
                was_started, had_result = convo.started, convo.result
                event = json.loads(value)
                reply = convo.receive(event)
                message = event.get('message')
                message_id = message.get('id') if type(message) is dict else None
                fresh_message = (event.get('type') == 'assistant' and same_session(event, session)
                                 and type(message_id) is str and message_id and _correlation(message_id) not in seen_messages)
                content = message.get('content') if type(message) is dict else None
                fresh_message = fresh_message and type(content) is list and bool(content)
                if fresh_message:
                    seen_messages.add(_correlation(message_id))
                control = event.get('response') if event.get('type') == 'control_response' else event
                request_id = control.get('request_id') if type(control) is dict else None
                fresh_request = (reply is not None and type(request_id) is str and request_id
                                 and _correlation(request_id) not in seen_requests)
                if fresh_request:
                    seen_requests.add(_correlation(request_id))
                if not had_result and (fresh_request or fresh_message or convo.started != was_started or convo.result):
                    waiting.note()
                if convo.started and not was_started:
                    last_passed,stage = 'tool-inventory','provider-response'
                if reply is not None:
                    require(inp[1] in handles,'group-worker-output-after-completion')
                    if reply.get('request',{}).get('subtype')=='mcp_status':
                        last_passed,stage = 'initialize','goal-delivery'
                    send(inp[1],reply)
                    if reply.get('type')=='user':
                        convo.prompt_sent = True
                        waiting.note()
                        last_passed = 'goal-delivery'
                        stage = 'provider-response' if convo.started else 'tool-inventory'
                if convo.result and inp[1] in handles:
                    last_passed,stage = 'provider-response','job-exit'
                    close(inp[1])
                # Release decoded payloads before waiting for another large response.
                del event, value, message, content, control, reply, message_id, request_id
        require(convo.result, RESPONSE_INCOMPLETE)
        require(job.code()==0,'group-worker-turn-incomplete')
        last_passed,stage = 'job-exit','edit-proof'
        require(bool(convo.edits),NO_EDITS)
        complete=True
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        first_failure = error
    finally:
        stopping.set()
        try:
            try:
                if job is not None:
                    try:
                        if not complete:
                            job.stop()
                            end=time.monotonic()+5
                            while not (job.exited() and job.active()==0):
                                require(time.monotonic()<end,'windows-child-closure-unknown')
                                time.sleep(.02)
                    finally:
                        job.close()
            finally:
                for handle in handles:
                    try:
                        a.close(handle)
                    except OSError:
                        close_failed.set()
                end=time.monotonic()+5
                for thread in threads:
                    thread.join(max(0,end-time.monotonic()))
                require(not any(thread.is_alive() for thread in threads),'windows-pipe-closure-unknown')
                require(not close_failed.is_set(),'windows-pipe-closure-unknown')
            if job is not None:
                execution = 'closed'
        except (OSError, ValueError) as error:
            execution = 'unknown'
            if first_failure is None:
                first_failure,stage = error,'cleanup'
    if first_failure is not None:
        code = getattr(first_failure,'code','group-worker-process-unavailable')
        raise ClaudeWorkerFailure(code,last_passed,stage,execution) from first_failure
    return dict(identity=session,provider='claude',started_ns=started,closed_ns=time.monotonic_ns(),
                writes=[str(convo.allowed[key].relative_to(root).as_posix()) for key in sorted(convo.edits)],
                job_closed=True,exit=0)
