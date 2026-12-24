"""POSIX native identities and no-follow snapshots behind the observation port."""
from __future__ import annotations
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
import base64
import hashlib
import os
import stat
import sys

from ..binding import NativeLocation
from ..codec import RecordError, canonical_bytes, require
from ..tree import canonical_entries, logical_path


def identity(info):
    require(info.st_ino>0,'file-identity-unavailable')
    return str(info.st_dev),str(info.st_ino)


_lookup = ContextVar('colvia_directory_lookup', default=False)


@contextmanager
def lookup_directories():
    """Only installed read commands may traverse ancestors without enumerating them."""
    token = _lookup.set(True)
    try:
        yield
    finally:
        _lookup.reset(token)


def open_directory(path: Path):
    require(os.name=='posix','platform-adapter-unavailable')
    path=Path(path)
    require(path.is_absolute() and all(part not in ('.','..') for part in path.parts),'absolute-native-path-required')
    final = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = final
    if sys.platform == 'darwin' and _lookup.get() and hasattr(os, 'O_SEARCH'):
        parent = os.O_SEARCH | os.O_DIRECTORY | os.O_NOFOLLOW
    parts = path.parts[1:]
    fd=os.open('/',parent if parts else final)
    try:
        for i,component in enumerate(parts, 1):
            child=os.open(component,final if i == len(parts) else parent,dir_fd=fd)
            os.close(fd);fd=child
        return fd
    except BaseException:
        os.close(fd);raise


def descriptor_location(path, fd):
    before=os.fstat(fd)
    live=identity(before)
    pair=live
    if sys.platform=='darwin':
        from .darwin_location import persistent_identity
        pair=persistent_identity(fd,before)
    require(identity(os.fstat(fd))==live,'directory-replaced')
    return NativeLocation(str(path),*pair),live


def directory_location(path):
    fd=open_directory(path)
    try:return descriptor_location(path,fd)
    finally:os.close(fd)


def location(path: Path) -> NativeLocation:
    return directory_location(path)[0]


@dataclass(frozen=True)
class ObservationBudget:
    entries: int
    read_bytes: int


@dataclass(frozen=True)
class NativeStamp:
    native_path: str
    volume: str
    file_id: str
    mode: int
    size: int
    mtime_ns: int
    ctime_ns: int


def same_file_except_touch(before, after):
    from dataclasses import replace
    return (stat.S_ISREG(before.mode) and before.mtime_ns != after.mtime_ns
            and replace(before, mtime_ns=after.mtime_ns, ctime_ns=after.ctime_ns) == after)


def stamp(native,info):
    volume,file_id=identity(info)
    return NativeStamp(native,volume,file_id,info.st_mode,info.st_size,info.st_mtime_ns,info.st_ctime_ns)


@dataclass(frozen=True)
class Snapshot:
    root: NativeLocation
    entries: tuple[dict,...]
    stamps: tuple[NativeStamp,...]
    bytes_read: int
    inventory: tuple[NativeStamp,...] = ()
    git_blobs: tuple[tuple[str,str],...] = ()
    changing: tuple[str,...] = ()
    linked: frozenset[str] = frozenset()
    # st_dev is only a live mount identifier. The root carries the durable UUID.
    native_volume: str = ''


def strict_regular(directory, name, path, info, remaining, cancelled):
    """Discard a raced read. Only a complete, strictly stable read can escape."""
    original = stamp(path,info)
    def identity_fields(s):
        return (s.st_uid,s.st_gid,s.st_nlink,getattr(s,'st_flags',0),getattr(s,'st_birthtime_ns',None))
    previous = None
    used = 0
    for attempt in range(2):
        require(info.st_size <= remaining-used,'observation-byte-limit')
        current = os.stat(name,dir_fd=directory,follow_symlinks=False) if attempt else info
        fd = os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
        try:
            opened = os.fstat(fd)
            def same(s):
                state = stamp(path,s)
                require(identity_fields(info)==identity_fields(s) and stat.S_ISREG(s.st_mode)
                        and (state==original or (info.st_nlink==1 and same_file_except_touch(original,state))),
                        'file-observation-changed')
                return state
            first, start = same(current), same(opened)
            digest = hashlib.sha256()
            size = 0
            while data := os.read(fd,1024*1024):
                used += len(data)
                size += len(data)
                require(used<=remaining,'observation-byte-limit')
                require(not cancelled(),'observation-cancelled')
                digest.update(data)
            end = same(os.fstat(fd))
            last = same(os.stat(name,dir_fd=directory,follow_symlinks=False))
        finally:
            os.close(fd)
        value = digest.hexdigest()
        require(size==info.st_size and (previous is None or previous==value),'file-observation-changed')
        if first == start == end == last:
            return value,used,last
        previous = value
    raise RecordError('file-observation-changed')


