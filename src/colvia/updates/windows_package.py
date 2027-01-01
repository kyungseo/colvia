"""Per-user Windows Installed Apps registration and verified helper updates."""
import ctypes
import hashlib
from io import BytesIO
from pathlib import Path
import re
import sys

from ..codec import RecordError, canonical_bytes, decode_canonical, require
from ..platforms.owned_install_files import present
from ..platforms.windows_architecture import pe_architecture
from .uninstall import MARKER, require_default_home

PRODUCT_CODE = 'Colvia.Colvia'
UNINSTALL_FEATURE = 'winget-uninstall-v1'
PACKAGE_LOCK = 'winget/update.lock'
_NATIVE = 'native/colvia-uninstall.exe'
_FEATURE = 'winget-uninstall-v2'
_PENDING = 'winget/uninstaller-update.json'
_CHANGED = 'winget-uninstaller-replacement-changed'
_REQUIRED = 'winget-uninstaller-replacement-required'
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


def require_uninstall_version(slot):
    require(UNINSTALL_FEATURE in slot.features, _REQUIRED)


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _slot_helper(home, pointer, slot, download=None):
    """Only a member of the verified slot may replace an existing executable."""
    require_uninstall_version(slot)
    directory = home.slots.root / 'slots' / pointer['slot']
    source = directory / _NATIVE
    if not present(source):
        from .release_targets import install_path
        ordinary = f'colvia-windows-{home.slots.architecture}.zip'
        require(_FEATURE not in slot.features and
                not (download and download['path'].startswith('release-colvia-windows-')) and
                (not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', slot.release) or
                 install_path(ordinary, slot.release) == ordinary), _REQUIRED)
        return None
    raw = home.files.read(directory / 'manifest.json', 4 * 1024 * 1024)
    require(pointer == dict(slot=slot.slot, manifest_sha256=slot.manifest_sha256) and
            _digest(raw) == slot.manifest_sha256, _CHANGED)
    manifest = decode_canonical(raw)
    item = next((i for i in manifest['inventory'] if i['path'] == _NATIVE), None)
    require(item and item['kind'] == 'regular' and item['mode'] == '100755' and
            0 < item['size'] <= LIMIT, _REQUIRED)
    image = home.files.read(source, item['size'])
    require(len(image) == item['size'] and _digest(image) == item['sha256'], _CHANGED)
    offset = int.from_bytes(image[60:64], 'little')
    require(pe_architecture(BytesIO(image)) == home.architecture and
            image[offset + 24:offset + 26] == b'\x0b\x02', 'winget-uninstaller-image-invalid')
    return image


def check_activation(home, pointer, *, download=None):
    if home.os_name != 'windows':
        return
    if not present(paths(home.root)[0]):
        # A missing cache is normal only when Installed Apps has no entry.
        require(registration_snapshot(home.root) is None, _REQUIRED)
        return
    verify_helper(home)
    registration_snapshot(home.root)
    _slot_helper(home, pointer, home.slots.verify(pointer), download)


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
    require(not present(exe) or not source.samefile(exe), 'winget-uninstaller-pin-invalid')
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


def _intended(root, release, registry):
    command = string_command(root)
    values = {name: [text, registry.REG_SZ] for name, text in (
        ('InstallLocation', str(root)), ('UninstallString', command),
        ('QuietUninstallString', command), ('DisplayName', 'Colvia'), ('Publisher', 'Colvia'),
        ('DisplayVersion', release), ('DisplayIcon', str(root / 'bin/colvia.exe')),
    )}
    values.update(NoModify=[1, registry.REG_DWORD], NoRepair=[1, registry.REG_DWORD])
    return values


def _registration_values(key, root, registry, *, creating=None):
    subkeys, count, _ = registry.QueryInfoKey(key)
    require(not subkeys and count <= len(_VALUES), 'winget-registration-is-foreign')
    values = {name: [data, kind] for name, data, kind in
              (registry.EnumValue(key, index) for index in range(count))}
    if creating is not None and count < len(_VALUES):
        # Resume only an interrupted prefix of our own first registration.
        require(values == dict(list(creating.items())[:count]), 'winget-registration-is-foreign')
    else:
        require(values.keys() == _VALUES and isinstance(values['DisplayVersion'][0], str) and
                values == _intended(root, values['DisplayVersion'][0], registry),
                'winget-registration-is-foreign')
    return values


def _snapshot(root, *, creating=None):
    import winreg
    try:
        handle = winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY, 0,
                                winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
    except FileNotFoundError:
        return None
    with handle:
        return _registration_values(handle, root, winreg, creating=creating)


