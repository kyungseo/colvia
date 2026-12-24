"""Per-user Windows Installed Apps integration for the independent prototype."""
import ctypes
import hashlib
from pathlib import Path
import re
import sys

from ..codec import RecordError, require
from ..platforms.owned_install_files import present
from .uninstall import MARKER, require_default_home

PRODUCT_CODE = 'Colvia.Colvia'
UNINSTALL_FEATURE = 'winget-uninstall-v1'
PACKAGE_LOCK = 'winget/update.lock'
_VALUES = frozenset(('InstallLocation', 'UninstallString', 'QuietUninstallString',
                     'DisplayName', 'Publisher', 'DisplayVersion', 'DisplayIcon',
                     'NoModify', 'NoRepair'))
KEY = r'Software\Microsoft\Windows\CurrentVersion\Uninstall' + chr(92) + PRODUCT_CODE
LIMIT = 48 * 1024 * 1024


def paths(root):
    directory = root / 'winget'
    return directory, directory / 'colvia-uninstall.exe', directory / 'uninstaller.sha256'


def string_command(root):
    return '"' + str(paths(root)[1]) + '" --uninstall'


def owned(key, root, registry):
    location, location_type = registry.QueryValueEx(key, 'InstallLocation')
    uninstall, uninstall_type = registry.QueryValueEx(key, 'UninstallString')
    require(location_type == uninstall_type == registry.REG_SZ and
            location == str(root) and uninstall == string_command(root),
            'winget-registration-is-foreign')


def require_uninstall_version(slot):
    require(UNINSTALL_FEATURE in slot.features, "winget-uninstaller-replacement-required")


def check_activation(home, pointer):
    if home.os_name == "windows" and present(paths(home.root)[0]):
        verify_helper(home)
        registration_snapshot(home.root)
        require_uninstall_version(home.slots.verify(pointer))


def verify_helper(home):
    folder, exe, pin = paths(home.root)
    home.files.private_directory(folder)
    expected = home.files.read(pin, 128)
    require(re.fullmatch(b'[0-9a-f]{64}', expected) is not None, 'winget-uninstaller-pin-invalid')
    with home.files.read_stream(exe, LIMIT) as source:
        actual = hashlib.file_digest(source, 'sha256').hexdigest().encode()
    require(actual == expected, 'winget-uninstaller-changed')
    return expected


def copy_helper(home, source):
    files = home.files
    folder, exe, pin = paths(home.root)
    if not present(folder):
        files.create_directory(folder)
    files.private_directory(folder)
    pinned = files.read(pin, 128) if present(pin) else None
    if pinned is not None and present(exe):
        verify_helper(home)
        return
    with source.open('rb') as stream:
        require(0 < source.stat().st_size <= LIMIT, 'winget-uninstaller-size')
        expected = hashlib.file_digest(stream, 'sha256').hexdigest().encode()
    require(pinned is None or pinned == expected, "winget-uninstaller-replacement-required")
    if not present(exe):
        # Keep Windows provenance streams from the original download.
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        copy = kernel.CopyFileW
        copy.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_int)
        copy.restype = ctypes.c_int
        if not copy(str(source), str(exe), 1):
            raise ctypes.WinError(ctypes.get_last_error())
        files.sync_directory(folder)
    with files.read_stream(exe, LIMIT) as stream:
        actual = hashlib.file_digest(stream, 'sha256').hexdigest().encode()
    require(actual == expected, 'winget-uninstaller-copy-incomplete')
    if pinned is None:
        files.create(pin, expected)
    verify_helper(home)