def _sample_file(fd, name, path, info, remaining, cancelled):
    # Read at most the original length even when a writer appends indefinitely.
    require(info.st_size <= remaining, 'observation-byte-limit')
    used = 0
    def safe(s):
        require(stat.S_ISREG(s.st_mode) and s.st_nlink == 1, 'file-observation-changed')
        return stamp(path,s)
    original = safe(info)
    try:
        handle = os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        try:
            begin = os.fstat(handle)
            if begin.st_nlink == 0:
                return None,used
            opened = safe(begin)
            if opened != original:
                return None,used
            digest = hashlib.sha256()
            while used < info.st_size:
                require(not cancelled(),'observation-cancelled')
                data = os.read(handle,min(info.st_size-used,1024*1024))
                if not data:
                    break
                used += len(data)
                digest.update(data)
                if used < info.st_size:
                    interim = os.fstat(handle)
                    if interim.st_nlink == 0 or safe(interim) != original:
                        return None,used
            end = os.fstat(handle)
            final = safe(os.stat(name,dir_fd=fd,follow_symlinks=False))
            if end.st_nlink == 0 and final != original:
                return None,used
            if original != safe(end) or original != final:
                return None,used
            require(used==info.st_size,'file-observation-changed')
            return digest.hexdigest(),used
        finally:
            os.close(handle)
    except FileNotFoundError:
        return None,used


