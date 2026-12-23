"""Source-only native Windows Codex startup admission for a separate native transport.

No discovery, credential migration, device setup or Work routing occurs here.
The installed composition must independently pin the runtime, verify effective
MXC behavior, and own the Windows Job and policy inputs across this operation.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import PureWindowsPath
import re

from ..pseudonym_limits import PSEUDONYM_RESULT_LIMIT
from ..codec import RecordError, require
from ..execution import schema
from .windows_codex_notice import notice_audit, policy_notice_fields
from .codex_protected_features import (DENIED_FEATURES as _DENIED_FEATURES, NEUTRAL, METHOD,
                                       exact_feature, feature_audit, neutral)
from .codex_managed_policy import confirm_requirements, read_requirements
from .windows_codex_versions import (CodexBuild, FIXED_VERSION, build, installed_release_version,
                                     installed_version_tuple)


PROFILE = 'colvia-scoped-windows'
VERSION = FIXED_VERSION  # Compatibility for existing startup-only verifiers.
ENGINE_SHA_BY_ARCHITECTURE = {arch:build(arch).engine_sha256 for arch in ('x64','arm64')}
ENGINE_SHA = ENGINE_SHA_BY_ARCHITECTURE['x64']
CODE_MODE_MODEL = 'gpt-6.2-sol'
_STRUCTURED_FEATURES = {
    'code_mode': {'enabled': False, 'excluded_tool_namespaces': ['functions']},
    'code_mode_host': {'enabled': True, 'disable_in_process_fallback': True},
    'multi_agent_v2': {'enabled': False, 'disable_native_tools': True},
}
_CODE_MODE_TOOL_FLAGS = ('shell_tool', 'view_image', 'sleep_tool')
_HOST_ENV = ('SYSTEMROOT','WINDIR','COMSPEC','USERPROFILE','LOCALAPPDATA','APPDATA',
             'PROGRAMDATA','SYSTEMDRIVE','USERNAME','USERDOMAIN','HOMEDRIVE','HOMEPATH')
_ERROR = 'scoped-git-codex-startup-unproven'


def local(path):
    require(type(path) is str and len(path.encode('utf-16-le'))//2<=247 and
            re.match(r'^[A-Za-z]:\\[^\\]',path) is not None and path.count(':')==1 and
            not re.search(r'[<>|?*"/\x00-\x1f]',path) and
            all(part not in ('.','..','') and part[-1] not in ' .' for part in path[3:].split('\\')),
            _ERROR)
    p=PureWindowsPath(path)
    require(str(p)==path,_ERROR)
    return p


def recorded_installation(path, architecture):
    """Read version and installation family from a concrete, recorded path."""
    executable = local(path)
    root = executable.parent.parent
    version = installed_release_version(root.name, architecture)
    style = 'standalone' if version is not None else 'programs'
    if version is None:
        version = root.name
    parsed = installed_version_tuple(version)
    require(executable == root/'bin'/'codex.exe' and parsed is not None,
            'scoped-git-codex-runtime-version-unqualified')
    return (root.parent, style), parsed


def _default_installation_profile(family):
    directory, style = family
    suffix = (('AppData','Local','Programs','OpenAI','Codex') if style == 'programs' else
              ('.codex','packages','standalone','releases'))
    # The entire relative default path must match, including its style.
    if (len(directory.parts) <= len(suffix) + 1 or
            PureWindowsPath(*directory.parts[-len(suffix):]) != PureWindowsPath(*suffix)):
        return None
    return directory.parents[len(suffix)-1]


def compatible_installation_family(original, selected, *, installed_selection, live=False):
    """Keep same-family rules; cross the two default layouts only on automatic selection."""
    if original == selected:
        return True
    if installed_selection is not True or original[1] == selected[1]:
        return False
    profile = _default_installation_profile(original)
    if profile is None or profile != _default_installation_profile(selected):
        return False
    if not live:
        # Historical proof is independent of the current account or installed files.
        return True
    from .windows_paths import user_profile, local_appdata

    try:
        appdata = profile/'AppData'/'Local'
        codex_home = os.environ.get('CODEX_HOME')
        return (local(user_profile()) == profile and local(local_appdata()) == appdata and
                local(os.environ.get('USERPROFILE')) == profile and
                local(os.environ.get('LOCALAPPDATA')) == appdata and
                (not codex_home or local(codex_home) == profile/'.codex'))
    except (OSError,RecordError,ValueError):
        return False


def _inside(path,root):
    return path == root or path.is_relative_to(root)


def _overlap(first,second):
    return _inside(first,second) or _inside(second,first)


def _file_grants(scope):
    grants = {':minimal':'read',
              str(scope.edit):'read',str(scope.scratch):'write',str(scope.home):'deny'}
    if not scope.file_worker:
        grants.update((str(path),'write') for path in scope.writes)
    grants.update((str(path),'deny') for path in scope.protected)
    if scope.namespace_plan_sha256 is not None:
        grants[str(scope.namespace_marker.parent)] = 'deny'
    return grants


def _policy(scope):
    return {'filesystem':_file_grants(scope),'network':{'enabled':False}}


def _toml(initial):
    if type(initial) is dict:
        return '{'+','.join(json.dumps(key)+'='+_toml(value) for key,value in initial.items())+'}'
    return json.dumps(initial,ensure_ascii=False,separators=(',',':'))


@dataclass(frozen=True)
class WindowsCodexScope:
    work_sha256: str
    executable: PureWindowsPath
    edit: PureWindowsPath
    scratch: PureWindowsPath
    home: PureWindowsPath
    writes: tuple
    protected: tuple
    native_inventory_sha256: str
    environment: tuple
    architecture: str = 'x64'
    code_mode_host: bool = False
    file_worker: bool = False
    pseudonym: bool = False
    expanded_file_worker: bool = False
    namespace_plan_sha256: str | None = None
    namespace_probe: PureWindowsPath | None = None
    portable_in_place: bool = False
    runtime_version: str = FIXED_VERSION
    search_member: tuple | None = None
    verified_runtime: CodexBuild | None = None

    @property
    def namespace_marker(self):
        require(self.namespace_plan_sha256 is not None, _ERROR)
        return self.edit.parent / 'namespace-proof' / 'receipt'

    @property
    def x64_pseudonym_in_place(self):
        return (self.architecture == 'x64' and self.pseudonym and self.portable_in_place and
                type(self.verified_runtime) is CodexBuild and self.verified_runtime.architecture == 'x64' and
                self.search_member is not None)

    @property
    def tool_namespace(self):
        from .windows_codex_edit_calls import COLVIA_TOOL_NAMESPACE

        if self.file_worker and (self.architecture == 'arm64' or self.verified_runtime is not None):
            return COLVIA_TOOL_NAMESPACE
        return None

    @property
    def structured_code_mode(self):
        # This is a config syntax boundary. Admission still depends on the
        # installed files and the effective settings read from the actual job.
        return (self.code_mode_host and self.verified_runtime is not None
                and installed_version_tuple(self.runtime_version) >= (0, 175, 0))

    @property
    def runtime(self):
        return self.verified_runtime or build(self.architecture,self.runtime_version)

    @property
    def engine_sha256(self):
        return self.runtime.engine_sha256

    def digest(self):
        return schema.digest({
            'work_sha256':self.work_sha256,'executable':str(self.executable),
            'engine_sha256':self.engine_sha256,'native_inventory_sha256':self.native_inventory_sha256,
            'home':str(self.home),'edit':str(self.edit),'scratch':str(self.scratch),
            'policy':_policy(self),'argv':list(self.argv()),'environment':dict(self.environment),
            **({'worker_targets':list(map(str,self.writes))} if self.expanded_file_worker
               else {'worker_target':str(self.writes[0])} if self.file_worker else {}),
            **({'pseudonym':True} if self.pseudonym else {}),
            **({'portable_in_place':True} if self.portable_in_place else {}),
            **({'search_member':list(self.search_member)} if self.search_member is not None else {}),
            **({'runtime_version':self.runtime_version} if self.runtime_version != FIXED_VERSION else {}),
            **({'namespace_plan':self.namespace_plan_sha256, 'namespace_probe':str(self.namespace_probe)}
               if self.namespace_plan_sha256 is not None else {}),
        })

    def argv(self):
        require(type(self.code_mode_host) is bool and type(self.structured_code_mode) is bool,_ERROR)
        require(not self.file_worker or self.code_mode_host,_ERROR)
        require(not self.pseudonym or (self.file_worker and
                    (self.architecture == 'arm64' or self.x64_pseudonym_in_place)), _ERROR)
        require(not self.expanded_file_worker or (self.file_worker and not self.pseudonym),_ERROR)
        require(self.namespace_plan_sha256 is None or (self.expanded_file_worker and self.namespace_probe is not None),
                _ERROR)
        settings = (
            *NEUTRAL, ('windows.sandbox','mxc'),('default_permissions',PROFILE),
            ('permissions.'+PROFILE,_policy(self)),('approval_policy','never'),
            ('forced_login_method','chatgpt'),('mcp_servers',{}),('web_search','disabled'),
            ('features.skip_host_skill_discovery',True),('project_doc_max_bytes',0),('notify',[]),
            ('history.persistence','none'),('analytics.enabled',False),('suppress_unstable_features_warning',True),
            *[('features.'+name,self.code_mode_host if name=='code_mode_host' else False)
              for name in _DENIED_FEATURES],
        )
        if self.code_mode_host:
            require(self.architecture=='x64' or (self.architecture=='arm64' and self.file_worker),_ERROR)
            settings += (('features.incremental_tools',False),('model',CODE_MODE_MODEL))
        if self.structured_code_mode:
            settings = tuple((key, _STRUCTURED_FEATURES.get(key.removeprefix('features.'), value))
                             for key, value in settings)
            settings += tuple(('features.' + key, False) for key in _CODE_MODE_TOOL_FLAGS)
            settings += (('tools.experimental_request_user_input', {'enabled': False}),)
        flags=[]
        for name,value in settings:
            flags.extend(('-c',name+'='+_toml(value)))
        return (str(self.executable),*flags,'app-server','--strict-config','--listen','stdio://')


def prepare_scope(*, work_sha256, executable, edit, scratch, home, writes, protected,
                  native_inventory_sha256, host_environment, architecture='x64',
                  namespace_plan_sha256=None, namespace_probe=None,runtime_version=FIXED_VERSION,
                  verified_runtime=None):
    if verified_runtime is None:
        build(architecture,runtime_version)
    else:
        require(type(verified_runtime) is CodexBuild and verified_runtime.architecture == architecture
                and verified_runtime.version == runtime_version
                and installed_version_tuple(runtime_version) is not None
                and verified_runtime.inventory_sha256() == native_inventory_sha256, _ERROR)
    schema.sha(work_sha256)
    schema.sha(native_inventory_sha256)
    exe,workspace,tmp,private=map(local,(executable,edit,scratch,home))
    require(exe.name.casefold()=='codex.exe' and not any(_overlap(exe,path)
            for path in (workspace,tmp,private)),_ERROR)
    require(not _overlap(workspace,tmp) and not _overlap(workspace,private) and
            not _overlap(tmp,private),_ERROR)
    require((namespace_plan_sha256 is None) is (namespace_probe is None),_ERROR)
    if namespace_plan_sha256 is not None:
        schema.sha(namespace_plan_sha256)
        namespace_probe = local(namespace_probe)
        require(namespace_probe != workspace and _inside(namespace_probe, workspace) and
                not any(_overlap(workspace.parent/'namespace-proof', path) for path in (workspace,tmp,private,exe)),
                _ERROR)
    require(type(writes) in (list,tuple) and len(writes)<=64 and (writes or namespace_plan_sha256 is not None) and
            type(protected) in (list,tuple) and 0<len(protected)<=32,_ERROR)
    clean_writes=tuple(map(local,writes))
    clean_protected=tuple(map(local,protected))
    require(len(set(clean_writes))==len(clean_writes) and len(set(clean_protected))==len(clean_protected) and
            all(path!=workspace and _inside(path,workspace) for path in clean_writes) and
            not any(_overlap(path,root) for path in clean_protected for root in (workspace,tmp,private,exe)),
            _ERROR)
    require(type(host_environment) is dict and all(type(k) is str and type(v) is str and
            '\0' not in k and '\0' not in v for k,v in host_environment.items()),_ERROR)
    normalized={k.upper():v for k,v in host_environment.items()}
    require(len(normalized)==len(host_environment) and 'SYSTEMROOT' in normalized,_ERROR)
    host_root=local(normalized['SYSTEMROOT'])
    env={k:normalized[k] for k in _HOST_ENV if k in normalized}
    env.update(PATH=str(host_root/'System32'),TEMP=str(tmp),TMP=str(tmp),CODEX_HOME=str(private),RUST_LOG='off',
               CODEX_INTERNAL_APP_SERVER_REMOTE_CONTROL_DISABLED='1')
    return WindowsCodexScope(work_sha256,exe,workspace,tmp,private,clean_writes,clean_protected,
                            native_inventory_sha256,tuple(sorted(env.items())),architecture,
                            namespace_plan_sha256=namespace_plan_sha256,namespace_probe=namespace_probe,
                            runtime_version=runtime_version,verified_runtime=verified_runtime)


@dataclass(frozen=True)
class NativeStartupInputs:
    launch_sha256: str
    engine_sha256: str
    native_inventory_sha256: str
    version: str
    signer_receipt_sha256: str
    isolated_configuration_sha256: str
    scope_canary_sha256: str

    def admit(self,launch):
        require(self.launch_sha256==launch.digest() and self.engine_sha256==launch.engine_sha256 and
                self.native_inventory_sha256==launch.native_inventory_sha256 and self.version==launch.runtime.version,
                _ERROR)
        for digest in (self.signer_receipt_sha256,self.isolated_configuration_sha256,self.scope_canary_sha256):
            schema.sha(digest)


def _without_null_defaults(value, fields):
    require(type(value) is dict,_ERROR)
    return {key:item for key,item in value.items() if key not in fields or item is not None}


def _observed_policy_is_expected(profiles, launch):
    # Codex 0.172.0 resolves a profile to stable explicit null defaults on the wire.
    # Drop only fields known to be unset. Unknown fields and explicit choices
    # (including defaults sent as bools) remain part of the comparison.
    require(type(profiles) is dict and set(profiles)=={PROFILE},_ERROR)
    actual=_without_null_defaults(profiles[PROFILE],('description','extends','workspace_roots','credentials'))
    require(set(actual)=={'filesystem','network'},_ERROR)
    filesystem=_without_null_defaults(actual['filesystem'],('glob_scan_max_depth',))
    network=_without_null_defaults(actual['network'],(
        'proxy_url','enable_socks5','transparent_tcp','socks_url','enable_socks5_udp',
        'allow_upstream_proxy','dangerously_allow_non_loopback_proxy','dangerously_allow_all_unix_sockets',
        'mode','domains','unix_sockets','allow_local_binding','mitm'))
    return filesystem==_file_grants(launch) and network=={'enabled':False}


def _config_admitted(raw,launch):
    require(type(raw) is dict and type(raw.get('layers')) is list and 1<=len(raw['layers'])<=8,_ERROR)
    flags=0
    for layer in raw['layers']:
        require(type(layer) is dict and type(layer.get('name')) is dict and type(layer.get('config')) is dict,_ERROR)
        name=layer['name']
        kind=name.get('type')
        if kind=='sessionFlags':
            flags+=1
        elif kind=='user':
            require(local(name.get('file'))==launch.home/'config.toml' and
                    name.get('profile') is None and layer['config']=={},_ERROR)
        elif kind in ('system','packagedDefaults'):
            # Empty implicit layers may exist on reads of a fresh profile.
            require(layer['config']=={},_ERROR)
        else:
            require(False,_ERROR)
    require(flags==1,_ERROR)
    c=raw.get('config')
    require(type(c) is dict and type(c.get('features')) is dict, _ERROR)
    require(type(launch.code_mode_host) is bool and type(launch.structured_code_mode) is bool
            and (not launch.structured_code_mode or launch.code_mode_host),_ERROR)
    expected = {key: key == 'code_mode_host' and launch.code_mode_host for key in _DENIED_FEATURES}
    if launch.structured_code_mode:
        for key, value in _STRUCTURED_FEATURES.items():
            require(exact_feature(c['features'].get(key),value), _ERROR)
            del expected[key]
        expected.update(dict.fromkeys(_CODE_MODE_TOOL_FLAGS, False))
        ui_tools = c.get('tools', {})
        require(type(ui_tools) is dict and (ui_tools.get('experimental_request_user_input') is None or
                exact_feature(ui_tools['experimental_request_user_input'],{'enabled':False})), _ERROR)
    require(all(c['features'].get(key) is value for key, value in expected.items()) and
            c['features'].get('skip_host_skill_discovery') is True, _ERROR)
    if launch.code_mode_host:
        require(c['features'].get('incremental_tools') is False and c.get('model')==CODE_MODE_MODEL,_ERROR)
    require(neutral(c) and type(c.get('windows')) is dict and c['windows'].get('sandbox')=='mxc' and c.get('approval_policy')=='never' and
            c.get('default_permissions')==PROFILE and _observed_policy_is_expected(c.get('permissions'),launch) and
            c.get('forced_login_method')=='chatgpt' and
            c.get('mcp_servers')=={} and not any(c.get(key) for key in ('plugins','apps','hooks','notify')) and
            c.get('project_doc_max_bytes')==0 and c.get('web_search')=='disabled' and
            c.get('suppress_unstable_features_warning') is True,_ERROR)


def _empty_mcp(reply):
    require(type(reply) is dict and reply.get('data')==[] and 'nextCursor' in reply and
            reply['nextCursor'] is None,_ERROR)


def inspect_startup(channel,launch,*,owned_check=None,pseudonym_work=None,namespace_plan=None,
                    approved_references=None):
    if owned_check is not None or (launch.file_worker and launch.architecture == 'arm64' and launch.code_mode_host):
        channel.routing_ready_seen = False
    hello=channel.call('initialize',{'clientInfo':{'name':'colvia','version':'1'},
                                   'capabilities':{'experimentalApi':True,
                                                   'optOutNotificationMethods':['thread/readState/changed']}})
    require(type(hello) is dict and hello.get('platformFamily')=='windows' and
            hello.get('platformOs')=='windows' and local(hello.get('codexHome'))==launch.home,_ERROR)
    channel.notify('initialized',{})
    account=channel.call('account/read',{'refreshToken':False})
    require(type(account) is dict and 'account' in account,_ERROR)
    session=account['account']
    require(session is None or (type(session) is dict and
            session.get('type') in ('chatgpt','apiKey')),_ERROR)
    require(session is not None and session['type']=='chatgpt',
            'scoped-git-codex-login-required')
    requirements = read_requirements(channel.call,notices=policy_notice_fields(channel))
    notice_audit(channel)
    raw=channel.call('config/read',{'cwd':str(launch.edit),'includeLayers':True})
    _config_admitted(raw,launch)
    checked = (('incremental_tools',) if launch.code_mode_host else ())
    if launch.structured_code_mode:
        checked += _CODE_MODE_TOOL_FLAGS
    channel.feature_audit=feature_audit([raw.get('config',{}).get('features',{})],
        lambda _,params:channel.call(METHOD,params),additional=checked)
    ready=channel.call('windowsSandbox/readiness',{})
    require(type(ready) is dict and ready.get('status')=='ready',_ERROR)
    _empty_mcp(channel.call('mcpServerStatus/list',{'limit':20,'detail':'toolsAndAuthOnly'}))
    params = {'cwd':str(launch.edit),'permissions':PROFILE,'approvalPolicy':'never',
              'ephemeral':True,'runtimeWorkspaceRoots':[str(launch.edit)]}
    if launch.file_worker and namespace_plan is None:
        from .windows_codex_file_editor import edit_tool_spec

        from .windows_pseudonym_work import EMPTY_EDIT_SHA256

        empty_target = pseudonym_work is not None and pseudonym_work.initial == EMPTY_EDIT_SHA256
        params['dynamicTools'] = [edit_tool_spec(pseudonym=launch.pseudonym,
                                               empty_pseudonym_target=empty_target)]
        params['developerInstructions'] = (
            'Read the approved file at ' + json.dumps(str(launch.writes[0].relative_to(launch.edit))) +
            '. Use the shell for read-only inspection or stdout. To edit the file, call '
            'colvia_propose_file_edit with file_id approved-file, the current file SHA-256, '
            'and the complete new UTF-8 text. Await each tool result. The editing copy is '
            'read-only to the shell and built-in editor.')
        if launch.architecture == 'arm64' or launch.x64_pseudonym_in_place:
            if not launch.pseudonym:
                from .windows_codex_edit_calls import approved_file_read_tool

                params['dynamicTools'].append(approved_file_read_tool())
                params['developerInstructions'] = (
                    'Read the approved editing copy using colvia_read_approved_file with file_id approved-file. '
                    'To edit that copy, call colvia_propose_file_edit with the same ID, the returned SHA-256, '
                    'and the complete new UTF-8 text. Await each result. Finish once the requested edit is confirmed. '
                    'Read the same approved-file again whenever you need to inspect its current contents. For another edit '
                    'use the latest confirmed SHA-256. Use only these tools.')
            else:
                params['developerInstructions'] = (
                    'Use only the declared Colvia tools. After obtaining the approved pseudonym copy, '
                    'use colvia_propose_file_edit with file_id and before_sha256 copied exactly from the '
                    'ready response of prepare_copy. Do not use a path or copy_id as file_id. '
                    'The markdown from prepare_copy is the source document. The hash identifies the output file. '
                    'Start with non-empty new_text and omit old_text unless you already know literal, unique text '
                    'in the output file. An empty old_text is allowed only when ready reports target_empty=true. '
                    'Include the source slide or page references from the approved copy and any stated '
                    'extraction omissions in the result without waiting for a separate request. '
                    'For a long document write the opening with one unique continuation marker, then replace '
                    'that marker using old_text and the next section in new_text. Use the confirmed SHA-256 '
                    'from each edit for the next one. Keep each request within 20 KiB UTF-8 and omit the '
                    f'marker from the final edit. The completed Markdown may be up to {PSEUDONYM_RESULT_LIMIT // 1024} KiB.')
    if owned_check is not None:
        from .windows_codex_owned_check import owned_check_spec

        require(launch.file_worker and launch.code_mode_host and launch.architecture == 'x64', _ERROR)
        params.setdefault('dynamicTools', []).append(owned_check_spec(owned_check))
        first_check = 'First call colvia_run_approved_check with the approved check_id and await the result. '
        if launch.pseudonym:
            params['developerInstructions'] = first_check + params['developerInstructions']
        elif not launch.expanded_file_worker:
            from .windows_codex_edit_calls import approved_file_read_tool

            params['dynamicTools'].append(approved_file_read_tool())
            params['developerInstructions'] = (
                first_check +
                'Then use colvia_read_approved_file with file_id approved-file. Edit with colvia_propose_file_edit, '
                'the same file ID, the returned SHA-256 and the complete replacement in UTF-8. Await each result. '
                'Read approved-file again whenever you need to verify its contents. For another edit use the latest '
                'confirmed SHA-256. Finish when your edits are confirmed. Use only the declared Colvia tools.'
            )
    require((namespace_plan is not None) is (launch.namespace_plan_sha256 is not None), _ERROR)
    if namespace_plan is not None:
        params.setdefault('dynamicTools', []).append(namespace_plan.spec())
        params['developerInstructions'] = (
            ('First call the declared approved check and await its result. ' if owned_check is not None else '') +
            namespace_plan.instructions(with_references=approved_references is not None))
    elif launch.expanded_file_worker:
        from .windows_codex_edit_calls import approved_file_read_tool
        from .windows_codex_file_editor import approved_file_ids, edit_tool_spec

        approved = approved_file_ids(launch.writes)
        params['dynamicTools'] = [edit_tool_spec(approved, partial=True), approved_file_read_tool(approved, paged=True)]
        if owned_check is not None:
            params['dynamicTools'].append(owned_check_spec(owned_check))
        files = {file_id:target.relative_to(launch.edit).as_posix() for file_id,target in approved.items()}
        params['developerInstructions'] = (
            ('First call colvia_run_approved_check with its declared check_id and await its result. '
             if owned_check is not None else '') +
            'The editing copy already contains the approved additions and rename destinations. '
            'The approved deletions and old rename paths were omitted. '
            'Use only the declared Colvia tools. The mapping below uses tool file IDs as keys and project '
            'paths as values. For each file you edit, first call colvia_read_approved_file with the exact key '
            'as file_id. Wait for the read, then call colvia_propose_file_edit with the very same file_id and '
            'copy the read result SHA-256 into before_sha256. Never put a path or a reference ID in an edit. '
            'On a large file, follow the returned offsets to read pages, then give the unique old_text and '
            'replacement new_text. For a small file omit old_text and supply the complete new text. '
            'Await each result. Finish once the requested edits are confirmed. To read the same approved file again, '
            'start from byte zero and follow the offsets for that snapshot. For another edit use the latest confirmed '
            'SHA-256. File ID to project path: ' + json.dumps(files, ensure_ascii=False) + '.')
    require((pseudonym_work is not None) == launch.pseudonym,_ERROR)
    if pseudonym_work is not None:
        from .windows_codex_pseudonym_calls import pseudonym_tool_spec

        require(launch.file_worker and launch.code_mode_host and
                ((launch.architecture == 'arm64' and owned_check is None) or
                 (launch.x64_pseudonym_in_place and owned_check is not None)), _ERROR)
        params['dynamicTools'].append(pseudonym_tool_spec(pseudonym_work.grant))
        params['developerInstructions'] += (
            ' Prepare the authorized pseudonym copy before requesting an edit. Reopen any source part '
            'with prepare_copy. Inspect the edited result with read_result and the latest edit SHA-256. '
            'If local review prevents delivery, finish without editing. After verification, finish the turn '
            'so Colvia can publish the pseudonym review for the owner.'
        )
    if approved_references is not None:
        from .windows_codex_edit_calls import approved_file_read_tool, _READ_TOOL

        require(launch.file_worker and not launch.pseudonym, _ERROR)
        tools = params['dynamicTools']
        for index, tool in enumerate(tools):
            if tool.get('name') == _READ_TOOL:
                current = tool['inputSchema']['properties']['file_id']['enum']
                tools[index] = approved_file_read_tool([*current,*approved_references],paged=True)
                break
        else:
            tools.append(approved_file_read_tool(approved_references,paged=True))
        params['developerInstructions'] += (
            ' Read these approved reference files with colvia_read_approved_file and their reference IDs. '
            'Continue with the returned byte offset when there are more pages. Reference IDs allow reading '
            'only. The reference file IDs are ' + json.dumps(approved_references,ensure_ascii=False) + '.')
    if namespace := getattr(launch,'tool_namespace',None):
        tools = params['dynamicTools']
        if launch.pseudonym:
            documents = tools.pop()
            require(documents.get('type') == 'namespace' and
                    documents.get('name') == namespace,_ERROR)
            tools.extend(documents['tools'])
        params['dynamicTools'] = [{
            'type': 'namespace', 'name': namespace,
            'description': 'Use the approved Colvia tools for this Work.', 'tools': tools,
        }]
    result=channel.call('thread/start',params)
    require(type(result) is dict and type(result.get('thread')) is dict and
            result.get('activePermissionProfile')=={'id':PROFILE,'extends':None} and
            result.get('approvalPolicy')=='never' and local(result.get('cwd'))==launch.edit and
            result.get('instructionSources')==[] and result.get('modelProvider')=='openai' and
            result.get('runtimeWorkspaceRoots')==[str(launch.edit)],_ERROR)
    if launch.code_mode_host:
        require(result.get('model')==CODE_MODE_MODEL,_ERROR)
    thread=result['thread']
    handle=thread.get('id')
    require(type(handle) is str and re.fullmatch(r'[A-Za-z0-9_-]{1,128}',handle) and
            thread.get('ephemeral') is True and thread.get('sessionId')==handle,_ERROR)
    _empty_mcp(channel.call('mcpServerStatus/list',{'threadId':handle,'limit':20,'detail':'toolsAndAuthOnly'}))
    return handle, requirements


@contextmanager
def scoped_startup(launch, native):
    """Yield an identified clean starting thread in the same owned connection.

    A release-owned native port pins files and exclusion attestations before any
    Codex starts, exposes correlated RPC only, and must guarantee Job cleanup on
    every exit. This module is not connected to the product routing table.
    """
    with native.hold(launch) as proof:
        require(type(proof) is NativeStartupInputs,_ERROR)
        proof.admit(launch)
        with native.open_owned(launch.argv(),str(launch.edit),dict(launch.environment)) as channel:
            thread, requirements = inspect_startup(channel,launch)
            confirm_requirements(channel.call, requirements)
            receipt={'launch_sha256':launch.digest(),'thread_sha256':schema.digest(thread),
                     'managed_requirements_sha256':schema.digest({'login_restriction':requirements}),
                     'native_inventory_sha256':proof.native_inventory_sha256,
                     'signer_sha256':proof.signer_receipt_sha256,
                     'config_isolation_sha256':proof.isolated_configuration_sha256,
                     'scope_canary_sha256':proof.scope_canary_sha256}
            yield channel,thread,receipt
