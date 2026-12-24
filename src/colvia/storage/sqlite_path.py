"""Read the Mac SQLite path budget without changing the default VFS."""
from contextlib import closing
from functools import lru_cache
import hashlib
import os
import sqlite3
import sys

from ..codec import require

_JOURNAL_BYTES = len(b'-journal')
# This Mac ARM64 Python embeds SQLite without exporting its VFS symbols.
# The bundled executable and SQLite source ID pin the VFS's observed limit.
_MAC_BUILTIN_SQLITE = (
    b'2026-05-05 10:34:17 c88b22011a54b4f6fbd149e9f8e4de77658ce58143a1af0e3785e4e6475127e9',
    '4ea27c03ca77725ab30d944ca832f310aee8a8be20ff48ae984f7faaf556567f',
    512,
)


@lru_cache(maxsize=1)
def macos_sqlite_path_limit():
    import _sqlite3
    import ctypes as C

    class VFSLayout(C.Structure):
        _fields_ = [('version', C.c_int), ('file_bytes', C.c_int), ('max_path', C.c_int)]

    try:
        with closing(sqlite3.connect(':memory:')) as db:
            python_source = db.execute('SELECT sqlite_source_id()').fetchone()[0].encode('ascii')
    except sqlite3.Error:
        return None
    # A symbol found in the process can belong to Apple's separate SQLite.
    # Confirm it resolves to the SQLite used by Python before reading the VFS.
    extension = getattr(_sqlite3, '__file__', None)
    try:
        library = C.CDLL(extension)
        source_id = library.sqlite3_sourceid
        source_id.argtypes = ()
        source_id.restype = C.c_char_p
        if source_id() == python_source:
            find = library.sqlite3_vfs_find
            find.argtypes = (C.c_char_p,)
            find.restype = C.POINTER(VFSLayout)
            vfs = find(None)
            if bool(vfs) and vfs.contents.version >= 1 and vfs.contents.max_path > 0:
                return vfs.contents.max_path
    except (AttributeError, OSError, ValueError):
        pass
    expected_source, expected_binary, limit = _MAC_BUILTIN_SQLITE
    if sys.platform == 'darwin' and extension is None and python_source == expected_source:
        try:
            with open(sys.executable, 'rb') as executable:
                if hashlib.file_digest(executable, 'sha256').hexdigest() == expected_binary:
                    return limit
        except OSError:
            pass
    return None


def require_macos_sqlite_path(path, *, code='store-path-too-long'):
    if sys.platform != 'darwin':
        return
    need = len(os.fsencode(path)) + _JOURNAL_BYTES
    # Short paths fit the Mac unix VFS used by both supported runtime builds.
    if need > 512:
        limit = macos_sqlite_path_limit()
        require(limit is None or need <= limit, code)
