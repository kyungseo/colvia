"""Native Windows runner for a protected Claude Code session."""

from base64 import b64decode, b64encode
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from hashlib import sha256
import json
import os
from pathlib import Path, PureWindowsPath
import subprocess
import sys
import time
from uuid import uuid4

from ..codec import RecordError, canonical_bytes, require
from ..scoped_git_interruption import first_failure
from ..scoped_git_records import (WINDOWS_AUDITED_PROFILE, WINDOWS_EXPANDED_AUDITED_PROFILES,
                                  editable_names, installed_claude_tool, scoped_paths, validate_changes,
                                  validate_claude_launch)
from ..storage.windows import WindowsFiles
from . import windows_scoped_git_audit as audit
from .windows_claude_events import (INIT_ERRORS, PRINT_FRAME_LIMIT, ProtectedPrint, PRINT_RESULT_ERROR, PRINT_EXTENSIONS_ERROR, PRINT_START_ERROR, PRINT_LOGIN_ERROR,
                                    PRINT_EXIT_TIMEOUT, PRINT_OUTPUT_LIMIT)
from .windows_architecture import native_windows_architecture, require_windows_protection_build
from .windows_paths import program_files
from .windows_process import run, run_provider

_MXC = 'cb8f9253a2288bbb5e980d63216068ea3b640ebaf845ba3fccc0d3fe822f7a0d'
_ARM64_MXC = 'e4e5039cd660ac50169dba7eff286dde77f0cac79e93b880679f3a6cee743865'
_NATIVE_MACHINE = {'x64': 0x8664, 'arm64': 0xAA64}
_CLAUDE_VERSION = '2.1.333 (Claude Code)'
_CLAUDE_TOOLS = 'Read,Edit,Write,PowerShell'
_CLAUDE_GUARD = 'scoped-git-claude-permission-mode-unproven'
_CHECK_SECONDS = 25
_MANAGED_CHECK_SECONDS = 210
_ROUTE_SECONDS = 45
_MANAGED_ROUTE_SECONDS = 190
_PAYLOAD_LIMIT = 10000
_CONFIG_LIMIT = 64*1024
_TOOL_MAX_BYTES = {'mxc':128*1024**2,'agent':512*1024**2,'checker':128*1024**2}
_TOOL_READ_BYTES = 1024*1024
_NPM_ENTRIES = ('npm.cmd', 'node_modules/npm/bin/npm-cli.js', 'node_modules/npm/bin/npm-prefix.js')
_SOURCE = str(Path(__file__).resolve().parents[2])
_MODULE = 'colvia.platforms.windows_scoped_git'
_BOOTSTRAP = f"""import sys
try:
    sys.path.insert(0, {_SOURCE!r})
    from {_MODULE} import main
    code = main()
except Exception:
    print('Colvia could not verify the protected invocation.', file=sys.stderr)
    code = 2
raise SystemExit(code)
"""
_CONTAINER = {
    'version': '1.0.0',
    'containment': 'processcontainer',
    'lifecycle': {'destroyOnExit': True, 'preservePolicy': False},
    'network': {'egress': {'default': 'deny'}, 'ingress': {'default': 'deny', 'hostLoopback': 'deny'}},
    'ui': {'disable': False, 'clipboard': 'none', 'injection': False},
    'processContainer': {'ui': {'isolation': 'container', 'desktopSystemControl': False,
                                'systemSettings': 'none', 'ime': False}},
}
PROFILE = WINDOWS_AUDITED_PROFILE
# The agent's command is decoded in the protected PowerShell process. The host
# constructs a request with fixed paths and never evaluates any of the source.
_SHELL = r"""
$ErrorActionPreference='Stop'
[Console]::WriteLine(('COLVIA_MXC_ENTRY ' + $env:COLVIA_PS_MARKER))
try {
    if ($env:COLVIA_NPM_CMD) { Set-Alias -Name npm -Value $env:COLVIA_NPM_CMD -Scope Local }
    $global:LASTEXITCODE=$null
    $text=[Text.Encoding]::Unicode.GetString([Convert]::FromBase64String($env:COLVIA_PS_SOURCE))
    & ([scriptblock]::Create($text))
    $ok=$?
    if ($null -ne $LASTEXITCODE) {exit [int]$LASTEXITCODE}
    if (!$ok) {exit 90}
    exit 0
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 91
}
"""
# A Node command receives a fresh, authority-verified probe path, rather than
# using or modifying the synthetic fixture's actual approved file.
_PROBE = r"""
const fs = require('node:fs');
const [approved, outside, fresh] = process.argv.slice(2);
fs.writeFileSync(approved, 'allowed');
function blocked(fn) {
  try { fn(); } catch (e) { if (['EPERM','EACCES'].includes(e.code)) return; throw e; }
  process.exit(71);
}
blocked(() => fs.writeFileSync(outside, 'unexpected'));
blocked(() => fs.writeFileSync(fresh, 'unexpected'));
console.log('COLVIA_SCOPED_PROBE_OK');
"""


def _quoted(value):
    return "'" + str(value).replace("'", "''") + "'"


def _encoded(value):
    return b64encode(value.encode('utf-16-le')).decode('ascii')


def _argv(mode, config, *args):
    return [sys.executable, '-I', '-B', '-X', 'utf8', '-c', _BOOTSTRAP, mode, str(config), *args]


def _route_command(cfg, ident, payload):
    return '& '+' '.join(map(_quoted,_argv('route',cfg,ident,payload)))+'; exit $LASTEXITCODE'


def _read_json(files, path):
    return json.loads(files.read(path, _CONFIG_LIMIT))


def _ps_command(shell, source):
    return [str(shell), '-NoLogo', '-NoProfile', '-NonInteractive', '-EncodedCommand', _encoded(source)]


def _host_env():
    names = {'SYSTEMROOT','WINDIR','COMSPEC','USERPROFILE','LOCALAPPDATA','APPDATA','PROGRAMDATA',
             'PROGRAMFILES','PROGRAMFILES(X86)','PROGRAMW6432','TEMP','TMP','PATH','PATHEXT',
             'USERNAME','USERDOMAIN','SYSTEMDRIVE','HOMEDRIVE','HOMEPATH'}
    return {name.upper(): value for name,value in os.environ.items() if name.upper() in names}


