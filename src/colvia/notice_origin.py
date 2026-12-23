"""Optional, local navigation for a single installed notification request.

The invoking user conversation opts in with a surface hint. Neither that hint
nor a session environment variable is authorization to run or accept anything.
"""
import hashlib
import os
import re
import stat
import uuid

from .codec import canonical_bytes, decode_canonical, require

CLIENTS = ('codex-app', 'codex-cli', 'claude-desktop', 'claude-cli')
_DIRECTORY = 'notice-origins'
_INVALID = 'notice-origin-invalid'
_LIMIT = 1024


def _session(value):
    return (isinstance(value, str) and
            re.fullmatch('[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[89ab][a-f0-9]{3}-[a-f0-9]{12}', value)
            and str(uuid.UUID(value)) == value)


def _caller(client, env):
    if client not in CLIENTS:
        return None
    codex = env.get('CODEX_THREAD_ID')
    claude = env.get('CLAUDE_CODE_SESSION_ID')
    if bool(codex) == bool(claude):
        return None
    candidate = codex if client.startswith('codex-') else claude
    return candidate if _session(candidate) else None


def _digest(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def _key(store, request):
    # The immutable request includes the delivery, Work and registration link.
    return _digest(dict(project=store.project, instance=store.instance,
                        generation=store.generation, request=request.ref.as_dict()))


def _read(files, path, key):
    require(stat.S_ISREG(path.lstat().st_mode), _INVALID)
    raw = files.read(path, _LIMIT)
    value = decode_canonical(raw)
    require(type(value) is dict and set(value) == {'version', 'key', 'client', 'session_id', 'digest'}
            and type(value['version']) is int and value['version'] == 1 and value['key'] == key
            and value['client'] in CLIENTS and _session(value['session_id']), _INVALID)
    require(value['digest'] == _digest({k: v for k, v in value.items() if k != 'digest'}), _INVALID)
    return value, hashlib.sha256(raw).hexdigest()


def remember(home, delivery, delivery_id, receipt, client):
    """Run only after the authorized start succeeds. Never invite a retry."""
    try:
        session = _caller(client, os.environ)
        if session is None:
            return
        from .delivery.service import prepared_key
        store = delivery.store
        ref = store.head(prepared_key(delivery_id))
        request = delivery.obj(ref)
        if (ref.kind != 'delivery.request' or request.payload['delivery'] != delivery_id or
                request.payload['receiver'] is None or
                receipt != delivery.service._receipt('delivery-start', request.payload['work'], ref)):
            return
        key = _key(store, request)
        value = dict(version=1, key=key, client=client, session_id=session)
        value['digest'] = _digest(value)
        files = home.files
        directory = home.root / _DIRECTORY
        with files.exclusion(home.root / 'management.lock', timeout=0.15):
            if not directory.exists():
                files.create_directory(directory)
            files.private_directory(directory)
            files.create(directory / (key + '.json'), canonical_bytes(value))
    except Exception:
        # Navigation is optional. A committed delivery remains committed.
        return


def resolve(home, store, request, workspace):
    """Read one origin only after the final detail verified this workspace."""
    try:
        from .workspace import LocalWorkspace
        if (not isinstance(workspace, LocalWorkspace) or workspace.store is not store or
                workspace.workspace != request.payload['workspace'] or
                not workspace.root.is_absolute() or request.payload['receiver'] is None):
            return None
        directory = home.root / _DIRECTORY
        home.files.private_directory(directory)
        key = _key(store, request)
        value, _ = _read(home.files, directory / (key + '.json'), key)
        from .connection import workspace_key
        from .records import link
        if store.head(workspace_key(workspace.workspace)) != link(request, 'registration'):
            return None
        return dict(client=value['client'], session_id=value['session_id'], directory=str(workspace.root))
    except Exception:
        return None


def inventory_origins(home, claim):
    """Claim only complete, schema-checked records in an authorized purge."""
    from .platforms.owned_install_files import present
    root = home.root / _DIRECTORY
    if not present(root):
        return
    home.files.private_directory(root)
    claim(root)
    for path in root.iterdir():
        # Only recognize a complete, verified sibling of a private publication.
        # An interrupted partial file or an unrelated file must not be erased.
        match = re.fullmatch(r'([0-9a-f]{64})\.json(?:\.prepared-[0-9a-f]{32})?', path.name)
        if match is None:
            continue  # Collected separately in the complete removal preview.
        _, digest = _read(home.files, path, match.group(1))
        claim(path, digest)
