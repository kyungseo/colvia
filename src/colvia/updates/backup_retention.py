"""Keep two independent pre-update recovery points per active authority.

Only the automatic successful update path calls rotate. Each reclaim intent
belongs to the project's activation scratch, outside the runtime payload.
The release janitor never removes activation records. Missing data without
this evidence is still a full-removal inventory error.
"""
from collections import defaultdict
from hashlib import sha256
import os
import stat

from ..backup_service import matches_backup_stamp, published_backup_stamp, verify_published_backup
from ..codec import canonical_bytes, require
from ..platforms.owned_install_files import _info, present
from .release_cleanup import _areas, _read, _release_records, _scope
from .uninstall import MARKER, OTHER_PENDING

_ERROR = 'update-backup-retention-unconfirmed'
_FAILURES = (OSError, ValueError, TypeError, KeyError, IndexError, OverflowError)
_MARK = 'retire.json'


def _proof(area, project, prepared_digest, done):
    # The prepared digest binds path, instance/generation, root, manifest,
    # published file stamp and size. No user-selected paths in the intent.
    return canonical_bytes(dict(version=1, activation=area.name, project=project,
                                prepared=prepared_digest, completion=done))


def claim_retirement(files, area, project, prepared, backup, destination, claim):
    """Purge may account for an absent export only with exact prior intent."""
    marker = area/project/_MARK
    if not present(marker):
        return False
    done, _ = _read(files, area/'completed.json')
    expected = _proof(area, project, sha256(canonical_bytes(prepared)).hexdigest(), done)
    require(files.read(marker) == expected and backup.get('file_stamp_sha256'), _ERROR)
    claim(marker, sha256(expected).hexdigest())
    if present(destination):
        # A crash after durable intent may leave the exact original in place.
        # Check identity here; inventory still verifies content and any audit.
        _check_stamp(files, destination, backup)
        return False
    return True


def _check_stamp(files, path, record):
    with files.read_stream(path, record['bytes'], with_stamp=True) as (stream, stamp):
        require(matches_backup_stamp(stamp, record['file_stamp_sha256'], stream=stream), _ERROR)


def _dispose(files, path, stamp):
    # Same application-private directories and native file ports as publication.
    files.private_directory(path.parent)
    if hasattr(files, 'api'):
        api = files.api
        with api.ancestors(path), api.opened(path, access=0x80030000, share=0) as handle:
            state = api.state(handle, path)
            current = tuple(state[k] for k in ('identity', 'links', 'size', 'write', 'change'))
            require(not state['directory'] and state['links'] == 1 and state['change'] > 0
                    and published_backup_stamp(current) == stamp, _ERROR)
            api.private(handle)
            disposition = api.W.BOOL(True)
            import ctypes
            api.ok(api.SetFileInformationByHandle(handle, 4, ctypes.byref(disposition),
                                                    ctypes.sizeof(disposition)))
        files.sync_directory(path.parent)
        return
    from ..platforms.posix import open_directory
    parent = open_directory(path.parent)
    try:
        directory = os.fstat(parent)
        require(directory.st_uid == os.getuid() and not directory.st_mode & 0o077, _ERROR)
        fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
        try:
            info = os.fstat(fd)
            current = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                       info.st_ctime_ns, info.st_mode, info.st_nlink)
            require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                    and not info.st_mode & 0o077 and info.st_nlink == 1
                    and matches_backup_stamp(current, stamp, fd=fd)
                    and info == os.stat(path.name, dir_fd=parent, follow_symlinks=False), _ERROR)
            os.unlink(path.name, dir_fd=parent)
            os.fsync(parent)
        finally:
            os.close(fd)
    finally:
        os.close(parent)


def _collect(home, releases, selection):
    rows = defaultdict(list)
    seen = set()
    for area, intent, done, release in releases:
        if (intent.get('recovery') is not False or intent.get('replacement') is not False
                or release.get('replacement')):
            continue
        seq = done['selection']['high_sequence']
        require(type(seq) is int and release['before']['high_sequence'] < seq <= selection['high_sequence']
                and seq == release['download']['custom']['colvia']['sequence'] and seq not in seen
                and done['selection']['recovery'] == release['before']['selected'], _ERROR)
        seen.add(seq)
        prepared, digest = _read(home.files, area/'prepared.json')
        require(prepared['version'] == 1, _ERROR)
        names = set()
        for state, backup in zip(prepared['states'], prepared['backups'], strict=True):
            name = state['project']
            require(name not in names and state['pointer']['project'] == name, _ERROR)
            names.add(name)
            rows[name].append((seq, area, done, state, backup, digest))
    return rows


