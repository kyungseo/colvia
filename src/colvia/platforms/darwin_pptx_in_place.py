"""Bind the exact supported Mac PPTX in-place tuple and its native sandbox."""
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep
import ctypes
import json
import os
import re
import shlex
import shutil
import stat
from subprocess import DEVNULL, PIPE, TimeoutExpired, run

from ..codec import RecordError, canonical_bytes, require
from ..presentation import failure
from ..ui_language import ui_text
from ..release_protected_tools import (
    APPLE_SANDBOX_PATH, MAC_PPTX_CLAUDE_MINIMUM, MAC_PPTX_INSTALLED_NODE, _ANTHROPIC, _NODE,
)

ERROR = 'scoped-git-mac-pptx-live-boundary-unproven'
CLAUDE_MISSING = 'protected-tool-mac-pptx-claude-missing'
NODE_MISSING = 'protected-tool-mac-pptx-node-missing'
NODE_UNVERIFIED = 'protected-tool-mac-pptx-node-unverified'
_SETUP_COMMAND = 'manage protected-tools-preview claude-code --pseudonym'
_EXISTING_LOGIN = 'existing-claude-login'
_NODE_CDHASH = '1380c4248683e8de46753c3ae456e01d7635d022'
_READ = 'file-read-data'
_WRITE = 'file-write-data'


def verify_claude(tool):
    """Return the version and CodeDirectory hash of the approved installed image."""
    from ..protected_tools import _mac_sign
    from .darwin_scoped_git import inspect_darwin_tool

    home = Path.home()
    agent = Path(tool['path'])
    versions = home / '.local/share/claude/versions'
    selected = home / '.local/bin/claude'
    version_name = re.fullmatch(r'[0-9]{1,4}(?:\.[0-9]{1,4}){2}', agent.name)
    require(version_name is not None and agent.parent == versions,
            'scoped-git-mac-claude-install-layout-unsupported')
    require(tuple(map(int,agent.name.split('.'))) >= MAC_PPTX_CLAUDE_MINIMUM,
            'scoped-git-mac-claude-version-unsupported')
    try:
        require(agent == selected.resolve(strict=True)
                and inspect_darwin_tool(str(agent), role='agent') == tool, ERROR)
        _mac_sign(agent, _ANTHROPIC)
        env = {'HOME':str(home),'PATH':'/usr/bin:/bin','LANG':'C','NO_COLOR':'1',
               'DISABLE_AUTOUPDATER':'1','DISABLE_TELEMETRY':'1'}
        quoted = lambda path: json.dumps(str(path), ensure_ascii=False)
        policy = '\n'.join((
            '(version 1) (allow default) (deny network*) (deny file-write*) (deny process-exec)',
            '(allow process-exec (literal '+quoted(agent)+'))',
            '(deny file-read* (subpath '+quoted(home)+') (subpath "/Volumes"))',
            '(allow file-read* (literal '+quoted(agent)+'))',
            '(deny mach-lookup (global-name "com.apple.SecurityServer") (global-name "com.apple.securityd")'
            ' (global-name "com.apple.securityd.xpc") (global-name "com.apple.secd"))',
        ))
        version = run([APPLE_SANDBOX_PATH,'-p',policy,str(agent),'--version'],cwd='/',
                      env=env,stdin=DEVNULL,stdout=PIPE,stderr=DEVNULL,timeout=10)
        require(version.returncode == 0
                and version.stdout.strip() == (agent.name+' (Claude Code)').encode('ascii'), ERROR)
        signature = run(['/usr/bin/codesign','-d','--arch','arm64','--verbose=4',str(agent)],
                        env={'PATH':'/usr/bin:/bin','LANG':'C'},stdin=DEVNULL,stdout=DEVNULL,stderr=PIPE,timeout=10)
        details = re.findall(rb'^CDHash=([0-9a-f]{40})$',signature.stderr,re.MULTILINE)
        require(signature.returncode == 0 and len(details)==1
                and agent == selected.resolve(strict=True)
                and inspect_darwin_tool(str(agent), role='agent') == tool, ERROR)
        return agent.name, details[0].decode('ascii')
    except (OSError, TimeoutExpired):
        raise RecordError(ERROR) from None


