"""Free space for a particular update write, reported for its actual destination."""
import errno
import os
from contextlib import contextmanager, nullcontext
from pathlib import Path
import shutil
import sqlite3

from ..codec import RecordError


STAGING_ALLOWANCE = 16 * 1024**2


class SpaceError(RecordError):
    def __init__(self, code, path, phase, *, required=None, available=None):
        super().__init__(code)
        volume = _volume(path)
        if os.name == 'nt' and (len(volume) != 3 or volume[1:2] != ':'):
            volume = ''
        self.diagnostic = dict(phase=phase, volume=volume)
        if required is not None:
            self.diagnostic['required_bytes'] = required
        if available is not None:
            self.diagnostic['available_bytes'] = available


def _volume(path, *, strict=False):
    path = Path(path)
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes

        get_volume = ctypes.WinDLL('kernel32').GetVolumePathNameW
        get_volume.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
        get_volume.restype = wintypes.BOOL
        buffer = ctypes.create_unicode_buffer(32768)
        if get_volume(str(path), buffer, len(buffer)):
            return buffer.value
        if strict:
            raise OSError("unknown volume")
    return path.anchor


def require_space(path, required, phase, *, code='update-space-insufficient'):
    try:
        available = _available(path) if phase in ('slot-expand', 'target-download') else shutil.disk_usage(path).free
    except OSError:
        raise SpaceError('update-space-query-unavailable', path, phase, required=required) from None
    if available < required:
        raise SpaceError(code, path, phase, required=required, available=available)


def windows_write_space(home, path, phase):
    return write_space(path, phase) if home.os_name == 'windows' else nullcontext()


@contextmanager
def write_space(path, phase, *, expansion=None):
    try:
        yield
    except (OSError, RecordError, sqlite3.OperationalError) as error:
        unknown_write = getattr(error, 'code', None) in (
            'lifecycle-create-outcome-unknown', 'lifecycle-replace-durability-unknown')
        source = error.__cause__ if unknown_write and isinstance(error.__cause__, OSError) else error
        winerror = getattr(source, 'winerror', None)
        os_error = getattr(source, 'errno', None)
        quota = winerror == 1295 or os_error == getattr(errno, 'EDQUOT', -1)
        insufficient = phase == 'project-backup' and getattr(error, 'code', None) == 'backup-insufficient-space'
        sqlite_full = phase == 'project-backup' and getattr(error, 'sqlite_errorcode', None) == sqlite3.SQLITE_FULL
        if not (quota or insufficient or sqlite_full or os_error == errno.ENOSPC or winerror in (39, 112)):
            raise
        available = required = None
        if not quota and _WINDOWS and (expansion is not None or phase not in ('slot-expand', 'target-download')):
            try:
                available = _available(path)
            except OSError:
                pass
            if expansion is not None:
                required = expansion.remaining
        failure = SpaceError('update-space-insufficient' if insufficient else 'update-disk-full',
                             path, phase, required=required, available=available)
        if quota:
            failure.diagnostic['quota_exceeded'] = True
        raise failure from error


_WINDOWS = os.name == 'nt'


def _available(path):
    if not _WINDOWS:
        return shutil.disk_usage(path).free
    # The caller's quota may be smaller than the free space on the disk.
    import ctypes
    from ctypes import wintypes
    query = ctypes.WinDLL('kernel32', use_last_error=True).GetDiskFreeSpaceExW
    query.argtypes = [wintypes.LPCWSTR] + [ctypes.POINTER(ctypes.c_ulonglong)] * 3
    query.restype = wintypes.BOOL
    available = ctypes.c_ulonglong()
    if not query(str(path), ctypes.byref(available), None, None):
        raise ctypes.WinError(ctypes.get_last_error())
    return available.value


def _cluster_size(path):
    import ctypes
    from ctypes import wintypes
    root = _volume(path, strict=True)
    if not root:
        raise OSError('unknown volume')
    query = ctypes.WinDLL('kernel32', use_last_error=True).GetDiskFreeSpaceW
    query.argtypes = [wintypes.LPCWSTR] + [ctypes.POINTER(wintypes.DWORD)] * 4
    query.restype = wintypes.BOOL
    sectors, size, free, total = (wintypes.DWORD() for _ in range(4))
    if not query(root.rstrip('\\') + '\\', ctypes.byref(sectors), ctypes.byref(size),
                 ctypes.byref(free), ctypes.byref(total)) or not sectors.value or not size.value:
        raise OSError('unknown allocation unit')
    return sectors.value * size.value


class ExpansionSpace:
    """Count a new slot only. The archive is already on disk."""
    interval = 8 * 1024**2
    batch = 128

    def __init__(self, path):
        self.path = path
        self.remaining = STAGING_ALLOWANCE
        self.written = self.entries = 0
        try:
            self.unit = _cluster_size(path) if _WINDOWS else 1
        except OSError:
            raise SpaceError('update-space-query-unavailable', path, 'slot-expand') from None

    def allocated(self, size):
        return (size + self.unit - 1) // self.unit * self.unit

    def check(self):
        require_space(self.path, self.remaining, 'slot-expand', code='package-space-unavailable')
        self.written = self.entries = 0

    def before_file(self, size):
        if _WINDOWS and (self.entries >= self.batch or self.written >= self.interval
                         or (size >= self.interval and self.entries)):
            self.check()

    def progress(self, count):
        self.remaining -= count
        self.written += count
        if _WINDOWS and self.written >= self.interval:
            self.check()

    def finish_file(self, size):
        padding = self.allocated(size) - size
        self.remaining -= padding
        self.written += padding
        self.entries += 1