def synchronize(home, *, register_from=None, removed=False, restore=False):
    """Call while the selected runtime and management state are excluded."""
    if sys.platform != 'win32':
        return
    import winreg
    registry = winreg.HKEY_CURRENT_USER
    access = winreg.KEY_WOW64_64KEY | winreg.KEY_READ | winreg.KEY_WRITE
    try:
        key = winreg.OpenKey(registry, KEY, 0, access)
    except FileNotFoundError:
        key = None
    if removed:
        if key is not None:
            with key:
                snapshot = _registration_values(key, home.root, winreg)
            remove_registration(home.root, snapshot)
        return
    if key is None and restore and present(paths(home.root)[0]):
        register_from = paths(home.root)[1]
    if register_from is None:
        if key is not None:
            with key:
                owned(key, home.root, winreg)
                verify_helper(home)
                slot = home.slots.verify(home.slots.selection()[1]['selected'])
                winreg.SetValueEx(key, 'DisplayVersion', 0, winreg.REG_SZ, slot.release)
                winreg.FlushKey(key)
        return

    require_default_home(home)
    require(not present(home.root / MARKER), 'uninstall-transition-pending')
    slot = home.slots.verify(home.slots.selection()[1]['selected'])
    require_uninstall_version(slot)
    copy_helper(home, Path(register_from))
    lock = home.root / PACKAGE_LOCK
    if not present(lock):
        home.files.create(lock, b"")
    command = string_command(home.root)
    intended = {name: (text, winreg.REG_SZ) for name, text in (
        ('InstallLocation', str(home.root)), ('UninstallString', command),
        ('QuietUninstallString', command), ('DisplayName', 'Colvia'), ('Publisher', 'Colvia'),
        ('DisplayVersion', slot.release), ('DisplayIcon', str(home.root / 'bin/colvia.exe')),
    )}
    intended.update(NoModify=(1, winreg.REG_DWORD), NoRepair=(1, winreg.REG_DWORD))
    with key or winreg.CreateKeyEx(registry, KEY, 0, access) as target:
        try:
            owned(target, home.root, winreg)
        except FileNotFoundError:
            subkeys, count, _ = winreg.QueryInfoKey(target)
            require(subkeys == 0, 'winget-registration-is-foreign')
            for index in range(count):
                name, data, kind = winreg.EnumValue(target, index)
                require(intended.get(name) == (data, kind), 'winget-registration-is-foreign')
        for name, (data, kind) in intended.items():
            winreg.SetValueEx(target, name, 0, kind, data)
        winreg.FlushKey(target)


def _registration_values(key, root, registry):
    owned(key, root, registry)
    subkeys, count, _ = registry.QueryInfoKey(key)
    require(subkeys == 0 and count == len(_VALUES), 'winget-registration-is-foreign')
    values = {name: [data, kind] for name, data, kind in
              (registry.EnumValue(key, index) for index in range(count))}
    require(values.keys() == _VALUES and
            values['QuietUninstallString'] == [string_command(root), registry.REG_SZ] and
            values['DisplayName'] == ['Colvia', registry.REG_SZ] and
            values['Publisher'] == ['Colvia', registry.REG_SZ] and
            values['DisplayIcon'] == [str(root / 'bin/colvia.exe'), registry.REG_SZ] and
            values['NoModify'] == values['NoRepair'] == [1, registry.REG_DWORD] and
            values['DisplayVersion'][1] == registry.REG_SZ and
            isinstance(values['DisplayVersion'][0], str), 'winget-registration-is-foreign')
    return values


def registration_snapshot(root):
    if sys.platform != 'win32':
        return None
    import winreg
    try:
        handle = winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY, 0,
                                winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
    except FileNotFoundError:
        return None
    with handle:
        return _registration_values(handle, root, winreg)


def remove_registration(root, approved):
    current = registration_snapshot(root)
    if current is None:
        return
    require(approved is not None and current == approved, 'winget-registration-review-changed')
    import winreg
    winreg.DeleteKeyEx(winreg.HKEY_CURRENT_USER, KEY, winreg.KEY_WOW64_64KEY)
    require(registration_snapshot(root) is None, 'winget-registration-removal-unconfirmed')


def cache_inventory(home, claim):
    if home.os_name != 'windows':
        return
    folder, exe, pin = paths(home.root)
    if not present(folder):
        return
    digest = verify_helper(home)
    claim(folder)
    claim(exe, digest.decode('ascii'))
    claim(pin, hashlib.sha256(digest).hexdigest())
    lock = home.root / PACKAGE_LOCK
    if present(lock):
        claim(lock, hashlib.sha256(b'').hexdigest())


def synchronize_after_activation(home, *, restore=False):
    # The runtime selection is already committed. Registration can be repaired
    # by re-running the setup for that exact installed version.
    try:
        synchronize(home, restore=restore)
    except (OSError, RecordError) as error:
        return dict(state='winget-registration-deferred',
                    reason=error.code if isinstance(error, RecordError) else 'winget-registration-unavailable')
    return None
