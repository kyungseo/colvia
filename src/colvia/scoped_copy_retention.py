"""Retire closed editing copies only from an attested creation inventory."""

from hashlib import sha256

from .codec import RecordError, canonical_bytes, decode_canonical
from .platforms.owned_install_files import _info, checked_directory, directory_pin

EDITING_COPY_PIN = 'editing_copy_inventory_sha256'
_LIMIT = 128 * 1024


class EditingCopies:
    def __init__(self, files, scope, start):
        self.files = files
        self.scope = scope
        self.root = scope / 'editing'
        self.path = scope / 'edit-ownership.json'
        self.start = start
        self.entries = {}
        self.parents = {}

    def remember(self, path, _body):
        try:
            node = _info(self.files, path)
            if node['kind'] == 'file':
                name = path.relative_to(self.root).as_posix()
                if path.parent not in self.parents:
                    live = self.files.directory_identity(path.parent)
                    pin = directory_pin(self.files, path.parent, live, 'lifecycle-parent-changed')
                    self.parents[path.parent] = live, pin
                live, pin = self.parents[path.parent]
                identity = node['identity']
                if pin != live:
                    # A regular file and its pinned parent must share the mount.
                    if len(identity) != 3 or identity[0] != live[0]:
                        return
                    identity = [pin[0], *identity[1:]]
                self.entries[name] = [identity, pin]
        except (OSError, RecordError):
            pass

    def save(self):
        if not self.entries:
            return None
        try:
            raw = canonical_bytes({'start': self.start, 'files': self.entries})
            if len(raw) > _LIMIT:
                return None
            self.files.create(self.path, raw)
        except (OSError, RecordError):
            return None
        return sha256(raw).hexdigest()

    def retire(self, pin, reproducible):
        if pin is None:
            return
        try:
            raw = self.files.read(self.path, _LIMIT)
            if sha256(raw).hexdigest() != pin:
                return
            evidence = decode_canonical(raw)
            if type(evidence) is not dict or evidence.get('start') != self.start:
                return
            entries = evidence.get('files')
            if type(entries) is not dict:
                return
        except (OSError, RecordError):
            return
        # Use only caller-enumerated approved paths. The saved inventory never
        # supplies a path and never grants permission to remove a whole tree.
        for name, body in reproducible.items():
            ownership = entries.get(name)
            if (type(ownership) is not list or len(ownership) != 2 or
                    any(type(identity) is not list for identity in ownership)):
                continue
            path = self.root / name
            try:
                identity, pin = ownership
                live = checked_directory(self.files, path.parent, pin, 'lifecycle-parent-changed')
                if pin != live:
                    if len(identity) != 3 or identity[0] != pin[0]:
                        continue
                    identity = [live[0], *identity[1:]]
                self.files.remove_failed_check_input(path, body, identity, live)
            except (OSError, RecordError):
                # A missing, changed, locked or replaced copy is not ours to retire.
                continue
