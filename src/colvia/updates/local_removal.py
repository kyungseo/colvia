"""Prepare a short-lived removal runtime from the verified installed release.

The caller must retain the manager's response, verify the copy before executing
anything in it, and wait for the manager to exit. This is never an approval.
"""
import hashlib
import os
import re
import uuid

from ..codec import RecordError, canonical_bytes, decode_canonical, require
from ..platforms.owned_install_files import capture, present, remove_empty
from ..storage.sqlite import _token
from ..worker_state import path_namespace
from .package import _portable
from .purge import standard_account
from .removal_seed import inside_seed
from .space import ExpansionSpace, write_space
from .staging import _identity

ACTIONS = ('uninstall-preview', 'uninstall', 'purge-preview', 'purge')
_CHANGED = 'local-removal-source-changed'
_STAGE = 'local-removal-stage-changed'


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _subset(home, selected):
    slot = selected['slot']
    _token(slot)
    source = home.slots.root / 'slots' / slot
    raw = home.files.read(source / 'manifest.json', 4 * 1024**2)
    require(_digest(raw) == selected['manifest_sha256'], _CHANGED)
    manifest = decode_canonical(raw)
    expected = 'runtime/python.exe' if home.os_name == 'windows' else 'runtime/bin/python3.14'
    require((manifest['os'], manifest['architecture'], manifest['python'], manifest['manager']) ==
            (home.os_name, home.architecture, expected, 'manager.py'), _CHANGED)
    items = [v for v in manifest['inventory'] if inside_seed(v['path'])]
    paths = [_portable(v['path']) for v in items]
    path_namespace(paths + ['manifest.json'])
    require({expected, 'manager.py', 'product.py', 'installation.json',
             'lib/colvia/updates/local_removal.py'} <= set(paths), _CHANGED)
    manifest['inventory'] = items
    return source, manifest


_CONTEXT = 'local-removal.json'


def _bound_manifest(manifest, context):
    item = dict(kind='regular', path=_CONTEXT, mode='100644', size=len(context), sha256=_digest(context))
    entries = sorted([*manifest['inventory'], item], key=lambda v: v['path'].encode('utf-8'))
    return canonical_bytes(dict(manifest, inventory=entries))


def check_handoff(root, runtime, files, maintenance):
    """Bind the operation inside the inventory verified by the external launcher.

    A resumed purge may already have moved the entire account. Never reload
    a replacement installation to authenticate that recovery.
    """
    require(runtime.name == 'runtime' and runtime.parent.parent == root.parent and
            re.fullmatch(r'Colvia-local-[a-f0-9]{32}', runtime.parent.name) and
            maintenance and maintenance[0] in (*ACTIONS, 'purge-resume', 'uninstall-resume'), _STAGE)
    action, operation, receipt = maintenance
    raw = files.read(runtime / _CONTEXT, 4096)
    scope = decode_canonical(raw)
    require(isinstance(scope, dict) and scope.get('version') == 1 and
            scope.get('operation') == operation and scope.get('action') == action.removesuffix('-resume') and
            scope.get('stage') == runtime.parent.name and scope.get('root') == _digest(str(root).encode()), _STAGE)
    if action.endswith('-resume'):
        # CompleteRemoval/Uninstall also require exact existing journal + receipt.
        require(isinstance(receipt, str) and re.fullmatch('[a-f0-9]{64}', receipt), _STAGE)
    if not present(root):
        require(action == 'purge-resume', _STAGE)
    else:
        require(files.directory_identity(root) == scope.get('identity'), _STAGE)


def check_local_source(home, runtime, digest):
    """Reject a stale handoff even if a newer installation uses the same channel."""
    selected = home.slots.selection()[1]['selected']
    _, manifest = _subset(home, selected)
    context = home.files.read(runtime / _CONTEXT, 4096)
    require(decode_canonical(context).get('selected') == selected and
            _digest(_bound_manifest(manifest, context)) == digest, _CHANGED)