def snapshot(root: Path, budget: ObservationBudget, *, admit=lambda _:True, verify_touches=False, boundary_policy=None,
             protected=frozenset(), boundaries=None, cancelled=lambda:False,
             reject_nested_git=False, reject_nested_colvia=False, git_algorithm=None, opaque_entries=None, repositories=None) -> Snapshot:
    """Prune only caller-proved native structural boundaries, not name guesses.

    The caller owns Git/policy verification. `boundaries` maps exact native relative
    paths to expected (device,inode) pairs. All other directories, including ignored
    ones, are enumerated so an old protected path cannot disappear under a rule.
    """
    require(type(budget.entries) is int and 0<budget.entries<=1_000_000 and
            type(budget.read_bytes) is int and budget.read_bytes>=0,'invalid-observation-budget')
    require(git_algorithm in (None,'sha1','sha256'),'unsupported-git-object-format')
    opaque_entries=dict(opaque_entries or {})
    boundaries=dict(boundaries or {})
    for path,pair in boundaries.items():
        require(logical_path(path)==path and type(pair) is tuple and len(pair)==2,'invalid-boundary')
    root=Path(root);rootfd=open_directory(root)
    try:root_location,root_live=descriptor_location(root,rootfd)
    except BaseException:
        os.close(rootfd);raise
    entries=[];stamps=[];inventory=[];git_blobs=[];visited=0;read_bytes=0;metadata_bytes=0;aliases=set()
    def listing(fd,limit,reason='observation-entry-limit',regular_names=None):
        names=[]
        with os.scandir(fd) as scan:
            for item in scan:
                require(len(names)<limit,reason)
                names.append(item.name)
                if regular_names is not None and item.is_file(follow_symlinks=False):
                    regular_names.add(item.name)
        return sorted(names,key=os.fsencode)
    # Recursive calls retain only directory descriptors; cap depth before OS limits.
    def visit(fd,parts,depth):
        nonlocal visited,read_bytes,metadata_bytes
        require(depth<=128,'observation-depth-limit')
        before=os.fstat(fd)
        listed_files=set() if boundary_policy is not None else None
        names=listing(fd,budget.entries-visited,regular_names=listed_files)
        if repositories is not None and reject_nested_git and parts:
            def marker(member):
                info = os.stat('.git',dir_fd=fd,follow_symlinks=False)
                if member is not None:
                    require(stat.S_ISREG(info.st_mode) and info.st_nlink==1
                            and descriptor_location(root.joinpath(*parts),fd)[0]==member,
                            'structural-boundary-changed')
                else:
                    require(stat.S_ISDIR(info.st_mode),'unsafe-git-marker')
                    gitfd = os.open('.git',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
                    try:
                        require(identity(os.fstat(gitfd))==identity(info),'structural-boundary-changed')
                        for leaf in ('HEAD','objects','refs'):
                            child = os.stat(leaf,dir_fd=gitfd,follow_symlinks=False)
                            require((stat.S_ISREG if leaf=='HEAD' else stat.S_ISDIR)(child.st_mode),
                                    'unsafe-git-marker')
                    finally:
                        os.close(gitfd)
                return identity(info)
            if repositories.skip(parts,names,identity(before),marker):
                require(identity(os.fstat(fd))==identity(before),'structural-boundary-changed')
                return
        regular = set()
        missing = set()
        for name in names:
            require(not cancelled(),'observation-cancelled')
            native='/'.join((*parts,name));logical=logical_path(native)
            folded=logical.casefold()
            require(folded not in aliases,'path-collision')
            aliases.add(folded)
            try:
                info=os.stat(name,dir_fd=fd,follow_symlinks=False)
            except FileNotFoundError:
                if listed_files is None or name not in listed_files or native in boundaries:
                    raise
                boundary_policy.gone(logical)
                missing.add(name)
                regular.add(name)
                visited+=1
                continue
            if boundary_policy is not None and stat.S_ISREG(info.st_mode):
                if info.st_nlink==1:
                    regular.add(name)
                else:
                    boundary_policy.linked.add(logical)
            visited+=1;require(visited<=budget.entries,'observation-entry-limit')
            git_marker=reject_nested_git and (folded=='.git' or folded.endswith('/.git'))
            root_git_marker=git_marker and not parts
            if root_git_marker:
                require(not any(peer!=name and peer.casefold()=='.git' for peer in names),'path-collision')
            # The topology proof uses the canonical root marker key. A listing on
            # a case-insensitive volume can return a different spelling.
            boundary='.git' if root_git_marker and native not in boundaries else native
            if boundary in boundaries:
                require(not any(p==logical or p.startswith(logical+'/') or
                                (root_git_marker and p.partition('/')[0].casefold()=='.git')
                                for p in protected),'boundary-swallows-protected')
                require(identity(info)==boundaries[boundary] and not stat.S_ISLNK(info.st_mode),'structural-boundary-changed')
                continue
            if git_marker:
                from ..connection_boundary import ConnectionBoundaryError
                raise ConnectionBoundaryError('unregistered-nested-git',str(root.joinpath(*parts)),str(root))
            if reject_nested_colvia and name.casefold()=='.colvia-link.json' and (parts or name!='.colvia-link.json'):
                from ..connection_boundary import ConnectionBoundaryError
                raise ConnectionBoundaryError('workspace-nested-project',str(root.joinpath(*parts)),str(root))
            inventory.append(stamp(native,info))
            if native in opaque_entries:
                pair,entry=opaque_entries[native]
                require(stat.S_ISDIR(info.st_mode) and identity(info)==pair,'opaque-entry-changed')
                require(entry['path']==logical and entry['kind']=='gitlink','invalid-opaque-entry')
                canonical_entries([entry])
                metadata_bytes+=len(canonical_bytes(entry))
                require(metadata_bytes<=512*1024*1024,'observation-metadata-limit')
                entries.append(entry);stamps.append(stamp(native,info))
                continue
            if stat.S_ISDIR(info.st_mode):
                child=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
                try:
                    require(identity(os.fstat(child))==identity(info),'directory-replaced')
                    visit(child,(*parts,name),depth+1)
                    require(identity(os.stat(name,dir_fd=fd,follow_symlinks=False))==identity(info),'directory-replaced')
                finally:os.close(child)
                continue
            if not (admit(logical) or logical in protected):
                continue
            initial=stamp(native,info)
            sample = (boundary_policy is not None and stat.S_ISREG(info.st_mode) and
                      info.st_nlink == 1 and boundary_policy.independent(logical))
            if sample:
                sha, used = _sample_file(fd,name,native,info,budget.read_bytes-read_bytes,cancelled)
                read_bytes += used
                if sha is None:
                    boundary_policy.mark(logical)
                    continue
                entry=dict(path=logical,kind='regular',mode='100755' if info.st_mode & 0o111 else '100644',
                           size=info.st_size,sha256=sha)
            elif verify_touches and stat.S_ISREG(info.st_mode) and git_algorithm is None:
                sha, used, initial = strict_regular(fd,name,native,info,budget.read_bytes-read_bytes,cancelled)
                read_bytes += used
                inventory[-1] = initial
                entry=dict(path=logical,kind='regular',mode='100755' if info.st_mode & 0o111 else '100644',
                           size=info.st_size,sha256=sha)
            elif stat.S_ISREG(info.st_mode):
                require(read_bytes+info.st_size<=budget.read_bytes,'observation-byte-limit')
                filefd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
                try:
                    require(stamp(native,os.fstat(filefd))==initial,'file-observation-changed')
                    digest=hashlib.sha256();size=0
                    blob=hashlib.new(git_algorithm) if git_algorithm else None
                    if blob is not None:blob.update(b'blob '+str(info.st_size).encode('ascii')+b'\0')
                    while raw:=os.read(filefd,1024*1024):
                        size+=len(raw);read_bytes+=len(raw)
                        require(read_bytes<=budget.read_bytes,'observation-byte-limit')
                        require(not cancelled(),'observation-cancelled');digest.update(raw)
                        if blob is not None:blob.update(raw)
                    require(size==info.st_size and stamp(native,os.fstat(filefd))==initial,'file-observation-changed')
                finally:os.close(filefd)
                entry=dict(path=logical,kind='regular',mode='100755' if info.st_mode & 0o111 else '100644',
                           size=size,sha256=digest.hexdigest())
                if blob is not None:git_blobs.append((logical,blob.hexdigest()))
            elif stat.S_ISLNK(info.st_mode):
                target=os.fsencode(os.readlink(name,dir_fd=fd))
                entry=dict(path=logical,kind='symlink',mode='120000',target=base64.b64encode(target).decode('ascii'))
                if git_algorithm:
                    blob=hashlib.new(git_algorithm);blob.update(b'blob '+str(len(target)).encode('ascii')+b'\0'+target)
                    git_blobs.append((logical,blob.hexdigest()))
            else:raise RecordError('unsupported-entry-type')
            if not sample and not (verify_touches and stat.S_ISREG(info.st_mode) and git_algorithm is None):
                require(stamp(native,os.stat(name,dir_fd=fd,follow_symlinks=False))==initial,'file-observation-changed')
            metadata_bytes+=len(canonical_bytes(entry))
            require(metadata_bytes<=512*1024*1024,'observation-metadata-limit')
            entries.append(entry);stamps.append(initial)
        if boundary_policy is None:
            require(names==listing(fd,len(names),'directory-observation-changed') and
                    stamp('',before)==stamp('',os.fstat(fd)),'directory-observation-changed')
        else:
            last = listing(fd,len(names)+budget.entries-visited,'observation-entry-limit')
            after = os.fstat(fd)
            require((identity(before),before.st_mode,before.st_uid,before.st_gid)==
                    (identity(after),after.st_mode,after.st_uid,after.st_gid),'directory-replaced')
            # A missing stat followed by a same-name save has no listing delta.
            revived={n for n in missing if n in last}
            for name in (set(names)^set(last)) | revived:
                logical=logical_path('/'.join((*parts,name)))
                if name in last:
                    if name in revived:
                        boundary_policy.mark(logical)
                    else:
                        require(logical.casefold() not in aliases,'path-collision')
                        aliases.add(logical.casefold())
                        visited+=1
                    try:
                        added=os.stat(name,dir_fd=fd,follow_symlinks=False)
                    except FileNotFoundError:
                        boundary_policy.gone(logical)
                        continue
                    require(stat.S_ISREG(added.st_mode) and added.st_nlink==1,'directory-observation-changed')
                    require(not added.st_mode & 0o111, 'directory-observation-changed')
                    inventory.append(stamp('/'.join((*parts,name)), added))
                    # Present at the final listing but without a measured body.
                    boundary_policy.mark(logical)
                else:
                    require(name in regular,'directory-observation-changed')
                    boundary_policy.gone(logical)
    try:
        visit(rootfd,(),0)
        require(directory_location(root)==(root_location,root_live),'root-observation-changed')
        result=canonical_entries(entries)
        return Snapshot(root_location,tuple(result),tuple(stamps),read_bytes,tuple(inventory),tuple(git_blobs),
                        native_volume=root_live[0])
    finally:os.close(rootfd)
