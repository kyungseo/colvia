"""Pinned logical backup publication with no activation or result acceptance.

The qualified native no-replace primitive publishes a fresh user-selected file.
The last-export receipt is local lifecycle metadata, not a semantic history edit.
Only an unchanged verified temporary from this attempt can be discarded.
Unverified interruptions and ambiguous replacements remain for recovery.
"""
import hashlib,json,os,stat,time,uuid,sys
from pathlib import Path
from .backup import ExportReader,ExportBudget,write_export,audit_requirements,_header,MAGIC
from .codec import RecordError,canonical_bytes,require
from .graph import BACKUP_GRAPH, GraphAudit
from .platforms import exclusive
from .platforms.posix import open_directory
from .platforms.owned_install_files import present
from .storage.sqlite import _token


def _signature(info):
    return info.st_dev,info.st_ino,info.st_mode,info.st_nlink,info.st_size,info.st_mtime_ns,info.st_ctime_ns


def export_size(project,audit):
    header=canonical_bytes(_header(project,audit.root,**audit_requirements(audit)))
    count=len(MAGIC)+4+len(header)
    for ref in audit.refs():count+=5+len(canonical_bytes(ref.as_dict()))+ref.byte_length
    # SHA-256 has fixed width. Include the final frame before writing any bytes.
    tail = canonical_bytes(dict(objects=audit.count, bytes=count, sha256='0'*64))
    check_export_size(count + 5 + len(tail))
    return count+1024


def _verify(directory,name,*,root,audit,byte_limit,cancelled):
    fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=directory)
    try:
        info=os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink==1,'backup-file-identity')
        with os.fdopen(os.dup(fd),'rb') as stream:
            reader=ExportReader(stream,ExportBudget(audit.count,byte_limit))
            require(reader.root==root,'backup-root-mismatch')
            expected=iter(audit.refs());count=0
            for ref,_ in reader.objects():
                require(not cancelled(),'export-cancelled')
                require(ref==next(expected,None),'backup-object-mismatch');count+=1
            require(reader.complete and count==audit.count and next(expected,None) is None,'backup-incomplete')
        require(_signature(info)==_signature(os.fstat(fd))==_signature(os.stat(name,dir_fd=directory,follow_symlinks=False)),
                'backup-file-changed')
        return reader.manifest,info
    finally:os.close(fd)


def check_export_size(size):
    require(size <= BACKUP_GRAPH.total_bytes, 'backup-archive-limit')


def check_user_export(authority, workspace, destination, scratch):
    """Check both user-selected locations. Internal recovery owns separate paths."""
    code = 'backup-outside-project'
    require(destination.is_absolute() and scratch.is_absolute() and getattr(workspace, 'root', None), code)
    try:
        root = Path(authority.root)
        managed = Path(getattr(authority, 'management_root', root))
        protected = [Path(workspace.root), root, managed]
        if root.parent.name == 'authorities':
            protected.append(root.parent.parent)
        excluded = {(st.st_dev, st.st_ino) for st in map(Path.stat, protected)}
        seen = set()
        for folder in (destination.parent, scratch):
            require('..' not in folder.parts, code)
            for directory in (folder, *folder.parents):
                require(not directory.is_symlink() and not directory.is_junction(), code)
                st = directory.stat()
                ident = st.st_dev, st.st_ino
                require(ident not in excluded, code)
                if ident in seen:
                    continue
                seen.add(ident)
                require(not present(directory/'.colvia-link.json') and not present(directory/'.git')
                        and not (present(directory/'HEAD') and present(directory/'objects')
                                 and present(directory/'refs')), code)
    except OSError as error:
        raise RecordError(code) from error


def backup_audit_paths(scratch, operation):
    # The operation and project are already recorded outside this scratch
    # database. Keep the binding in its leaf without repeating the full IDs.
    token = hashlib.sha256(operation.encode('utf-8')).hexdigest()[:32]
    return scratch/('a-'+token+'.db'), scratch/(operation+'-audit.sqlite3')


