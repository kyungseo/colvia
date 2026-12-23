"""Narrow managed input contract for two tracked files in the primary checkout."""
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

from .adapters.git import read_file
from .codec import require, canonical_bytes


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def windows_security(api, handle, *, retained_original, raw=False):
    import ctypes as C
    from ctypes import wintypes as W
    owner, acl, sd = C.c_void_p(), C.c_void_p(), C.c_void_p()
    error = api.GetSecurityInfo(handle, 1, 7, C.byref(owner), None, C.byref(acl), None, C.byref(sd))
    if error:
        raise C.WinError(error)
    try:
        # The access check and fingerprint must describe the same snapshot.
        if retained_original:
            api.check_private_descriptor(sd, owner, acl, permission_error='managed-target-permissions-unsupported')
        length = api.adv.GetSecurityDescriptorLength
        length.argtypes = [C.c_void_p]
        length.restype = W.DWORD
        size = length(sd)
        require(0 < size <= 65536, 'managed-file-security')
        descriptor = C.string_at(sd, size)
        return descriptor if raw else digest(descriptor)
    finally:
        api.LocalFree(sd)


def metadata(path, port, *, retained_original=False, creation_mode=False):
    if sys.platform == 'win32':
        import ctypes as C
        from ctypes import wintypes as W
        api = port.files.api
        with api.ancestors(path), api.opened(path) as handle:
            state = api.state(handle,path)
            require(not state['directory'] and state['links']==1,'managed-file-metadata')
            security = windows_security(api, handle, retained_original=retained_original)
        attrs = windows_stream_attributes(path)
        return {'security':security,'attributes':attrs}
    st=path.lstat()
    mode=stat.S_IMODE(st.st_mode)
    if creation_mode:
        require(mode & ~0o666==0,'managed-file-metadata')
    else:
        require(mode==0o644,'managed-file-metadata')
    require(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and not st.st_flags and st.st_uid==os.getuid(),
            'managed-file-metadata')
    def output(*argv):
        r=subprocess.run(argv,stdin=subprocess.DEVNULL,capture_output=True,timeout=10,env={'LC_ALL':'C'})
        require(r.returncode==0,'managed-file-metadata')
        return r.stdout
    require(len(output('/bin/ls','-lde',str(path)).splitlines())==1,'managed-acl-unsupported')
    attrs=output('/usr/bin/xattr',str(path)).splitlines()
    require(set(attrs)<={b'com.apple.provenance'},'managed-xattr-unsupported')
    value=output('/usr/bin/xattr','-px','com.apple.provenance',str(path)).strip().decode('ascii') if attrs else None
    return {'uid':st.st_uid,'gid':st.st_gid,'mode':mode,'provenance':value}


def windows_stream_attributes(path):
    import ctypes as C
    from ctypes import wintypes as W
    # Named streams are not represented in the submission. Refuse files
    # with extra data streams instead of dropping them during replacement.
    class StreamData(C.Structure):
        _fields_=[('size',C.c_longlong),('name',C.c_wchar*296)]
    kernel=C.WinDLL('kernel32',use_last_error=True)
    first=kernel.FindFirstStreamW
    first.argtypes=[W.LPCWSTR,C.c_int,C.POINTER(StreamData),W.DWORD]
    first.restype=W.HANDLE
    nxt=kernel.FindNextStreamW
    nxt.argtypes=[W.HANDLE,C.POINTER(StreamData)]
    nxt.restype=W.BOOL
    close=kernel.FindClose
    close.argtypes=[W.HANDLE]
    info=StreamData()
    h=first(str(path),0,C.byref(info),0)
    require(h!=C.c_void_p(-1).value,'managed-file-streams-unavailable')
    try:
        require(info.name=='::$DATA' and not nxt(h,C.byref(info)) and C.get_last_error()==38,
                'managed-extra-file-streams')
    finally:
        close(h)
    attrs=path.stat(follow_symlinks=False).st_file_attributes
    require(attrs & ~0xA0 == 0,'managed-file-attributes')
    return attrs


def eligible_workspace(workspace):
    _,top,_=workspace.verify()
    root=workspace.root
    git=workspace.git
    require(git is not None and top.kind=='git' and Path(top.gitdir.path)==root/'.git'
            and top.gitdir==top.common,'managed-primary-git-required')
    # Only root-level inputs are admitted; no nested ignore file can govern them.
    forbidden=('.gitignore','.gitattributes','.gitmodules','.git/info/attributes',
               '.git/info/sparse-checkout','.git/index.lock','.git/MERGE_HEAD','.git/rebase-merge',
               '.git/rebase-apply','.git/commondir','.git/config.worktree')
    require(not any(os.path.lexists(root/p) for p in forbidden),'managed-policy-unsupported')
    return root, git, top


def git_context(workspace, target, dependency, *, prior=None):
    root, git, top = eligible_workspace(workspace)
    names=sorted((target,dependency))
    result=git._run(root,('ls-files','--stage','-v','--debug','--',*names),limit=8192).stdout.decode('ascii')
    entries=re.findall(r'^H 100644 [0-9a-f]{40,64} 0\t([^\n]+)$',result,re.M)
    require(entries==names and re.findall(r'flags: (\S+)',result)==['0','0'],'managed-tracked-regular-required')
    require(not git.ignored(root,names) and not git._run(root,('check-attr','--all','--',*names),limit=8192).stdout,
            'managed-policy-unsupported')
    policy=git.policy(top,())
    git_files={p:digest(read_file(root/'.git'/p,128*1024*1024)) for p in ('index','HEAD','config','colvia/connection.json')}
    head=git._run(root,('rev-parse','--verify','HEAD'),limit=256).stdout.strip().decode('ascii')
    def stamp(observed):
        return digest(canonical_bytes({'files':git_files,'head':head,'policy':observed.digest}))

    if prior is None:
        return stamp(policy)
    from dataclasses import replace
    from .git_registration import same_git, prior_registered_tool

    if 'git_tool' in prior:
        recorded = prior['git_tool']
        require(type(recorded) is dict and set(recorded)=={'tool','git_origin'}
                and same_git(git,recorded),'managed-input-changed')
        return stamp(replace(policy,tool=recorded['tool']))
    # A legacy record stores only the combined digest. Try the previous
    # verified registration, without changing any other hashed input.
    current = stamp(policy)
    old = prior_registered_tool(git)
    if current!=prior['policy'] and old and same_git(git,{'tool':old}):
        return stamp(replace(policy,tool=old))
    return current


def read_input(port,name, *, retained_original=False, ancestors=None,
               size_error='managed-regular-input-required'):
    ancestors = {} if ancestors is None else ancestors
    entry,native=port.inspect_target(name,ancestors)
    require(entry is not None and entry['mode']=='100644','managed-regular-input-required')
    require(entry['size']<=4*1024*1024,size_error)
    meta=metadata(port.root/name,port,retained_original=retained_original)
    raw=read_file(port.root/name,4*1024*1024)
    require(digest(raw)==entry['sha256'] and port.inspect_target(name,ancestors)==(entry,native),'managed-input-changed')
    return {'entry':entry,'native':native,'metadata':meta},raw

