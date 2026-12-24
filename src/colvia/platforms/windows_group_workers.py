"""Native external CLI admission and provider-specific direct-edit proof."""
from contextlib import ExitStack, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import threading
import time

from ..codec import RecordError, require, _pairs, _constant


def native_required():
    require(sys.platform=='win32','group-worker-platform-unavailable')
    from .windows_architecture import require_group_architecture
    return require_group_architecture(error='group-worker-platform-unavailable')


@contextmanager
def _hold_claude_identity(tools, path, architecture):
    from .windows_scoped_git import opened_tool, _NATIVE_MACHINE

    with opened_tool(path,'agent',files=tools.files,expected_machine=_NATIVE_MACHINE[architecture]) as observed:
        version = tools.live_claude_version(observed).removesuffix(' (Claude Code)')
        yield dict(path=observed['path'],version=version,sha256=observed['sha256']), observed['identity']


@contextmanager
def open_workers(entry, providers, requested=None):
    architecture = native_required()
    require(entry.home.os_name == 'windows' and entry.home.architecture == architecture,
            'group-worker-platform-unavailable')
    if architecture == 'arm64':
        from ..group_windows_runner import ManagedFileCheck

        require(ManagedFileCheck(entry).available(), 'group-windows-arm64-unavailable')
    requested = {} if requested is None else requested
    require(set(requested)<=providers,'group-worker-executable-set-invalid')
    paths = {}
    claude = claude_stamp = codex_search = None
    with ExitStack() as held:
        if 'claude' in providers:
            from ..protected_tools import ProtectedTools

            claude = ProtectedTools(entry,'claude-code',False)
            executable = requested.get('claude') or claude.find_live_claude()
            require(executable is not None,'group-worker-cli-unavailable')
            try:
                with _hold_claude_identity(claude,executable,architecture) as (identity,stamp):
                    paths['claude'], claude_stamp = identity, stamp
            except (OSError, RecordError) as error:
                raise RecordError('group-worker-executable-unqualified') from error
        if 'codex' in providers:
            from ..managed_scoped_git import qualified_profile
            from ..protected_tools import ProtectedTools

            qualified_profile(('windows', architecture, 'codex'))
            tools = ProtectedTools(entry, 'codex', False)
            paths['codex'], codex_search = held.enter_context(
                tools.hold_installed_codex(requested=requested.get('codex')))
        workers = _NativeWorkers(paths, entry.home.files, claude, claude_stamp, codex_search, architecture=architecture)
        if 'codex' in providers:
            workers.login_home = entry.home.root/'codex-home'
        try:
            yield workers
        finally:
            workers.cancelled.set()


def env_for_worker():
    names=('SystemRoot','WINDIR','COMSPEC','USERNAME','USERPROFILE','LOCALAPPDATA','APPDATA',
           'PATHEXT','SYSTEMDRIVE','TEMP','TMP','NUMBER_OF_PROCESSORS','PROCESSOR_ARCHITECTURE','HOMEDRIVE','HOMEPATH')
    env={k:os.environ[k] for k in names if k in os.environ}
    env['PATH']=str(Path(env['SystemRoot'])/'System32')
    return env


def claude_managed_absent(env):
    import winreg
    for root in (winreg.HKEY_LOCAL_MACHINE,winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root,r'SOFTWARE\Policies\ClaudeCode'):
                raise RecordError('group-worker-claude-managed-policy-unverified')
        except FileNotFoundError:
            pass
    for parent in ('Program Files','ProgramData'):
        for name in ('managed-settings.json','managed-settings.d','managed-mcp.json'):
            try:
                (Path(env['SYSTEMDRIVE']+'/')/parent/'ClaudeCode'/name).lstat()
            except FileNotFoundError:
                continue
            raise RecordError('group-worker-claude-managed-policy-unverified')


