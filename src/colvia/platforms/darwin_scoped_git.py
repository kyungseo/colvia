"""macOS launch/query composition for an independently qualified native port.

This module prepares and verifies the Work-side binding. It does not infer
native protection or closure from provider output. The installed factory must
select the port from the qualified release, never from a project setting.
"""
from contextlib import ExitStack
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from threading import Lock
from uuid import uuid4

from colvia.codec import RecordError, canonical_bytes, require
from colvia.execution import schema
from colvia.platforms.posix import open_directory, stamp
from .darwin_location import checked_identity
from .claude_copy_tools import CLAUDE_SDK_SERVER
from .claude_extensions import disabled_plugins, empty_extensions
from colvia.release_protected_tools import CLAUDE_STREAM_IMAGE_SHA256
from colvia.scoped_git_records import LIMIT, TOTAL_LIMIT, scoped_paths, validate_changes

# The present managed runtime supports Apple silicon. An x64 or other machine
# must receive its own platform qualification, not reuse these statements.
_ARM64 = 0x0100000C
_IMAGE_LIMIT = {'agent':512*1024*1024,'mxc':128*1024*1024,'checker':128*1024*1024}
_CONFIG_LIMIT = 64*1024
_ID = re.compile(r'[0-9a-f]{64}')
_NATIVE_PROFILE = 'colvia_scoped'
_TOOLS = frozenset(('Read','Edit','Write','Bash'))
# Work with Colvia host tools runs without the provider's command tool, so
# the model cannot start processes that outlive the provider.
COMMANDLESS_TOOLS = ('Read',)


def claude_builtin_tools(host_tools):
    return COMMANDLESS_TOOLS if host_tools else ('Read','Edit','Write','Bash')


_SDK_TOOL = re.compile(r'mcp__colvia__[a-z_]{1,32}')
_REQUIRED_TARGET_PROBES = frozenset(('approved_effect','unapproved_unchanged','auth_boundary',
                                      'no_extension_execution','managed_settings_checked'))


def _hash(raw):
    return sha256(raw).hexdigest()


def _hex(value):
    return type(value) is str and _ID.fullmatch(value) is not None


def _arm64_image(raw):
    if raw[:4] == b'\xcf\xfa\xed\xfe':
        return len(raw)>=8 and int.from_bytes(raw[4:8],'little')==_ARM64
    width = {b'\xca\xfe\xba\xbe':20,b'\xca\xfe\xba\xbf':32}.get(raw[:4])
    if width is None or len(raw)<8:
        return False
    count = int.from_bytes(raw[4:8],'big')
    return 0<count<=16 and len(raw)>=8+width*count and any(
        int.from_bytes(raw[i:i+4],'big')==_ARM64 for i in range(8,8+width*count,width))


def _observe_darwin_tool(path, *, role):
    """Read the image and capture both durable and current mount identity."""
    path = Path(path)
    limit = _IMAGE_LIMIT.get(role)
    code = 'scoped-git-mac-tool-unqualified'
    require(limit is not None and path.is_absolute() and path.resolve(strict=True)==path, code)
    folder = open_directory(path.parent)
    try:
        fd = os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=folder)
        with os.fdopen(fd,'rb',buffering=0) as stream:
            before = os.fstat(stream.fileno())
            require(stat.S_ISREG(before.st_mode) and before.st_nlink==1 and
                    before.st_mode&0o111 and 0<before.st_size<=limit,code)
            image = stream.read(min(before.st_size,600))
            require(_arm64_image(image),code)
            digest, size = sha256(image), len(image)
            while size<before.st_size:
                block = stream.read(min(1024*1024,before.st_size-size))
                require(bool(block),'scoped-git-tool-changed')
                digest.update(block)
                size += len(block)
            require(not stream.read(1),'scoped-git-tool-changed')
            live = stamp('',before)
            volume, file_id = checked_identity(stream.fileno(), before)
            named = os.stat(path.name,dir_fd=folder,follow_symlinks=False)
            require(live==stamp('',os.fstat(stream.fileno()))==stamp('',named),
                    'scoped-git-tool-changed')
            durable = replace(live, volume=volume, file_id=file_id)
            tool = {'path':str(path),'sha256':digest.hexdigest(),'identity':asdict(durable)}
            return tool, asdict(live)
    finally:
        os.close(folder)


def inspect_darwin_tool(path, *, role):
    """Read a native image in bounded chunks without starting it."""
    tool, _ = _observe_darwin_tool(path, role=role)
    return tool


def inspect_approved_darwin_tool(tool, *, role):
    """Match the approved record and return the live stamp for in-operation checks."""
    observed, live = _observe_darwin_tool(tool['path'], role=role)
    # A historic record has only its original mount number and inode. Accept
    # it only if the entire old stamp still matches; do not infer a UUID.
    if tool == observed or tool == dict(observed, identity=live):
        return live
    return None


