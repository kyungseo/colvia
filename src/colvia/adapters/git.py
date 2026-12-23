"""Read-only Git topology and index port with a caller-pinned executable.

No PATH fallback, fetch, index refresh, hook, checkout or Git metadata writes.
A future managed launcher resolves the qualified executable; this adapter never
starts an OS developer-tools installer to discover it.
"""
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
import hashlib,os,re,stat,sys

from ..platforms.owned_install_files import present
from ..binding import Membership,Topology
from ..codec import RecordError,require
from ..tree import logical_path
from ..platforms.posix import open_directory,stamp
from ..platforms.observation_port import location,file_stamp
from ..platforms.process import run


def read_file(path:Path,limit:int,*,missing=None):
    if sys.platform=='win32':
        from ..platforms.windows_observation import Observer
        try:return Observer().read_file(path,limit)
        except FileNotFoundError:
            if missing is not None:return missing
            raise
    try:parent=open_directory(path.parent)
    except FileNotFoundError:
        if missing is not None:return missing
        raise
    try:
        try:fd=os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=parent)
        except FileNotFoundError:
            if missing is not None:return missing
            raise
        try:
            before=os.fstat(fd)
            require(stat.S_ISREG(before.st_mode) and before.st_nlink==1 and before.st_size<=limit,'unsafe-metadata-file')
            data=bytearray()
            while raw:=os.read(fd,min(65536,limit+1-len(data))):
                data.extend(raw);require(len(data)<=limit,'metadata-file-limit')
            require(stamp('',before)==stamp('',os.fstat(fd)) and
                    stamp('',before)==stamp('',os.stat(path.name,dir_fd=parent,follow_symlinks=False)),
                    'metadata-file-changed')
            return bytes(data)
        finally:os.close(fd)
    finally:os.close(parent)


def _text(raw):
    try:text=raw.decode('utf-8')
    except UnicodeError:raise RecordError('git-path-encoding-unavailable') from None
    require('\x00' not in text and '\n' not in text and '\r' not in text,'git-path-encoding-unavailable')
    return text


def _absolute(base,raw):
    path=Path(_text(raw))
    return Path(os.path.normpath(str(path if path.is_absolute() else base/path)))


@dataclass(frozen=True)
class IndexEntry:
    native_path:str
    path:str
    mode:str
    oid:str


def inspect_executable(executable):
    """Read the selected executable without launching it."""
    if sys.platform == 'win32':
        from ..platforms.windows_observation import Observer
        from ..storage.windows import local_path

        path = Path(local_path(executable))
        with Observer().opened_git_executable(path) as (observed, digest):
            canonical = Path(local_path(os.path.realpath(path, strict=True)))
            require(str(canonical).casefold() == str(path).casefold() and
                    file_stamp(canonical) == observed, 'git-executable-changed')
            return canonical, observed, digest

    path = Path(executable)
    require(path.is_absolute(), 'qualified-git-required')
    before = file_stamp(path)
    raw = read_file(path, 128 * 1024 * 1024)
    require(file_stamp(path) == before, 'git-executable-changed')
    require(bool(before.mode & 0o111), 'git-not-executable')
    return path, before, hashlib.sha256(raw).hexdigest()


class AttributeSyntaxWarning(RecordError):
    """Git returned an effective policy, skipping only malformed rules."""


def _only_attribute_syntax(data):
    # Match the entire C-locale diagnostic stream, never individual substrings.
    # In particular, an accompanying I/O warning invalidates the observation.
    if not data or not data.endswith(b'\n'):
        return False
    lines = iter(data.splitlines())
    for line in lines:
        if line == b'warning: Negative patterns are ignored in git attributes':
            if next(lines,None) != rb"Use '\!' for literal leading exclamation.":
                return False
        elif not re.fullmatch(
                rb'(?:[^ \t\r\n]* is not a valid attribute name|\[attr\][^\r\n]+ not allowed): [^\r\n]+:[0-9]+',
                line):
            return False
    return True


class HeadUnavailable(RecordError):
    """Only errors reading HEAD are candidates for the first-commit hint."""


