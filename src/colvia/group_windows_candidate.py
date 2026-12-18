"""Native, disposable Windows check copies. Publication sources are independent."""
import ctypes as C
from contextlib import contextmanager
import hashlib
from uuid import uuid4

from .bodies import body_bytes
from .codec import RecordError, require
from .group_records import windows_path


def _streams(api, handle, *, directory):
    # NTFS regular files have one unnamed data stream. Directories have no
    # data stream unless one has been added. Any additional stream refuses.
    raw = C.create_string_buffer(1024)
    if not api.GetFileInformationByHandleEx(handle, 7, raw, len(raw)):
        require(directory and C.get_last_error() == 38, 'group-candidate-streams-unavailable')
        return
    next_offset = int.from_bytes(raw.raw[:4], 'little')
    size = int.from_bytes(raw.raw[4:8], 'little')
    require(not directory and next_offset == 0 and raw.raw[24:24+size] == '::$DATA'.encode('utf-16-le'),
            'group-candidate-unexpected-stream')


def entries(parts):
    files = {}
    directories = {'.'}
    spellings = {}
    for entry in parts[5]:
        require(entry['kind'] == 'regular', 'group-windows-entry-kind-unsupported')
        path = windows_path(entry['path'])
        pieces = path.split('/')
        for length in range(1, len(pieces) + 1):
            name = '/'.join(pieces[:length])
            require(spellings.setdefault(name.casefold(), name) == name, 'path-collision')
            if length < len(pieces):
                directories.add(name)
        files[path] = entry
    require(files.keys().isdisjoint(directories), 'path-collision')
    return files, directories


def _original(port, entry):
    observer = port.observer
    path = observer.resolve_selected(port.root, entry['path'], verify_path=True)
    require(path is not None, 'group-baseline-file-missing')
    with observer.opened(path, read=True) as (handle, state):
        require(not state['directory'] and state['links'] == 1 and state['size'] == entry['size'],
                'group-baseline-content-changed')
        _streams(port.api, handle, directory=False)
        with port.files._stream_handle(handle) as stream:
            while chunk := stream.read(1024*1024):
                yield chunk


def snapshot(port, root, files, directories):
    """Validate exact names, kinds and bytes and return native stamps."""
    stamps = {}
    observer = port.observer

    def visit(path, relative):
        is_directory = relative in directories
        with observer.opened(path, read=not is_directory) as (handle, state):
            require(state['directory'] == is_directory, 'group-candidate-content-changed')
            _streams(port.api, handle, directory=is_directory)
            stamps[relative] = observer.stamp(relative, state)
            if is_directory:
                names = observer.names(path, len(files) + len(directories))
                for name in names:
                    logical = windows_path(name if relative == '.' else relative + '/' + name)
                    require(logical in files or logical in directories, 'group-candidate-content-changed')
                    visit(path / name, logical)
                require(names == observer.names(path, max(1, len(names))), 'group-candidate-content-changed')
            else:
                expected = files[relative]
                require(state['links'] == 1 and state['size'] == expected['size'], 'group-candidate-content-changed')
                observed, _ = observer.regular(path, state, limit=expected['size'], mode=expected['mode'],
                                               cancelled=lambda: False)
                require(observed == {k: v for k, v in expected.items() if k != 'path'},
                        'group-candidate-content-changed')

    visit(root, '.')
    require(stamps.keys() == files.keys() | directories, 'group-candidate-content-changed')
    return stamps


def controls(port, trial):
    """Capture only this runner's fixed envelope, never follow reparse points."""
    names = {'.': ['control','files','request.json','scratch','unlisted.txt'],
             'control': ['protected.txt'], 'scratch': []}
    result = {}
    for key in (*names, 'unlisted.txt', 'request.json', 'control/protected.txt'):
        path = trial / key
        with port.observer.opened(path, read=key not in names) as (handle,state):
            directory = key in names
            require(state['directory'] == directory, 'group-check-directory-changed')
            _streams(port.api, handle, directory=directory)
            if directory:
                require(port.observer.names(path, len(names[key])+1) == names[key],
                        'group-check-directory-changed')
            else:
                require(state['links'] == 1, 'group-check-directory-changed')
            result[key] = port.observer.stamp(key, state)
    return result


def remove_checked(port, path, key, expected, directory):
    # Mark only the opened object. A concurrent rename or writer refuses
    # exclusive access. A nonempty directory cannot be recursively removed.
    api = port.api
    with api.ancestors(path), api.opened(path, access=0x80030000, share=0) as handle:
        state = api.state(handle, path)
        current = port.observer.stamp(key, state)
        require(state['directory'] == directory, 'group-check-directory-changed')
        _streams(api, handle, directory=directory)
        if directory:
            # Removing known children changes directory times.
            require((current.volume,current.file_id) == (expected.volume,expected.file_id),
                    'group-check-directory-changed')
        else:
            require(state['links']==1 and current==expected, 'group-check-directory-changed')
        disposition = api.W.BOOL(True)
        api.ok(api.SetFileInformationByHandle(handle, 4, C.byref(disposition), C.sizeof(disposition)))


@contextmanager
def disposable_copy(service, port, parts):
    require(port.locked, 'effect-lock-required')
    records, directories = entries(parts)
    parent = service.authority / 'group-checks'
    try:
        port.files.private_directory(parent)
    except FileNotFoundError:
        port.files.create_directory(parent)
    trial = parent / uuid4().hex
    root = trial / 'files'
    scratch = trial / 'scratch'
    from .group_check_cleanup import retained
    port.files.create_directory(trial)
    retained(trial, 'incomplete')
    for path in (root, scratch):
        port.files.create_directory(path)
    identity = port.files.directory_identity(trial)
    try:
        for name in sorted(directories - {'.'}, key=lambda path: (path.count('/'), path)):
            port.files.create_directory(root / name)
        baseline = {entry['path']: entry for entry in parts[4]}
        bodies = parts[7]
        for name, expected in records.items():
            chunks = body_bytes(bodies[name], service.store.load) if name in bodies else _original(port, baseline[name])
            with port.files.create_stream(root / name) as stream:
                size = 0
                digest = hashlib.sha256()
                for chunk in chunks:
                    size += len(chunk)
                    require(size <= expected['size'], 'group-baseline-content-changed')
                    digest.update(chunk)
                    stream.write(chunk)
                require(size == expected['size'] and digest.hexdigest() == expected['sha256'],
                        'group-baseline-content-changed')
        before = snapshot(port, root, records, directories)
    except OSError as error:
        raise RecordError('group-check-environment-unavailable') from error

    def unchanged():
        try:
            return snapshot(port, root, records, directories) == before
        except (OSError, RecordError):
            return False

    def clean(proof):
        try:
            require(port.files.directory_identity(trial) == identity, 'group-check-directory-changed')
            require(controls(port, trial)==proof, 'group-check-directory-changed')
            for key in records:
                remove_checked(port, root/key, key, before[key], False)
            for key in sorted(directories, key=lambda k: len((root/k).parts), reverse=True):
                remove_checked(port, root/key, key, before[key], True)
            for key in ('control/protected.txt','request.json','unlisted.txt'):
                remove_checked(port, trial/key, key, proof[key], False)
            for key in ('control','scratch','.'):
                remove_checked(port, trial/key, key, proof[key], True)
        except (OSError, RecordError):
            return False
        return True

    yield root, scratch, unchanged, clean