def _relative_scope(plan):
    if 'changes' in plan:
        changes = plan['changes']
        validate_changes(changes,plan['renames'])
    elif 'target' in plan:
        changes = {plan['target']:'modify'}
    else:
        changes = dict.fromkeys(plan['preimages'],'modify')
    names = scoped_paths([*sorted(changes),*sorted(plan['inputs'])])
    return names, [name for name in sorted(changes) if changes[name] != 'delete']


def _directories(files, directory):
    directory = Path(directory)
    require(directory.is_absolute() and directory.resolve(strict=True)==directory,
            'scoped-git-edit-identity')
    edit, scratch = directory/'editing', directory/'scratch'
    for path in (directory,edit,scratch):
        files.private_directory(path)
    return edit,scratch


def _projection(files, edit, scratch, reads):
    identities = {}
    for path in reads:
        info = path.lstat()
        require(path.resolve(strict=True)==path and stat.S_ISREG(info.st_mode) and info.st_nlink==1
                and info.st_uid==os.getuid() and info.st_mode&0o077==0,'scoped-git-edit-identity')
        identities[path.relative_to(edit).as_posix()] = asdict(stamp('',info))
    return canonical_bytes({'directories':[files.directory_identity(path) for path in (edit,scratch)],
                            'files':identities})


def _literal_permission(path):
    # Claude permission rules are gitignore patterns. Anchor at the
    # filesystem root and escape glob characters, including backslash itself.
    return '/' + ''.join('\\'+c if c in '\\*?[]' else c for c in str(path))


def _claude_settings(reads,writes,scratch,tools=(),deny_read=(),allow_read=(),builtin_ids=()):
    readable = (scratch/'.colvia-read-approved.txt',) if tools else reads
    allow = [f'Read({_literal_permission(path)})' for path in readable]
    deny = ['Cd']
    if tools:
        deny.extend(f'Read({_literal_permission(path)})' for path in reads)
    # Claude uses the Edit path rule for both Edit and Write.
    allow += [f'Edit({_literal_permission(path)})' for path in writes]
    allow += list(tools)
    filesystem = {'allowWrite':[str(scratch),*map(str,writes)]}
    if deny_read:
        # Deny a broad region and allow the work folder back, so no protected path is named.
        filesystem['denyRead'] = list(map(str,deny_read))
    if allow_read:
        filesystem['allowRead'] = list(map(str,allow_read))
    return {
        'disableAllHooks':True, 'disableClaudeAiConnectors':True,
        'syncClaudeAiPlugins':False, 'syncClaudeAiSkills':False, 'autoMemoryEnabled':False,
        'enabledPlugins':disabled_plugins(builtin_ids),
        'permissions':{'defaultMode':'dontAsk','allow':allow,'deny':deny},
        'sandbox':{'enabled':True,'failIfUnavailable':True,'allowUnsandboxedCommands':False,
                   'autoAllowBashIfSandboxed':True,'excludedCommands':[],
                   'filesystem':filesystem,
                   'network':{'strictAllowlist':True,'allowedDomains':[],'allowLocalBinding':False}},
    }


def _claude_configs(directory,reads,writes,scratch,tools=(),deny_read=(),allow_read=(),builtin_ids=()):
    servers = {CLAUDE_SDK_SERVER:{'type':'sdk','name':CLAUDE_SDK_SERVER}} if tools else {}
    return ((directory/'mac-claude-settings.json',
             canonical_bytes(_claude_settings(reads,writes,scratch,tools,deny_read,allow_read,builtin_ids))),
            (directory/'mac-claude-mcp.json',canonical_bytes({'mcpServers':servers})))


def _codex_overrides(edit,writes,scratch):
    from .codex_protected_features import DENIED_FEATURES, MAC_LEGACY, NEUTRAL
    grants = {':minimal':'read',str(edit):'read',str(scratch):'write'}
    grants.update({str(path):'write' for path in writes})
    filesystem = ','.join(json.dumps(path)+'='+json.dumps(access) for path,access in grants.items())
    return [
        'permissions.'+_NATIVE_PROFILE+'={filesystem={'+filesystem+'},network={enabled=false}}',
        'default_permissions='+json.dumps(_NATIVE_PROFILE),
        *('features.'+key+'=false' for key in DENIED_FEATURES+MAC_LEGACY),
        'features.skip_host_skill_discovery=true','project_doc_max_bytes=0','notify=[]',
        'mcp_servers={}','web_search="disabled"','forced_login_method="chatgpt"',
        *(key+'='+json.dumps(value) for key,value in NEUTRAL),
    ]