class Git:
    def __init__(self,executable:Path,*,environment=None,expected_sha256=None,expected_stamp=None):
        self.executable, self.stamp, self.sha256 = inspect_executable(executable)
        require(expected_sha256 is None or self.sha256 == expected_sha256, 'managed-git-changed')
        require(expected_stamp is None or self.stamp == expected_stamp, 'git-registration-review-changed')
        self.env={k:v for k,v in (os.environ if environment is None else environment).items() if not k.upper().startswith('GIT_')}
        self.env.update(GIT_OPTIONAL_LOCKS='0',GIT_NO_LAZY_FETCH='1',GIT_TERMINAL_PROMPT='0',GIT_PAGER='cat',LC_ALL='C')
        # A fixture may explicitly remove only user/system configuration, never
        # inject a foreign worktree/index/alternate object store through GIT_*.
        if environment is not None and environment.get('GIT_CONFIG_NOSYSTEM')=='1':
            self.env.update(GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull,GIT_CONFIG_SYSTEM=os.devnull)
        result=self._run(self.executable.parent,('--version',),limit=4096)
        self.version=_text(result.stdout.removesuffix(b'\n').removesuffix(b'\r'))
        require(self.version.startswith('git version '),'git-version-unavailable')

    @property
    def identity(self):return self.version+' sha256:'+self.sha256

    @contextmanager
    def guard_executable(self):
        guard = nullcontext()
        if sys.platform == 'win32':
            from ..platforms.windows_observation import Observer

            # Hold the selected name and ancestor handles through child execution.
            # Other hard-link names may change while this handle is held.
            guard = Observer().opened_git_executable(self.executable)
        with guard as observed:
            if observed is not None:
                require(observed == (self.stamp, self.sha256), 'git-executable-changed')
            require(file_stamp(self.executable) == self.stamp, 'git-executable-changed')
            yield
            require(file_stamp(self.executable) == self.stamp, 'git-executable-changed')

    def _run(self,root,args,*,allowed=(0,),input_bytes=b'',limit=64*1024*1024,isolate_attributes=False,
             ordinary_attributes=False):
        environment = dict(self.env,GIT_ATTR_NOSYSTEM='1') if isolate_attributes else self.env
        options = {}
        if sys.platform == 'darwin':
            from ..platforms.darwin_git_progress import observes_objects
            if observes_objects(args):
                options = {'seconds':30, 'git_progress':True}
        with self.guard_executable():
            result=run([str(self.executable),'--no-optional-locks','-c','core.fsmonitor=false',
                        '-c','core.untrackedCache=false','-C',str(root),*args],cwd=root,env=environment,
                       input_bytes=input_bytes,output_limit=limit,**options)
        require(result.code in allowed,'git-observation-unavailable')
        # Git can return a partial policy with exit 0 (or 1 for check-ignore).
        # Skip only our global options, never search user path arguments.
        i = 0
        while i < len(args) and args[i] in ('-c','--literal-pathspecs'):
            i += 2 if args[i] == '-c' else 1
        if i < len(args) and args[i] in ('check-attr','check-ignore') and result.stderr:
            if args[i] != 'check-attr' or result.code != 0 or not _only_attribute_syntax(result.stderr):
                raise RecordError('git-attributes-unavailable')
            if not ordinary_attributes:
                raise AttributeSyntaxWarning('git-attributes-unavailable')
        return result

    def topology(self,target:Path):
        return self._topology(target, with_exclude=False)[0]

    def _topology(self,target:Path,*,with_exclude):
        # Git publishes a worktree's registration and commondir in separate
        # steps. A partial read is never evidence. Re-run the full read-only
        # proof once, including every backlink and the final list comparison.
        try:
            return self._topology_once(target,with_exclude=with_exclude)
        except RecordError as exc:
            if exc.code not in ('git-topology-changed','foreign-worktree-common-dir'):
                raise
        # A single add can publish a pending HEAD, commondir and backlink in
        # different scheduler slices. Yield before the one full retry. Never
        # use incomplete evidence or extend a writer's approval on a timer.
        from time import sleep
        sleep(0.5)
        return self._topology_once(target,with_exclude=with_exclude)

    def _topology_once(self,target:Path,*,with_exclude):
        target=Path(target);location(target)
        args=('rev-parse','--path-format=absolute','--show-toplevel','--absolute-git-dir',
              '--git-common-dir','--show-superproject-working-tree')
        limit=131072
        if with_exclude:
            args+=('--git-path','info/exclude')
            limit+=32768
        result=self._run(target,args,limit=limit)
        raw=result.stdout
        exclude_raw=None
        if with_exclude:
            # The superproject line is optional. Remove the final --git-path
            # line first so a submodule still fails the original topology check.
            raw,separator,exclude_raw=raw.removesuffix(b'\n').rpartition(b'\n')
            diagnostics=len(result.stderr)
            if not separator or not exclude_raw or len(raw)+1+diagnostics>131072 or len(exclude_raw)+1+diagnostics>32768:
                # Preserve the old independent output/error budgets if the
                # combined result cannot be partitioned unambiguously.
                topology=self.topology(target)
                return topology,self._info_exclude_path(Path(topology.root.path))
        lines=raw.splitlines()
        require(len(lines)==3,'nested-submodule-project-not-supported')
        root,gitdir,common=(_absolute(target,p) for p in lines)
        exclude=_absolute(root,exclude_raw) if exclude_raw is not None else None
        rootloc,gitloc,commonloc=location(root),location(gitdir),location(common)
        raw=self._run(root,('worktree','list','--porcelain','-z'),limit=8*1024*1024).stdout
        groups=raw.split(b'\0\0');members=[]
        for group in groups:
            if not group:continue
            fields=group.split(b'\0');first=fields[0]
            require(first.startswith(b'worktree '),'invalid-worktree-list')
            # A lock reason is user text, not evidence of registration. Require
            # the member's ref and every structural check below, including the
            # second raw listing. An unborn branch can legitimately have a zero id.
            heads = [item[5:] for item in fields[1:] if item.startswith(b'HEAD ')]
            refs = [item for item in fields[1:] if item.startswith(b'branch ') or item == b'detached']
            require(len(heads) == len(refs) == 1 and len(heads[0]) in (40,64)
                    and all(c in b'0123456789abcdef' for c in heads[0])
                    and (refs[0] == b'detached' and heads[0].strip(b'0')
                         or refs[0].startswith(b'branch refs/heads/') and refs[0] != b'branch refs/heads/'),
                    'git-topology-changed')
            require(not any(f==b'bare' or f.startswith(b'prunable') for f in fields[1:]),'stale-or-bare-worktree')
            require(all(f.startswith((b'HEAD ',b'branch ',b'locked ')) or f in (b'detached',b'locked') for f in fields[1:]),
                    'unknown-worktree-field')
            member_root=_absolute(root,first[len(b'worktree '):])
            marker=member_root/'.git'
            try:
                memberloc=location(member_root)
                info=marker.lstat()
            except FileNotFoundError:
                if any(f == b'locked' or f.startswith(b'locked ') for f in fields[1:]):
                    raise RecordError('locked-worktree-missing') from None
                raise
            require(not stat.S_ISLNK(info.st_mode),'unsafe-git-marker')
            if stat.S_ISDIR(info.st_mode):member_git=marker
            else:
                data=read_file(marker,16384)
                require(data.startswith(b'gitdir: ') and data.endswith(b'\n') and data.count(b'\n')==1,'invalid-git-marker')
                member_git=_absolute(member_root,data[8:-1])
            member_gitloc=location(member_git)
            common_file=member_git/'commondir'
            data=read_file(common_file,16384,missing=b'')
            member_common=_absolute(member_git,data.rstrip(b'\n')) if data else member_git
            require(location(member_common)==commonloc,'foreign-worktree-common-dir')
            if data:
                backlink=read_file(member_git/'gitdir',16384)
                require(_absolute(member_git,backlink.rstrip(b'\n'))==marker,'worktree-backlink-mismatch')
            members.append(Membership(memberloc,member_gitloc))
            require(len(members)<=10000,'worktree-count-limit')
        require(raw==self._run(root,('worktree','list','--porcelain','-z'),limit=8*1024*1024).stdout,'git-topology-changed')
        return Topology('git',rootloc,commonloc,gitloc,tuple(members)),exclude

    def require_unborn(self, root, *, expected=None):
        """A failed HEAD read alone cannot establish an empty branch."""
        error = 'git-observation-unavailable'
        def branch():
            result = self._run(root, ('symbolic-ref','--no-recurse','-q','HEAD'), limit=32768)
            require(not result.stderr and result.stdout.endswith(b'\n'), error)
            ref = _text(result.stdout[:-1])
            require(ref.startswith('refs/heads/') and ref != 'refs/heads/', error)
            require(expected is None or ref == expected, error)
            return ref

        ref = branch()
        self._run(root, ('check-ref-format',ref), limit=32768)
        result = self._run(root, ('show-ref','--exists',ref), allowed=(2,129), limit=32768)
        require(not result.stdout, error)
        if result.code == 129:
            # Older Git uses loose/packed refs. A warning can mean a broken ref.
            common = Path(self.topology(root).common.path)
            require(not present(common/ref), error)
            listed = self._run(root, ('for-each-ref','--format=%(refname)',ref), limit=32768)
            require(not listed.stdout and not listed.stderr, error)
        require(branch() == ref, error)

    def review_ref(self, root):
        """Bind this worktree's ref, commit and staged entries, including unborn HEAD."""
        raw = self._run(root, ('worktree','list','--porcelain','-z'), limit=8*1024*1024).stdout
        local = location(root)
        matches = []
        for group in raw.split(b'\0\0'):
            if not group:
                continue
            first, *fields = group.split(b'\0')
            require(first.startswith(b'worktree '), 'invalid-worktree-list')
            if location(_absolute(root, first[9:])) == local:
                heads = [f for f in fields if f.startswith(b'HEAD ')]
                refs = [f for f in fields if f.startswith(b'branch ') or f == b'detached']
                require(len(heads) == len(refs) == 1, 'invalid-worktree-list')
                matches.append(heads[0] + b'\0' + refs[0])
        require(len(matches) == 1, 'invalid-worktree-list')
        head, ref = matches[0].split(b'\0',1)
        if head in (b'HEAD '+b'0'*40,b'HEAD '+b'0'*64):
            self.require_unborn(root, expected=_text(ref.removeprefix(b'branch ')))
        return matches[0]

    def review_basis(self, root):
        ref = self.review_ref(root)
        staged = self._run(root, ('ls-files','--stage','--full-name','-z')).stdout
        return hashlib.sha256(ref + b'\0' + staged).hexdigest()

    def index(self,root:Path):
        raw=self._run(root,('ls-files','--stage','--full-name','-z')).stdout
        values={};aliases=set()
        for line in raw.split(b'\0'):
            if not line:continue
            parts=line.split(b'\t',1);require(len(parts)==2,'invalid-index-record')
            header=parts[0].split(b' ');require(len(header)==3,'invalid-index-record')
            mode,oid,stage=(_text(p) for p in header)
            require(stage=='0','unmerged-index')
            require(mode in ('100644','100755','120000','160000') and len(oid) in (40,64) and
                    all(c in '0123456789abcdef' for c in oid),'unsupported-index-entry')
            native=_text(parts[1]);path=logical_path(native)
            require(path.casefold() not in aliases,'index-path-collision')
            aliases.add(path.casefold());values[path]=IndexEntry(native,path,mode,oid)
            require(len(values)<=1_000_000,'index-entry-limit')
        return values

    def _global_ignore_path(self,root,*,has_configured_excludes=True):
        def line(raw):
            require(raw.endswith(b'\0'),'git-path-encoding-unavailable')
            return raw[:-1]
        def variable(name):
            values={v for k,v in self.env.items()
                    if (k.upper() if sys.platform=='win32' else k)==name}
            require(len(values)<=1,'git-global-ignore-location-unavailable')
            return next(iter(values),'')
        if has_configured_excludes:
            # Git owns interpretation of every configured path, including ones
            # using expanding syntax that depends on the pinned Git build.
            configured=self._run(root,('config','-z','--path','--get','core.excludesfile'),allowed=(0,1),limit=32768)
            if configured.code==0:
                return _absolute(root,line(configured.stdout))
        home,xdg=variable('HOME'),variable('XDG_CONFIG_HOME')
        if sys.platform=='win32' and not home and not xdg:
            # Git for Windows resolves its own home when the parent has no HOME.
            # Query the pinned Git with the same environment; do not inject one.
            expanded=self._run(root,('config','-z','--path','--default','~/.config/git/ignore',
                                    '--get','core.excludesfile'),limit=32768)
            path=Path(_text(line(expanded.stdout)))
            require(path.is_absolute(),'git-global-ignore-location-unavailable')
            return path
        base=xdg or str(Path(home)/'.config')
        require(Path(base).is_absolute(),'git-global-ignore-location-unavailable')
        return Path(base)/'git/ignore'

    def _info_exclude_path(self,root):
        info=self._run(root,('rev-parse','--path-format=absolute','--git-path','info/exclude'),limit=32768)
        return _absolute(root,info.stdout.rstrip(b'\n'))

    def policy(self,topology,inventory,*,info_path=None,checkout_eol=False):
        from ..observation import Policy,PolicySource
        root=Path(topology.root.path)
        pattern=r'^(core\.(ignorecase|precomposeunicode|filemode|symlinks|excludesfile|sparsecheckout|sparsecheckoutcone)|extensions\.(worktreeconfig|partialclone))$'
        if checkout_eol:
            pattern = pattern[:-2] + r'|core\.(autocrlf|eol|safecrlf|attributesfile))$'
        result=self._run(root,('config','--null','--show-origin','--get-regexp',pattern),allowed=(0,1),limit=1024*1024)
        fields=result.stdout.split(b'\0');require(fields[-1]==b'','invalid-git-config')
        fields=fields[:-1];require(len(fields)%2==0,'invalid-git-config')
        config=[]
        has_configured_excludes=False
        for n in range(0,len(fields),2):
            keyvalue=fields[n+1].split(b'\n',1);require(len(keyvalue)==2,'invalid-git-config')
            origin,key,value=_text(fields[n]),_text(keyvalue[0]),_text(keyvalue[1])
            # Git renders the same common config relatively in the primary checkout
            # and absolutely in a linked worktree. Preserve the exact resolved
            # origin and value; never drop origin or merge different overrides.
            if origin.startswith('file:'):origin='file:'+str(_absolute(root,origin[5:].encode('utf-8')))
            config.append((origin+' '+key,value))
            if key=='core.excludesfile':
                has_configured_excludes=True
            if key in ('core.sparsecheckout','core.sparsecheckoutcone'):
                require(value.lower() in ('false','no','off','0'),'sparse-worktree-not-supported')
            if key=='extensions.partialclone':raise RecordError('partial-clone-not-supported')
        config.extend((('forced:core.fsmonitor','false'),('forced:core.untrackedcache','false')))
        global_path=self._global_ignore_path(root,has_configured_excludes=has_configured_excludes)
        if info_path is None:
            info_path=self._info_exclude_path(root)
        sources=[PolicySource('global:'+str(global_path),read_file(global_path,4*1024*1024,missing=b'')),
                 PolicySource('git:info/exclude',read_file(info_path,4*1024*1024,missing=b''))]
        paths=sorted((s.native_path for s in inventory if Path(s.native_path).name=='.gitignore'),
                     key=lambda p:(p.count('/'),p.encode('utf-8')))
        for native in paths:
            sources.append(PolicySource('workspace:'+logical_path(native),read_file(root/native,4*1024*1024)))
        return Policy(tuple(sources),tuple(config),self.identity)

    def tracked_for_creation(self, root):
        """Include staged deletions which vanished from the index but still exist in HEAD."""
        paths = set(self.index(root))
        head = self._run(root, ('rev-parse','--verify','--quiet','HEAD^{tree}'), allowed=(0,1))
        if head.code == 0:
            tree = _text(head.stdout.strip())
            require(len(tree) in (40,64) and all(c in '0123456789abcdef' for c in tree), 'invalid-git-tree')
            files = self._run(root, ('ls-tree','-rz','--name-only',tree)).stdout
            paths.update(logical_path(_text(raw)) for raw in files.split(b'\0') if raw)
        else:
            require(not head.stdout and not head.stderr, 'git-observation-unavailable')
            self.require_unborn(root)
        return paths

    def ignored(self,root:Path,native_paths):
        result=set();batch=[];size=0
        def flush():
            if not batch:return
            output=self._run(root,('check-ignore','--no-index','-z','--stdin'),allowed=(0,1),
                             input_bytes=b'\0'.join(batch)+b'\0').stdout
            for raw in output.split(b'\0'):
                if raw:result.add(logical_path(_text(raw)))
        for path in native_paths:
            raw=path.encode('utf-8');require(b'\0' not in raw,'invalid-path')
            if size+len(raw)>65536:flush();batch=[];size=0
            batch.append(raw);size+=len(raw)+1
        flush();return frozenset(result)


