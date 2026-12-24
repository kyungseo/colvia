"""Darwin host-side document tools and observed Claude effects."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
from time import monotonic

from ..codec import RecordError, canonical_bytes, require
from .darwin_managed_policy import ClaudeManagedPolicy, _local_policy_presence
from .darwin_pptx_sealed import SealedPptxChecker, inspect_apple_sandbox
from .darwin_pptx_in_place import observe_claude, sandbox_argv, verify_claude
from .darwin_scoped_native import BoundChild
from .darwin_scoped_process import AppliedPolicy
from .windows_codex_edit_calls import _anchored_replacement
from ..pseudonym_limits import NAMES_LIMIT
from .windows_codex_file_editor import EDIT_ANCHOR_BYTES
from .windows_pseudonym_work import (
    COPY_PART_MAXIMUM, EDIT_SIZE_ERROR, ERROR, PSEUDONYM_EDIT_LIMIT, PSEUDONYM_RESULT_LIMIT,
    READ_RESULT, RESULT_SIZE_ERROR, SOURCE_LIMIT,
)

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




class HostTools:
    def __init__(self, work, files, target, session):
        self.work,self.files,self.target = work,files,target
        self.session,self.turn = session,None
        self.edited = None
        initial, self.target_stamp = self.read_target()
        require(_sha(initial) == work.initial, ERROR)
        self.pending_seen=False
        common=('project_id','document_id','copy_id')
        self.fields={'prepare_copy':common,READ_RESULT:(*common,'sha256'),'edit_copy':(*common,'markdown')}

    def tools(self):
        identifiers = {field:{'type':'string','enum':[self.work.grant[field]]}
                       for field in self.fields['prepare_copy']}
        options = {
            'prepare_copy': ('Get the authorized pseudonym copy or local review status. Once ready, '
                             'omit part or use part 1 for the beginning. Request any approved part again '
                             'as needed. Cite source page or slide headings and report marked omissions.',
                             {'part':{'type':'integer','minimum':1,'maximum':COPY_PART_MAXIMUM}}),
            READ_RESULT: ('After ready, if previous_result_sha256 is present, read the approved previous '
                          'review using that SHA-256 before the first edit. After an edit, read only the '
                          'result using the latest after_sha256. Request any part of that result as needed.',
                          {'sha256':{'type':'string','pattern':'^[a-f0-9]{64}$'},
                           'part':{'type':'integer','minimum':1,'maximum':COPY_PART_MAXIMUM}}),
            'edit_copy': (f'Edit the approved Work copy after receiving ready. Maximum '
                          f'{PSEUDONYM_EDIT_LIMIT} UTF-8 bytes per request. To replace a unique '
                          'old_text anchor, always give the current before_sha256. Only the first '
                          'edit may replace the whole file. For that edit, omit old_text and omit '
                          'before_sha256 or give the exact hash from ready. Use nonempty Markdown for a '
                          'whole file. For a replacement, the byte limit includes the anchor.',
                          {'markdown':{'type':'string','maxLength':PSEUDONYM_EDIT_LIMIT},
                           'old_text':{'type':'string','minLength':1,'maxLength':EDIT_ANCHOR_BYTES},
                           'before_sha256':{'type':'string','pattern':'^[a-f0-9]{64}$'}}),
        }
        tools = [{'name':name,'description':description,
                 'inputSchema':{'type':'object','additionalProperties':False,
                                'required':list(self.fields[name]),'properties':identifiers | properties}}
                for name,(description,properties) in options.items()]
        for tool in tools:
            if tool['name'] == 'edit_copy':
                tool['inputSchema']['dependentRequired'] = {'old_text': ['before_sha256']}
        return tools

    def begin_turn(self,session,turn):
        require(session==self.session and self.turn is None and type(turn) is str and bool(turn),ERROR)
        self.turn=turn

    def read_target(self, expected=None):
        with self.files.read_stream(self.target,PSEUDONYM_RESULT_LIMIT,with_stamp=True) as (stream,stamp):
            require(stamp is not None and (expected is None or expected == stamp),
                    'scoped-git-pseudonym-target')
            raw = stream.read(PSEUDONYM_RESULT_LIMIT+1)
            require(len(raw) <= PSEUDONYM_RESULT_LIMIT, ERROR)
        return raw, stamp

    def invoke(self, name, args):
        invalid = 'scoped-git-pseudonym-arguments'
        require(self.turn is not None and type(name) is str and name in self.fields and type(args) is dict, invalid)
        fields = set(self.fields[name])
        segment = name == 'edit_copy' and 'old_text' in args
        if segment:
            require('before_sha256' in args, 'scoped-git-pseudonym-missing-version')
            fields.add('old_text')
        if name == 'edit_copy' and 'before_sha256' in args:
            fields.add('before_sha256')
        if name in ('prepare_copy', READ_RESULT) and 'part' in args:
            fields.add('part')
        require(args.keys() == fields, invalid)
        if 'part' in args:
            require(type(args['part']) is int, invalid)
        for key in ('before_sha256', 'sha256'):
            if key in args:
                require(type(args[key]) is str and re.fullmatch(r'[a-f0-9]{64}', args[key]), invalid)
        require(all(args[key] == self.work.grant[key] for key in self.fields['prepare_copy']),
                'scoped-git-pseudonym-identity')
        part = args.get('part', 1)
        if name == 'prepare_copy':
            maximum = len(self.work.parts) if self.work.delivered is not None else 1
            require(1 <= part <= min(maximum, COPY_PART_MAXIMUM),
                    'scoped-git-pseudonym-section')
            return self.work.copy_response(self.session, self.turn, part)
        if name == READ_RESULT:
            latest = self.edited
            if latest is None:
                # Only the common owner-review gate can authorize an initial read.
                # A read of that previous review is not an edit in this turn.
                latest = getattr(self.work, 'previous_result_sha256', None)
                require(latest is not None and latest == self.work.initial,
                        'scoped-git-pseudonym-result-early')
            require(args['sha256'] == latest, 'scoped-git-pseudonym-result-version')
            require(1 <= part <= COPY_PART_MAXIMUM, 'scoped-git-pseudonym-result-check')
            try:
                return self.work.read_result(self.session, self.turn, args['sha256'], latest, part,
                                             read=lambda: self.read_target(self.target_stamp)[0])
            except RecordError as error:
                if error.code != ERROR:
                    raise
                raise RecordError('scoped-git-pseudonym-result-check') from error

        self._authorize_edit()
        raw = self._edit_bytes(args['markdown'])
        prior, _ = self.read_target(self.target_stamp)
        current = _sha(prior)
        require(current == (self.edited or self.work.initial), 'scoped-git-pseudonym-target')
        require(segment or self.edited is None, 'scoped-git-pseudonym-overwrite')
        if 'before_sha256' in args:
            require(args['before_sha256'] == current, 'scoped-git-pseudonym-version')
        if segment:
            anchor = self._edit_bytes(args['old_text'])
            require(0 < len(anchor) <= EDIT_ANCHOR_BYTES, invalid)
            require(len(anchor) + len(raw) <= PSEUDONYM_EDIT_LIMIT, EDIT_SIZE_ERROR)
            raw = _anchored_replacement(prior, anchor, raw, limit=PSEUDONYM_RESULT_LIMIT,
                                        error='scoped-git-pseudonym-anchor', size_error=RESULT_SIZE_ERROR)
        else:
            require(bool(raw), invalid)
            require(len(raw) <= PSEUDONYM_EDIT_LIMIT, EDIT_SIZE_ERROR)
        try:
            self.work.check_text(raw.decode('utf-8'))
        except RecordError as error:
            if error.code != ERROR:
                raise
            raise RecordError('scoped-git-pseudonym-safety') from error
        require(raw != prior, 'scoped-git-pseudonym-unchanged')
        self._authorize_edit()
        self.files.replace(self.target, raw, prior, limit=PSEUDONYM_RESULT_LIMIT)
        written, stamp = self.read_target()
        require(written == raw, 'scoped-git-pseudonym-write')
        self.edited, self.target_stamp = _sha(written), stamp
        return {'status':'edited', 'copy_id':self.work.grant['copy_id'], 'after_sha256':self.edited}

    @staticmethod
    def _edit_bytes(value):
        require(type(value) is str, 'scoped-git-pseudonym-arguments')
        try:
            return value.encode('utf-8')
        except UnicodeEncodeError:
            raise RecordError('scoped-git-pseudonym-arguments') from None

    def _authorize_edit(self):
        try:
            self.work.authorize_edit(self.session, self.turn, self.target)
        except RecordError as error:
            if error.code != ERROR:
                raise
            raise RecordError('scoped-git-pseudonym-delivery') from error

    def response_sent(self,name,value):
        if name=='prepare_copy':
            if value['status']=='ready':
                self.work.delivered_to(self.session,self.turn)
            elif value['status']=='pending_review':
                self.pending_seen=True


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
