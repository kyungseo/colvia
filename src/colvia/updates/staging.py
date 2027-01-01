"""Reclaim only payloads created by an unprepared, private release attempt."""

import hashlib
import os
import re
import stat
from pathlib import PurePosixPath
from zipfile import ZipFile

from ..codec import RecordError, canonical_bytes, decode_canonical, require
from ..platforms.owned_install_files import _info, move, present, remove_empty
from .space import SpaceError, _available
from .delivery import MAX_RELEASE_BYTES


_ARCHIVE = 'download-owner.json'
_SLOT = 'expansion-owner.json'
_CODE = 'update-staging-unverified'
_IDENTITY_FIELDS = ('path', 'length', 'sha256')
_INTENTS = ('download-intent.json', 'install-intent.json')
_PREPARED = ('release.json', 'prepared.json', 'completed.json', 'quarantine-intent.json')
_LIMIT = MAX_RELEASE_BYTES
_DIGEST = re.compile(r'[a-f0-9]{64}')


def _identity(stream, files, path):
    if hasattr(files, 'api'):
        import msvcrt

        state = files.api.state(msvcrt.get_osfhandle(stream.fileno()), path)
        require(state['links'] == 1 and not state['directory'], _CODE)
        return list(state['identity'])
    info = os.fstat(stream.fileno())
    birth = getattr(info, 'st_birthtime_ns', round(getattr(info, 'st_birthtime', 0) * 10**9))
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and birth > 0, _CODE)
    return [info.st_dev, info.st_ino, birth]


def _target(value):
    result = {key: value[key] for key in _IDENTITY_FIELDS}
    require(type(result['path']) is str and
            type(result['length']) is int and 0 < result['length'] <= _LIMIT and
            type(result['sha256']) is str and _DIGEST.fullmatch(result['sha256']), _CODE)
    return result