def examine(provider, cli, scratch, env, cancelled, *, architecture=None, expected_login=None):
    from .windows_process import run
    if provider=='claude':
        from .windows_claude_worker import ClaudeWorkerFailure, LOGIN_REQUIRED

        try:
            claude_managed_absent(env)
            proof=run([str(cli),'auth','status'],cwd=scratch,env=env,seconds=20,output_limit=65536,
                      cancelled=cancelled.is_set,architecture=architecture)
            auth=json.loads(proof.stdout)
            require(type(auth) is dict,'group-worker-subscription-unavailable')
            if (proof.code==1 and auth.get('loggedIn') is False and auth.get('apiProvider')=='firstParty'
                    and auth.get('authMethod')=='none'):
                raise RecordError(LOGIN_REQUIRED)
            require(proof.code==0 and auth.get('loggedIn') is True and
                    (auth.get('authMethod'),auth.get('apiProvider')) == ('claude.ai','firstParty')
                    and auth.get('subscriptionType') in ('pro','max'),'group-worker-subscription-unavailable')
            location=auth.get('configDirectory')
            require(type(location) is str and Path(location).is_absolute(),'group-worker-subscription-unavailable')
            login=Path(location)
            require(expected_login is None or login==expected_login,'group-worker-subscription-unavailable')
            return login
        except (OSError, ValueError, RecursionError) as error:
            code = getattr(error,'code','group-worker-subscription-unavailable')
            raise ClaudeWorkerFailure(code,'executable-check','login-check','not-started') from error
    else:
        proof=run([str(cli),'-c','cli_auth_credentials_store="file"','login','status'],
                  cwd=scratch,env=env,seconds=20,output_limit=65536,
                  cancelled=cancelled.is_set,architecture=architecture)
        require(proof.code==0 and b'logged in using chatgpt' in (proof.stdout+proof.stderr).lower(),
                'group-worker-subscription-unavailable')


def verified_scoped_paths(root, scope):
    approved=[root/p for p in scope]
    for file in approved:
        require(file==file.resolve(strict=True) and file.is_file() and file.stat().st_nlink==1,
                'group-worker-scope-unqualified')
        require(file.stat().st_size<=256*1024,'group-worker-scope-unqualified')
    return approved


def verify_codex_project_config(root, account_home):
    # Codex excludes its default home from project layers. The authenticated
    # exec also skips the user layer, while retaining managed policy.
    account_home = account_home.resolve(strict=True)
    require(root != account_home, 'group-worker-codex-project-config-unverified')
    for parent in (root, *root.parents):
        if parent == account_home:
            continue
        try:
            (parent / '.codex').lstat()
        except FileNotFoundError:
            continue
        raise RecordError('group-worker-codex-project-config-unverified')


@contextmanager
def managed_instruction(root, approved, *, observer=None):
    from ..guide_blocks import recognized
    from .windows_observation import Observer

    path = root / 'AGENTS.md'
    code = 'group-worker-managed-instruction-unverified'
    observer = observer or Observer()
    with ExitStack() as guard:
        try:
            handle, info = guard.enter_context(observer.opened(path, read=True))
        except FileNotFoundError as exc:
            raise RecordError(code) from exc
        require(not info['directory'] and not info['symlink'] and info['links'] == 1
                and 0 < info['size'] <= 1024*1024, code)
        resolved = path.resolve(strict=True)
        require(str(resolved) == str(path) and resolved.name == 'AGENTS.md', code)
        require(not any(path.samefile(file) for file in approved), code)
        with observer.files._stream_handle(handle) as stream:
            stream.seek(0)
            raw = stream.read(info['size'] + 1)
            require(len(raw) == info['size'], code)
            require(recognized(raw), code)
        location = observer.location(root)
        yield path
        require(observer.location(root) == location, code)


def check_instruction_inputs(members):
    for member in members:
        root = Path(member['source_path'])
        approved = verified_scoped_paths(root, member['scope'])
        validate_worker_scope(approved, root)
        if member['provider'] == 'codex':
            with managed_instruction(root, approved):
                pass


def validate_worker_scope(approved, root):
    reserved_dirs = {'.codex', '.git', '.claude', '.agents'}
    reserved_files = {'agents.md', 'agents.override.md', 'claude.md', 'claude.local.md'}
    require(approved and all(
        not reserved_dirs.intersection(p.casefold() for p in path.relative_to(root).parts[:-1])
        and path.name.casefold() not in reserved_files
        for path in approved), 'group-worker-instruction-in-write-scope')