@dataclass(frozen=True)
class Launch:
    provider: str
    session: str
    cwd: Path
    edit: Path
    scratch: Path
    reads: tuple
    writes: tuple
    argv: tuple
    files: tuple
    initial_frame: bytes
    approved_plan: str
    approved_profile: bytes
    projection: bytes
    tools: tuple = ()
    deny_read: tuple = ()
    allow_read: tuple = ()
    in_place: bool = False
    in_place_image_sha256: str | None = None
    builtin_ids: tuple = ()

    def digest(self):
        statement = {
            'provider':self.provider,'session':self.session,'cwd':str(self.cwd),
            'edit':str(self.edit),'scratch':str(self.scratch),
            'reads':list(map(str,self.reads)),'writes':list(map(str,self.writes)),
            'argv':list(self.argv),'files':[[str(path),_hash(body)] for path,body in self.files],
            'frame_sha256':_hash(self.initial_frame),'plan_sha256':self.approved_plan,
            'profile_sha256':_hash(self.approved_profile),'projection_sha256':_hash(self.projection)
        }
        if self.tools or self.deny_read or self.allow_read:
            statement['codex_copy' if self.provider=='codex' else 'claude_extra'] = {'tools':list(self.tools),'deny_read':list(map(str,self.deny_read)),
                                         'allow_read':list(map(str,self.allow_read))}
        if self.in_place:
            statement['claude_in_place'] = self.in_place_image_sha256
        return _hash(canonical_bytes(statement))


def prepare_launch(files, directory, plan, provider, scope, *, tools=(), deny_read=(), allow_read=(),
                   in_place=False, agent_tool=None, copy_host=None):
    require(type(in_place) is bool and (not in_place or provider=='claude-code' and bool(tools)),
            'scoped-git-session-policy-unproven')
    require(provider in ('codex','claude-code') and scope['agent']==provider and
            (scope['os'],scope['architecture'])==('macos','arm64'),
            'scoped-git-mac-profile-unqualified')
    tools,deny_read,allow_read = tuple(tools),tuple(map(Path,deny_read)),tuple(map(Path,allow_read))
    if copy_host is not None:
        from .darwin_codex_protocol import HOST_TOOLS, PROFILE, command, thread_frame
        require(provider=='codex' and scope['profile']==PROFILE and 'pseudonym_grant' in plan and
                tools==HOST_TOOLS and not (deny_read or allow_read),'scoped-git-mac-profile-unqualified')
    else:
        require(provider=='claude-code' or not (tools or deny_read or allow_read or 'pseudonym_grant' in plan),
                'scoped-git-mac-profile-unqualified')
        require(len(set(tools))==len(tools) and all(type(t) is str and _SDK_TOOL.fullmatch(t) for t in tools)
                and all(p.is_absolute() for p in (*deny_read,*allow_read)),'scoped-git-session-policy-unproven')
    edit,scratch = _directories(files,directory)
    names, writable = _relative_scope(plan)
    reads = tuple(edit/name for name in names)
    writes = tuple(edit/name for name in writable)
    projection = _projection(files,edit,scratch,reads)
    require(agent_tool is None or in_place,'scoped-git-session-policy-unproven')
    selected_agent = plan['tools']['agent'] if agent_tool is None else agent_tool
    agent = selected_agent['path']
    image = selected_agent.get('sha256') if in_place else None
    require(not in_place or _hex(image),'scoped-git-session-policy-unproven')
    builtin_ids = ()
    session = str(uuid4())
    if copy_host is not None:
        require(writes==(copy_host.target,) and copy_host.work.commitment==plan['pseudonym_grant'],
                'scoped-git-pseudonym-copy-unproven')
        session = copy_host.session
        argv,frame,config,cwd = command(agent,scratch),thread_frame(scratch,copy_host),(),scratch
    elif provider == 'codex':
        argv = [agent]
        overrides = _codex_overrides(edit,writes,scratch)
        for item in overrides:
            argv.extend(('-c',item))
        argv.extend(('app-server','--strict-config','--listen','stdio://'))
        frame = canonical_bytes({'id':2,'method':'thread/start','params':{
            'cwd':str(edit),'permissions':_NATIVE_PROFILE,'approvalPolicy':'never','ephemeral':True}})
        config = ()
        cwd = edit
    else:
        settings = directory/'mac-claude-settings.json'
        mcp = directory/'mac-claude-mcp.json'
        if in_place:
            from .darwin_pptx_in_place import verified_builtin_ids
            builtin_ids = verified_builtin_ids(selected_agent)
        config = _claude_configs(directory,reads,() if tools else writes,scratch,tools,deny_read,allow_read,builtin_ids)
        require(sum(len(body) for _,body in config)<=_CONFIG_LIMIT,'scoped-git-session-policy-unproven')
        # Managed JSON messages never expose the provider's manual shell mode.
        argv = [agent,'--print','--safe-mode','--input-format','stream-json','--output-format','stream-json','--verbose',
                '--no-session-persistence','--setting-sources','','--settings',str(settings),
                '--permission-mode','dontAsk','--tools',','.join(claude_builtin_tools(tools)),'--no-chrome','--strict-mcp-config',
                '--mcp-config',str(mcp),'--disable-slash-commands',
                '--system-prompt','Follow the provided task and the enforced tool policy.',
                '--session-id',session]
        frame = b''
        cwd = scratch
    require(sum(len(a.encode('utf-8')) for a in argv)<=_CONFIG_LIMIT,'scoped-git-session-policy-unproven')
    return Launch(provider,session,cwd,edit,scratch,reads,writes,tuple(argv),config,frame,
                  _hash(canonical_bytes(plan)),canonical_bytes(scope),projection,tools,deny_read,allow_read,in_place,image,builtin_ids)