def _private_stamp(files, path):
    node = _info(files, path)
    info = path.lstat()
    return node, (info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _unlink(files, path, stamp):
    parent = files.directory_identity(path.parent)
    require(stamp[0]['kind'] == 'file' and parent[0] == stamp[0]['identity'][0], _CODE)
    if hasattr(files, 'api'):
        from ..storage.windows import local_path

        with files.api.ancestors(path):
            require(files.directory_identity(path.parent) == parent and
                    _private_stamp(files, path) == stamp, _CODE)
            files.api.ok(files.api.DeleteFileW(local_path(path)))
    else:
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            require([info.st_dev, info.st_ino] == parent and
                    _private_stamp(files, path) == stamp, _CODE)
            os.unlink(path.name, dir_fd=fd)
        finally:
            os.close(fd)
    files.sync_directory(path.parent)
    require(files.directory_identity(path.parent) == parent and not present(path), _CODE)


class StagingAttempt:
    """Owns release.zip and an incomplete slot, never an activation receipt."""

    def __init__(self, home, area):
        self.home = home
        self.files = home.files
        self.area = area
        self.name = area.name
        self.archive = area / 'release.zip'
        self.slot = home.slots.root / 'slots' / self.name
        self.uncertain = False

    def _marker(self, filename, identity, target=None):
        value = dict(version=1, operation=self.name, area=self.files.directory_identity(self.area),
                     identity=identity)
        if target is not None:
            value['target'] = _target(target)
        self.files.create(self.area / filename, canonical_bytes(value))

    def _read(self, filename):
        path = self.area / filename
        raw = self.files.read(path, 8192)
        value = decode_canonical(raw)
        fields = {'version', 'operation', 'area', 'identity'}
        if filename == _ARCHIVE:
            fields.add('target')
        require(type(value) is dict and value.keys() == fields and type(value['version']) is int and
                value['version'] == 1 and value['operation'] == self.name and
                value['area'] == self.files.directory_identity(self.area) and
                type(value['identity']) is list and len(value['identity']) == 3, _CODE)
        if filename == _ARCHIVE:
            require(value['target'] == _target(value['target']), _CODE)
        return raw, value

    def download_created(self, description, stream):
        self._marker(_ARCHIVE, _identity(stream, self.files, self.archive), description)

    def expansion_created(self, path):
        require(path == self.slot, _CODE)
        self._marker(_SLOT, _info(self.files, path)['identity'])

    def _drop_marker(self, filename):
        if present(self.area / filename):
            raw, _ = self._read(filename)
            self.files.remove(self.area / filename, raw)

    def _unprepared(self):
        return (any(present(self.area / entry) for entry in _INTENTS) and
                not any(present(self.area / entry) for entry in _PREPARED))

    def _intent(self):
        from ..storage.sqlite import _token
        from .trust import _target as target_name

        intents = [self.area / entry for entry in _INTENTS if present(self.area / entry)]
        require(len(intents) == 1, _CODE)
        raw = self.files.read(intents[0], 8192)
        value = decode_canonical(raw)
        _token(self.name)
        fields = {'version', 'target'}
        if intents[0].name == _INTENTS[0]:
            fields.update(('channel', 'before'))
        else:
            fields.add('operation')
        require(type(value) is dict and value.keys() == fields and type(value['version']) is int and
                value['version'] == 1, _CODE)
        target_name(value['target'])
        if 'before' in value:
            _token(value['channel'])
            before = value['before']
            require(type(before) is dict and set(before) == {'version', 'high_sequence', 'selected', 'recovery'}
                    and before['version'] == 1 and type(before['high_sequence']) is int
                    and before['high_sequence'] > 0, _CODE)
            for pointer in (before['selected'], before['recovery']):
                if pointer is None and before['selected'] is not None:
                    continue
                require(type(pointer) is dict and set(pointer) == {'slot', 'manifest_sha256'} and
                        type(pointer['manifest_sha256']) is str and _DIGEST.fullmatch(pointer['manifest_sha256']), _CODE)
                _token(pointer['slot'])
        else:
            require(value['operation'] == self.name, _CODE)
        return intents[0], raw, value['target']

    def _archive_state(self, target):
        _, marker = self._read(_ARCHIVE)
        recorded = marker['target']
        require(recorded['path'] == target, _CODE)
        stamp = _private_stamp(self.files, self.archive)
        info, (size, _, _) = stamp
        require(info['kind'] == 'file' and info['identity'] == marker['identity'] and
                size <= recorded['length'], _CODE)
        if size < recorded['length']:
            return recorded, stamp, False
        with self.files.read_stream(self.archive, size) as source:
            complete = hashlib.file_digest(source, 'sha256').hexdigest() == recorded['sha256']
        return recorded, stamp, complete

    def _discard_slot(self, has_complete_archive):
        if not present(self.slot):
            self._drop_marker(_SLOT)
            return
        _, marker = self._read(_SLOT)
        root = _info(self.files, self.slot)
        require(root['kind'] == 'directory' and root['identity'] == marker['identity'], _CODE)
        if present(self.home.slots.root / 'runtime.json'):
            _, selection = self.home.slots.selection()
            require(not any(selection[key] and selection[key]['slot'] == self.name
                            for key in ('selected', 'recovery')), _CODE)
        if not any(self.slot.iterdir()):
            remove_empty(self.files, self.slot, root)
        else:
            require(has_complete_archive, _CODE)
            self._remove_members(root)
        self._drop_marker(_SLOT)

    def _remove_members(self, root):
        """A partial file must match the exact prefix of an authenticated ZIP member."""
        from .package import _portable

        files = self.files
        nodes = {}
        with files.read_stream(self.archive, _LIMIT) as source, ZipFile(source) as package:
            items = package.infolist()
            require(len(items) <= 100001, _CODE)
            members = {}
            directories = set()
            for item in items:
                name = _portable(item.filename)
                require(name not in members and not item.is_dir(), _CODE)
                members[name] = item
                directories.update(str(parent) for parent in PurePosixPath(name).parents)
            pending = list(self.slot.iterdir())
            while pending:
                path = pending.pop()
                name = path.relative_to(self.slot).as_posix()
                stamp = _private_stamp(files, path)
                kind = stamp[0]['kind']
                if kind == 'directory':
                    require(name in directories, _CODE)
                    pending.extend(path.iterdir())
                else:
                    require(name in members and stamp[1][0] <= members[name].file_size, _CODE)
                    with files.read_stream(path, members[name].file_size) as existing, package.open(members[name]) as incoming:
                        while chunk := existing.read(1024 * 1024):
                            require(chunk == incoming.read(len(chunk)), _CODE)
                require(_private_stamp(files, path) == stamp, _CODE)
                nodes[path] = stamp
        for path, stamp in sorted(nodes.items(), key=lambda item: len(item[0].parts), reverse=True):
            if stamp[0]['kind'] == 'directory':
                remove_empty(files, path, stamp[0])
            else:
                _unlink(files, path, stamp)
        remove_empty(files, self.slot, root)

    def _reconcile(self, current=None, verify=None, successor=None):
        """Remove a proven partial payload, or move one verified complete ZIP."""
        if not self._unprepared():
            return False
        _, _, target = self._intent()
        record, stamp, complete = self._archive_state(target) if present(self.archive) else (None, None, False)
        self._discard_slot(complete)
        if not complete:
            if stamp is not None:
                _unlink(self.files, self.archive, stamp)
            self._drop_marker(_ARCHIVE)
            return False
        if current is None:
            return False
        if record == _target(current) and successor is not None:
            require(verify is not None, _CODE)
            with self.files.read_stream(self.archive, record['length']) as source:
                verify(source)
            successor._marker(_ARCHIVE, stamp[0]['identity'], record)
            try:
                require(_private_stamp(self.files, self.archive) == stamp, _CODE)
                move(self.files, self.archive, successor.archive, stamp[0], inspect=_info)
            except (OSError, RecordError):
                if not present(successor.archive):
                    successor._drop_marker(_ARCHIVE)
                raise
            self._drop_marker(_ARCHIVE)
            return True
        _unlink(self.files, self.archive, stamp)
        self._drop_marker(_ARCHIVE)
        return False

    def reuse(self, description, verify, *, wanted=True):
        reused = False
        for area in sorted(self.area.parent.iterdir()):
            if area == self.area:
                continue
            prior = StagingAttempt(self.home, area)
            try:
                if not any(present(area / filename) for filename in _INTENTS) or not prior._unprepared():
                    continue
                same = prior._reconcile(description, verify, self if wanted and not reused else None)
                reused = reused or same
            except (OSError, RecordError, ValueError, TypeError, LookupError):
                self.uncertain = True
        return reused

    def failed(self, error):
        try:
            self._reconcile()
        except (OSError, RecordError, ValueError, TypeError, LookupError):
            self.uncertain = True
        if detail := self.advisory():
            if isinstance(error, SpaceError):
                error.diagnostic.update(detail)
            error.staging_diagnostic = detail

    def advisory(self):
        if not self.uncertain:
            return None
        diagnostic = {'leftovers_need_review': True}
        try:
            diagnostic['available_bytes'] = _available(self.home.root)
        except OSError:
            pass
        return diagnostic

    def prepared(self):
        for filename in (_SLOT, _ARCHIVE):
            try:
                self._drop_marker(filename)
            except (OSError, RecordError, ValueError, TypeError, LookupError):
                # A durable preparation remains resumable if housekeeping is interrupted.
                break

    def claim_empty_update_intent(self, claim):
        path = self.area / _INTENTS[0]
        if (self._unprepared() and present(path) and
                not any(present(item) for item in (self.archive, self.slot, self.area / _ARCHIVE, self.area / _SLOT))):
            _, raw, _ = self._intent()
            claim(path, hashlib.sha256(raw).hexdigest())

    def claim_prepared_markers(self, claim):
        for filename in (_SLOT, _ARCHIVE):
            if present(self.area / filename):
                raw, _ = self._read(filename)
                claim(self.area / filename, hashlib.sha256(raw).hexdigest())