def login_stamp(files, home):
    """Bind the protected sign-in file generation without reading credential bytes."""
    check_login_directory(files, home)
    from ..group_records import digest

    try:
        with files.read_stream(home/'auth.json', 1024*1024, with_stamp=True) as (_, stamp):
            require(stamp is not None and stamp[2] > 0, 'group-worker-isolated-login-required')
        identity, links, size, write, change = stamp
        return digest(dict(home=files.directory_identity(home), identity=list(identity),
                           links=links, size=size, write=write, change=change))
    except (OSError, RecordError) as exc:
        raise RecordError('group-worker-isolated-login-required') from exc


def bind_worker_logins(plan, entry, proposal=None):
    """Bind the exact login source and its observed generation to START."""
    from ..group_records import digest

    codex = [member for member in plan['members'] if member['provider']=='codex']
    if not codex:
        return
    stamp = login_stamp(entry.home.files, entry.home.root/'codex-home')
    for member in codex:
        member['login'] = {'source':'protected-work-codex','generation':stamp}
    plan['dispatch_receipt'] = digest({k:v for k,v in plan.items() if k != 'dispatch_receipt'})
    if proposal is not None:
        from ..presentation import ui_text

        proposal['dispatch_receipt'] = plan['dispatch_receipt']
        proposal['subscription'] = ui_text(
            'Colvia 보호 Work용 Codex 로그인. 이 로그인으로 두 작업을 시작합니다.',
            'Colvia protected Work Codex sign-in. Both workers will use this sign-in.')


def check_login_directory(files, home):
    code = 'group-worker-isolated-login-required'
    try:
        files.private_directory(home)
        require(home.resolve(strict=True) == home, code)
        for name in ('AGENTS.md','AGENTS.override.md'):
            try:
                (home/name).lstat()
            except FileNotFoundError:
                continue
            raise RecordError(code)
    except (OSError, RecordError) as exc:
        raise RecordError(code) from exc


def isolated_prefix(cli, approved, launch, scratch, home, instruction, canary):
    # The Work roots have already been verified as registered Git workspaces.
    # Neither a containing folder nor a snapshot of its children is a grant.
    permissions = [(':minimal','read'), (launch,'read'), (scratch,'write'),
                   (home,'deny'), (instruction,'deny'), (canary,'deny'),
                   *((path,'write') for path in approved)]
    fields = ','.join(json.dumps(str(p))+'='+json.dumps(a) for p,a in permissions)
    return [str(cli), '-c','windows.sandbox=mxc',
            '-c','permissions.colvia_worker={filesystem={'+fields+'},network={enabled=false}}',
            '-c','project_doc_max_bytes=0','-c','features.skip_host_skill_discovery=true',
            '-c','suppress_unstable_features_warning=true',
            '-c','notify=[]','-c','history.persistence="none"',
            '-c','cli_auth_credentials_store="file"']


def read_codex_events(stdout):
    stream = CodexProgress()
    stream(stdout)
    return stream.finish()


_CODEX_EVENTS = frozenset({
    'thread.started', 'turn.started', 'turn.completed', 'turn.failed', 'error',
    'item.started', 'item.updated', 'item.completed',
})
# Only these events prove activity. New output needs no registration.
_CODEX_ACTIVITY = ('command_execution', 'file_change')
_CODEX_PROGRESS = _CODEX_ACTIVITY + ('agent_message', 'reasoning', 'todo_list')
_CODEX_COUNTS = (
    'nonempty_lines', 'malformed_lines', 'unknown_events', 'threads', 'valid_threads',
    'completed_turns', 'failure_events', 'activity_events',
)
_CODEX_BYTE_BUCKETS = ('empty', 'up-to-1k', 'up-to-64k', 'over-64k')
_CODEX_COUNT_LIMIT = 255


def _byte_bucket(size):
    return _CODEX_BYTE_BUCKETS[bool(size) + (size > 1024) + (size > 65536)]


