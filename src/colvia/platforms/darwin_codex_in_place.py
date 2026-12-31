"""Use a release-identified native Codex pair and a separate local sign-in."""
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
from subprocess import DEVNULL, PIPE, TimeoutExpired, run
import sys

from ..codec import RecordError, canonical_bytes, require
from ..release_protected_tools import (APPLE_SANDBOX_PATH, MAC_CODEX_IMAGES,
                                       MAC_CODEX_VERSION, MAC_CODEX_PROFILE)
from .darwin_pptx_in_place import _bundled_node, _select_node, verify_foundation
from .darwin_scoped_git import inspect_approved_darwin_tool, inspect_darwin_tool

_KEY = ('macos','arm64','codex',True)
_ERROR = 'protected-tool-mac-codex-unverified'
_CHECK = 'manage protected-tools-preview codex --pseudonym'
_LOGIN = 'manage protected-tools-login codex --pseudonym'


def codex_home(entry):
    return entry.home.root/'codex-home'


def _agent():
    # Resolve the official npm layout without executing the JS wrapper.
    name = shutil.which('codex')
    require(name and os.path.isabs(name), _ERROR)
    path = Path(name).resolve(strict=True)
    if path.name == 'codex.js':
        require(path.parts[-4:] == ('@openai','codex','bin','codex.js'), _ERROR)
        path = (path.parents[1]/'node_modules/@openai/codex-darwin-arm64/vendor'
                /'aarch64-apple-darwin/bin/codex')
    require(path.name=='codex', _ERROR)
    return path


def _signature(tool, name):
    from ..protected_tools import _mac_sign

    pin = MAC_CODEX_IMAGES[name]
    path = Path(tool['path'])
    require(path.name==name and tool['sha256']==pin['sha256'],_ERROR)
    stamp = inspect_approved_darwin_tool(tool,role='agent')
    require(stamp is not None,_ERROR)
    _mac_sign(path,pin['requirement'],diagnose_trust=True)
    result = run(['/usr/bin/codesign','-dvvv',str(path)],stdin=DEVNULL,stdout=DEVNULL,
                 stderr=PIPE,env={'PATH':'/usr/bin:/bin','LANG':'C'},timeout=10)
    rows = re.findall(rb'^CDHash=([0-9a-f]{40})$',result.stderr,re.MULTILINE)
    require(result.returncode==0 and rows==[pin['cdhash'].encode('ascii')]
            and inspect_approved_darwin_tool(tool,role='agent')==stamp,_ERROR)
    return pin['cdhash']


def verify_tools(tools):
    require(type(tools) is dict and set(tools)=={'agent','checker','mxc'},_ERROR)
    try:
        verify_foundation(tools)
        agent = tools['agent']
        peer = Path(agent['path']).with_name('codex-code-mode-host')
        helper = inspect_darwin_tool(str(peer),role='agent')
        return _signature(agent,'codex'), _signature(helper,peer.name)
    except (OSError, RuntimeError, TimeoutExpired):
        raise RecordError(_ERROR) from None


def _environment(home):
    return dict(HOME=str(home), CODEX_HOME=str(home), PATH='/usr/bin:/bin:/usr/sbin:/sbin',
                LANG='en_US.UTF-8', TERM='xterm-256color')


def _login_command(tools):
    # Codex accepts --strict-config for app-server but rejects it for login.
    return [tools['agent']['path'],'-c','cli_auth_credentials_store="file"',
            '-c','forced_login_method="chatgpt"','login']


class CodexSetup:
    def __init__(self,entry):
        self.entry = entry
        self.files = entry.home.files
        self.home = codex_home(entry)

    def _tools(self):
        from ..protected_tools import ProtectedTools
        from ..release_protected_tools import supply_for

        require((self.entry.home.os_name,self.entry.home.architecture)==_KEY[:2]
                and supply_for(_KEY,entry=self.entry) is not None,_ERROR)
        slot = ProtectedTools(self.entry,'codex',True)._release_catalog()
        tools = dict(agent=inspect_darwin_tool(str(_agent()),role='agent'),
                     checker=_select_node(_bundled_node(self.entry,slot)),
                     mxc=inspect_darwin_tool(APPLE_SANDBOX_PATH,role='mxc'))
        verify_tools(tools)
        return tools

    def _ready(self):
        try:
            self.files.private_directory(self.home)
        except FileNotFoundError:
            return False
        require(not os.path.lexists(self.home/'AGENTS.md')
                and self.files.read(self.home/'config.toml',1)==b'',_ERROR)
        return True

    def _preview(self,tools):
        value = dict(kind='protected-tools',agent='codex',os='macos',architecture='arm64',
                     pseudonym=True,authentication='dedicated-codex-login',login_command=_LOGIN,
                     download_bytes=0,local_copy_bytes=0,required_bytes=0,
                     available_bytes=shutil.disk_usage(self.entry.home.root).free,
                     tools=[dict(name='codex',version=MAC_CODEX_VERSION,source='installed'),
                            dict(name='node',version='24.23.0',source='bundled')])
        if self._ready():
            return dict(value,state='ready',recovery_command=_CHECK)
        basis = dict(profile=MAC_CODEX_PROFILE,tools=tools,manifest=self.entry.pointer['manifest_sha256'],
                     target=str(self.home),operation='create-private-home')
        return dict(value,state='home-setup-required',receipt=sha256(canonical_bytes(basis)).hexdigest(),
                    recovery_command=_CHECK,prepare_command='manage protected-tools-prepare codex --pseudonym')

    def preview(self):
        with self.entry.lease.hold():
            try:
                return self._preview(self._tools())
            except (OSError,RecordError,TimeoutExpired) as exc:
                return dict(kind='protected-tools',agent='codex',os='macos',architecture='arm64',
                            pseudonym=True,state='verification-required',error=getattr(exc,'code',_ERROR),
                            recovery_command=_CHECK,qualified_agent_version=MAC_CODEX_VERSION)

    def login_present(self):
        return self._ready() and self.files.exists(self.home/'auth.json')

    def plan_paths(self):
        tools = self._tools()
        require(self._ready(),'protected-tool-setup-required')
        require(self.login_present(),'protected-tool-login-required')
        return {k:tool['path'] for k,tool in tools.items()}

    def prepare(self, receipt):
        with self.files.exclusion(self.entry.home.root/'management.lock'), self.entry.lease.hold():
            tools = self._tools()
            shown = self._preview(tools)
            require(shown['state']=='home-setup-required' and shown['receipt']==receipt
                    and not os.path.lexists(self.home),'protected-tool-preflight-changed')
            self.files.create_directory(self.home)
            self.files.private_directory(self.home)
            self.files.create(self.home/'config.toml',b'')
            return self._preview(tools)

    def login(self):
        require(sys.stdin.isatty() and sys.stdout.isatty(),'protected-tool-login-terminal-required')
        with self.entry.lease.hold():
            tools = self._tools()
            require(self._ready(),'protected-tool-setup-required')
            try:
                result=run(_login_command(tools),cwd=self.home,env=_environment(self.home),timeout=300)
            except (OSError,TimeoutExpired):
                raise RecordError('protected-tool-login-unconfirmed') from None
            require(result.returncode==0 and self._ready(),'protected-tool-login-unconfirmed')
            verify_tools(tools)
        return dict(kind='protected-tools',state='login-command-completed')