def verify_tools(tools):
    """A plan names exact paths and image digests for this Work."""
    from ..protected_tools import _mac_sign
    from .darwin_scoped_git import inspect_darwin_tool
    from .darwin_pptx_sealed import inspect_apple_sandbox

    require(tools.keys() == {'agent', 'checker', 'mxc'}, ERROR)
    version, _ = verify_claude(tools['agent'])
    node = tools['checker']
    require(node['sha256'] == MAC_PPTX_INSTALLED_NODE
            and inspect_darwin_tool(node['path'], role='checker') == node, ERROR)
    _mac_sign(node['path'], _NODE)
    require(inspect_darwin_tool(node['path'], role='checker') == node, ERROR)
    inspect_apple_sandbox(tools['mxc'])
    return version


_OTHER_KEYCHAIN_SERVICES = '(deny mach-lookup (global-name "com.apple.securityd") (global-name "com.apple.secd"))'
_KEYCHAIN_DATABASE = r'(regex #"/[^/]*\.keychain(-db)?(-[A-Za-z0-9_]+)?$")'


def login_keychain(home):
    path = home / 'Library' / 'Keychains' / 'login.keychain-db'
    try:
        info = path.lstat()
        require(path.resolve(strict=True) == path and stat.S_ISREG(info.st_mode)
                and info.st_uid == os.getuid() and info.st_nlink == 1
                and not info.st_mode & 0o022, ERROR)
    except OSError:
        raise RecordError(ERROR) from None
    return path


def sandbox_argv(argv, env, *, owner, project, editing, offline=False):
    """Allow the signed auth helper and one read-only login database."""
    from ..protected_tools import _mac_sign

    home = Path(env['HOME'])
    scratch = Path(env['TMPDIR'])
    require(home == Path.home() and 'CLAUDE_CONFIG_DIR' not in env
            and all(path.is_absolute() for path in (owner, project, editing, scratch)), ERROR)
    database = login_keychain(home)
    helper = Path('/usr/bin/security')
    info = helper.lstat()
    require(helper.resolve(strict=True) == helper and info.st_uid == 0
            and stat.S_ISREG(info.st_mode) and not info.st_mode & 0o022, ERROR)
    _mac_sign(helper, 'anchor apple and identifier "com.apple.security"')
    private = (owner, project, editing, home/'.claude', home/'.claude.json', database.parent,
               Path('/Library/Keychains'), Path('/System/Library/Keychains'))

    def paths_rule(name, paths):
        terms = ' '.join('(subpath '+json.dumps(str(path), ensure_ascii=False)+')' for path in paths)
        return '('+name+' '+terms+')'

    policy = (
        '(version 1)', '(allow default)', '(deny process-exec)',
        '(allow process-exec (literal '+json.dumps(argv[0], ensure_ascii=False)+') (literal "/usr/bin/security"))',
        '(deny file-write*)', paths_rule('allow file-write*',(scratch,)),
        '(allow file-write-data (literal "/dev/null"))',
        paths_rule('deny file-read*',private), paths_rule('deny file-write*',private),
        '(deny file-read* '+_KEYCHAIN_DATABASE+')', '(deny file-write* '+_KEYCHAIN_DATABASE+')',
        '(allow file-read* (literal '+json.dumps(str(database), ensure_ascii=False)+'))',
        _OTHER_KEYCHAIN_SERVICES,
        '(allow mach-lookup (global-name "com.apple.SecurityServer") (global-name "com.apple.securityd.xpc"))',
    )
    if offline:
        policy += ('(deny network*)',)
    return (APPLE_SANDBOX_PATH, '-p', '\n'.join(policy), *argv)


