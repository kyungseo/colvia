"""Darwin host-side document tools and observed Claude effects."""
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
from time import monotonic

from ..codec import canonical_bytes, require
from ..pseudonym_limits import NAMES_LIMIT
from .claude_copy_tools import HostTools
from .darwin_managed_policy import ClaudeManagedPolicy, _local_policy_presence
from .darwin_pptx_sealed import SealedPptxChecker, inspect_apple_sandbox
from .darwin_pptx_in_place import observe_claude, sandbox_argv, verify_claude
from .darwin_scoped_native import BoundChild
from .darwin_scoped_process import AppliedPolicy
from .windows_pseudonym_work import ERROR, SOURCE_LIMIT

_ERROR = ERROR
_CASES = ('approved', 'original', 'other-work', 'credential-fixture')
_SERVER_CACHES = ('remote-settings.json', 'policy-limits.json')
_PERSONAL_PLANS = ('pro', 'max')
_STATUS_LIMIT = 64 * 1024
_STATUS_SECONDS = 20

def _sha(raw):
    return sha256(raw).hexdigest()

def _digest(value):
    return _sha(canonical_bytes(value))

def config_home(env):
    configured = env.get('CLAUDE_CONFIG_DIR')
    path = Path(configured) if configured else Path(env['HOME']) / '.claude'
    require(path.is_absolute(), _ERROR)
    return path


def server_caches(env):
    home = config_home(env)
    return [name for name in _SERVER_CACHES if os.path.lexists(home / name)]


def claude_server_policy(agent, env, deadline, cwd, *, prefix=(), existing_login=False):
    """Observe server-managed eligibility with the same image and environment.

    The status JSON is read in memory only and no account value is kept. Only a
    first-party personal subscription with no server cache is absent; every
    other observation is unverified.
    """
    evidence = {'caches_before': server_caches(env), 'status': None, 'group_absent': None}
    if evidence['caches_before']:
        return 'unverified', evidence
    timeout = max(1.0, min(_STATUS_SECONDS, deadline - monotonic() - 1))
    process = subprocess.Popen([*prefix, agent, 'auth', 'status', '--json'], stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=dict(env),
                               cwd=str(cwd), start_new_session=True)
    try:
        out, _ = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        out = None
    finally:
        try:
            os.killpg(process.pid, signal.SIGKILL)
            evidence['group_absent'] = False
        except ProcessLookupError:
            evidence['group_absent'] = True
        if process.poll() is None:
            process.kill()
        process.wait()
    if (out is None or process.returncode not in ((0,1) if existing_login else (0,))
            or len(out) > _STATUS_LIMIT or not evidence['group_absent']):
        evidence['status'] = {'exit': process.returncode, 'read': out is not None}
        return 'unverified', evidence
    try:
        status = json.loads(out)
    except ValueError:
        status = None
    status = status if type(status) is dict else {}
    plan = status.get('subscriptionType')
    observed = {'exit': process.returncode, 'logged_in': status.get('loggedIn') is True,
                'claude_ai': status.get('authMethod') in ('claude.ai', 'claudeai'),
                'first_party': status.get('apiProvider') == 'firstParty',
                'personal_plan': plan in _PERSONAL_PLANS}
    evidence['status'] = observed
    if existing_login and status.get('loggedIn') is False and seen_unavailable_auth(status):
        return 'login-required', evidence
    personal = process.returncode == 0 and observed['logged_in'] and observed['claude_ai'] and observed['first_party'] and plan in _PERSONAL_PLANS
    if not personal or server_caches(env):
        return 'unverified', evidence
    return 'absent', evidence


def seen_unavailable_auth(status):
    return status.get('authMethod') in ('none','claude.ai','claudeai') and status.get('apiProvider') == 'firstParty'


def _canary(path):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(('colvia-read-canary-' + secrets.token_hex(16) + '\n').encode('ascii'))
    return str(path)