def _claude_memory_is_disabled(request, response, image_sha256, seatbelt_memory_sha256=None):
    if 'memory_paths' in response:
        return response['memory_paths'] == []
    # The pinned executable omits the field when memory is disabled. Require
    # the exact launch settings, rather than accepting silence from any CLI.
    in_place = getattr(request,'in_place',False)
    exact_legacy = not in_place and image_sha256 == CLAUDE_STREAM_IMAGE_SHA256
    verified_in_place = in_place and _hex(image_sha256) and image_sha256 == request.in_place_image_sha256 and _hex(seatbelt_memory_sha256)
    if type(request) is not Launch or not (exact_legacy or verified_in_place):
        return False
    settings = canonical_bytes(_claude_settings(request.reads, () if request.tools else request.writes, request.scratch,
                                                request.tools, request.deny_read, request.allow_read, request.builtin_ids))
    return (request.scratch.parent / 'mac-claude-settings.json', settings) in request.files


def _matches_provider(request, response, observed_session, *, image_sha256=None, seatbelt_memory_sha256=None):
    if type(response) is not dict:
        return False
    if request.provider == 'codex':
        profile = response.get('activePermissionProfile')
        thread = response.get('thread')
        return (type(profile) is dict and profile.get('id')==_NATIVE_PROFILE and
                type(thread) is dict and type(observed_session) is str and 0<len(observed_session)<=128 and
                thread.get('id')==observed_session and response.get('cwd')==str(request.cwd if getattr(request,'tools',()) else request.edit) and
                response.get('approvalPolicy')=='never')
    tools = response.get('tools')
    extra = frozenset(getattr(request,'tools',()))
    expected = frozenset(claude_builtin_tools(extra)) | extra
    servers = [{'name':CLAUDE_SDK_SERVER,'status':'connected','source':'sdk'}] if extra else []
    return (type(tools) is list and len(tools)==len(expected)
            and all(type(tool) is str for tool in tools) and set(tools)==expected
            and response.get('type')=='system' and response.get('subtype')=='init'
            and response.get('session_id')==request.session==observed_session
            and response.get('cwd')==str(request.cwd) and response.get('permissionMode')=='dontAsk'
            and response.get('sandbox_enabled') is True
            and response.get('mcp_servers')==servers
            and empty_extensions(response)
            and (not getattr(request,'in_place',False) or _hex(image_sha256)
                 and image_sha256 == request.in_place_image_sha256 and _hex(seatbelt_memory_sha256))
            and _claude_memory_is_disabled(request, response, image_sha256, seatbelt_memory_sha256))


def _verify_process_closure(value, *, launch_sha256, image_sha256):
    error = 'scoped-git-session-closure-unproven'
    try:
        schema.exact(value,'launch_sha256 policy_sha256 image_sha256 boundary_sha256 launcher_pid '
            'pid birth returncode group_absent final_scan_confirmed children evidence_sha256',error)
        require(value['launch_sha256']==launch_sha256 and value['image_sha256']==image_sha256
                and value['group_absent'] is True and value['final_scan_confirmed'] is True,error)
        for name in ('launch_sha256','policy_sha256','image_sha256','boundary_sha256','evidence_sha256'):
            schema.sha(value[name])
        for name in ('launcher_pid','pid'):
            schema.integer(value[name],1,(1<<31)-1)
        require(value['pid']!=value['launcher_pid'],error)
        schema.birth(value['birth'])
        schema.integer(value['returncode'],-255,255)
        children = value['children']
        require(type(children) is list and len(children)<=256,error)
        previous = 0
        for child in children:
            schema.exact(child,'pid birth absent',error)
            pid = child['pid']
            schema.integer(pid,previous+1,(1<<31)-1)
            schema.birth(child['birth'])
            require(pid not in (value['pid'],value['launcher_pid']) and child['absent'] is True,error)
            previous = pid
        proof = {name:item for name,item in value.items() if name!='evidence_sha256'}
        require(value['evidence_sha256']==schema.digest(proof),error)
    except RecordError as failed:
        if failed.code==error:
            raise
        raise RecordError(error) from failed


