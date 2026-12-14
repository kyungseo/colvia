"""Run one already recorded, user-local notification outside the Work process."""
import hashlib
import os
import re
import subprocess
import time
import uuid

from .codec import canonical_bytes, decode_canonical, require
from .platforms.owned_install_files import present

DIRECTORY = 'notice-dispatch'
LIFETIME_NS = 60 * 10**9


def read(home, path):
    raw = home.files.read(path, 1024)
    value = decode_canonical(raw)
    require(type(value) is dict and set(value) == {'nonce', 'route', 'expires_ns', 'selection'} and
            path.suffix == '.json' and _hex(path.stem, 32) and _hex(value['nonce'], 32) and
            _hex(value['route'], 64) and value['route'][:32] == path.stem and
            _hex(value['selection'], 64) and type(value['expires_ns']) is int and value['expires_ns'] > 0,
            'notice-dispatch-invalid')
    return raw, value


def _hex(value, length):
    return type(value) is str and re.fullmatch('[0-9a-f]{%d}' % length, value) is not None


def prepare(home, digest):
    """Caller owns the management lock and just published the opaque event."""
    directory = home.root / DIRECTORY
    if not present(directory):
        home.files.create_directory(directory)
    home.files.private_directory(directory)
    nonce = uuid.uuid4().hex
    raw = canonical_bytes(dict(nonce=nonce, route=digest, expires_ns=time.time_ns() + LIFETIME_NS,
                               selection=hashlib.sha256(home.slots.selection()[0]).hexdigest()))
    home.files.create(directory / (digest[:32] + '.json'), raw)
    return nonce


def start(entry, event, nonce):
    require(_hex(event, 32) and _hex(nonce, 32), 'notice-dispatch-invalid')
    home = entry.home
    slot = entry.lease.verified
    location = home.slots.root / 'slots' / slot.slot
    files = home.files
    entry.lease.check()
    raw = files.read(location / 'manifest.json', 4 * 1024**2)
    require(hashlib.sha256(raw).hexdigest() == slot.manifest_sha256, 'slot-manifest-mismatch')
    name = 'native/colvia.exe' if home.os_name == 'windows' else 'native/colvia'
    manifest = {item['path']:item for item in decode_canonical(raw)['inventory']}
    binary = location / name
    body = files.read(binary, 64 * 1024**2)
    require(name in manifest and manifest[name]['mode'] == '100755' and
            len(body) == manifest[name]['size'] and hashlib.sha256(body).hexdigest() == manifest[name]['sha256'],
            'native-entry-changed')
    entry.lease.check()
    if home.os_name == 'windows':
        options = dict(creationflags=subprocess.DETACHED_PROCESS)
    else:
        options = dict(start_new_session=True)
    # In particular, inherit no chat identity, provider credentials or terminal handles.
    keep = {'SYSTEMROOT', 'WINDIR', 'USERPROFILE', 'LOCALAPPDATA', 'TEMP', 'TMP', 'HOME', 'LANG'}
    environment = {k:v for k,v in os.environ.items() if k.upper() in keep}
    subprocess.Popen([str(binary), '--management-root', str(home.root), 'manage', 'notice-auto-deliver',
                      event, nonce], cwd=home.root, env=environment, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, **options)
    return 'queued'


def deliver(entry, event, nonce):
    from .notice_defaults import preference
    from .notice_routes import NoticeRoutes
    from .notice_manager import NoticeScope, receiver
    from .managed_entry import ManagedEntry, authority_for_project
    from .platforms.windows_notices import WindowsNotices

    require(_hex(event, 32) and _hex(nonce, 32), 'notice-dispatch-invalid')
    home = entry.home
    files = home.files
    directory = home.root / DIRECTORY
    path = directory / (event + '.json')
    with files.exclusion(home.root / 'management.lock', timeout=0.15):
        if not files.exists(path):
            return 'already-attempted'
        files.private_directory(directory)
        raw, ticket = read(home, path)
        require(nonce == ticket['nonce'], 'notice-dispatch-invalid')
        files.remove(path, raw)
        now = time.time_ns()
        if not now < ticket['expires_ns'] <= now + LIFETIME_NS or preference(home) != 'auto':
            return 'skipped'
        selection = hashlib.sha256(home.slots.selection()[0]).hexdigest()
        if ticket['selection'] != selection:
            return 'skipped'
        route = NoticeRoutes(home).read(event)
        require(route['version'] == 2 and
                hashlib.sha256(canonical_bytes(route)).hexdigest() == ticket['route'], 'notice-dispatch-invalid')
        if isinstance(entry, ManagedEntry):
            authority = authority_for_project(entry, route['project'])
            pointer = authority.pointer_value()
            if (pointer['instance'], pointer['generation']) != (route['instance'], route['generation']):
                return 'skipped'
    port = receiver(home)
    scope = None
    try:
        if isinstance(port, WindowsNotices):
            port.prepare_branded_emission = True
            if isinstance(entry, ManagedEntry):
                scope = NoticeScope()
                authority._notice_scope = scope
                if entry._take_verified_lease(authority, home.slots, entry.pointer) is not None:
                    port._notice_scope = scope
        elif not hasattr(port, 'emit_automatic'):
            port.check(port.receiver_identity)
        def enabled():
            return preference(home) == 'auto'
        if not enabled():
            return 'skipped'
        if isinstance(port, WindowsNotices):
            return port.emit_bound(event, ticket['route'], before_post=enabled)
        if hasattr(port, 'emit_automatic'):
            return port.emit_automatic(event, lease=entry.lease, before_post=enabled)
        if hasattr(port, 'emit_bound'):
            return port.emit_bound(event, ticket['route'])
        return port.emit(event)
    finally:
        if scope is not None:
            scope.close()