def registration_snapshot(root):
    if sys.platform != 'win32':
        return None
    require(not present(root / _PENDING), 'winget-uninstaller-replacement-pending')
    return _snapshot(root)


def _publish(home, image, selected, before, intended, creating, *, fresh):
    """Resume forward only. The journal never supplies executable bytes or paths."""
    files = home.files
    folder, exe, pin = paths(home.root)
    pending = home.root / _PENDING
    digest = _digest(image)
    parent = files.directory_identity(folder)
    registration = None if before is None else _digest(canonical_bytes(before))

    def intent(previous, registered):
        return canonical_bytes(dict(version=1, directory=parent, selection=_digest(selected),
                                    previous=previous, target=digest, registration=registered))

    def stable():
        require(home.slots.selection()[0] == selected and files.directory_identity(folder) == parent and
                _snapshot(home.root, creating=creating) == before, _CHANGED)

    if present(pending):
        record = files.read(pending)
        journal = decode_canonical(record)
        require(isinstance(journal, dict), _CHANGED)
        previous, original = journal.get('previous'), journal.get('registration')
        require(all(value is None or (isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value))
                    for value in (previous, original)) and record == intent(previous, original), _CHANGED)
    else:
        original = registration
        if fresh and before is None and not present(pin) and not present(exe):
            previous = None
        else:
            previous = verify_helper(home).decode()
            if previous == digest and before is not None:
                return None
        stable()
        record = intent(previous, original)
        files.create(pending, record)
    live = files.read(exe, LIMIT) if present(exe) else None
    pinned = files.read(pin, 128) if present(pin) else None
    if registration != original:
        # A stopped write may already have published all or part of our key.
        require(live == image and pinned == digest.encode() and
                (before == intended or (original is None and creating and before is not None and
                                       before == dict(list(intended.items())[:len(before)]))), _CHANGED)
    if previous is None:
        require(original is None and creating, _CHANGED)
    expected = previous.encode() if previous is not None else None
    if live != image:
        require(pinned == expected and
                (None if live is None else _digest(live)) == previous, _CHANGED)
        stable()
        require(files.read(pending) == record, _CHANGED)
        if previous is None:
            require(not present(pin), _CHANGED)
            files.create(exe, image)
        else:
            require(files.read(pin, 128) == pinned, _CHANGED)
            files.replace(exe, image, live, limit=LIMIT)
    if pinned != digest.encode():
        require(pinned == expected, _CHANGED)
        stable()
        require(files.read(pending) == record and files.read(exe, LIMIT) == image, _CHANGED)
        if previous is None:
            files.create(pin, digest.encode())
        else:
            files.replace(pin, digest.encode(), pinned)
    return record


def _check_bridge(home, operation, receipt, selected):
    """Only a completed, ordinary upgrade by a legacy manager can be finished."""
    from ..manager_entry import update_configuration
    from .package import descriptor
    from .reauthentication import forward_allowed
    from .recovered_reinstall import _completion
    from .release import ReleaseUpdate, _activation_children

    error = 'winget-registration-update-not-confirmed'
    files = home.files
    raw, state = home.slots.selection()
    require(state['selected'] == selected and selected['slot'] == operation and
            state['recovery'] is not None, error)
    forward_allowed(home, operation)
    area = home.root / 'operations' / operation
    files.private_directory(area)
    require(not any(present(home.root / name) for name in
                    (MARKER, 'native-update.json', 'notice-app.pending')) and
            not present(area / 'rollback-completed.json'), error)
    config = update_configuration(home)
    plan, actual = ReleaseUpdate(home, None, channel=config['channel'])._read(operation)
    require(receipt == actual, 'release-review-changed')
    before = plan['before']
    download = plan['download']
    info = descriptor(download['custom'], channel=config['channel'], os_name=home.os_name,
                      architecture=home.architecture)
    require(plan['version'] == 1 and plan['unchanged'] is False and plan['replacement'] is False and
            plan['target'] == selected and before['selected'] == state['recovery'] and
            download['path'] == config['target'] == f'colvia-windows-{home.architecture}.zip' and
            info['release'] == '0.7.2' and info['manifest_sha256'] == selected['manifest_sha256'] and
            type(before['high_sequence']) is int and
            before['high_sequence'] < state['high_sequence'] == info['sequence'], error)
    intent = dict(version=1, before=before, channel=config['channel'], target=download['path'])
    require(files.read(area / 'download-intent.json') == canonical_bytes(intent), error)
    completed = [child for child in _activation_children(home, plan)
                 if files.exists(child / 'completed.json')]
    require(len(completed) == 1, error)
    _completion(files, completed[0], before, state, recovery=False)
    prior = home.slots.verify(state['recovery'])
    require(prior.release in ('0.7.0', '0.7.1') and prior.sequence <= before['high_sequence'], error)
    return raw, prior.release