def export_backup(authority,*,destination,scratch,operation,graph_budget,registry,cancelled=lambda:False,
                  checkpoint=lambda phase:None,retire_audit=False,apfs_retention=False):
    """Returns publication and receipt status separately after an uncertain tail.

    A returned publication is exact readable-after-flush evidence, not proof of
    the storage medium, continued availability, off-device location or secrecy.
    """
    if sys.platform=='win32':
        from .windows_backup import export_backup as native_export
        return native_export(authority,destination=destination,scratch=scratch,operation=operation,graph_budget=graph_budget,
                             registry=registry,cancelled=cancelled,checkpoint=checkpoint,retire_audit=retire_audit)
    from .platforms.darwin_effects import _flush
    _token(operation);destination=Path(destination);scratch=Path(scratch)
    require(exclusive.available(),'backup-publication-platform-unavailable')
    require(destination.is_absolute() and destination.name not in ('','.','..'),'backup-destination-required')
    require(scratch.is_absolute() and scratch.is_dir(),'backup-scratch-required')
    directory=open_directory(destination.parent);audit=None;store=None
    audit_owner = result = None
    pinned_file = None
    prepared='.colvia-export-'+operation+'-'+uuid.uuid4().hex
    try:
        try:os.stat(destination.name,dir_fd=directory,follow_symlinks=False)
        except FileNotFoundError:pass
        else:raise RecordError('backup-destination-exists')
        audit_path, legacy_audit = backup_audit_paths(scratch, operation)
        # An interrupted legacy attempt still owns its original pathname.
        if present(legacy_audit):
            raise FileExistsError(legacy_audit)
        store=authority.store(readonly=True);pinned=store.root().ref
        audit=GraphAudit(audit_path,graph_budget)
        if retire_audit:
            from .platforms.owned_install_files import _info
            try:
                audit_owner = _info(authority.files, audit.path)
            except (OSError, RecordError):
                pass
        audit.run(pinned,store.load,registry,cancelled=cancelled,require_known=True)
        estimate=export_size(store.project,audit)
        space=os.fstatvfs(directory)
        require(space.f_bavail*space.f_frsize>=estimate,'backup-insufficient-space')
        fd=os.open(prepared,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=directory)
        with os.fdopen(fd,'wb') as stream:
            manifest=write_export(stream,project=store.project,audit=audit,load=store.load,cancelled=cancelled)
            stream.flush();_flush(stream.fileno())
            pinned_file = os.dup(stream.fileno())
        check_export_size(os.stat(prepared, dir_fd=directory, follow_symlinks=False).st_size)
        checkpoint('flushed')
        checked,info=_verify(directory,prepared,root=pinned,audit=audit,byte_limit=estimate,cancelled=cancelled)
        require(checked==manifest,'backup-manifest-mismatch')
        require(_signature(info)==_signature(os.fstat(pinned_file)), 'backup-file-changed')
        try:
            checkpoint('verified')
            require(not cancelled(),'export-cancelled')
            store.root()
            opened = os.fstat(directory)
            current = os.stat(destination.parent, follow_symlinks=False)
            require(os.path.samestat(opened, current), 'backup-directory-changed')
            require(_signature(info)==_signature(os.stat(prepared,dir_fd=directory,follow_symlinks=False)),'backup-file-changed')
            # Resolve the durable key before publication. Keep this descriptor
            # open through the post-rename ctime check, even for legacy homes.
            durable = None
            if apfs_retention and sys.platform == 'darwin':
                from .platforms.darwin_location import checked_identity
                durable = checked_identity(pinned_file, info)
            exclusive.rename(directory,prepared,directory,destination.name)
        except BaseException as error:
            # The user's directory may have moved. Never open the new path
            # for deletion, or touch the published name or any older attempt.
            try:
                if (_signature(info)==_signature(os.fstat(pinned_file))==
                        _signature(os.stat(prepared,dir_fd=directory,follow_symlinks=False))):
                    os.unlink(prepared, dir_fd=directory)
                else:
                    error.add_note('backup-preparation-changed')
            except OSError:
                error.add_note('backup-preparation-cleanup-unconfirmed')
            raise
        # Directory pathname still refers to the same opened destination.
        current=open_directory(destination.parent)
        try:require((os.fstat(current).st_dev,os.fstat(current).st_ino)==(os.fstat(directory).st_dev,os.fstat(directory).st_ino),'backup-directory-changed')
        finally:os.close(current)
        backup_stamp = None
        if retire_audit:
            # Publication changes ctime. Bind the post-rename name to the
            # already verified inode, then pin its new stamp for later checks.
            with authority.files.read_stream(destination, info.st_size, with_stamp=True) as (stream, stamp):
                require(_signature(os.fstat(stream.fileno()))[:-1] == _signature(info)[:-1],
                        'backup-published-file-changed')
                # User exports also retire their audit. Their destination may
                # not support APFS and must never opt in to automatic rotation.
                backup_stamp = _stamp_digest(stamp, durable)
        checkpoint('published')
        receipt=dict(version=1,operation=operation,project=store.project,instance=store.instance,
                     root=pinned.as_dict(),verified_ns=time.time_ns(),manifest=manifest,destination=str(destination),
                     file_identity=[info.st_dev,info.st_ino],bytes=info.st_size)
        result=dict(published=True,receipt_saved=False,root=pinned.as_dict(),bytes=info.st_size,
                    manifest=manifest,destination=str(destination))
        if backup_stamp:
            result['file_stamp_sha256'] = backup_stamp
        try:
            checkpoint('receipt')
            path=authority.root/'last-export.json'
            with authority.files.exclusion(authority.root/'lifecycle.lock'):
                require(authority.pointer_value()['instance']==store.instance,'backup-instance-changed')
                try:before=authority.files.read(path)
                except FileNotFoundError:authority.files.create(path,canonical_bytes(receipt))
                else:authority.files.replace(path,canonical_bytes(receipt),before)
            result['receipt_saved']=True
        except (OSError,RecordError):
            # Already published. Do not turn a receipt failure into instructions
            # to re-export, overwrite or automatically remove that file.
            result['receipt_unavailable']='backup-receipt-unavailable'
        return result
    finally:
        if pinned_file is not None:
            os.close(pinned_file)
        if audit is not None:
            audit.close()
            if result is not None and retire_audit and audit_owner is None:
                result['audit_cleanup_deferred'] = True
            if result is not None and audit_owner is not None:
                from .updates.staging import _private_stamp, _unlink
                try:
                    stamp = _private_stamp(authority.files, audit.path)
                    require(stamp[0] == audit_owner, 'backup-audit-identity-changed')
                    _unlink(authority.files, audit.path, stamp)
                except (OSError, RecordError):
                    result['audit_cleanup_deferred'] = True
        if store is not None:store.close()
        os.close(directory)