def _rotate_project(home, project, rows, selection, busy, result, checkpoint):
    files = home.files
    authority = home.authority(project)
    pointer = authority.pointer_value()
    last, _ = _read(files, authority.root/'last-export.json')
    require(last['project'] == project and last['instance'] == pointer['instance']
            and isinstance(last['destination'], str) and isinstance(last['file_identity'], list), _ERROR)
    rows.sort(key=lambda row: row[0], reverse=True)
    require(rows[0][2]['selection'] == selection, _ERROR)
    protected = _scope(selection) | busy
    keep, old = [], []
    for index, (_, area, done, state, backup, digest) in enumerate(rows):
        if state['pointer'] != pointer:
            require(index >= 2, _ERROR)
            continue
        dest = home.root/'backups'/area.name/(project+'.colvia-export')
        require(backup['published'] is True and backup['destination'] == str(dest)
                and backup['root'] == state['root'], _ERROR)
        retained = (index < 2 or done['selection']['selected']['slot'] in protected
                    or last['destination'].casefold() == str(dest).casefold())
        marker = area/project/_MARK
        proof = _proof(area, project, digest, done)
        recorded = present(marker)
        if recorded:
            require(not retained and files.read(marker) == proof, _ERROR)
            if not present(dest):
                continue
        if not backup.get('file_stamp_sha256') or backup.get('audit_cleanup_deferred'):
            result['preserved'] += 1
            if index < 2:
                # A previous manager may not have recorded file identity.
                # Wait until two proven copies exist before rotating any.
                return
            continue
        if retained:
            keep.append((dest, backup))
        else:
            old.append((dest, backup, marker, proof, recorded))
    if not old:
        return
    require(len(keep) >= 2, _ERROR)
    for dest, backup in keep:
        verify_published_backup(files, dest, backup, project=project)
    for dest, backup, marker, proof, recorded in old:
        try:
            identity = _info(files, dest)['identity']
            exported = last['file_identity']
            # Legacy export receipts carry only the live device and inode.
            # A possible alias may veto deletion, never authorize it.
            if (identity == exported or identity[:2] == exported or
                    (not hasattr(files, 'api') and len(exported) == 2 and identity[1] == exported[1])):
                result['preserved'] += 1
                continue
            verify_published_backup(files, dest, backup, project=project)
        except _FAILURES:
            # Unknown older evidence is never deleted, but a single edited
            # old copy must not cause newer eligible copies to pile up forever.
            result['preserved'] += 1
            result['deferred'] = True
            continue
        files.private_directory(marker.parent)
        if not recorded:
            checkpoint('before-intent')
            files.create(marker, proof)
            files.sync_directory(marker.parent)
        checkpoint('before-retire')
        require(files.read(marker) == proof and authority.pointer_value() == pointer, _ERROR)
        # Do not discard a fallback if a retained copy was moved, replaced
        # or modified after its full verification. Do not rehash large bodies.
        for retained, record in keep:
            _check_stamp(files, retained, record)
        _dispose(files, dest, backup['file_stamp_sha256'])
        checkpoint('retired')
        result['removed'] += 1
        result['logical_bytes'] += backup['bytes']


def rotate(home, operation, *, checkpoint=lambda phase: None):
    """Best effort after commit. Never convert a successful update into a retry."""
    result = dict(removed=0, logical_bytes=0, preserved=0, deferred=False)
    files = home.files
    try:
        with files.exclusion(home.root/'management.lock'), files.exclusion(home.slots.root/'runtime.lock'):
            require(not any(present(home.root/name) for name in (MARKER, *OTHER_PENDING)), _ERROR)
            _, selection = home.slots.selection()
            releases = []
            completed, busy = _release_records(home, _areas(home), activations=releases)
            require(completed[operation][0] == selection['selected'], _ERROR)
            rows = _collect(home, releases, selection)
            for project in home.projects():
                try:
                    if len(rows[project]) >= 3:
                        with files.exclusion(home.authority(project).root/'lifecycle.lock'):
                            _rotate_project(home, project, rows[project], selection, busy, result, checkpoint)
                except Exception:
                    # A committed update must never be reported as a failure.
                    result['deferred'] = True
    except Exception:
        result['deferred'] = True
    return result
