"""Local APFS file-effect port with exclusive moves and retained originals.

This port never accepts Work or decides authority. The caller must hold its lock,
reserve a durable effect, and validate whole-tree dependencies around each step.
Unknown outcomes preserve every remaining file. No cleanup or rollback API exists.
"""
from contextlib import contextmanager
import ctypes
import errno
import fcntl,hashlib,os,stat,sys
from pathlib import Path
from ..codec import RecordError,require
from ..storage.sqlite import _token
from ..tree import logical_path
from .posix import open_directory
from .exclusive import available,rename


from .darwin_location import checked_identity, filesystem


def effect_volume(volume):
    """Keep the decimal journal format. Bit 128 distinguishes UUIDs from dev_t."""
    from uuid import UUID
    from ..binding import DARWIN_VOLUME
    require(volume.startswith(DARWIN_VOLUME), 'effect-staging-volume-mismatch')
    number = UUID(volume[len(DARWIN_VOLUME):]).int
    require(number != 0, 'effect-staging-volume-mismatch')
    return str((1 << 128) | number)


def legacy_effect_volume(value):
    return value.isdecimal() and len(value) <= 20


def local_apfs(fd):
    require(sys.platform=='darwin' and available(),'effect-writer-unavailable')
    info=filesystem(fd)
    # MNT_LOCAL from the native SDK; do not infer local semantics from a path.
    require(info.fstype==b'apfs' and info.flags&0x1000,'effect-filesystem-unqualified')


def identity(info):
    require(info.st_ino>0 and hasattr(info,'st_birthtime'),'effect-native-identity-unavailable')
    birth=getattr(info,'st_birthtime_ns',round(info.st_birthtime*1_000_000_000))
    return dict(volume=str(info.st_dev),inode=str(info.st_ino),birth_ns=birth)


def _private(info):
    require(stat.S_ISDIR(info.st_mode) and info.st_uid==os.getuid() and info.st_mode&0o077==0,'unsafe-effect-staging-directory')


def _name(directory,logical,*,exact=False):
    found=None;aliases=set()
    with os.scandir(directory) as entries:
        for entry in entries:
            require(len(aliases)<1_000_000,'observation-entry-limit')
            value=logical_path(entry.name);alias=value.casefold()
            require(alias not in aliases,'path-collision');aliases.add(alias)
            if alias==logical.casefold():
                require(value==logical and (not exact or entry.name==logical),'worker-path-alias')
                found=entry.name
    require(not exact or found is not None or _stat(directory,logical) is None,'worker-path-alias')
    return logical if found is None else found


def _stat(directory,name):
    try:return os.stat(name,dir_fd=directory,follow_symlinks=False)
    except FileNotFoundError:return None


def _exact_path(fd, path):
    raw=fcntl.fcntl(fd,fcntl.F_GETPATH,bytes(1024)).split(b'\0',1)[0]
    require(os.fsdecode(raw)==os.fspath(path),'worker-path-alias')


def inspect(directory,name,path,*,physical=None):
    info=_stat(directory,name)
    if info is None:return None,None
    require(stat.S_ISREG(info.st_mode) and info.st_nlink==1,'effect-file-not-single-regular')
    fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=directory)
    try:
        if physical is not None:
            _exact_path(fd,physical)
        before=os.fstat(fd);native=identity(before)
        require(native==identity(info),'effect-file-changed')
        digest=hashlib.sha256();size=0
        while raw:=os.read(fd,1024*1024):digest.update(raw);size+=len(raw)
        after=os.fstat(fd);current=os.stat(name,dir_fd=directory,follow_symlinks=False)
        signature=lambda st:(identity(st),st.st_size,st.st_mtime_ns,st.st_ctime_ns,st.st_mode,st.st_nlink)
        require(signature(before)==signature(after)==signature(current) and size==before.st_size,'effect-file-changed')
        return dict(path=path,kind='regular',mode='100755' if before.st_mode&0o111 else '100644',size=size,sha256=digest.hexdigest()),native
    finally:os.close(fd)


def _flush(fd):
    os.fsync(fd)
    fcntl.fcntl(fd,51)  # F_FULLFSYNC: failure remains an uncertain effect.


