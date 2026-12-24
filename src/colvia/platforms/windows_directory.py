"""Bulk NTFS directory entries for ordinary Work's provisional observations."""
import ctypes as C
from dataclasses import dataclass
import stat
import struct
import sys

from ..codec import require
from ..storage.windows import require_local_content
from .posix import NativeStamp


class DirectoryObservationUnavailable(Exception):
    """The caller must use its existing full observation for this checkpoint."""

    def __init__(self, reason="directory-listing-unavailable"):
        super().__init__(reason)
        self.reason = reason


def report_full_fallback(reason):
    # Diagnostics must never change the outcome, including when stderr is closed.
    try:
        if sys.stderr is not None:
            sys.stderr.write("colvia: full-observation fallback: " + reason + "\n")
    except Exception:
        pass


@dataclass(frozen=True)
class WindowsStamp(NativeStamp):
    attributes: int


_HEADER = struct.Struct("<II6qIIII16s")
_DIRECTORY = 0x10
_REPARSE = 0x400
_NO_MORE_FILES = 18


def listing_stamps(data, directory, volume):
    """Read FILE_ID_EXTD_DIR_INFO records in a GetFileInformationByHandleEx buffer."""
    offset = 0
    while True:
        if offset + _HEADER.size > len(data):
            raise DirectoryObservationUnavailable()
        step, _, created, _, write, change, size, _, attrs, length, _, tag, file_id = _HEADER.unpack_from(data, offset)
        name_start = offset + _HEADER.size
        name_end = name_start + length
        if (not length or length % 2 or name_end > len(data) or
                (step and (step % 8 or step < _HEADER.size + length or offset + step >= len(data)))):
            raise DirectoryObservationUnavailable()
        try:
            name = bytes(data[name_start:name_end]).decode("utf-16-le")
        except UnicodeError as exc:
            raise DirectoryObservationUnavailable() from exc
        if name not in (".", ".."):
            if "/" in name or chr(92) in name or chr(0) in name or size < 0 or not any(file_id):
                raise DirectoryObservationUnavailable()
            require_local_content(attrs)
            if bool(attrs & _REPARSE) != bool(tag):
                raise DirectoryObservationUnavailable()
            if attrs & _REPARSE:
                mode = stat.S_IFLNK
            elif attrs & _DIRECTORY:
                mode = stat.S_IFDIR
            else:
                mode = stat.S_IFREG
            yield name, WindowsStamp(
                directory + "/" + name if directory else name, volume, file_id.hex() + ":" + str(created),
                mode, size, write, change, attrs)
        if not step:
            return
        offset += step


def directory_stamps(api, handle, directory, volume, limit):
    buffer = C.create_string_buffer(65536)
    entries = {}
    # Restart on the same directory handle for the second observation.
    kind = 20  # FileIdExtdDirectoryRestartInfo
    while api.GetFileInformationByHandleEx(handle, kind, buffer, len(buffer)):
        kind = 19  # FileIdExtdDirectoryInfo
        batch = list(listing_stamps(memoryview(buffer).cast("B"), directory, volume))
        for name, stamp in batch:
            require(len(entries) < limit, "observation-entry-limit")
            require(name not in entries, "path-collision")
            entries[name] = stamp
        if not batch and entries:
            raise DirectoryObservationUnavailable()
    if C.get_last_error() != _NO_MORE_FILES:
        raise DirectoryObservationUnavailable()
    return entries