def finish_registration(home, operation, receipt, selected):
    """Finish the legacy manager's confirmed upgrade without activating any slot."""
    from contextlib import ExitStack

    require(sys.platform == 'win32' and home.os_name == 'windows', 'winget-windows-required')
    import winreg

    root, files = home.root, home.files
    folder = paths(root)[0]
    lock = root / PACKAGE_LOCK
    with ExitStack() as locks:
        # Use the updater's lock order. Do not create a lock or registration.
        locked = present(folder) and present(lock)
        if locked:
            files.private_directory(folder)
            require(files.read(lock, 1) == b'', _CHANGED)
            locks.enter_context(files.exclusion(lock))
        locks.enter_context(files.exclusion(root / 'management.lock'))
        locks.enter_context(files.exclusion(home.slots.root / 'runtime.lock', shared=True))
        try:
            raw, previous = _check_bridge(home, operation, receipt, selected)
        except (KeyError, TypeError, AttributeError, IndexError) as error:
            raise RecordError('winget-registration-update-not-confirmed') from error
        registration = _snapshot(root)
        if registration is None:
            require(not present(root / _PENDING), _CHANGED)
            return dict(state='skipped')
        require(locked and registration['DisplayVersion'][0] in (previous, '0.7.2'), _CHANGED)
        synchronize(home, bridge=(raw, registration))
        require(registration_snapshot(root) == _intended(root, '0.7.2', winreg) and
                home.slots.selection()[0] == raw, _CHANGED)
        return dict(state='finished')


def synchronize(home, *, register_from=None, removed=False, restore=False, bridge=None):
    """Call while the selected runtime and management state are excluded."""
    if sys.platform != 'win32':
        return
    import winreg
    root, files = home.root, home.files
    if removed:
        remove_registration(root, registration_snapshot(root))
        return
    folder = paths(root)[0]
    explicit = register_from is not None
    if not explicit and not present(folder):
        require(registration_snapshot(root) is None, 'winget-registration-is-foreign')
        return
    require_default_home(home)
    require(not present(root / MARKER), 'uninstall-transition-pending')
    selected, state = home.slots.selection()
    pointer = state['selected']
    slot = home.slots.verify(pointer)
    image = _slot_helper(home, pointer, slot)
    intended = _intended(root, slot.release, winreg)
    creating = intended if explicit or restore else None
    pending = root / _PENDING
    # An incomplete key is recoverable only for an interrupted first write.
    before = _snapshot(root, creating=creating if present(pending) or image is None else None)
    if bridge is not None:
        require(bridge == (selected, before) and image is not None and _FEATURE in slot.features and
                slot.release == '0.7.2' and slot.sequence == state['high_sequence'], _CHANGED)
    if before is None and not creating:
        require(not present(pending), _CHANGED)
        return
    if not present(folder):
        require(before is None and explicit, _CHANGED)
        files.create_directory(folder)
    files.private_directory(folder)
    identity = files.directory_identity(folder)
    record = None
    if image is not None:
        record = _publish(home, image, selected, before, intended, creating, fresh=explicit)
    elif explicit:
        require(not present(pending), _CHANGED)
        copy_helper(home, Path(register_from))
    else:
        require(not present(pending), _CHANGED)
    checked = verify_helper(home)
    require(image is None or checked == _digest(image).encode(), _CHANGED)
    lock = root / PACKAGE_LOCK
    if creating and not present(lock):
        files.create(lock, b'')
    require(home.slots.selection()[0] == selected and files.directory_identity(folder) == identity and
            (files.read(pending) == record if record is not None else not present(pending)) and
            _snapshot(root, creating=creating) == before, _CHANGED)
    if bridge is not None and record is None and before == intended:
        return
    access = winreg.KEY_WOW64_64KEY | winreg.KEY_READ | winreg.KEY_WRITE
    open_key = winreg.OpenKey if before is not None else winreg.CreateKeyEx
    with open_key(winreg.HKEY_CURRENT_USER, KEY, 0, access) as target:
        current = _registration_values(target, root, winreg, creating=creating)
        require(current == (before or {}), _CHANGED)
        for name, (data, kind) in intended.items():
            if current.get(name) != [data, kind]:
                winreg.SetValueEx(target, name, 0, kind, data)
        winreg.FlushKey(target)
    require(_snapshot(root) == intended and verify_helper(home) == checked and
            home.slots.selection()[0] == selected and files.directory_identity(folder) == identity,
            'winget-registration-unconfirmed')
    if record is not None:
        files.remove(pending, record)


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
    require(not present(home.root / _PENDING), 'winget-uninstaller-replacement-pending')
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