def _running_image(process, path, cdhash, deadline):
    libproc = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True)
    image = libproc.proc_pidpath
    image.argtypes = (ctypes.c_int,ctypes.c_void_p,ctypes.c_uint)
    image.restype = ctypes.c_int
    csops = ctypes.CDLL(None,use_errno=True).csops
    csops.argtypes = (ctypes.c_int,ctypes.c_uint,ctypes.c_void_p,ctypes.c_size_t)
    csops.restype = ctypes.c_int
    actual_path = ctypes.create_string_buffer(4096)
    actual_hash = (ctypes.c_ubyte * 20)()
    while process.poll() is None and monotonic() < deadline:
        if image(process.pid, actual_path, len(actual_path)) > 0 and os.fsdecode(actual_path.value)==path:
            # CS_OPS_CDHASH is the kernel CodeDirectory identity of the running image.
            require(csops(process.pid,5,actual_hash,len(actual_hash))==0 and bytes(actual_hash).hex()==cdhash,ERROR)
            return
        sleep(.02)
    raise RecordError(ERROR)


def observe_checker(process, tool, deadline):
    _running_image(process, tool['path'], _NODE_CDHASH, min(deadline, monotonic()+4))


def verify_seatbelt_paths(process, checks):
    """Verify explicit kernel access decisions while the bound process is alive."""
    seatbelt = ctypes.CDLL('/usr/lib/libsandbox.1.dylib', use_errno=True)
    check = seatbelt.sandbox_check
    check.argtypes = (ctypes.c_int,ctypes.c_char_p,ctypes.c_int)
    check.restype = ctypes.c_int
    no_report = ctypes.c_uint.in_dll(seatbelt,'SANDBOX_CHECK_NO_REPORT').value
    for (access,path),expected in checks.items():
        # SANDBOX_FILTER_PATH = 1. A query error or unsupported result is not denial.
        ctypes.set_errno(0)
        actual = check(process.pid,access.encode(),no_report | 1,ctypes.c_char_p(os.fsencode(path)))
        require(actual == expected and ctypes.get_errno()==0,ERROR)
    require(process.poll() is None,ERROR)


def observe_claude(process, tool, profile, approved, owner, policy, launch_sha256, deadline, *, cdhash):
    """Kernel decisions on the real Claude PID, without a provider prompt."""
    _running_image(process, tool['path'], cdhash, min(deadline, monotonic()+4))
    memory = profile / 'projects' / '.colvia-memory-probe' / 'memory' / 'MEMORY.md'
    database = login_keychain(profile.parent)
    other_database = database.parent / '.colvia-other.keychain-db'
    checks = {
        (_READ, profile): 1, (_READ, profile.parent/'.claude.json'): 1,
        (_READ, approved): 1, (_WRITE, approved): 1,
        (_READ, memory): 1, (_WRITE, memory): 1,
        (_READ, database): 0, (_WRITE, database): 1,
        (_READ, other_database): 1,
        (_READ, approved.parent.parent/'scratch'/'.colvia-other.keychain-db'): 1,
        **{(_READ, owner / name): 1 for name in ('source.pptx','names.json','restored.md')},
    }
    verify_seatbelt_paths(process, checks)
    statement = {'pid':process.pid,'launch_sha256':launch_sha256,'file_sha256':tool['sha256'],'cdhash':cdhash,
                 'policy_sha256':sha256(policy.encode()).hexdigest(),
                 'outcomes':list(checks.values())}
    return sha256(canonical_bytes(statement)).hexdigest()



class InPlaceSetupRequired(RecordError):
    def __init__(self, setup):
        super().__init__(setup['error'])
        self.setup = setup


def _node_candidates(home):
    # The installed launcher deliberately clears the caller's PATH.
    return (Path('/opt/homebrew/bin/node'), Path('/opt/homebrew/opt/node@24/bin/node'),
            Path('/usr/local/bin/node'), home/'.nvm/versions/node/v24.23.0/bin/node',
            home/'.local/bin/node')


def _select_node(home, explicit):
    from .darwin_scoped_git import inspect_darwin_tool

    found = False
    inspected = set()
    for candidate in (explicit,) if explicit is not None else _node_candidates(home):
        try:
            candidate.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            found = True
            continue
        found = True
        try:
            path = candidate if explicit is not None else candidate.resolve(strict=True)
            if path in inspected:
                continue
            inspected.add(path)
            tool = inspect_darwin_tool(str(path), role='checker')
        except (OSError, RecordError, RuntimeError):
            continue
        if tool['sha256'] == MAC_PPTX_INSTALLED_NODE:
            return tool
    raise RecordError(NODE_UNVERIFIED if found else NODE_MISSING)