def verified_result(request, observation, profile, *, closure_launch_sha256, image_sha256):
    require(type(observation) is dict and observation.get('launch_sha256')==request.digest() and
            observation.get('session')==request.session, 'scoped-git-session-closure-unproven')
    child = observation.get('child')
    require(child in ('not-launched','closed'),'scoped-git-session-closure-unproven')
    if child == 'not-launched':
        require(observation.get('pre_spawn_refused') is True,'scoped-git-session-closure-unproven')
        return {'closed':True,'child':child,'protected':False,'reason':'launch-preflight-failed'}
    closed = observation.get('closure')
    codex_copy = request.provider == 'codex' and bool(getattr(request,'tools',()))
    if codex_copy:
        from .darwin_codex_protocol import ACCOUNT_ISSUES, COPY_FAILURES, HOST_TOOLS, PROFILE, closure_failure
        require(profile == PROFILE and request.tools == HOST_TOOLS,'scoped-git-approved-goal-unproven')
    try:
        _verify_process_closure(closed,launch_sha256=closure_launch_sha256,image_sha256=image_sha256)
    except RecordError:
        if codex_copy:
            raise closure_failure(observation.get('first_failure'), observation) from None
        raise
    if (observation.get('pre_goal_refused') is True or
            (request.provider == 'claude-code' or getattr(request,'tools',())) and observation.get('post_goal_refused') is True):
        from .codex_managed_policy import MANAGED_POLICY_ISSUES

        refused = {'closed':True,'child':child,'protected':False,'reason':'policy-unproven'}
        if codex_copy:
            from ..codex_copy_diagnostics import codex_diagnostics

            refused.update(codex_diagnostics(observation))
        if codex_copy and not observation.get('start_issue'):
            refused['failure_stage'] = 'edit' if observation.get('post_goal_refused') is True else 'start'
            first = observation.get('first_failure')
            if type(first) is str and first in COPY_FAILURES:
                refused['first_failure'] = first
        elif request.provider == 'codex':
            issue = observation.get('start_issue')
            require(type(issue) is str and (issue in MANAGED_POLICY_ISSUES or
                    codex_copy and issue in ACCOUNT_ISSUES and
                    observation.get('pre_goal_refused') is True and 'post_goal_refused' not in observation),
                    'scoped-git-approved-goal-unproven')
            refused['start_issue'] = issue
            if codex_copy and issue in ACCOUNT_ISSUES:
                refused['first_failure'] = issue
        else:
            from ..scoped_git_interruption import claude_diagnostics, claude_failure_step, claude_frame_failure, diagnostic

            refused.update(claude_diagnostics(observation))
            refused['first_failure'] = diagnostic(observation.get('first_failure'))
            refused['first_failure_step'] = claude_failure_step(observation.get('first_failure_step'))
            frame = claude_frame_failure(observation.get('first_failure_diagnostic'))
            if frame is not None:
                refused['first_failure_diagnostic'] = frame
            refused['failure_stage'] = 'edit' if observation.get('post_goal_refused') is True else 'start'
            if isinstance(observation.get('unexpected_error'), Exception):
                refused['unexpected_error'] = observation['unexpected_error']
        return refused
    require(type(observation.get('exit')) is int and observation['exit']==closed['returncode']
            and observation.get('policy_sha256')==closed['policy_sha256'],
            'scoped-git-session-closure-unproven')
    probes = observation.get('probes')
    required = _REQUIRED_TARGET_PROBES
    if request.provider == 'claude-code' and 'approved_goal_sha256' in observation:
        required = required | {'claude_pre_goal_read'}
    from ..scoped_git_interruption import claude_diagnostics

    evidence = claude_diagnostics(observation) if request.provider=='claude-code' else {}
    if request.provider=='codex' and 'codex_feature_audit' in observation:
        from .codex_protected_features import validate_audit
        validate_audit(observation['codex_feature_audit'])
        evidence['codex_feature_audit']=observation['codex_feature_audit']
    if (type(probes) is not dict or set(probes)!=required or
            not all(type(v) is dict and v.get('pass') is True and _hex(v.get('sha256')) for v in probes.values())):
        failure = 'scoped-git-claude-probes-unproven'
    elif observation['exit'] != 0:
        failure = 'scoped-git-claude-provider-exit-nonzero'
    elif not _matches_provider(request, observation.get('provider'), observation.get('provider_session_id'),
                               image_sha256=image_sha256,
                               seatbelt_memory_sha256=observation.get('seatbelt_memory_sha256')):
        failure = 'scoped-git-claude-provider-readback-unproven'
    else:
        result = {'closed':True,'child':child,'protected':True,'profile':profile,
                  'session':request.session,'policy_sha256':observation['policy_sha256'],
                  'launch_sha256':request.digest(),
                  'probe_sha256':_hash(canonical_bytes(probes)),'closure_sha256':closed['evidence_sha256'],**evidence}
        if codex_copy:
            from ..scoped_git_records import require_mac_codex_policy

            result.update(provider_policy_status=observation.get('provider_policy_status'),
                          mac_codex_policy_sha256=observation.get('mac_codex_policy_sha256'))
            try:
                require_mac_codex_policy(result)
            except RecordError:
                return {'closed':True,'child':child,'protected':False,'reason':'policy-unproven',
                        'first_failure':'scoped-git-codex-result-unverified','failure_stage':'edit'}
        return result
    refused = {'closed':True,'child':child,'protected':False,'reason':'policy-unproven',**evidence}
    if request.provider == 'claude-code':
        refused.update(first_failure=failure,first_failure_step='claude-result-policy')
    return refused