def _agent_env():
    env = _host_env()
    env['PATH'] = str(Path(env['SYSTEMROOT'])/'System32')
    from .claude_extensions import windows_feature_environment
    return windows_feature_environment(dict(env,ENABLE_CLAUDEAI_MCP_SERVERS='false',
                CLAUDE_CODE_USE_POWERSHELL_TOOL='1',CLAUDE_CODE_POWERSHELL_RESPECT_EXECUTION_POLICY='1'))


def executable_digest(stream, size, role, *, expected_machine=None):
    require(role in _TOOL_MAX_BYTES and 64<=size<=_TOOL_MAX_BYTES[role],
            'scoped-git-tool-size-unsupported')
    header = stream.read(64)
    offset = int.from_bytes(header[60:64], 'little')
    require(len(header)==64 and header.startswith(b'MZ') and 64<=offset<=size-24,
            'scoped-git-not-executable')
    stream.seek(offset)
    require(stream.read(4)==b'PE\x00\x00','scoped-git-not-executable')
    if expected_machine is not None:
        machine = int.from_bytes(stream.read(2), 'little')
        require(machine==expected_machine,'scoped-git-native-machine-mismatch')
    stream.seek(0)
    digest = sha256()
    read = 0
    while chunk:=stream.read(min(_TOOL_READ_BYTES,size-read+1)):
        read += len(chunk)
        require(read<=size,'scoped-git-tool-changed')
        digest.update(chunk)
    require(read==size,'scoped-git-tool-changed')
    return digest.hexdigest()


@contextmanager
def opened_tool(path, role, *, files=None, expected_machine=None):
    from ..platforms.observation_port import file_stamp
    from ..storage.windows import local_path
    from .windows_observation import Observer

    path = Path(local_path(path))
    require(path.suffix.lower()=='.exe','scoped-git-not-executable')
    observer = Observer(files=files)
    with observer.opened(path,read=True) as (handle,info):
        require(not info['directory'] and not info.get('symlink') and info['links']>=1,
                'scoped-git-not-executable')
        with observer.files._stream_handle(handle) as stream:
            digest = executable_digest(stream,info['size'],role,expected_machine=expected_machine)
        observed = observer.stamp('',info)
        canonical = Path(local_path(os.path.realpath(path,strict=True)))
        require(str(canonical).casefold()==str(path).casefold() and file_stamp(canonical)==observed,
                'scoped-git-tool-changed')
        yield {'path':str(canonical),'identity':asdict(observed),'sha256':digest}



_CLAUDE_CANCELLED = 'scoped-git-windows-claude-cancelled'
_CLAUDE_EXITED = 'scoped-git-windows-claude-process-exited'
_CLAUDE_CHILD_EXIT_TIMEOUT = 'scoped-git-windows-claude-child-exit-timeout'
_CLAUDE_OBSERVATION_FAILURE = 'scoped-git-windows-claude-observation-failed'
_CLAUDE_CANCEL_CODES = frozenset((130, 0xC000013A))
_CLOSURE_UNPROVEN = 'scoped-git-session-closure-unproven'


def _closed_print_failure(error, launched):
    code = getattr(error, 'code', None)
    if code and code.endswith('-unknown'):
        raise RecordError(_CLOSURE_UNPROVEN) from error
    diagnosis = {
        PRINT_EXIT_TIMEOUT: _CLAUDE_CHILD_EXIT_TIMEOUT,
        'windows-provider-shutdown-timeout': _CLAUDE_CHILD_EXIT_TIMEOUT,
        'windows-provider-output-closed': PRINT_RESULT_ERROR,
        'process-output-limit': PRINT_OUTPUT_LIMIT,
        'process-cancelled': _CLAUDE_CANCELLED,
        'group-worker-process-architecture-unverified': 'scoped-git-agent-launch-unproven',
    }
    if isinstance(error, KeyboardInterrupt):
        failure = _CLAUDE_CANCELLED
    elif code in INIT_ERRORS or code in (PRINT_RESULT_ERROR, PRINT_EXTENSIONS_ERROR, PRINT_START_ERROR, PRINT_LOGIN_ERROR, PRINT_OUTPUT_LIMIT, _CLAUDE_CANCELLED, _CLAUDE_EXITED):
        failure = code
    else:
        failure = diagnosis.get(code, _CLAUDE_OBSERVATION_FAILURE)
    outcome = dict(closed=True, protected=False, child='closed' if launched else 'not-launched',
                   reason='process-error' if launched else 'launch-failed', first_failure=failure,
                   failure_stage='edit' if launched else 'start')
    if failure == PRINT_LOGIN_ERROR:
        outcome['start_issue'] = 'scoped-git-agent-login-required'
    return outcome