class DarwinEffects:
    def __init__(self,root,authority,*,exact_names=False,grouped=False,legacy=False):
        self.root=Path(root);self.authority=Path(authority);self.locked=False
        self.exact_names=exact_names
        self.grouped=grouped
        with self._root() as fd,self._authority() as other:
            local_apfs(fd);local_apfs(other)
            require(os.fstat(fd).st_dev==os.fstat(other).st_dev,'effect-staging-volume-mismatch')
            self.device = os.fstat(fd).st_dev
            self.volume = str(self.device) if legacy else effect_volume(checked_identity(fd, os.fstat(fd))[0])
            if not legacy:
                require(self.volume == effect_volume(checked_identity(other, os.fstat(other))[0]), 'effect-staging-volume-mismatch')
            self.root_identity=self._pin(os.fstat(fd));self.authority_identity=self._pin(os.fstat(other))
            # Staging must not become part of the project's observed content tree.
            require(not self.authority.is_relative_to(self.root) and not self.root.is_relative_to(self.authority),'effect-staging-overlaps-workspace')

    def _pin(self, info):
        require(info.st_dev == self.device, 'effect-staging-volume-mismatch')
        return dict(identity(info), volume=self.volume)

    def _inspect(self, directory, name, path, **options):
        item, live = inspect(directory, name, path, **options)
        if live is None:
            return item, None
        require(live['volume'] == str(self.device), 'effect-staging-volume-mismatch')
        return item, dict(live, volume=self.volume)

    def _verify_root(self, fd, expected, error):
        info = os.fstat(fd)
        require(self._pin(info) == expected, error)
        if not legacy_effect_volume(self.volume):
            require(effect_volume(checked_identity(fd, info)[0]) == self.volume, error)

    @contextmanager
    def _root(self):
        fd=open_directory(self.root)
        try:
            if self.exact_names:
                _exact_path(fd,self.root)
            if hasattr(self,'root_identity'):self._verify_root(fd,self.root_identity,'effect-root-changed')
            yield fd
        finally:os.close(fd)

    @contextmanager
    def _authority(self):
        fd=open_directory(self.authority)
        try:
            _private(os.fstat(fd))
            if hasattr(self,'authority_identity'):self._verify_root(fd,self.authority_identity,'effect-authority-changed')
            yield fd
        finally:os.close(fd)

    def verify_roots(self):
        with self._root(), self._authority():
            pass

    @contextmanager
    def exclusion(self,*,create=True):
        require(not self.locked,'effect-lock-reentry')
        with self._authority() as directory:
            fd=os.open('effect.lock',os.O_RDWR|os.O_NOFOLLOW|(os.O_CREAT if create else 0),0o600,dir_fd=directory)
            acquired=False
            try:
                info=os.fstat(fd)
                require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_uid==os.getuid() and info.st_mode&0o077==0,'unsafe-effect-lock')
                try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);acquired=True
                except BlockingIOError:raise RecordError('effect-busy') from None
                require(identity(info)==identity(os.stat('effect.lock',dir_fd=directory,follow_symlinks=False)),'effect-lock-replaced')
                if create:os.fsync(directory)
                self.locked=True
                yield
            finally:
                self.locked=False
                if acquired:fcntl.flock(fd,fcntl.LOCK_UN)
                os.close(fd)

    @contextmanager
    def _stage(self,application,*,create=False,expected=None):
        _token(application)
        with self._authority() as root:
            if create:
                try:os.mkdir('effects',0o700,dir_fd=root);os.fsync(root)
                except FileExistsError:pass
            area=os.open('effects',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=root)
            try:
                _private(os.fstat(area))
                if create:
                    try:os.mkdir(application,0o700,dir_fd=area)
                    except FileExistsError:raise RecordError('effect-staging-already-exists') from None
                    os.fsync(area)
                directory=os.open(application,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=area)
                try:
                    _private(os.fstat(directory));current=self._pin(os.fstat(directory))
                    if expected is not None:require(current==expected,'effect-staging-replaced')
                    yield directory,current
                finally:os.close(directory)
            finally:os.close(area)

    @contextmanager
    def destination(self,path,ancestors,*,create=False,check_identity=True):
        require(logical_path(path)==path,'invalid-worker-path')
        with self._root() as root:
            directory=os.dup(root)
            try:
                parts=path.split('/');prefix=[]
                for part in parts[:-1]:
                    prefix.append(part);logical='/'.join(prefix);name=_name(directory,part,exact=self.exact_names);current=_stat(directory,name)
                    require(logical in ancestors,'unplanned-effect-ancestor')
                    expected=ancestors[logical]
                    if current is None:
                        if not create:yield None,None;return
                        require(expected is None,'effect-ancestor-missing')
                        os.mkdir(name,0o755,dir_fd=directory);os.fsync(directory)
                        current=os.stat(name,dir_fd=directory,follow_symlinks=False)
                    require(stat.S_ISDIR(current.st_mode),'unsafe-effect-ancestor')
                    if check_identity and expected is not None:require(self._pin(current)==expected,'effect-ancestor-changed')
                    child=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=directory)
                    os.close(directory);directory=child
                    if self.exact_names:
                        _exact_path(directory,self.root/logical)
                    require(identity(os.fstat(directory))==identity(current),'effect-ancestor-changed')
                yield directory,_name(directory,parts[-1],exact=self.exact_names)
            finally:os.close(directory)

    def _ancestors(self,changes):
        result={}
        with self._root() as root:
            for item in changes:
                directory=os.dup(root);prefix=[];missing=False
                try:
                    for part in item['path'].split('/')[:-1]:
                        prefix.append(part);logical='/'.join(prefix)
                        if missing:result[logical]=None;continue
                        name=_name(directory,part,exact=self.exact_names);info=_stat(directory,name)
                        if info is None:missing=True;result[logical]=None;continue
                        require(stat.S_ISDIR(info.st_mode),'unsafe-effect-ancestor')
                        result[logical]=self._pin(info)
                        child=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=directory)
                        os.close(directory);directory=child
                        if self.exact_names:
                            _exact_path(directory,self.root/logical)
                        require(self._pin(os.fstat(directory))==result[logical],'effect-ancestor-changed')
                finally:os.close(directory)
        return result

    def _inspect_target(self,directory,name,path):
        return self._inspect(directory,name,path,physical=self.root/path if self.exact_names else None)

    def inspect_target(self,path,ancestors):
        with self.destination(path,ancestors) as (directory,name):
            return self._inspect_target(directory,name,path) if directory is not None else (None,None)

    def check_add_parent(self, path, ancestors, group):
        """The staged file can preserve default creation only for this parent."""
        with self.destination(path,ancestors) as (directory,_):
            self._require_default_parent(directory,group)

    @staticmethod
    def _require_default_parent(directory,group):
        require(directory is not None and os.fstat(directory).st_gid==group,
                'scoped-git-macos-addition-permissions-unqualified')
        libc=ctypes.CDLL(None,use_errno=True)
        get=libc.acl_get_fd_np
        get.argtypes=(ctypes.c_int,ctypes.c_int)
        get.restype=ctypes.c_void_p
        release=libc.acl_free
        release.argtypes=(ctypes.c_void_p,)
        release.restype=ctypes.c_int
        acl=get(directory,0x100)  # ACL_TYPE_EXTENDED
        error=ctypes.get_errno()
        if acl:
            release(acl)
        require(not acl and error==errno.ENOENT,'scoped-git-macos-addition-permissions-unqualified')

    def create_approved_parents(self, manifest, verify):
        """Make approved parents before publishing any file. Never adopt a racing name."""
        require(self.locked and self.exact_names,'effect-lock-required')
        resolved = dict(manifest['ancestors'])
        needed = sorted((name for name,value in resolved.items() if value is None),
                        key=lambda name:(name.count('/'),name))
        with self._stage(manifest['application'],expected=manifest['stage']) as (stage,_):
            attempt = 'parents-creation-attempt'
            require(_stat(stage,attempt) is None,'scoped-git-parent-creation-unconfirmed')
            for index,path in enumerate(needed):
                verify()
                with self.destination(path,resolved) as (directory,name):
                    require(directory is not None and _stat(directory,name) is None,
                            'effect-destination-occupied')
                    staged_name = f'parent-{index:06d}'
                    os.mkdir(staged_name,0o777,dir_fd=stage)
                    created = os.open(staged_name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=stage)
                    try:
                        info = os.fstat(created)
                        self._require_default_parent(directory,info.st_gid)
                        self._require_default_parent(created,info.st_gid)
                        require(info.st_uid==os.getuid() and not info.st_mode&0o7000 and
                                info.st_flags==0 and not os.listdir(created),
                                'scoped-git-macos-addition-permissions-unqualified')
                        if index==0:
                            marker = os.open(attempt,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,
                                             0o600,dir_fd=stage)
                            try:
                                _flush(marker)
                            finally:
                                os.close(marker)
                            os.fsync(stage)
                        self._attached(path,resolved,directory)
                        rename(stage,staged_name,directory,name)
                        self._attached(path,resolved,directory)
                        _exact_path(created,self.root/path)
                        require(identity(os.fstat(created))==identity(os.stat(name,dir_fd=directory,follow_symlinks=False)),
                                'effect-ancestor-changed')
                        resolved[path] = self._pin(info)
                    finally:
                        os.close(created)
        require(self._ancestors(manifest['items'])==resolved,'effect-ancestor-changed')
        return resolved

    def prepare(self,application,changes,body,*,creation_paths=()):
        """Only reproducible post bodies are written before effect reservation."""
        require(self.locked,'effect-lock-required');ancestors=self._ancestors(changes);items=[]
        with self._stage(application,create=True) as (stage,native):
            for number,item in enumerate(changes):
                path=item['path'];post_name=f'{number:06d}.post';evacuated=f'{number:06d}.original'
                with self.destination(path,ancestors) as (directory,name):
                    observed,pre_native=self._inspect_target(directory,name,path) if directory is not None else (None,None)
                    require(observed==item['pre'],'worker-destination-baseline-changed')
                post_native=None
                if item['post'] is not None:
                    inherit_mode=path in creation_paths
                    require(not inherit_mode or item['pre'] is None and item['post']['mode']=='100644',
                            'scoped-git-macos-addition-permissions-unqualified')
                    fd=os.open(post_name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,
                               0o666 if inherit_mode else 0o600,dir_fd=stage)
                    try:
                        for raw in body(path):
                            remaining=memoryview(raw)
                            while remaining:
                                count=os.write(fd,remaining);require(count>0,'effect-short-write');remaining=remaining[count:]
                        if not inherit_mode:
                            os.fchmod(fd,0o755 if item['post']['mode']=='100755' else 0o644)
                        _flush(fd)
                    finally:os.close(fd)
                    actual,post_native=self._inspect(stage,post_name,path)
                    require(actual==item['post'],'effect-staged-body-mismatch');os.fsync(stage)
                items.append({**item,'post_name':post_name,'evacuated_name':evacuated,'pre_native':pre_native,'post_native':post_native})
            os.fsync(stage)
            return dict(application=application,root=self.root_identity,authority=self.authority_identity,stage=native,ancestors=ancestors,items=items)

    def state(self, manifest, index):
        observed = self.inspect_state(manifest, index)
        # A grouped move or acceptance needs the retained preimage as well as the live postimage.
        if self.grouped:
            require(not observed['retained_original_modified'], 'effect-evacuated-file-changed')
        return observed['state']

    def inspect_state(self,manifest,index):
        """Read actual entries; preserve late writes to the same retained original."""
        require(self.locked,'effect-lock-required');item=manifest['items'][index];path=item['path']
        require(manifest['root']==self.root_identity and manifest['authority']==self.authority_identity,'effect-port-identity-mismatch')
        with self._stage(manifest['application'],expected=manifest['stage']) as (stage,_):
            with self.destination(path,manifest['ancestors']) as (directory,name):
                current,native=self._inspect_target(directory,name,path) if directory is not None else (None,None)
            saved,saved_native=self._inspect(stage,item['evacuated_name'],path)
            staged,staged_native=self._inspect(stage,item['post_name'],path)
            if saved is not None:require(saved_native==item['pre_native'],'effect-evacuated-file-changed')
            modified=saved is not None and saved!=item['pre']
            if staged is not None:require(staged==item['post'] and staged_native==item['post_native'],'effect-staged-file-changed')
            if current==item['pre'] and native==item['pre_native'] and saved is None:
                require(staged==item['post'] and staged_native==item['post_native'],'effect-staged-file-missing');return dict(state='pre',retained_original_modified=False)
            if current==item['post'] and native==item['post_native'] and staged is None:
                require(saved_native==item['pre_native'] and (saved is None)==(item['pre'] is None),'effect-evacuated-file-missing')
                return dict(state='post',retained_original_modified=modified)
            if current is None and item['pre'] is not None and saved is not None and saved_native==item['pre_native']:
                require(staged==item['post'] and staged_native==item['post_native'],'effect-staged-file-missing');return dict(state='evacuated',retained_original_modified=modified)
            require(not modified,'effect-evacuated-file-changed')
            raise RecordError('effect-path-unknown')

    def retained_original_matches(self,manifest,index):
        """Verify the saved original even after a separate reverse effect."""
        require(self.locked,'effect-lock-required');item=manifest['items'][index]
        require(manifest['root']==self.root_identity and manifest['authority']==self.authority_identity,'effect-port-identity-mismatch')
        with self._stage(manifest['application'],expected=manifest['stage']) as (stage,_):
            saved,native=self._inspect(stage,item['evacuated_name'],item['path'])
            return saved==item['pre'] and native==item['pre_native']

    def _attached(self,path,ancestors,directory,*,check_identity=True):
        # Held descriptors prevent symlink traversal, but a renamed parent must
        # still be detected rather than silently writing into a detached tree.
        with self.destination(path,ancestors,check_identity=check_identity) as (current,_):
            require(current is not None and identity(os.fstat(current))==identity(os.fstat(directory)),'effect-ancestor-changed')

    def apply_one(self,manifest,index,*,before_effect=lambda:None,event=lambda name:None):
        """One original request only; a failed call never silently retries itself."""
        state=self.state(manifest,index);item=manifest['items'][index];path=item['path']
        if state=='post':
            self.sync(manifest,index);return
        with self._stage(manifest['application'],expected=manifest['stage']) as (stage,_):
            with self.destination(path,manifest['ancestors'],create=True) as (directory,name):
                if state=='pre' and item['pre'] is not None:
                    before_effect();event('before-evacuate');self._attached(path,manifest['ancestors'],directory)
                    rename(directory,name,stage,item['evacuated_name']);event('after-evacuate')
                    self._attached(path,manifest['ancestors'],directory)
                    saved,native=self._inspect(stage,item['evacuated_name'],path)
                    if saved!=item['pre'] or native!=item['pre_native']:
                        # Preserve a racing edit. Return only into a vacant name.
                        try:rename(stage,item['evacuated_name'],directory,name)
                        except (OSError,RecordError):pass
                        raise RecordError('effect-evacuated-file-changed')
                    fd=os.open(item['evacuated_name'],os.O_RDONLY|os.O_NOFOLLOW,dir_fd=stage)
                    try:_flush(fd)
                    finally:os.close(fd)
                if item['post'] is not None:
                    before_effect();event('before-install');self._attached(path,manifest['ancestors'],directory)
                    rename(stage,item['post_name'],directory,name);event('after-install')
                    self._attached(path,manifest['ancestors'],directory)
                    fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=directory)
                    try:_flush(fd)
                    finally:os.close(fd)
                os.fsync(directory);os.fsync(stage)
        require(self.state(manifest,index)=='post','effect-post-state-required')

    def sync(self,manifest,index):
        """Re-establish durability after a crash before publishing completion."""
        require(self.state(manifest,index)=='post','effect-post-state-required')
        item=manifest['items'][index]
        with self._stage(manifest['application'],expected=manifest['stage']) as (stage,_):
            if item['pre'] is not None:
                fd=os.open(item['evacuated_name'],os.O_RDONLY|os.O_NOFOLLOW,dir_fd=stage)
                try:_flush(fd)
                finally:os.close(fd)
            with self.destination(item['path'],manifest['ancestors']) as (directory,name):
                if item['post'] is not None:
                    fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=directory)
                    try:_flush(fd)
                    finally:os.close(fd)
                if directory is not None:os.fsync(directory)
            os.fsync(stage)
        require(self.state(manifest,index)=='post','effect-post-state-required')

    def cancellable(self,manifest,index):
        """Cancellation needs intact user preimages, not reproducible staged posts."""
        require(self.locked,'effect-lock-required');item=manifest['items'][index]
        require(manifest['root']==self.root_identity and manifest['authority']==self.authority_identity,'effect-port-identity-mismatch')
        with self._stage(manifest['application'],expected=manifest['stage']) as (stage,_):
            require(_stat(stage,item['evacuated_name']) is None,'worker-cancel-requires-all-pre')
            with self.destination(item['path'],manifest['ancestors'],check_identity=False) as (directory,name):
                current,native=self._inspect(directory,name,item['path']) if directory is not None else (None,None)
                if directory is not None:self._attached(item['path'],manifest['ancestors'],directory,check_identity=False)
            return current==item['pre']