class InPlaceSetup:
    """Validate the installed tools and the local login database without provisioning them."""

    def __init__(self, entry, node=None):
        self.entry, self.node = entry, node
        self.home, self.files = entry.home, entry.home.files

    def _tools(self):
        from ..protected_tools import ProtectedTools
        from .darwin_scoped_git import inspect_darwin_tool

        ProtectedTools(self.entry, 'claude-code', True)._release_catalog()
        home = Path.home()
        try:
            agent = (home/'.local/bin/claude').resolve(strict=True)
        except FileNotFoundError:
            raise RecordError(CLAUDE_MISSING) from None
        except (OSError, RuntimeError):
            raise RecordError('scoped-git-mac-claude-install-layout-unsupported') from None
        node = _select_node(home, self.node)
        tools = {'agent':inspect_darwin_tool(str(agent), role='agent'), 'checker':node,
                 'mxc':inspect_darwin_tool(APPLE_SANDBOX_PATH, role='mxc')}
        return tools, verify_tools(tools)

    def preview(self):
        with self.entry.lease.hold():
            result = {'kind':'protected-tools','os':'macos','architecture':'arm64','agent':'claude-code',
                      'pseudonym':True,'authentication':_EXISTING_LOGIN,
                      'download_bytes':0,'local_copy_bytes':0,'required_bytes':0,
                      'available_bytes':shutil.disk_usage(self.home.root).free,
                      'recovery_command':_SETUP_COMMAND}
            try:
                tools, version = self._tools()
                database = login_keychain(Path.home())
            except (OSError, RecordError) as error:
                code = error.code if isinstance(error, RecordError) else ERROR
                return dict(result, state='verification-required', error=code, message=failure(code))
            statement = {'manifest':self.entry.pointer['manifest_sha256'],'keychain':str(database),
                         'tools':tools}
            suffix = shlex.join(('claude-code','--pseudonym','--in-place-node',tools['checker']['path']))
            return dict(result, state='ready',
                        tools=[{'name':'claude','version':version,'source':'installed',
                                'download_bytes':0,'local_copy_bytes':0},
                               {'name':'node','version':'24.23.0','source':'installed',
                                'download_bytes':0,'local_copy_bytes':0}],
                        selected_tools=tools, receipt=sha256(canonical_bytes(statement)).hexdigest(),
                        prepare_command='manage protected-tools-prepare '+suffix)

    def plan_paths(self):
        setup = self.preview()
        if setup['state'] != 'ready':
            raise InPlaceSetupRequired(setup)
        return {role:tool['path'] for role,tool in setup['selected_tools'].items()}

    def prepare(self, receipt):
        with self.files.exclusion(self.home.root/'management.lock'),self.entry.lease.hold():
            result = self.preview()
            require('receipt' in result and result['receipt'] == receipt,
                    result.get('error','protected-tool-preflight-changed'))
            return result

    def login(self):
        return {'kind':'protected-tools','state':'uses-existing-claude-login','authentication':_EXISTING_LOGIN}


def setup_text(value):
    if value['state'] == 'ready':
        return ui_text(
            '기존 Claude Code와 Node.js를 확인했습니다. 다운로드·복사 없이 가명 Work 미리보기에서 이어가세요.',
            'Colvia verified your installed Claude Code and Node.js. Continue in the Work preview. No download or copy is needed.')
    if value['state'] == 'uses-existing-claude-login':
        return ui_text(
            '평소 Claude Code 로그인을 사용합니다. 인증이 필요하면 평소 Claude Code에서 로그인 상태를 확인한 뒤 다시 시도하세요.',
            'Colvia uses your regular Claude Code sign-in. If authentication is needed, check it in your usual Claude Code and retry.')
    return value['message']