PENDING_OPERATIONS = ('MERGE_HEAD','CHERRY_PICK_HEAD','REVERT_HEAD','REBASE_HEAD',
                      'BISECT_LOG','rebase-apply','rebase-merge','sequencer')


def _matches_kind(path, test):
    try:
        return test(path.stat().st_mode)
    except FileNotFoundError:
        return False


def needs_git(target: Path) -> bool:
    """Route by the same markers as discovery. This is never a topology proof."""
    target=Path(target);location(target)
    for parent in (target,*target.parents):
        marker=parent/'.git'
        if present(marker):
            return True
        if (_matches_kind(parent/'HEAD',stat.S_ISREG) and _matches_kind(parent/'objects',stat.S_ISDIR)
                and _matches_kind(parent/'refs',stat.S_ISDIR)):
            raise RecordError('bare-or-ambiguous-git-root')
    return False


def discover(target:Path,git:Git|None,*,with_exclude=False):
    """Plain folders need no Git executable. Ambiguous markers never become plain."""
    target=Path(target)
    if needs_git(target):
        require(git is not None,'git-prerequisite-required')
        if with_exclude:return git._topology(target,with_exclude=True)
        return git.topology(target)
    topology=Topology('plain',location(target))
    return (topology,None) if with_exclude else topology
