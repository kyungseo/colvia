"""Explicit working files, independent of immutable approvals and restore proofs."""
from contextlib import contextmanager
import os
from pathlib import Path
import sys
from unicodedata import normalize

from .adapters.git import read_file
from .codec import decode_canonical, require
from .knowledge import PROFILE_LIMIT, document_path, validate
from .platforms.observation_port import file_stamp, location
from .platforms.owned_install_files import present
from .pseudonym_limits import COPY_LIMIT
from .support_report import _destination, _validate_folder


REFUSED = 'copy-export-unavailable'


def _key(path):
    return normalize('NFC', str(path)).casefold()


def _outside_search(home, path):
    """Cover every project's registered external folders, not just this view.

    Relative folders and automatic project documents are under connected
    roots, already excluded by the ancestor check. Compare both spellings
    and persistent identities in case a selected folder was renamed.
    """
    parents = {_key(p) for p in path.parents}
    identities = None
    with os.scandir(home.root) as records:
        for item in records:
            if not (item.name.startswith('knowledge-') and item.name.endswith('.json')):
                continue
            require(item.is_file(follow_symlinks=False), REFUSED)
            data = decode_canonical(home.files.read(Path(item.path), PROFILE_LIMIT))
            require(type(data) is dict and type(data.get('folders', [])) is list
                    and 'catalog' in data, REFUSED)
            validate(data['catalog'])
            require(all(_key(row['path']) != _key(path)
                        for row in data['catalog']['documents']), REFUSED)
            for pin in data.get('folders', []):
                require(type(pin) is dict and type(pin.get('path')) is str
                        and type(pin.get('identity')) is list and len(pin['identity']) == 2
                        and all(type(n) is str for n in pin['identity']), REFUSED)
                folder = Path(pin['path'])
                require(folder.is_absolute() == (pin.get('external') is True)
                        and _key(folder) not in parents, REFUSED)
                if identities is None:
                    identities = set()
                    for parent in path.parents:
                        if parent == parent.parent:
                            continue
                        node = location(parent)
                        identities.add((str(node.volume), str(node.file_id)))
                require(tuple(pin['identity']) not in identities, REFUSED)


def _filename(path):
    require(path.suffix.lower() in ('.txt', '.md') and not path.name.startswith('.')
            and all(ch.isprintable() for ch in str(path)) and document_path(str(path)) == path,
            REFUSED)


def _verified(path, parent, body, *, previous=None):
    stamp = file_stamp(path)
    require((previous is None or stamp == previous)
            and read_file(path, COPY_LIMIT) == body and stamp == file_stamp(path)
            and location(path.parent) == parent, REFUSED)
    return stamp


@contextmanager
def _scope(store, copy, path, *, local=False):
    _filename(path)
    home = store.entry.home
    with store.access() as scope:
        require(_key(path) != _key(copy.source), REFUSED)
        require(store._read(*scope, copy.commitment, local=local) == copy, REFUSED)
        # A concurrent catalog publication must not add the folder during
        # creation. No shell, dialog or interaction while the lock is held.
        with home.files.exclusion(home.root / 'management.lock'):
            parent = location(path.parent)
            _validate_folder(path.parent, home, store.project)
            _outside_search(home, path)
            yield home, parent
            require(parent == location(path.parent), REFUSED)
            _validate_folder(path.parent, home, store.project)
            _outside_search(home, path)


def save(store, copy, path, body, *, restored=False):
    """Write once, without opening a pre-existing file, then check by name."""
    raw = body.encode()
    require(0 < len(raw) <= COPY_LIMIT and (restored or copy.text == body), REFUSED)
    with _scope(store, copy, path, local=restored) as (home, parent):
        require(not present(path), REFUSED)
        # Index only the verified private result. Subsequent changes to the
        # exported working file must not invalidate unrelated portal lookups.
        if restored:
            store._save_result(home.files, copy, raw)
        with _destination(path.parent, home, store.project, require_empty=False) as (_, create):
            require(location(path.parent) == parent, REFUSED)
            with create(path.name) as stream:
                require(location(path.parent) == parent, REFUSED)
                _validate_folder(path.parent, home, store.project)
                require(stream.write(raw) == len(raw), REFUSED)
                stream.flush()
                stream.seek(0)
                require(stream.read(len(raw)+1) == raw, REFUSED)
            stamp = _verified(path, parent, raw)
    return parent, stamp


def verify(store, copy, path, body, proof):
    with _scope(store, copy, path, local=True) as (_, parent):
        require(parent == proof[0], REFUSED)
        _verified(path, parent, body.encode(), previous=proof[1])


def reveal(path):
    """Select the verified item. Never execute the file or pass it to a shell."""
    if sys.platform == 'darwin':
        import subprocess
        script = """ObjC.import('AppKit');
        var b = $.NSFileHandle.fileHandleWithStandardInput.readDataToEndOfFile;
        var p = $.NSString.alloc.initWithDataEncoding(b, 4);
        if (!$.NSWorkspace.sharedWorkspace.selectFileInFileViewerRootedAtPath(p, '')) throw Error('folder');"""
        result = subprocess.run(['/usr/bin/osascript', '-l', 'JavaScript', '-e', script],
                                input=str(path).encode(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                env={'PATH':'/usr/bin:/bin'}, timeout=8, check=False)
        require(result.returncode == 0, REFUSED)
    elif os.name == 'nt':
        import ctypes as c
        shell, ole = c.WinDLL('shell32'), c.WinDLL('ole32')
        ole.CoInitializeEx.argtypes = [c.c_void_p, c.c_ulong]
        code = ole.CoInitializeEx(None, 2)
        require(code in (0, 1), REFUSED)
        item = c.c_void_p()
        try:
            shell.SHParseDisplayName.argtypes = [c.c_wchar_p, c.c_void_p, c.POINTER(c.c_void_p),
                                                 c.c_ulong, c.c_void_p]
            shell.SHOpenFolderAndSelectItems.argtypes = [c.c_void_p, c.c_uint, c.c_void_p, c.c_ulong]
            require(shell.SHParseDisplayName(str(path), None, c.byref(item), 0, None) == 0
                    and item.value and shell.SHOpenFolderAndSelectItems(item, 0, None, 0) == 0, REFUSED)
        finally:
            if item.value:
                ole.CoTaskMemFree(item)
            ole.CoUninitialize()
    else:
        require(False, REFUSED)