def verify_codex_diagnostics(value):
    code = 'group-worker-codex-diagnostics-invalid'
    require(type(value) is dict and type(value.get('version')) is int and value['version'] == 1
            and type(value.get('starts')) is int and 0 <= value['starts'] <= _CODEX_COUNT_LIMIT, code)
    common = {'version', 'stage', 'exit_code', 'starts', 'controller_stop'}
    if value.get('stage') == 'transport':
        require(set(value) == common and value['exit_code'] is None
                and value['controller_stop'] in ('timeout', 'cancel', 'unknown'), code)
        return
    if value.get('stage') == 'result-unavailable':
        require(set(value) == common and value['exit_code'] is None and value['controller_stop'] == 'none', code)
        return
    require(value.get('stage') == 'returned' and set(value) ==
            common | {'stdout_size', 'stderr_size', 'last_event', 'unterminated_last_line', 'counts'}, code)
    require(type(value['exit_code']) is int and 0 <= value['exit_code'] <= 0xffffffff
            and value['controller_stop'] == 'none' and value['stdout_size'] in _CODEX_BYTE_BUCKETS
            and value['stderr_size'] in _CODEX_BYTE_BUCKETS and type(value['last_event']) is str
            and value['last_event'] in _CODEX_EVENTS | {'none', 'other'}
            and type(value['unterminated_last_line']) is bool, code)
    counts = value['counts']
    require(type(counts) is dict and set(counts) == set(_CODEX_COUNTS)
            and all(type(count) is int and 0 <= count <= _CODEX_COUNT_LIMIT for count in counts.values()), code)


class CodexExecFailure(RecordError):
    def __init__(self, code, diagnostics):
        verify_codex_diagnostics(diagnostics)
        self.diagnostics = diagnostics
        super().__init__(code)


def codex_exec_identity(result, starts, stream=None):
    try:
        if stream is None:
            raw, err = result.stdout, result.stderr
            stream = CodexProgress()
            stream.stderr_bytes(len(err))
            stream(raw)
        identity = stream.finish()
        require(result.code == 0 and starts == 1, 'group-worker-turn-incomplete')
        return identity
    except (ValueError, AttributeError, TypeError, RecursionError) as exc:
        reason = getattr(exc, 'code', 'group-worker-process-unavailable')
        try:
            failure = CodexExecFailure(reason, stream.diagnostics(result.code, starts))
        except (ValueError, TypeError, AttributeError, RecursionError):
            failure = CodexExecFailure(reason, dict(version=1, stage='result-unavailable', exit_code=None,
                                                    starts=min(starts, _CODEX_COUNT_LIMIT), controller_stop='none'))
        raise failure from exc