class _Preparation:
    def __init__(self, files, stage):
        self.files = files
        self.stage = stage
        self.dirs = {}
        self.created = []
        self.pending = None

    def directory(self, path):
        if path in self.dirs:
            return
        if path != self.stage:
            self.directory(path.parent)
            require(capture(self.files, path.parent) == self.dirs[path.parent], _STAGE)
        self.files.create_directory(path)
        self.dirs[path] = capture(self.files, path)

    def write(self, path, raw, executable=False, *, digest=None):
        self.directory(path.parent)
        parent = self.files.directory_identity(path.parent)
        require(parent == self.dirs[path.parent]['identity'][:len(parent)], _STAGE)
        with self.files.create_stream(path, executable=executable) as out:
            identity = _identity(out, self.files, path)
            self.pending = (path, raw)
            self.created.append((path, identity, parent, len(raw), digest or _digest(raw)))
            require(out.write(raw) == len(raw), 'lifecycle-short-write')

        self.pending = None

    def rollback(self):
        # No tree walk or name-based cleanup. A replaced node is never ours.
        for path, identity, parent, size, digest in reversed(self.created):
            raw = self.files.read(path, size)
            if self.pending and self.pending[0] == path:
                require(self.pending[1].startswith(raw), _STAGE)
            else:
                require(len(raw) == size and _digest(raw) == digest, _STAGE)
            self.files.remove_failed_check_input(path, raw, identity, parent)
        for path, node in reversed(self.dirs.items()):
            if path != self.stage:
                remove_empty(self.files, path, node)
        if self.stage in self.dirs:
            # The account's application directory need not be owner-only.
            require(capture(self.files, self.stage) == self.dirs[self.stage], _STAGE)
            if hasattr(self.files, 'api'):
                from ..storage.windows import local_path
                with self.files.api.ancestors(self.stage):
                    require(capture(self.files, self.stage) == self.dirs[self.stage], _STAGE)
                    self.files.api.ok(self.files.api.RemoveDirectoryW(local_path(self.stage)))
            else:
                os.rmdir(self.stage)


def prepare(entry, action, operation):
    home = entry.home
    standard_account(home.root, home.os_name)
    require(action in ACTIONS, 'uninstall-maintenance-invalid')
    _token(operation)
    if action.startswith('purge'):
        require(re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', operation), 'purge-operation-id')
    else:
        require(len(operation) <= 110, 'uninstall-operation-limit')
    files = home.files
    stage = home.root.parent / ('Colvia-local-' + uuid.uuid4().hex)
    runtime = stage / 'runtime'
    created = _Preparation(files, stage)
    try:
        with entry.lease.hold():
            selected = entry.lease.selection['selected']
            source, manifest = _subset(home, selected)
            home_id = files.directory_identity(home.root)
            context = canonical_bytes(dict(version=1, root=_digest(str(home.root).encode()), identity=home_id,
                                           selected=selected, action=action, operation=operation, stage=stage.name))
            raw = _bound_manifest(manifest, context)
            items = manifest['inventory']
            space = ExpansionSpace(stage.parent)
            space.remaining += sum(space.allocated(v['size']) for v in items) + space.allocated(len(raw)) + space.allocated(len(context))
            space.check()
            with write_space(stage.parent, 'slot-expand', expansion=space):
                for item in items:
                    size = item['size']
                    space.before_file(size)
                    with files.read_stream(source / item['path'], size) as stream:
                        data = stream.read(size + 1)
                    require(len(data) == size and _digest(data) == item['sha256'], _CHANGED)
                    created.write(runtime / item['path'], data, item['mode'] == '100755', digest=item['sha256'])
                    space.progress(size)
                    space.finish_file(size)
                created.write(runtime / _CONTEXT, context)
                created.write(runtime / 'manifest.json', raw)
            require(files.directory_identity(home.root) == home_id and
                    capture(files, stage) == created.dirs[stage] and
                    capture(files, runtime) == created.dirs[runtime], _STAGE)
            result = dict(version=1, action=action, operation=operation,
                          os=home.os_name, architecture=home.architecture, stage=str(stage),
                          python=manifest['python'], manager=manifest['manager'], manifest_sha256=_digest(raw),
                          slot=selected['slot'], source_manifest_sha256=selected['manifest_sha256'],
                          home_identity=home_id, stage_identity=created.dirs[stage]['identity'])
            result['binding_sha256'] = _digest(canonical_bytes(result))
        return result
    except BaseException as exc:
        try:
            created.rollback()
        except (OSError, RecordError, ValueError):
            error = RecordError('local-removal-preparation-retained')
            error.preparation = stage.name
            raise error from exc
        raise


def preview(entry, action, operation, *, exclude=False):
    """Inspect in place. The removal engines acquire their own exclusive locks."""
    from ..manager_entry import update_configuration
    from .installation import configuration
    from .purge import CompleteRemoval
    from .uninstall import Uninstall

    require(action in ('purge-preview', 'uninstall-preview') and
            (not exclude or action == 'purge-preview'), 'uninstall-maintenance-invalid')
    home = entry.home
    standard_account(home.root, home.os_name)
    entry.lease.check()
    selected = entry.lease.selection['selected']
    source = home.slots.root / 'slots' / selected['slot']
    config = configuration(home.files, source)
    own = update_configuration(home)
    require(all(own[k] == config[k] for k in ('channel', 'metadata_url', 'target_url', 'target')),
            'installation-channel-changed')
    if action == 'purge-preview':
        removal = CompleteRemoval(home.root, home.files, home.os_name, home.architecture, operation)
        result = removal.preview(exclude)
    else:
        result = Uninstall(home).preview(operation)
    entry.lease.check()
    return result