def published_backup_stamp(stamp, *, fd=None):
    durable = None
    if stamp and fd is not None and sys.platform == 'darwin':
        from .platforms.darwin_location import checked_identity
        info = os.fstat(fd)
        require(stamp == (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                          info.st_ctime_ns, info.st_mode, info.st_nlink), 'backup-file-changed')
        durable = checked_identity(fd, info)
    return _stamp_digest(stamp, durable)


def _stamp_digest(stamp, durable):
    if stamp and durable is not None:
        stamp = ('apfs-export-v1', *durable, *stamp[1:])
    return hashlib.sha256(json.dumps(stamp,separators=(',', ':')).encode('ascii')).hexdigest() if stamp else None


def matches_backup_stamp(stamp, expected, *, stream=None, fd=None):
    if not stamp or not expected:
        return False
    if published_backup_stamp(stamp) == expected:
        return True  # Exact native stamp, including pre-UUID receipts.
    if sys.platform != 'darwin' or len(stamp) != 7:
        return False
    if fd is None:
        fd = stream.fileno()
    return published_backup_stamp(stamp, fd=fd) == expected


def verify_published_backup(files, path, backup, *, project):
    """Revalidate the same self-contained export recorded by this activation."""
    with files.read_stream(path, backup['bytes'], with_stamp=True) as (stream, stamp):
        require(matches_backup_stamp(stamp, backup.get('file_stamp_sha256'), stream=stream),
                'backup-file-changed')
        reader = ExportReader(stream, ExportBudget(backup['manifest']['objects'], backup['bytes']))
        require(reader.header['project'] == project and reader.root.as_dict() == backup['root'],
                'backup-root-mismatch')
        for _ in reader.objects():
            pass
        require(reader.complete and reader.manifest == backup['manifest'], 'backup-manifest-mismatch')


def backup_status(authority):
    from .codec import decode_canonical,ObjectRef
    try:value=decode_canonical(authority.files.read(authority.root/'last-export.json'))
    except FileNotFoundError:return dict(verified_export_recorded=False)
    require(type(value) is dict and set(value)=={'version','operation','project','instance','root','verified_ns','manifest','destination','file_identity','bytes'} and
            value['version']==1 and value['project']==authority.project and type(value['verified_ns']) is int and value['verified_ns']>0,'invalid-backup-receipt')
    root=ObjectRef.parse(value['root']);current=authority.pointer_value()
    result=dict(verified_export_recorded=True,verified_ns=value['verified_ns'],same_instance=value['instance']==current['instance'],
                destination_availability='not_checked')
    if result['same_instance']:
        store=authority.store(readonly=True)
        try:result['different_root']=store.root().ref!=root
        finally:store.close()
    return result