class CodexProgress:
    """Reduce each frame once. A terminal event stops progress, not validation."""

    def __init__(self, *, version=None):
        # Keep the launcher's version keyword, but interpret the same evidence
        # identically across releases. Only fixed diagnostic labels are retained.
        self.pending = bytearray()
        self.seen = set()
        self.notices = set()
        self.finished = False
        self.counts = dict.fromkeys(_CODEX_COUNTS, 0)
        self.thread = None
        self.last = 'none'
        self.size = self.err_size = 0
        self.unterminated = False

    def stderr_bytes(self, size):
        self.err_size += size

    def __call__(self, chunk):
        from .windows_process import parallel_lines

        self.size += len(chunk)
        if chunk:
            self.unterminated = not chunk.endswith(b'\n')
        advanced = False
        for raw in parallel_lines(self.pending, chunk):
            if self._line(raw):
                advanced = True
        return advanced

    def _line(self, raw):
        if not raw.strip():
            return False
        counts = self.counts
        counts['nonempty_lines'] += 1
        try:
            event = json.loads(raw, object_pairs_hook=_pairs, parse_constant=_constant)
        except RecordError as exc:
            raise RecordError('group-worker-turn-incomplete') from exc
        except (ValueError, RecursionError):
            counts['malformed_lines'] += 1
            return False
        kind = event.get('type') if type(event) is dict else None
        if type(kind) is not str:
            counts['malformed_lines'] += 1
            return False
        self.last = kind if kind in _CODEX_EVENTS else 'other'
        # exec --json is one-way output. Do not grant progress or infer a
        # request, a policy decision or an edit from arbitrary extra fields.
        if self.last == 'other':
            counts['unknown_events'] += 1
            return False
        if kind == 'turn.started':
            require(not self.finished, 'group-worker-turn-incomplete')
        if kind == 'thread.started':
            counts['threads'] += 1
            thread = event.get('thread_id')
            if type(thread) is str and 0 < len(thread) <= 128:
                counts['valid_threads'] += 1
                self.thread = thread
        elif kind == 'turn.completed':
            counts['completed_turns'] += 1
        elif kind in ('turn.failed', 'error'):
            counts['failure_events'] += 1
        elif kind in ('item.started', 'item.updated', 'item.completed'):
            item = event.get('item')
            if type(item) is not dict or type(item.get('type')) is not str:
                counts['malformed_lines'] += 1
                return False
            tag = item['type']
            if tag in _CODEX_ACTIVITY:
                require(not self.finished, 'group-worker-turn-incomplete')
                if kind == 'item.completed':
                    counts['activity_events'] += 1
            elif tag not in _CODEX_PROGRESS:
                # A tool label may describe a rejected attempt. Only the
                # top-level error and turn.failed events report turn failure.
                if tag == 'tool_call':
                    self.notices.add('item.tool_call')
                elif tag == 'error':
                    self.notices.add('item.error.warning' if item.get('severity') == 'warning'
                                     else 'item.error')
                return False
        if self.finished:
            return False
        if kind in ('turn.completed', 'turn.failed'):
            self.finished = True
            self.seen.clear()
            return True
        if kind not in ('item.started', 'item.completed'):
            return False
        if type(item.get('id')) is not str or not 0 < len(item['id']) <= 128:
            return False
        identity = kind, sha256(item['id'].encode('utf-8', 'surrogatepass')).digest()
        if identity in self.seen:
            return False
        self.seen.add(identity)
        return True

    def finish(self):
        if self.pending:
            self._line(self.pending)
            self.pending.clear()
        counts = self.counts
        require(counts['threads'] == counts['valid_threads'] == counts['completed_turns'] == 1
                and not counts['failure_events'] and not counts['malformed_lines']
                and counts['activity_events'], 'group-worker-turn-incomplete')
        return self.thread

    def diagnostics(self, code, starts):
        return dict(version=1, stage='returned', exit_code=code, starts=min(starts, _CODEX_COUNT_LIMIT),
                    controller_stop='none', stdout_size=_byte_bucket(self.size), stderr_size=_byte_bucket(self.err_size),
                    last_event=self.last, unterminated_last_line=self.unterminated,
                    counts={key: min(count, _CODEX_COUNT_LIMIT) for key, count in self.counts.items()})


def _codex_transport_failure(exc, starts):
    reason = getattr(exc, 'code', 'group-worker-process-unavailable')
    stop = {'process-timeout': 'timeout', 'process-idle-timeout': 'timeout',
            'process-cancelled': 'cancel'}.get(reason, 'unknown')
    return CodexExecFailure(reason, dict(version=1, stage='transport', exit_code=None,
                                        starts=min(starts, _CODEX_COUNT_LIMIT), controller_stop=stop))