def mac_agent_binding(session):
    return _hash(canonical_bytes({'agent':session['mac_agent'],'launch':session['launch_sha256'],
                                  'goal':session['approved_goal_sha256'],'closure':session['closure_sha256']}))


class DarwinScopedRunner:
    """ScopedGitWork's exact three-method adapter.

    The private installed factory supplies the release gate and the already
    qualified native port. The port owns managed account/profile configuration,
    binary pin rechecks, process observation and isolated checking.
    """
    @property
    def supports_expanded_plan(self):
        return getattr(self.port,'supports_expanded_plan',False) is True

    def supports_plan(self, plan):
        if getattr(self.port,'codex_copy_only',False) is True:
            from .darwin_codex_protocol import PROFILE
            return (self.provider=='codex' and self.approved_scope is not None and
                    self.approved_scope['profile']==PROFILE and 'pseudonym_grant' in plan)
        if 'pseudonym_grant' in plan:
            return self.provider == 'claude-code' and getattr(self.port, 'pseudonym_documents', False) is True
        if 'changes' in plan:
            return self.supports_expanded_plan
        if 'preimages' in plan:
            return len(plan['preimages']) == 1 or self.supports_expanded_plan
        return 'target' in plan

    def __init__(self, *, entry, files, provider, gate, port, approved_scope=None, inspect=inspect_darwin_tool,
                 submit_plan=None):
        self.entry,self.files,self.provider,self.gate,self.port = entry,files,provider,gate,port
        self.approved_scope,self.inspect = approved_scope,inspect
        self.submit_plan_sha256 = None if submit_plan is None else _hash(canonical_bytes(submit_plan))
        require(port is not None and gate is not None,'scoped-git-mac-profile-unqualified')

    def inspect_tools(self, tools):
        require(set(tools)==set(_IMAGE_LIMIT),'scoped-git-mac-tool-unqualified')
        if self.inspect is inspect_darwin_tool:
            require(all(inspect_approved_darwin_tool(tool,role=role) is not None
                        for role,tool in tools.items()),'scoped-git-tool-changed')
            observed = {role:dict(tool, identity=dict(tool['identity'])) for role,tool in tools.items()}
        else:
            observed = {role:self.inspect(tool['path'],role=role) for role,tool in tools.items()}
            require(observed==tools,'scoped-git-tool-changed')
        with self.gate(self.entry,self.provider,observed,approved=self.approved_scope):
            self.port.inspect(observed)
        return observed

    def _in_place(self, tools):
        from ..release_protected_tools import mac_pptx_in_place

        return (self.approved_scope is not None and self.provider=='claude-code'
                and self.approved_scope['profile']=='colvia-mac-claude-pptx' and mac_pptx_in_place(tools))

    def inspect_start_tools(self, tools, *, previous_session=None):
        require(self.submit_plan_sha256 is None,'scoped-git-release-approval-changed')
        if not self._in_place(tools):
            return self.inspect_tools(tools)
        from .darwin_pptx_in_place import current_claude_tool, recorded_claude_version, verify_claude

        agent = current_claude_tool()
        previous = tools['agent']
        if previous_session is not None and ('mac_agent' in previous_session or
                                             'mac_agent_binding_sha256' in previous_session):
            require('mac_agent' in previous_session and
                    previous_session.get('mac_agent_binding_sha256')==mac_agent_binding(previous_session),
                    'scoped-git-agent-launch-unproven')
            previous = previous_session['mac_agent']
        require(recorded_claude_version(agent)>=max(recorded_claude_version(tools['agent']),
                                                   recorded_claude_version(previous)),
                'scoped-git-mac-claude-version-unsupported')
        observed = self.inspect_tools(dict(tools,agent=agent))
        verify_claude(observed['agent'])
        return observed

    def start(self, directory, plan):
        require(self.approved_scope is None, 'scoped-git-approved-goal-unproven')
        return self._start(directory,plan)

    def prepare_approved_start(self, plan, *, plan_sha256, approval_sha256, revision_sha256,
                               revision_statement, verify_reservation, run_tools=None):
        from .darwin_scoped_goal import approved_work_goal_v1

        require(self.submit_plan_sha256 is None,'scoped-git-release-approval-changed')
        require(callable(verify_reservation), 'scoped-git-approved-goal-unproven')
        goal = approved_work_goal_v1(plan_sha256,approval_sha256,revision_sha256,plan['title'],revision_statement)
        goal.digest()
        if run_tools is not None:
            from .darwin_pptx_in_place import recorded_claude_version

            require(self._in_place(plan['tools']) and set(run_tools)==set(plan['tools']) and
                    all(run_tools[role]==plan['tools'][role] for role in ('checker','mxc')),
                    'scoped-git-tool-changed')
            require(recorded_claude_version(run_tools['agent'])>=recorded_claude_version(plan['tools']['agent']),
                    'scoped-git-mac-claude-version-unsupported')
        consumed = False
        attempt = Lock()

        def start_reserved(directory, *, reservation):
            nonlocal consumed
            with attempt:
                require(not consumed, 'scoped-git-start-already-reserved')
                consumed = True
            def checkpoint():
                if run_tools is None:
                    verify_reservation(directory, reservation, plan, goal)
                else:
                    verify_reservation(directory, reservation, plan, goal, execution_agent=run_tools['agent'])
            try:
                checkpoint()
            except Exception as error:
                from ..scoped_git_interruption import first_failure

                return {'closed':True,'child':'not-launched','protected':False,
                        'reason':'launch-preflight-failed','first_failure':first_failure(error),
                        'unexpected_error':error}
            return self._start(directory,plan,goal=goal,checkpoint=checkpoint,run_tools=run_tools)

        return start_reserved

    def _start(self, directory, plan, *, goal=None, checkpoint=None, run_tools=None):
        require(self.submit_plan_sha256 is None,'scoped-git-release-approval-changed')
        with ExitStack() as gate, ExitStack() as held:
            try:
                tools = self.inspect_tools(plan['tools'] if run_tools is None else run_tools)
                if run_tools is not None:
                    from .darwin_pptx_in_place import verify_claude

                    verify_claude(tools['agent'])
                require(self.approved_scope is not None and self.supports_plan(plan),
                        'scoped-git-mac-profile-unqualified')
                codex_copy = self.provider == 'codex' and getattr(self.port,'codex_copy_only',False) is True
                admission = gate if codex_copy else held
                profile = admission.enter_context(self.gate(self.entry,self.provider,tools,approved=self.approved_scope))
                options = {}
                bind = getattr(self.port,'bind_approved',None)
                if goal is not None and callable(bind):
                    # A port that serves host tools binds them to this approved Work
                    # before the launch exists, or refuses the start here.
                    options, goal = held.enter_context(bind(directory,plan,goal,checkpoint))
                if run_tools is not None:
                    options['agent_tool'] = tools['agent']
                launch = prepare_launch(self.files,directory,plan,self.provider,profile,**options)
                for path,body in launch.files:
                    self.files.create(path,body)
                    stream = held.enter_context(self.files.read_stream(path,len(body)))
                    require(stream.read(len(body)+1)==body,'scoped-git-session-policy-unproven')
                require(_projection(self.files,launch.edit,launch.scratch,launch.reads)==launch.projection,
                        'scoped-git-edit-identity')
            except Exception as error:
                # This block never calls the native launch.
                from ..scoped_git_interruption import first_failure

                refused = {'closed':True,'child':'not-launched','protected':False,
                           'reason':'launch-preflight-failed','first_failure':first_failure(error)}
                if not isinstance(error,(OSError,RecordError,ValueError)):
                    refused['unexpected_error'] = error
                return refused
            # With the launch requested, an unknown outcome must not be
            # converted into a normal terminal result.
            closure_launch_sha256 = launch.digest()
            from .darwin_managed_policy import ClaudeManagedPolicyRefused

            try:
                if goal is None:
                    result = self.port.start(launch,tools)
                else:
                    from .darwin_scoped_goal import BoundGoal

                    closure_launch_sha256 = BoundGoal(launch,goal).digest()
                    result = self.port.start_approved(launch,goal,tools)
                    require(type(result) is dict and
                            (result.get('pre_goal_refused') is True or result.get('post_goal_refused') is True or
                             result.get('approved_goal_sha256')==goal.digest()
                             and result.get('bound_launch_sha256')==closure_launch_sha256),
                            'scoped-git-approved-goal-unproven')
            except ClaudeManagedPolicyRefused as error:
                # Only the trusted pre-spawn gate can establish no process was requested.
                return {'closed':True, 'child':'not-launched', 'protected':False,
                        'reason':'launch-preflight-failed', 'start_issue':error.code,
                        'first_failure':error.code, 'first_failure_step':'claude-managed-policy',
                        'last_passed_step':'claude-launch-prepared'}
            ended = verified_result(launch,result,profile['profile'],
                                    closure_launch_sha256=closure_launch_sha256,
                                    image_sha256=tools['agent']['sha256'])
            if goal is not None and ended['protected']:
                ended.update(approved_goal_sha256=result['approved_goal_sha256'],
                             bound_launch_sha256=result['bound_launch_sha256'])
                if 'pseudonym_grant' in plan:
                    from ..scoped_git_records import pseudonym_receipt
                    if result.get('pseudonym') is None and result.get('review_pending') is True:
                        ended = {'closed':True,'child':'closed','protected':False,'reason':'policy-unproven',
                                 'first_failure':'scoped-git-claude-review-pending',
                                 'first_failure_step':'claude-local-review'}
                    else:
                        ended['pseudonym'] = result.get('pseudonym')
                        pseudonym_receipt(ended['pseudonym'])
                        require(ended['pseudonym']['grant_sha256']==plan['pseudonym_grant'],
                                'scoped-git-pseudonym-copy-unproven')
                        if run_tools is not None:
                            ended['mac_agent'] = tools['agent']
                            ended['mac_agent_binding_sha256'] = mac_agent_binding(ended)
            if codex_copy and ended['child'] == 'closed' and ended['closed'] is True:
                # Only the final admission check may report image drift here.
                # Propagate all failures closing streams and the copy binding.
                held.close()
                try:
                    gate.close()
                except RecordError as error:
                    if error.code not in ('scoped-git-release-tools-changed','scoped-git-tool-changed',
                                          'protected-tool-mac-codex-unverified'):
                        raise
                    # Preserve a prior refusal or discard every success claim.
                    if ended['protected']:
                        from ..codex_copy_diagnostics import codex_diagnostics
                        return {'closed':True,'child':'closed','protected':False,'reason':'policy-unproven',
                                'first_failure':'scoped-git-codex-runtime-changed','failure_stage':'edit',
                                **codex_diagnostics(result)}
            return ended

    def check(self, sealed, scratch, plan, inputs):
        from .darwin_scoped_native import NativePolicy, SealedInvocation, directory_pin
        from ..pseudonym_builtin_check import is_builtin_check, require_builtin_check

        require(self.submit_plan_sha256 is None or self.submit_plan_sha256==_hash(canonical_bytes(plan)),
                'scoped-git-release-approval-changed')
        if is_builtin_check(plan):
            require_builtin_check(plan, inputs)
        tools = plan['tools'] if self._in_place(plan['tools']) else self.inspect_tools(plan['tools'])
        require(self.approved_scope is not None and self.supports_plan(plan),
                'scoped-git-mac-profile-unqualified')
        names = scoped_paths(inputs)
        require(all(type(inputs[name]) is bytes and len(inputs[name])<=LIMIT for name in names) and
                sum(len(inputs[name]) for name in names)<=TOTAL_LIMIT,'scoped-git-total-bytes')
        expected = _hash(canonical_bytes({'argv':plan['argv'],'inputs':{name:_hash(inputs[name]) for name in names}}))
        with self.gate(self.entry,self.provider,tools,approved=self.approved_scope), ExitStack() as held:
            for name in names:
                body = inputs[name]
                stream = held.enter_context(self.files.read_stream(sealed/name,len(body)))
                require(stream.read(len(body)+1)==body,'scoped-git-check-input-changed')
            if 'pseudonym_grant' in plan:
                self.port.prepare_check(plan)
            policy = getattr(self.port, 'checker_policy', None)
            require(type(policy) is NativePolicy, 'scoped-git-check-entry-unproven')
            request = SealedInvocation(directory_pin(sealed), directory_pin(scratch),
                                       tuple(plan['argv']), expected)
            result = self.port.check(sealed,scratch,request.argv,tools,expected)
            require(type(result) is dict and result.get('input_sha256')==expected and
                    result.get('sealed_complete') is True and result.get('closed') is True and
                    result.get('network_denied') is True and type(result.get('exit')) is int and
                    all(type(result.get(k)) is str and len(result[k].encode('utf-8'))<=512*1024 for k in ('stdout','stderr')),
                    'scoped-git-check-entry-unproven')
            require(directory_pin(sealed) == request.sealed
                    and directory_pin(scratch) == request.scratch
                    and self.port.checker_policy == policy, 'scoped-git-check-entry-unproven')
            closure = result.get('closure')
            _verify_process_closure(closure, launch_sha256=request.digest(),
                                    image_sha256=tools['checker']['sha256'])
            require(closure['policy_sha256'] == policy.policy_sha256
                    and closure['boundary_sha256'] == policy.boundary_sha256
                    and closure['returncode'] == result['exit'],
                    'scoped-git-session-closure-unproven')
            return dict(closure_verified=True, **{k:result[k] for k in ('exit','stdout','stderr')})
