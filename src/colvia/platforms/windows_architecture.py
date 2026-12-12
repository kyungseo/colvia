"""Check the native host as well as the executing Windows process architecture."""
import ctypes as C
import sys

from ..codec import require


def require_windows_protection_build():
    require(sys.platform == 'win32' and sys.getwindowsversion().build >= 26300,
            'scoped-git-windows-build-unqualified')


def native_windows_architecture():
    if sys.platform != 'win32':
        return None
    try:
        api = C.WinDLL('kernel32', use_last_error=True)
        query = api.IsWow64Process2
    except (AttributeError, OSError):
        return None
    api.GetCurrentProcess.argtypes = []
    api.GetCurrentProcess.restype = C.c_void_p
    query.argtypes = [C.c_void_p, C.POINTER(C.c_ushort), C.POINTER(C.c_ushort)]
    query.restype = C.c_int
    process, machine = C.c_ushort(), C.c_ushort()
    if not query(api.GetCurrentProcess(), C.byref(process), C.byref(machine)) or process.value != 0:
        return None
    return {0x8664: 'x64', 0xAA64: 'arm64'}.get(machine.value)


def native_x64():
    return native_windows_architecture() == 'x64'