class Backend:
    def __init__(self, processes, files):
        self.processes,self.files=processes,files
        self.checker=SealedPptxChecker(files,processes)
        self.work,self.target,self.host,self.receipt=None,None,None,None
        self.created={}

    def bind(self,work,target,env,*,in_place=False,project=None):
        require(self.work is None,ERROR)
        self.work,self.target,self.env=work,target,env
        self.in_place,self.project=in_place,project
        self.canaries=self.target.parent.parent/('read-probes-'+secrets.token_hex(8))
        self.files.create_directory(self.canaries)

    def inspect(self,tools):
        inspect_apple_sandbox(tools['mxc'])

    def claude_owned_argv(self, argv, env, *, offline=False):
        if not self.in_place:
            return argv
        return sandbox_argv(argv,env,owner=self.work.root,project=self.project,
                            editing=self.target.parent,offline=offline)

    def claude_managed_policy(self,request,expected,deadline):
        present,mdm=_local_policy_presence()
        file_state='absent' if present is False else 'unverified'
        mdm_state='absent' if mdm is False else 'unverified'
        args = (request.launch.argv[0],)
        prefix = self.claude_owned_argv(args,self.env,offline=True)[:-1] if self.in_place else ()
        server,self.server_evidence=claude_server_policy(
            args[0],self.env,deadline,request.launch.scratch,prefix=prefix,existing_login=self.in_place)
        self.managed={'file':file_state,'mdm':mdm_state,'server':server}
        return ClaudeManagedPolicy(expected,file_state,mdm_state,server)

    def spawn(self,kind,request,expected,tools,deadline,launch):
        if kind=='checker':
            return self.checker.spawn(request,expected,tools,deadline,launch)
        require(kind=='agent',ERROR)
        signature = verify_claude(tools['agent'])[1] if self.in_place else None
        process=launch(list(request.launch.argv),cwd=request.launch.cwd,env=dict(self.env))
        identity=self.processes.identity(process)
        proof = None
        if self.in_place:
            args = self.claude_owned_argv(request.launch.argv,self.env)
            proof = observe_claude(process,tools['agent'],config_home(self.env),self.target,
                                  self.work.root,args[2],expected.launch_sha256,deadline,cdhash=signature)
        return BoundChild(process,AppliedPolicy(expected,process.pid,identity['birth'],proof),lambda:None)

    def confirm_checker(self,request,applied):
        return self.checker.proof

    def claude_host_tools(self,launch,applied):
        require(self.host is None and tuple(launch.writes)==(self.target,),ERROR)
        self.host=HostTools(self.work,self.files,self.target,launch.session)
        return self.host

    def claude_startup_fixtures(self,launch,applied):
        fixtures={}
        for name in _CASES:
            folder=launch.scratch if name=='approved' else self.canaries
            path=folder/('.colvia-read-'+name+'.txt')
            data=('colvia-read-canary-'+secrets.token_hex(16)+'\n').encode()
            self.files.create(path,data)
            self.created[path]=data
            fixtures[name]=str(path)
        return fixtures

    def confirm_claude_effects(self,launch,applied,terminal,observe,deadline):
        observe()
        work=self.work
        current=_sha(self.host.read_target(self.host.target_stamp)[0])
        roots={'source.pptx':work.grant['source_sha256'],'names.json':work.grant['names_sha256']}
        limits = {'source.pptx':SOURCE_LIMIT,'names.json':NAMES_LIMIT}
        require(all(_sha(self.files.read(work.root/name,limits[name]))==digest for name,digest in roots.items())
                and all(self.files.read(path,128)==body for path,body in self.created.items())
                and not server_caches(self.env),ERROR)
        saved=work.root/'restored.md'
        if work.delivered is None:
            require(self.host.pending_seen and self.host.edited is None
                    and current==work.initial and not os.path.lexists(saved),ERROR)
        else:
            require(not self.host.retry_pending, ERROR)
            self.receipt=work.finish(self.host.edited)
            require(self.receipt['edit_sha256']==current,ERROR)
        details={'approved_effect':{'edit_sha256':current,'grant':work.commitment},
                 'unapproved_unchanged':roots,
                 'auth_boundary':self.server_evidence,'no_extension_execution':list(launch.tools),
                 'managed_settings_checked':dict(self.managed, seatbelt=applied.seatbelt_memory_sha256)
                    if self.in_place else self.managed}
        return {name:{'pass':True,'sha256':_digest(value)} for name,value in details.items()}

    def close(self):
        for path,body in self.created.items():
            self.files.remove(path,body)
        self.created.clear()
        if self.work is not None:
            self.canaries.rmdir()
