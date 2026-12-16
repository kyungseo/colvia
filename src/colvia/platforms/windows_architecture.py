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


def require_group_x64(error='group-platform-unqualified'):
    architecture = native_windows_architecture()
    require(architecture != 'arm64', 'group-windows-arm64-unavailable')
    require(architecture == 'x64', error)


_GROUP_TYPES = {0x8664: 'x64', 0xAA64: 'arm64'}


class _ProcessMachine(C.Structure):
    _fields_ = [('machine', C.c_uint16), ('reserved', C.c_uint16), ('attributes', C.c_uint32)]


def native_group_process(process=None):
    """Return a native, non-hybrid process type for an owned Windows handle."""
    if sys.platform != 'win32':
        return None
    try:
        api = C.WinDLL('kernel32', use_last_error=True)
        wow64 = api.IsWow64Process2
        information = api.GetProcessInformation
    except (AttributeError, OSError):
        return None
    api.GetCurrentProcess.argtypes = []
    api.GetCurrentProcess.restype = C.c_void_p
    wow64.argtypes = [C.c_void_p, C.POINTER(C.c_uint16), C.POINTER(C.c_uint16)]
    wow64.restype = C.c_int
    information.argtypes = [C.c_void_p, C.c_int, C.c_void_p, C.c_uint32]
    information.restype = C.c_int
    handle = process if process is not None else api.GetCurrentProcess()
    guest, host = C.c_uint16(), C.c_uint16()
    image = _ProcessMachine()
    if (not handle or not wow64(handle, C.byref(guest), C.byref(host)) or guest.value != 0
            or not information(handle, 9, C.byref(image), C.sizeof(image))):  # ProcessMachineTypeInfo
        return None
    return _GROUP_TYPES.get(host.value) if host.value == image.machine else None


def pe_architecture(stream):
    start = stream.tell()
    try:
        header = stream.read(64)
        if len(header) != 64 or header[:2] != b'MZ':
            return None
        offset = int.from_bytes(header[60:64], 'little')
        if not 64 <= offset <= 1024 * 1024:
            return None
        stream.seek(offset)
        pe = stream.read(6)
        if len(pe) != 6 or pe[:4] != b'PE\0\0':
            return None
        return _GROUP_TYPES.get(int.from_bytes(pe[4:], 'little'))
    finally:
        stream.seek(start)


def require_group_architecture(expected=None, error='group-platform-unqualified'):
    architecture = native_group_process()
    require(architecture is not None, error)
    try:
        with open(sys.executable, 'rb') as image:
            require(pe_architecture(image) == architecture, error)
    except OSError:
        require(False, error)
    if expected is not None:
        require(architecture == expected, 'group-plan-host-mismatch')
    if architecture == 'arm64':
        require_windows_protection_build()
    return architecture


def require_group_child(child, executable, architecture):
    require(native_group_process(child.process) == architecture and child.has_image(executable),
            'group-worker-process-architecture-unverified')
