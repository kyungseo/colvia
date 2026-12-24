"""Owner-local UI preferences. The display language never grants Work authority."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
import sys

from .codec import RecordError, canonical_bytes, decode_canonical, require
from .storage.files import platform_files


CHOICES = ("auto", "ko", "en")
_PREFERENCE = "ui-language.json"
_LIMIT = 256
_context = ContextVar("colvia_ui_context", default=None)


@dataclass
class _DisplayContext:
    home: object
    status: dict | None = None


@contextmanager
def ui_scope(home):
    """Bind a verified manager home for this invocation or local UI request."""
    token = _context.set(_DisplayContext(home))
    try:
        yield
    finally:
        _context.reset(token)


def _location():
    context = _context.get()
    if context is not None:
        return context.home.root, context.home.files
    if sys.platform == "win32":
        from .platforms.windows_paths import local_appdata

        return local_appdata() / "Colvia", platform_files()
    if sys.platform == "darwin":
        import os
        import pwd

        root = Path(pwd.getpwuid(os.getuid()).pw_dir) / "Library" / "Application Support" / "Colvia"
        return root, platform_files()
    return None, None


def _system_name():
    import ctypes as ct

    if sys.platform == "win32":
        preferred = ct.WinDLL("kernel32").GetUserPreferredUILanguages
        preferred.argtypes = [ct.c_uint32, ct.POINTER(ct.c_uint32), ct.c_wchar_p, ct.POINTER(ct.c_uint32)]
        preferred.restype = ct.c_int
        count, size = ct.c_uint32(), ct.c_uint32()
        names = 0x8  # MUI_LANGUAGE_NAME
        if preferred(names, ct.byref(count), None, ct.byref(size)) and 1 < size.value <= 16384:
            buffer = ct.create_unicode_buffer(size.value)
            if preferred(names, ct.byref(count), buffer, ct.byref(size)) and count.value:
                return buffer.value
    if sys.platform == "darwin":
        cf = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        cf.CFLocaleCopyPreferredLanguages.argtypes = []
        cf.CFLocaleCopyPreferredLanguages.restype = ct.c_void_p
        cf.CFArrayGetCount.argtypes = [ct.c_void_p]
        cf.CFArrayGetCount.restype = ct.c_long
        cf.CFArrayGetValueAtIndex.argtypes = [ct.c_void_p, ct.c_long]
        cf.CFArrayGetValueAtIndex.restype = ct.c_void_p
        cf.CFStringGetCString.argtypes = [ct.c_void_p, ct.c_char_p, ct.c_long, ct.c_uint32]
        cf.CFStringGetCString.restype = ct.c_ubyte
        cf.CFRelease.argtypes = [ct.c_void_p]
        cf.CFRelease.restype = None
        languages = cf.CFLocaleCopyPreferredLanguages()
        if languages:
            try:
                if cf.CFArrayGetCount(languages):
                    first = cf.CFArrayGetValueAtIndex(languages, 0)
                    buffer = ct.create_string_buffer(256)
                    if first and cf.CFStringGetCString(first, buffer, len(buffer), 0x08000100):
                        return buffer.value.decode("utf-8")
            finally:
                cf.CFRelease(languages)
    return None


def _automatic_language():
    try:
        name = _system_name()
    except (OSError, AttributeError, ValueError):
        return "en"
    return "ko" if name and name.lower().replace("_", "-").split("-", 1)[0] == "ko" else "en"


def ui_preference():
    """Return the explicit choice, or auto for a missing or unreadable preference."""
    try:
        root, files = _location()
        if root is not None and files.exists(root / _PREFERENCE):
            files.private_directory(root)
            record = decode_canonical(files.read(root / _PREFERENCE, _LIMIT))
            if (type(record) is dict and set(record) == {"version", "language"}
                    and type(record["version"]) is int and record["version"] == 1
                    and record["language"] in CHOICES):
                return record["language"]
    except (OSError, KeyError, TypeError, RecordError):
        pass
    return "auto"


def set_ui_preference(choice):
    """Change only the preference in the current owner's established home."""
    require(choice in CHOICES, "ui-language-invalid")
    root, files = _location()
    require(root is not None, "ui-language-unavailable")
    files.private_directory(root)
    path = root / _PREFERENCE
    raw = canonical_bytes({"version": 1, "language": choice})
    with files.exclusion(root / "management.lock"):
        if files.exists(path):
            before = files.read(path, _LIMIT)
            if before != raw:
                files.replace(path, raw, before, limit=_LIMIT)
        elif choice != "auto":
            files.create(path, raw)
    context = _context.get()
    if context is not None:
        context.status = None
    return language_status()


def ui_language():
    return language_status()["language"]


def ui_text(ko, en):
    return ko if ui_language() == "ko" else en


def language_status():
    context = _context.get()
    if context is not None and context.status is not None:
        return context.status.copy()
    preference = ui_preference()
    language = _automatic_language() if preference == "auto" else preference
    status = {"preference": preference, "language": language}
    if context is not None:
        context.status = status
    return status.copy()