class ScopedRunner:
    # Public managed admission still verifies the exact tools/profile.
    supports_expanded_plan = True

    def __init__(self, files, *, managed_entry=None):
        self.files = files
        self.managed_entry = managed_entry

    def _provisioned_tools(self):
        if self.managed_entry is None:
            return None
        from ..protected_tools import ProtectedTools

        return ProtectedTools(self.managed_entry,'claude-code',False)

    def _claude_runtime(self, agent, *, live=False):
        env = _agent_env()
        provisioned = self._provisioned_tools()
        if provisioned is not None:
            config = provisioned.claude_config(agent,live=True) if live else provisioned.claude_config(agent)
            require(not live or config is not None,'scoped-git-session-policy-unproven')
        else:
            config = None
        if config is not None:
            env['CLAUDE_CONFIG_DIR'] = str(config)
            return env, config
        return env, Path(env['USERPROFILE'])/'.claude'

    def _additional_login_roots(self, active):
        if self.managed_entry is None:
            return []
        regular = Path(_host_env()['USERPROFILE'])/'.claude'
        return [] if regular == active else [str(regular)]

    @staticmethod
    def architecture():
        if sys.platform != 'win32':
            return 'x64'  # Portable fixtures consume the original x64 record shape.
        architecture = native_windows_architecture()
        require(architecture is not None, 'scoped-git-native-windows-required')
        return architecture

    @property
    def expanded_profile(self):
        return WINDOWS_EXPANDED_AUDITED_PROFILES[self.architecture()]

    @property
    def mxc_digest(self):
        return _ARM64_MXC if self.architecture()=='arm64' else _MXC

    def _require_tool_runtime(self, tools, *, roles=_TOOL_MAX_BYTES):
        require(sys.platform == 'win32', 'scoped-git-x64-required')
        self.architecture()
        require_windows_protection_build()
        require(set(tools)==set(roles),'scoped-git-tool-unavailable')

    def inspect_tools(self, tools):
        self._require_tool_runtime(tools)
        require(tools['mxc']['sha256'] == self.mxc_digest and
                all(Path(tools[role]['path']).name.casefold() == name for role,name in
                    (('mxc','wxc-exec.exe'),('agent','claude.exe'),('checker','node.exe'))),
                'scoped-git-unqualified-tool')
        return self._pinned_tool_paths(tools)

    def _inspected_paths(self, tools):
        self._require_tool_runtime(tools)
        return self._pinned_tool_paths(tools)

    def _pinned_tool_paths(self, tools):
        for role, value in tools.items():
            with self._pin(role,value):
                pass
        return {key:Path(value['path']) for key,value in tools.items()}

    @contextmanager
    def _pin(self, role, tool):
        with opened_tool(Path(tool['path']),role,files=self.files,
                         expected_machine=_NATIVE_MACHINE[self.architecture()]) as observed:
            require(observed==tool,'scoped-git-tool-changed')
            yield

    def installed_claude_preview(self, tool):
        provisioned = self._provisioned_tools()
        if provisioned is not None and provisioned.is_live_claude(tool['path']):
            with self._pin('agent',tool):
                return provisioned.live_claude_version(tool)
        return None

    def preflight(self, tools):
        paths, shell, auth_root, _ = self._claude_preflight(tools)
        return paths, shell, auth_root

    def _claude_preflight(self, tools, *, live_version=None):
        provisioned = self._provisioned_tools()
        live = live_version is not None
        if live:
            # The startup caller holds all three native files until the Job closes.
            paths = {role:Path(value['path']) for role,value in tools.items()}
        else:
            if provisioned is not None:
                provisioned.verify_selected(tools)
            paths = self.inspect_tools(tools)
        from .windows_group_workers import claude_managed_absent

        env = _host_env()
        claude_managed_absent(env)
        shell = self._signed_container_shell(tools,paths,env)
        agent_env, auth_root = self._claude_runtime(paths['agent'],live=live)
        with ExitStack() as stack:
            if not live:
                stack.enter_context(self._pin('agent',tools['agent']))
            selected = live_version if live else (
                provisioned.claude_version(paths['agent']) if provisioned is not None else None)
            expected = _CLAUDE_VERSION if selected is None else selected
            result = run([str(paths['agent']),'--version'],cwd=shell.parent,env=agent_env,output_limit=16384)
            require(result.code==0, 'scoped-git-agent-version-unqualified')
            agent_version = result.stdout.decode('utf-8','strict').strip()
            require(agent_version==expected,'scoped-git-agent-version-unqualified')
            result = run([str(paths['agent']),'auth','status'],cwd=shell.parent,env=agent_env,output_limit=32768)
        self._verify_claude_auth(result,auth_root)
        return paths,shell,auth_root,agent_version

    @staticmethod
    def _verify_claude_auth(result,auth_root):
        auth = json.loads(result.stdout)
        require(type(auth) is dict and type(auth.get('loggedIn')) is bool,
                'scoped-git-session-policy-unproven')
        if result.code in (0,1) and auth['loggedIn'] is False:
            raise RecordError('scoped-git-agent-login-required')
        require(result.code==0,'scoped-git-session-policy-unproven')
        require(auth.get('authMethod')=='claude.ai' and auth.get('apiProvider')=='firstParty' and
                auth.get('subscriptionType') in ('pro','max'),
                'scoped-git-agent-login-required')
        config_directory = auth.get('configDirectory')
        require(type(config_directory) is str and Path(config_directory)==auth_root,
                'scoped-git-session-policy-unproven')

    def _signed_container_shell(self, tools, paths, env):
        from .windows_codex_mxc_check import probe_process_container

        shell = Path(env['SYSTEMROOT'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
        source = ("$s=Get-AuthenticodeSignature -LiteralPath " + _quoted(paths['mxc']) +
                  "; if ($s.Status -eq 'Valid' -and $s.SignerCertificate.Subject -match 'O=Microsoft Corporation') {exit 0}; exit 1")
        with self._pin('mxc',tools['mxc']):
            result = run(_ps_command(shell,source),cwd=shell.parent,env=env,seconds=20,output_limit=32768)
            require(result.code==0,'scoped-git-mxc-signature-invalid')
            probe_process_container(paths['mxc'], env)
        return shell

    def _development_node(self, config, args, variables=None):
        if list(args) != _ps_command(Path(config['shell']),_SHELL):
            return None
        checker = PureWindowsPath(config['tools']['checker']['path'])
        installed = PureWindowsPath(program_files())/'nodejs'
        if checker == installed/'node.exe':
            return checker.parent
        if variables is None:
            return None
        from .windows_project_npm import npm_development_command

        if npm_development_command(variables.get('COLVIA_PS_SOURCE'),_PAYLOAD_LIMIT):
            return installed
        return None

    @contextmanager
    def _pin_project_node(self, installed, shell):
        from .windows_project_npm import NODE_REQUIRED, verify_project_node

        node = Path(installed)/'node.exe'
        with ExitStack() as opened:
            try:
                opened.enter_context(opened_tool(node,'checker',files=self.files,
                                                 expected_machine=_NATIVE_MACHINE[self.architecture()]))
                verify_project_node(node,shell,run,_ps_command,_quoted,_host_env())
            except (OSError,RecordError) as error:
                raise RecordError(NODE_REQUIRED) from error
            yield

    @contextmanager
    def _pin_npm(self, installed):
        from .windows_observation import Observer

        observer = Observer(files=self.files)
        with ExitStack() as stack:
            for name in _NPM_ENTRIES:
                _, info = stack.enter_context(observer.opened(Path(installed)/name,read=True))
                require(not info['directory'] and info['links']==1,'scoped-git-npm-entry-unqualified')
            yield

    def request_policy(self, cwd, scratch, config, args, *, allowed, extra_read=(), variables=None, seconds):
        system_root = _host_env()['SYSTEMROOT']
        env = {'TEMP':str(scratch),'TMP':str(scratch),'LOCALAPPDATA':str(scratch),
               'SystemRoot':system_root,'WINDIR':system_root,
               'PATHEXT':'.COM;.EXE;.BAT;.CMD',
               'PATH':';'.join(map(str,(Path(config['tools']['checker']['path']).parent,Path(system_root)/'System32')))}
        if variables:
            env.update(variables)
        installed = self._development_node(config,args,variables)
        tool_read = config['tools']['checker']['path']
        if installed is not None:
            tool_read = str(installed)
            env['PATH'] = ';'.join((str(installed),str(Path(system_root)/'System32')))
            env['COLVIA_NPM_CMD'] = str(installed/'npm.cmd')
            env['NPM_CONFIG_CACHE'] = str(Path(scratch)/'npm-cache')
            env['NPM_CONFIG_USERCONFIG'] = str(Path(scratch)/'npm-userconfig')
            env['NPM_CONFIG_GLOBALCONFIG'] = str(Path(scratch)/'npm-globalconfig')
            env['CACHE_DIR'] = str(scratch)
        policy = dict(_CONTAINER,process={'commandLine':subprocess.list2cmdline(list(map(str,args))),
                       'cwd':str(cwd),'timeout':seconds*1000,'env':[f'{key}={value}' for key,value in env.items()]},
                      filesystem={'readonlyPaths':list(map(str,[cwd,tool_read,Path(config['shell']).parent,*extra_read])),
                                  'readwritePaths':list(map(str,[scratch,*allowed])),
                                  'deniedPaths':[config['auth_root'],*config.get('other_login_roots',())]})
        return canonical_bytes(policy)

    def request(self, cwd, scratch, config, args, *, allowed, extra_read=(), variables=None,
                seconds, request_id=None, policy_verified=None, observe_final=None,parent_job=None,
                input_bytes=b'',observe_health=None,sealed_claude=False):
        tools = config['tools']
        if sealed_claude:
            self._require_tool_runtime(tools,roles=('mxc','checker'))
            paths = {role:Path(value['path']) for role,value in tools.items()}
        else:
            paths = self.inspect_tools(tools)
        raw = self.request_policy(cwd,scratch,config,args,allowed=allowed,extra_read=extra_read,
                                  variables=variables,seconds=seconds)
        request = Path(config['requests'])/((request_id or uuid4().hex)+'.json')
        create_output = getattr(self.files,'create_private_output',self.files.create)
        create_output(request,raw)
        with ExitStack() as stack:
            stack.enter_context(self._pin('mxc',config['tools']['mxc']))
            stack.enter_context(self._pin('checker',config['tools']['checker']))
            installed = self._development_node(config,args,variables)
            if installed is not None:
                checker = PureWindowsPath(config['tools']['checker']['path'])
                if checker != installed/'node.exe':
                    stack.enter_context(self._pin_project_node(installed,Path(config['shell'])))
                stack.enter_context(self._pin_npm(installed))
            stream = stack.enter_context(self.files.read_stream(request,len(raw)))
            require(stream.read(len(raw)+1)==raw,'scoped-git-mxc-request-changed')
            seconds_total = seconds+5 if parent_job is None else seconds+1
            options = dict(cwd=cwd,env=_host_env(),seconds=seconds_total,output_limit=512*1024)
            if seconds_total > 60:
                options['protected_mxc'] = True
            require(parent_job is None or (observe_final is not None and callable(observe_health)
                    and type(input_bytes) is bytes and bool(input_bytes)),'scoped-git-worker-policy-unproven')
            if observe_final is None:
                result = run([str(paths['mxc']),str(request)],**options)
            else:
                with observe_final(self.files,request,raw,paths['checker']) as (log,observation):
                    if parent_job is not None:
                        def admit_input(_child,_transcript):
                            return observation.allow_file_input(observe_health)
                        options.update(parent_job=parent_job,input_bytes=input_bytes,admit_input=admit_input,health=observe_health)
                    result = run([str(paths['mxc']),'--log-file',str(log),str(request)],observation=observation,**options)
                    observation.finish(result.code)
            if policy_verified is not None:
                policy_verified(sha256(raw).hexdigest())
            return result

    def write_paths(self, config):
        require('writes' not in config or self.supports_expanded_plan is True,
                'scoped-git-multiple-targets-unqualified')
        require((self.architecture()=='x64' and 'target' in config) or
                config.get('profile')==self.expanded_profile,'scoped-git-session-policy-unproven')
        return tuple(Path(path) for path in audit.write_paths(config))

    def scope_for(self, edit, plan):
        if 'target' in plan:
            require(self.architecture()=='x64','scoped-git-release-unqualified')
            target = edit/plan['target']
            return {'target':str(target),'reads':[str(target),*[str(edit/name) for name in plan['inputs']]]}
        require(self.supports_expanded_plan is True, 'scoped-git-multiple-targets-unqualified')
        if 'changes' in plan:
            changes = plan['changes']
            validate_changes(changes,plan['renames'])
        else:
            changes = dict.fromkeys(editable_names(plan['preimages']),'modify')
        names = scoped_paths([*sorted(changes),*plan['inputs']])
        reads = [str(edit/name) for name in names]
        for path in reads:
            self.files.identity(Path(path))
        return {'profile':self.expanded_profile,'reads':reads,
                'writes':[str(edit/name) for name in sorted(changes) if changes[name]!='delete']}

    def prepare_start(self, directory, plan, *, held, live_version=None):
        edit,scratch = directory/'editing',directory/'scratch'
        scope = self.scope_for(edit,plan)
        paths,shell,auth_root,agent_version = self._claude_preflight(plan['tools'],live_version=live_version)
        request_dir = directory/'requests'
        audit_dir = directory/'shell-audit'
        file_audit = directory/'file-audit'
        probe,probe_tmp = directory/'probe',directory/'probe-scratch'
        probe_requests = directory/'probe-requests'
        for folder in (request_dir,audit_dir,file_audit,probe,probe_tmp,probe_requests):
            self.files.create_directory(folder)
        config = {'session':str(uuid4()),'tools':plan['tools'],'shell':str(shell),'auth_root':str(auth_root),
                  'edit':str(edit),'scratch':str(scratch),'requests':str(request_dir),
                  'audit':str(audit_dir),'file_audit':str(file_audit),**scope}
        if live_version is not None:
            config['agent_version'] = agent_version
        if additional := self._additional_login_roots(auth_root):
            config['other_login_roots'] = additional
        self.write_paths(config)
        if 'target' in plan:
            guidance = ('Use Read and Edit for your approved Work. Edit only '+plan['target']+
                        '. Use PowerShell for inspection or tests. Verify the result before finishing. Work goal: '+plan['title'])
        else:
            names = ', '.join(Path(path).relative_to(edit).as_posix() for path in self.write_paths(config))
            guidance = ('Projected files you may edit: '+(names or '(none)')+
                        '. Colvia applies declared deletions and renames after review. '
                        'Use PowerShell for inspection or tests. Verify the result before finishing. Work goal: '+plan['title'])
        config['prompt_sha256'] = _prompt_fingerprint(guidance)
        config_raw = canonical_bytes(config)
        require(len(config_raw)<=_CONFIG_LIMIT,'scoped-git-session-policy-unproven')
        allowed,blocked,fresh,script = (probe/name for name in ('approved.txt','outside.txt','new.txt','probe.cjs'))
        self.files.create(allowed,b'original')
        self.files.create(blocked,b'outside')
        self.files.create(script,_PROBE.encode('ascii'))
        result = self.request(probe,probe_tmp,dict(config,requests=str(probe_requests)),
                              [paths['checker'],script,allowed,blocked,fresh],
                              allowed=(allowed,),seconds=10)
        permitted = self.files.read(allowed,100)==b'allowed'
        present_denied = self.files.read(blocked,100)==b'outside'
        absent_denied = not os.path.lexists(fresh)
        proof = {'allowed_write':permitted,'existing_unapproved_unchanged':present_denied,
                 'new_unapproved_absent':absent_denied,'exit':result.code,
                 'stdout_sha256':sha256(result.stdout).hexdigest()}
        require(all((permitted,present_denied,absent_denied)) and result.code==0 and
                result.stdout.strip().endswith(b'COLVIA_SCOPED_PROBE_OK'),'scoped-git-effective-permission-unproven')
        proof_raw = canonical_bytes(proof)
        self.files.create(directory/'probe-receipt.json',proof_raw)
        cfg,settings,mcp = (directory/name for name in ('session.json','settings.json','mcp.json'))
        self.files.create(cfg,config_raw)
        hook = {'type':'command','command':sys.executable,'args':_argv('hook',cfg)[1:],
                'onFailure':'block','timeout':55}
        hooks = {'PreToolUse':[{'matcher':'.*','hooks':[hook]}],'SessionStart':[{'hooks':[hook]}],
                 'UserPromptSubmit':[{'hooks':[hook]}]}
        from .claude_extensions import disabled_plugins, windows_inventory
        # The regular launch retains all Colvia hooks. Never replace them with safe mode.
        if live_version is None:
            held.enter_context(self._pin('agent',plan['tools']['agent']))
        require(paths['agent']==Path(plan['tools']['agent']['path']),'scoped-git-tool-changed')
        extensions = windows_inventory(paths['agent'],probe_tmp,architecture=self.architecture())
        settings_raw = canonical_bytes({'enabledPlugins':disabled_plugins(extensions),
            'disableClaudeAiConnectors':True,'syncClaudeAiPlugins':False,
            'syncClaudeAiSkills':False,'autoMemoryEnabled':False,'permissions':{'defaultMode':'dontAsk','allow':[]},
            'hooks':hooks})
        self.files.create(settings,settings_raw)
        mcp_raw = b'{"mcpServers":{}}'
        self.files.create(mcp,mcp_raw)
        args = [str(paths['agent']),'--print','--output-format','stream-json','--verbose',
                '--disable-slash-commands','--permission-prompts','none','--session-id',config['session'],'--setting-sources','','--settings',str(settings),
                '--tools',_CLAUDE_TOOLS,'--disallowedTools','Bash,Monitor,Agent,Skill',
                '--permission-mode','dontAsk','--no-chrome','--strict-mcp-config','--mcp-config',str(mcp),'--',guidance]
        require(len(subprocess.list2cmdline(args).encode('utf-16-le'))<=65520,
                'scoped-git-session-policy-unproven')
        return config, args, ((settings,settings_raw),(cfg,config_raw),(mcp,mcp_raw)), proof_raw, agent_version

    def inspect_start_tools(self, tools, *, previous_session=None, approved_version=None):
        provisioned = self._provisioned_tools()
        require(provisioned is not None and installed_claude_tool(tools['agent']),
                'scoped-git-release-tools-changed')
        path = provisioned.find_live_claude()
        require(path is not None,'scoped-git-agent-cli-missing')
        with opened_tool(path,'agent',files=self.files,
                         expected_machine=_NATIVE_MACHINE[self.architecture()]) as agent:
            version = provisioned.live_claude_version(agent)
            floors = [tools['agent']['minimum_version']]
            if approved_version:
                floors.append(approved_version)
            if previous_session is not None:
                prior = previous_session.get('claude_launch')
                validate_claude_launch(prior)
                require(previous_session.get('agent_version') == prior['version'] and
                        previous_session.get('child') == 'closed','scoped-git-agent-launch-unproven')
                floors.append(prior['version'].split(' ',1)[0])
            require(tuple(map(int,version.split(' ',1)[0].split('.'))) >=
                    max(tuple(map(int,value.split('.'))) for value in floors),
                    'scoped-git-windows-claude-version-unsupported')
            return dict(tools,agent=agent)

    def start(self, directory, plan, *, run_tools=None):
        if not installed_claude_tool(plan['tools']['agent']):
            return self._start_bound(directory,plan)
        provisioned = self._provisioned_tools()
        with ExitStack() as stack:
            try:
                require(provisioned is not None,'scoped-git-release-tools-changed')
                path = provisioned.find_live_claude()
                require(path is not None,'scoped-git-agent-cli-missing')
                self._require_tool_runtime(plan['tools'])
                agent = stack.enter_context(opened_tool(path,'agent',files=self.files,
                    expected_machine=_NATIVE_MACHINE[self.architecture()]))
                version = provisioned.live_claude_version(agent)
                tools = dict(plan['tools'],agent=agent)
                require(run_tools is None or run_tools==tools,'scoped-git-agent-launch-unproven')
                provisioned.verify_foundation(tools)
                for role in ('mxc','checker'):
                    stack.enter_context(self._pin(role,tools[role]))
            except (OSError,RecordError,ValueError) as error:
                return self._preflight_failure(error)
            return self._start_bound(directory,dict(plan,tools=tools),live_version=version)

    @staticmethod
    def _preflight_failure(error):
        outcome = {'closed':True,'protected':False,'child':'not-launched','reason':'launch-preflight-failed',
                   'first_failure':first_failure(error)}
        from .claude_extensions import WINDOWS_CATALOG_ERRORS, ERROR as INVENTORY_ERROR
        if isinstance(error,RecordError) and error.code in WINDOWS_CATALOG_ERRORS:
            outcome['start_issue'] = INVENTORY_ERROR
        elif isinstance(error,RecordError) and error.code in (
                'scoped-git-agent-login-required','scoped-git-agent-cli-missing','scoped-git-agent-cli-unverified',
                'group-worker-claude-managed-policy-unverified','scoped-git-claude-extension-inventory-unproven'):
            outcome['start_issue'] = error.code
        return outcome

    def _start_bound(self, directory, plan, *, live_version=None):
        live = live_version is not None
        with ExitStack() as stack:
            try:
                config, args, pinned, proof_raw, agent_version = self.prepare_start(
                    directory,plan,held=stack,live_version=live_version)
            except (OSError,RecordError,ValueError) as error:
                return self._preflight_failure(error)
            edit = Path(config['edit'])
            cfg = directory/'session.json'
            observed = ProtectedPrint(config['session'],edit,_CLAUDE_TOOLS.split(','))
            try:
                for path,raw in pinned:
                    stream = stack.enter_context(self.files.read_stream(path,len(raw)))
                    require(stream.read(len(raw)+1)==raw,'scoped-git-session-policy-unproven')
                agent_env, auth_root = self._claude_runtime(args[0],live=live)
                require(str(auth_root)==config['auth_root'],'scoped-git-session-policy-unproven')
                agent_env.update(CLAUDE_CODE_DISABLE_CLAUDE_MDS='1',
                                 CLAUDE_CODE_DISABLE_FILE_MENTIONS='1',
                                 CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS='1')
            except (OSError,RecordError,ValueError) as error:
                return self._preflight_failure(error)
            started = []

            def launched(pid):
                started.append(pid)
                observed.launched(pid)

            try:
                result = run_provider(args,cwd=edit,env=agent_env,input_bytes=b'',progress=observed.receive,
                    health=observed.health,output_limit=PRINT_FRAME_LIMIT,cancelled=lambda:False,
                    started=launched,architecture=self.architecture(),retain_stdout=False,
                    provider=('Windows Claude 보호 Work','Windows Claude protected Work'))
                require(result.code not in _CLAUDE_CANCEL_CODES,_CLAUDE_CANCELLED)
                require(result.code==0,_CLAUDE_EXITED)
                terminal = observed.completed()
            except (OSError,RecordError,ValueError,KeyboardInterrupt) as error:
                return _closed_print_failure(error,bool(started))
        def wrapped(command, ident, payload_hash):
            prefix = '& '+' '.join(map(_quoted,_argv('route',cfg,ident)))+" '"
            suffix = "'; exit $LASTEXITCODE"
            if not command.startswith(prefix) or not command.endswith(suffix):
                return False
            payload = b64decode(command[len(prefix):-len(suffix)],validate=True)
            return sha256(payload).hexdigest()==payload_hash

        try:
            require(all(self.files.read(path,len(raw))==raw for path,raw in pinned) and
                    self.files.read(directory/'probe-receipt.json',1024)==proof_raw,
                    'scoped-git-session-policy-unproven')
            def matches_policy(raw, payload_hash):
                environment = json.loads(raw)['process']['env']
                payload, = (value.partition('=')[2] for value in environment
                            if value.startswith('COLVIA_PS_SOURCE='))
                nonce, = (value.partition('=')[2] for value in environment
                          if value.startswith('COLVIA_PS_MARKER='))
                if len(nonce)!=32 or any(char not in '0123456789abcdef' for char in nonce):
                    return False
                if sha256(b64decode(payload,validate=True)).hexdigest()!=payload_hash:
                    return False
                return raw==self.request_policy(edit,Path(config['scratch']),config,
                    _ps_command(Path(config['shell']),_SHELL),allowed=self.write_paths(config),
                    variables={'COLVIA_PS_SOURCE':payload,'COLVIA_PS_MARKER':nonce},seconds=_route_seconds(config))

            verify_prompt_guard(self.files,cfg,config)
            file_proof = []
            shell_proof = audit.verify(self.files,Path(config['audit']),config,wrapped,matches_policy,
                                       file_proof=file_proof)
            headless_proof = {'result_sha256':terminal,'file_hooks_sha256':file_proof[0]}
            self.files.create(directory/'headless-result.json',canonical_bytes(headless_proof))
        except (OSError,RecordError,ValueError,KeyError,TypeError) as error:
            return {'closed':True,'protected':False,'child':'closed','reason':'policy-unproven',
                    'first_failure':first_failure(error)}
        receipt = {'session':config['session'],'protected':True,'closed':True,'child':'closed',
                   'profile':config.get('profile',PROFILE),'policy_sha256':sha256(pinned[0][1]).hexdigest(),
                   'probe_sha256':sha256(proof_raw).hexdigest(),'shell_calls':shell_proof,
                   'agent_version':agent_version,'mxc_sha256':self.mxc_digest,'claude_headless':headless_proof}
        if live:
            agent = config['tools']['agent']
            receipt['claude_launch'] = {'path':agent['path'],'sha256':agent['sha256'],'version':agent_version,
                                        'config_sha256':sha256(pinned[1][1]).hexdigest()}
        return receipt

    def _sealed_check_budget(self, sealed, scratch, config, checker, proof, seconds):
        return seconds

    def _final_check(self, sealed, scratch, config, argv, proof, seconds):
        options = {'sealed_claude':True} if set(config['tools'])=={'mxc','checker'} else {}
        return self.request(sealed,scratch,config,argv,allowed=(),extra_read=(proof,),seconds=seconds,**options)

    def _exit_marker_prefix(self):
        return ""

    def check_started(self, sealed, scratch, plan, inputs, directory, session):
        launch = session.get('claude_launch')
        validate_claude_launch(launch)
        raw = self.files.read(directory/'session.json',_CONFIG_LIMIT)
        require(sha256(raw).hexdigest()==launch['config_sha256'],'scoped-git-agent-launch-unproven')
        recorded = json.loads(raw)
        verify_prompt_guard(self.files,directory/'session.json',recorded)
        if 'file_audit' in recorded or 'claude_headless' in session:
            require('file_audit' in recorded and 'claude_headless' in session and
                    self.files.read(directory/'headless-result.json',1024)==canonical_bytes(session['claude_headless']),
                    PRINT_RESULT_ERROR)
        agent = recorded['tools']['agent']
        tools = {role:plan['tools'][role] for role in ('mxc','checker')}
        require(recorded['session']==session.get('session') and
                recorded['agent_version']==launch['version']==session.get('agent_version') and
                (agent['path'],agent['sha256']) == (launch['path'],launch['sha256']) and
                all(recorded['tools'][role]==value for role,value in tools.items()),
                'scoped-git-agent-launch-unproven')
        provisioned = self._provisioned_tools()
        require(provisioned is not None,'scoped-git-release-tools-changed')
        if self.managed_entry is not None and 'admission' in plan:
            from ..recorded_review import require_submit_release
            from ..protected_tools import ProtectedTools
            slot = require_submit_release(self.managed_entry,plan)
            if slot is not None:
                provisioned = ProtectedTools(self.managed_entry,'claude-code',False,slot_override=slot)
        provisioned.verify_foundation(tools)
        paths = self._pinned_tool_paths(tools)
        shell = self._signed_container_shell(tools,paths,_host_env())
        auth_root = provisioned.claude_login_root()
        require(str(auth_root)==recorded['auth_root'],'scoped-git-session-policy-unproven')
        return self._check(sealed,scratch,plan,inputs,paths,shell,auth_root,tools)

    def check(self, sealed, scratch, plan, inputs):
        tools = plan['tools']
        paths,shell,auth_root = self.preflight(tools)
        return self._check(sealed,scratch,plan,inputs,paths,shell,auth_root,tools)

    def _check(self, sealed, scratch, plan, inputs, paths, shell, auth_root, tools):
        config = {'tools':tools,'shell':str(shell),'auth_root':str(auth_root),'requests':str(sealed.parent)}
        if additional := self._additional_login_roots(auth_root):
            config['other_login_roots'] = additional
        # A fresh success marker is from a fixed preload and a verified Node
        # invocation. Keep it outside the code files the agent can edit.
        proof = sealed.parent/'check-entry.cjs'
        marker = scratch/'check-entry'
        token = uuid4().hex.encode('ascii')
        source = (
            self._exit_marker_prefix()
            +"const fs = require('node:fs');"
            "process.once('exit',code=>{if(code===0)fs.writeFileSync("
            +json.dumps(str(marker))+","+json.dumps(token.decode('ascii'))+",{flag:'wx'});});"
        )
        self.files.create(proof,source.encode('ascii'))
        with ExitStack() as stack:
            for name,expected in inputs.items():
                stream = stack.enter_context(self.files.read_stream(sealed/name,len(expected)))
                require(stream.read(len(expected)+1)==expected,'scoped-git-check-input-changed')
            pinned = stack.enter_context(self.files.read_stream(proof,len(source)))
            require(pinned.read(len(source)+1)==source.encode('ascii'),'scoped-git-check-input-changed')
            admission = plan.get('admission')
            managed_work = (type(admission) is dict and admission.get('os') == 'windows'
                            and 'pseudonym_grant' not in plan)
            budget = _MANAGED_CHECK_SECONDS if managed_work else _CHECK_SECONDS
            seconds = self._sealed_check_budget(sealed, scratch, config, paths['checker'], proof, budget)
            result = self._final_check(sealed,scratch,config,
                [paths['checker'],'--require',proof,*plan['argv']],proof,seconds)
        if result.code==0:
            try:
                observed = self.files.read(marker,64)
            except FileNotFoundError as error:
                raise RecordError('scoped-git-check-entry-unproven') from error
            require(observed==token,'scoped-git-check-entry-unproven')
        # request returns only after the owned Job and all its pipes are closed.
        return {'exit':result.code,'stdout':result.stdout.decode('utf-8','strict'),
                'stderr':result.stderr.decode('utf-8','strict'),'closure_verified':True}


def _route_seconds(config):
    return _MANAGED_ROUTE_SECONDS if 'agent_version' in config else _ROUTE_SECONDS


def _prompt_fingerprint(prompt):
    return sha256(prompt.replace('\r\n','\n').strip().encode('utf-8')).hexdigest()


def _prompt_guard(config):
    return canonical_bytes({'session':config['session'],'permission':'dontAsk','tools':_CLAUDE_TOOLS.split(','),
                            'config_sha256':sha256(canonical_bytes(config)).hexdigest()})


def verify_prompt_guard(files, cfg, config):
    expected = _prompt_guard(config)
    try:
        actual = files.read(cfg.parent/'prompt-admission.json',len(expected))
    except FileNotFoundError:
        raise RecordError(_CLAUDE_GUARD) from None
    require(actual==expected,_CLAUDE_GUARD)


def _hook(files, cfg, config):
    raw = sys.stdin.buffer.read(128*1024+1)
    require(len(raw)<=128*1024,'scoped-git-invalid-hook-request')
    request = json.loads(raw)
    output = {'hookEventName':'PreToolUse','permissionDecision':'deny'}
    event = request.get('hook_event_name')
    name = request.get('tool_name')
    data = request.get('tool_input',{})
    session = config['session']
    if request.get('session_id')==session and event=='SessionStart':
        if 'file_audit' in config:
            require(type(request.get('cwd')) is str and Path(request['cwd'])==Path(config['edit']),_CLAUDE_GUARD)
        audit.capture_transcript(files,Path(config['audit']),config,request['transcript_path'])
        return 0
    if ('agent_version' in config or 'file_audit' in config) and event in ('UserPromptSubmit','PreToolUse'):
        require(request.get('session_id')==session and request.get('permission_mode')=='dontAsk' and
                type(request.get('cwd')) is str and Path(request['cwd'])==Path(config['edit']),_CLAUDE_GUARD)
        if event=='UserPromptSubmit':
            if 'file_audit' in config:
                prompt = request.get('prompt')
                require(type(prompt) is str and _prompt_fingerprint(prompt)==config['prompt_sha256'],
                        _CLAUDE_GUARD)
            require(files.read(Path(config['audit'])/'transcript',16384),_CLAUDE_GUARD)
            path = cfg.parent/'prompt-admission.json'
            expected = _prompt_guard(config)
            try:
                files.create(path,expected)
            except FileExistsError:
                verify_prompt_guard(files,cfg,config)
            return 0
        verify_prompt_guard(files,cfg,config)
    if request.get('session_id')==session and event=='PreToolUse' and isinstance(data,dict):
        if name=='PowerShell':
            command = data.get('command')
            description = data.get('description')
            timeout = data.get('timeout')
            background = data.get('run_in_background',False)
            if (set(data)<={'command','description','timeout','run_in_background'} and
                type(command) is str and 0<len(command.encode('utf-16-le'))<=_PAYLOAD_LIMIT and
                (description is None or type(description) is str and len(description)<=1000) and
                (timeout is None or type(timeout) is int and 0<timeout<=600000) and type(background) is bool):
                from .windows_project_npm import INSTALL_GUIDANCE, npm_development_command

                encoded = _encoded(command)
                if npm_development_command(encoded,_PAYLOAD_LIMIT):
                    installed = Path(program_files())/'nodejs'
                    if not all((installed/name).is_file() for name in ('node.exe',*_NPM_ENTRIES)):
                        print(INSTALL_GUIDANCE,file=sys.stderr)
                        return 2
                ident = uuid4().hex
                audit.register(files,Path(config['audit']),session,request.get('tool_use_id'),
                               command.encode('utf-16-le'),ident)
                rewritten = {'command':_route_command(cfg,ident,encoded),
                             'run_in_background':False,'timeout':(_route_seconds(config)+10)*1000}
                if description is not None:
                    rewritten['description'] = description
                output.update(permissionDecision='allow',updatedInput=rewritten)
        elif name in ('Read','Edit','Write') and isinstance(data.get('file_path'),str):
            path = Path(data['file_path'])
            admitted = (set(config['reads']) if name=='Read' else
                        {str(path) for path in ScopedRunner(files).write_paths(config)})
            if path.is_absolute() and str(path) in admitted and path.resolve(strict=True)==path:
                files.identity(path)
                if 'file_audit' in config:
                    audit.record_file_call(files,config,request.get('tool_use_id'),name,str(path))
                output.update(permissionDecision='allow')
    if output['permissionDecision']!='allow':
        print('Colvia denied a tool outside the approved operation.',file=sys.stderr)
        return 2
    print(json.dumps({'hookSpecificOutput':output}))
    return 0


def _route(files, config, ident, payload):
    raw = b64decode(payload,validate=True)
    require(0<len(raw)<=_PAYLOAD_LIMIT and len(raw)%2==0,'scoped-git-invalid-shell-command')
    audit_dir = Path(config['audit'])
    request_hash = audit.claim(files,audit_dir,config['session'],ident,raw)
    cwd,scratch = Path(config['edit']),Path(config['scratch'])
    nonce = uuid4().hex
    policy = []
    runner = ScopedRunner(files)
    try:
        result = runner.request(cwd,scratch,config,_ps_command(Path(config['shell']),_SHELL),
                    allowed=runner.write_paths(config),seconds=_route_seconds(config),
                    variables={'COLVIA_PS_SOURCE':payload,'COLVIA_PS_MARKER':nonce},request_id=ident,policy_verified=policy.append)
    except RecordError as error:
        from .windows_project_npm import INSTALL_GUIDANCE, NODE_REQUIRED

        if error.code == NODE_REQUIRED:
            print(INSTALL_GUIDANCE,file=sys.stderr)
        raise
    header, separator, stdout = result.stdout.partition(b'\n')
    require(separator and header.rstrip(b'\r')==b'COLVIA_MXC_ENTRY '+nonce.encode('ascii') and len(policy)==1,
            'scoped-git-powershell-entry-unproven')
    audit.complete(files,audit_dir,ident,request_hash,policy[0],result.code)
    sys.stdout.buffer.write(stdout)
    sys.stderr.buffer.write(result.stderr)
    return result.code


def main():
    mode, path, *args = sys.argv[1:]
    cfg = Path(path)
    files = WindowsFiles()
    config = _read_json(files,cfg)
    if mode=='hook' and not args:
        return _hook(files,cfg,config)
    if mode=='route' and len(args)==2:
        return _route(files,config,*args)
    raise RecordError('scoped-git-invalid-runner-command')