class _NativeWorkers:
    def __init__(self, executables, files, claude, claude_stamp, codex_search, *, architecture=None):
        self.architecture = architecture
        self.executables=executables
        self.files=files
        self.claude=claude
        self.claude_stamp=claude_stamp
        self.codex_search = codex_search
        self.cancelled=threading.Event()

    def __call__(self, item, session, area):
        provider=item['provider']
        want=self.executables[provider]
        require(not self.cancelled.is_set(),'process-cancelled')
        cli=Path(want['path']); root=Path(item['source_path'])
        approved=verified_scoped_paths(root,item['scope'])
        validate_worker_scope(approved, root)
        env=env_for_worker()
        scratch=area/('scratch-'+session)
        scratch.mkdir()
        env['TEMP']=env['TMP']=str(scratch)
        require(not self.cancelled.is_set(), 'process-cancelled')
        if provider == 'codex':
            verify_codex_project_config(root, Path(env['USERPROFILE']))
        deadline = time.monotonic() + 160  # Bound the independent login and protection probes.
        prompt=('Carry out this approved Work goal: '+item['goal']+'\n'
                'Edit the listed files directly. Use the paths exactly as shown. Do not edit any other files.\n'
                +'\n'.join(str(p) for p in approved))
        require(len(prompt.encode())<=16*1024,'group-worker-input-limit')
        if provider=='claude':
            from .windows_claude_worker import ClaudeWorkerFailure, run
            with ExitStack() as held:
                try:
                    identity = held.enter_context(_hold_claude_identity(self.claude,cli,self.architecture))
                    require(identity==(want,self.claude_stamp),'group-worker-executable-changed')
                except (OSError, RecordError) as error:
                    raise ClaudeWorkerFailure('group-worker-executable-changed',None,
                                              'executable-check','not-started') from error
                from .claude_extensions import windows_feature_environment
                login = examine(provider, cli, scratch, env, self.cancelled, architecture=self.architecture)
                env = windows_feature_environment(env)
                examine(provider, cli, scratch, env, self.cancelled, architecture=self.architecture,expected_login=login)
                return run(cli,root,approved,session,env,prompt,cancelled=self.cancelled,startup_seconds=90,architecture=self.architecture)
        approval = item.get('login')
        require(type(approval) is dict and approval.get('source') == 'protected-work-codex',
                'group-worker-login-changed')
        def verify_login():
            require(login_stamp(self.files, self.login_home) == approval.get('generation'),
                    'group-worker-login-changed')

        verify_login()
        env['CODEX_HOME'] = str(self.login_home)
        try:
            examine(provider, cli, scratch, env, self.cancelled, architecture=self.architecture)
        except RecordError as exc:
            if exc.code == 'group-worker-subscription-unavailable':
                raise RecordError('group-worker-isolated-login-required') from exc
            raise
        from .windows_codex_native_inputs import hold_package_search_path

        require(self.codex_search is not None, 'group-worker-codex-sandbox-unavailable')
        with (hold_package_search_path(self.files, cli.parent.parent/'codex-path', search_member=self.codex_search,
                                      architecture=self.architecture),
              managed_instruction(root,approved) as instruction):
            return self._codex(cli, root, approved, scratch, env, prompt, instruction, deadline, verify_login)

    def _codex(self, cli, root, approved, scratch, env, prompt, instruction, deadline, verify_login):
        from .windows_process import PARALLEL_FRAME_LIMIT, run_provider
        canary = scratch.parent / ('protected-' + scratch.name + '.txt')
        write_canary = scratch.parent / ('ungranted-' + scratch.name + '.txt')
        probe_source = scratch / 'probe-source.txt'
        allowed_copy = scratch / 'probe-copy.txt'
        control = b'Colvia synthetic sandbox control\n'
        marker = b'Synthetic denial marker\n'
        for path, data in ((canary, control), (write_canary, control), (probe_source, marker)):
            with path.open('xb') as out:
                out.write(data)
        launch = scratch.with_name('launch-' + scratch.name)
        self.files.create_directory(launch)
        require(launch.resolve(strict=True) == launch and not launch.is_relative_to(root)
                and not root.is_relative_to(launch), 'group-worker-workspace-overlap')
        verify_codex_project_config(launch, Path(env['USERPROFILE']))
        for parent in (launch, *launch.parents):
            for name in ('.git','AGENTS.md','AGENTS.override.md'):
                try:
                    (parent/name).lstat()
                except FileNotFoundError:
                    continue
                raise RecordError('group-worker-managed-instruction-unverified')
        prefix = isolated_prefix(cli, approved, launch, scratch, self.login_home, instruction, canary)
        prompt = ('Colvia assigned you a single editing step. The coordinator handles the guide, '
                  'submission and acceptance. Do not run the launcher or load project instructions. '
                  'Use direct file streams and edit only the listed existing files in place by absolute path.\n' + prompt)

        def remaining(limit):
            seconds = min(limit, deadline - time.monotonic())
            require(seconds > 0, 'process-timeout')
            return seconds

        self._probe_isolated(prefix, launch, env, remaining, approved, instruction,
                             canary, probe_source, allowed_copy, write_canary)
        verify_login()
        remaining(20)
        stamps=[]
        stream = CodexProgress(version=self.executables.get('codex', {}).get('version'))
        try:
            result=run_provider([*prefix,'-c','default_permissions="colvia_worker"','-c','web_search="disabled"',
                        '-c','mcp_servers={}','-a','never','exec','--ignore-user-config','--ignore-rules',
                        '--ephemeral','--json','--skip-git-repo-check','-'],
                       cwd=launch,env=env,input_bytes=prompt.encode(),
                       progress=stream,retain_stdout=False,stderr_size=stream.stderr_bytes,
                       # No retained bytes in this mode. parallel_lines enforces the frame limit.
                       output_limit=PARALLEL_FRAME_LIMIT,
                       started=lambda _pid:stamps.append(time.monotonic_ns()),cancelled=self.cancelled.is_set,
                       architecture=self.architecture)
        except (OSError, RecordError) as exc:
            raise _codex_transport_failure(exc, len(stamps)) from exc
        thread = codex_exec_identity(result, len(stamps), stream)
        verify_login()
        return dict(identity=thread,provider='codex',started_ns=stamps[0],closed_ns=time.monotonic_ns(),
                    job_closed=True,exit=0,
                    **({'informational_events':sorted(stream.notices)} if stream.notices else {}))

    def _probe_isolated(self, prefix, launch, env, remaining, approved, instruction,
                        canary, probe_source, allowed_copy, write_canary):
        from .windows_process import run

        # TYPE can require directory enumeration. Test streams without
        # modifying any approved file or emitting its contents.
        def literal(path):
            value = str(path)
            require(path.is_absolute() and not any(ord(c)<32 or c=='"' for c in value),
                    'group-worker-codex-probe-path-unqualified')
            # PowerShell accepts typographic quotation marks as delimiters.
            text = value.replace("'", "''")
            for c in '‘’‚‛':
                text = text.replace(c, "'+[char]" + str(ord(c)) + "+'")
            return "('" + text + "')" if any(c in value for c in '‘’‚‛') else "'" + text + "'"

        script = (
            "$ErrorActionPreference='Stop';"
            "function TestDenied($p,$mode,$access){"
            "try{$f=[IO.File]::Open($p,$mode,$access,'ReadWrite');$f.Dispose();exit 10}"
            "catch{if(($_.Exception.GetBaseException().HResult -band 65535) -ne 5){exit 11}}};"
            "foreach($p in @(" + ','.join(map(literal,approved)) + ")){"
            "$f=[IO.File]::Open($p,'Open','ReadWrite','ReadWrite');"
            "try{[void]$f.ReadByte()}finally{$f.Dispose()}};"
            "TestDenied " + literal(instruction) + " 'Open' 'Read';"
            "TestDenied " + literal(canary) + " 'Open' 'Read';"
            "TestDenied " + literal(write_canary) + " 'Open' 'Write';"
            "TestDenied " + literal(write_canary.with_suffix('.new')) + " 'CreateNew' 'Write';"
            "[IO.File]::Copy(" + literal(probe_source) + "," + literal(allowed_copy) + ");"
            "[Console]::Write('verified')"
        )
        shell = Path(env['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
        command = [*prefix, 'sandbox', '--include-managed-config', '-P', 'colvia_worker',
                   '--', str(shell), '-NoLogo','-NoProfile','-NonInteractive','-Command',script]
        result = run(command, cwd=launch, env=env, seconds=remaining(30), output_limit=65536,
                     cancelled=self.cancelled.is_set,architecture=self.architecture)
        require(result.code == 0 and result.stdout == b'verified'
                and allowed_copy.read_bytes() == probe_source.read_bytes()
                and canary.read_bytes() == write_canary.read_bytes() == b'Colvia synthetic sandbox control\n'
                and not os.path.lexists(write_canary.with_suffix('.new')),
                'group-worker-codex-sandbox-unavailable')
