"""Separate independent regular files from evidence needed by an ordinary Work."""
import stat
import unicodedata
from hashlib import sha256
from .codec import require
from .tree import logical_path
from .work_impact import key, managed
from .rework import PathIndex, boundary_error


class NestedRepositories:
    """Opaque directories for one ordinary Git observation, never a policy exemption."""
    def __init__(self, scope, protected, index, topology, registrations):
        from pathlib import Path
        root = Path(topology.root.path)
        known = {(row.root,row.gitdir) for row in registrations}
        self.opaque_roots = set()
        self.members = {}
        for member in topology.members:
            directory = Path(member.root.path)
            if directory != root and directory.is_relative_to(root):
                relative = directory.relative_to(root).as_posix()
                if (member.root, member.gitdir) in known:
                    self.opaque_roots.add(relative)
                else:
                    self.members[relative] = member.root
        self.sources = (scope, protected, index)
        self.required = None
        self.current = {}
        self.previous = None

    def skip(self, parts, names, identity, inspect):
        if not parts:
            return False
        path = '/'.join(parts)
        markers = [n for n in names if n.casefold()=='.git']
        if not markers:
            require(path not in self.members and (self.previous is None or path not in self.previous),
                    'structural-boundary-changed')
            return False
        require(markers==['.git'],'unsafe-git-marker')
        require(not any(n.casefold() in ('.colvia-link.json','.colvia') for n in names),
                'workspace-nested-project')
        require(logical_path(path)==path and not managed(path),'noncanonical-structural-path')
        if self.required is None:
            self.required = PathIndex(key(p) for paths in self.sources for p in paths)
        require(not self.required.overlaps(key(path)),'boundary-swallows-protected')
        token = (identity, inspect(self.members.get(path)))
        require(self.previous is None or self.previous.get(path)==token,'structural-boundary-changed')
        self.current[path] = token
        return True

    def finish_pass(self):
        # Never descend through an opaque root to rediscover a deeper worktree.
        # Only an exact path component ancestor can cover a missing member.
        from pathlib import PurePosixPath
        for path in self.members.keys() - self.current.keys():
            require(any(parent.as_posix() in self.opaque_roots or parent.as_posix() in self.current
                        for parent in PurePosixPath(path).parents), 'structural-boundary-changed')
        require(self.previous is None or self.previous==self.current,'structural-boundary-changed')
        self.previous,self.current = self.current,{}


class ReadBoundary:
    """One scan, no ambient process state. Never passed to a check or export."""
    def __init__(self, scope):
        self.strict = PathIndex(key(p) for p in scope)
        self.changing = set()
        self.departed = set()
        self.linked = set()

    def gone(self, path):
        self.mark(path)
        self.departed.add(path)

    def finish(self, result):
        """Names gone before the observation cut are absent, never an unknown live input."""
        from dataclasses import replace
        uncertain = self.changing - self.departed
        if not uncertain and not self.departed and not self.linked:
            return result
        return replace(result,linked=frozenset(self.linked),changing=tuple(sorted(uncertain)),
                       entries=tuple(e for e in result.entries if e['path'] not in self.departed),
                       stamps=tuple(s for s in result.stamps if logical_path(s.native_path) not in self.departed))

    def independent(self, path):
        folded = key(path)
        return (not managed(path) and not self.strict.overlaps(folded)
                and folded.rsplit('/', 1)[-1] not in {
                    '.gitignore', '.gitattributes', '.gitmodules', 'agents.md', 'claude.md'})

    def mark(self, path):
        require(self.independent(path), 'workspace-observation-changed')
        self.departed.discard(path)
        self.changing.add(path)

    def compare(self, before, after, measured):
        """Git membership can change between metadata discovery and content read."""
        left = {s.native_path:s for s in before}
        right = {s.native_path:s for s in after}
        require(len(left)==len(before) and len(right)==len(after),'path-collision')
        for native in left.keys() | right.keys():
            a,b = left.get(native),right.get(native)
            if a == b:
                continue
            if a and b and stat.S_ISDIR(a.mode) and (a.volume,a.file_id,a.mode) == (b.volume,b.file_id,b.mode):
                continue
            path = logical_path(native)
            if self.independent(path) and all(stat.S_ISREG(s.mode) for s in (a,b) if s):
                if a and b:
                    require(a.mode==b.mode,'workspace-observation-changed')
                if b is None:
                    if path not in self.changing:
                        self.gone(path)
                elif path not in self.departed and path not in measured:
                    self.mark(path)
            else:
                yield a,b


def _token(volume, file_id):
    # Windows includes creation time after ':'. It can change independently
    # of the file and must not mask an in-place rename. Keep v5/v6 separate.
    require(isinstance(file_id,str) and isinstance(volume,str), 'outside-scope-change')
    native_id = file_id.partition(':')[0]
    require(native_id and volume,'outside-scope-change')
    return sha256((volume + '\0' + native_id).encode()).digest()


def _fingerprint(snapshot, stamp):
    require(stamp.volume and
            stamp.volume == (snapshot.native_volume or snapshot.root.volume),
            'outside-scope-change')
    return _token(snapshot.root.volume, stamp.file_id)


def file_ids(snapshot, paths, *, physical=False):
    """Evidence of a possible move, never permission to read or approve a file."""
    if not paths:
        return {}
    wanted = set(paths)
    found = {}
    for stamp in snapshot.inventory:
        # Only compare to names already validated by the observation.
        path = unicodedata.normalize('NFC', stamp.native_path)
        if path not in wanted:
            continue
        require(stat.S_ISREG(stamp.mode) and stamp.volume and stamp.file_id
                and stamp.volume == (snapshot.native_volume or snapshot.root.volume)
                and path not in snapshot.linked and path not in found, 'outside-scope-change')
        found[path] = (_fingerprint(snapshot, stamp).hex() if physical else
                       sha256((snapshot.root.volume + '\0' + stamp.file_id).encode()).hexdigest())
    require(found.keys() == wanted, 'outside-scope-change')
    return found


def check_moves(sources, targets):
    require(set(sources.values()).isdisjoint(targets.values()), 'outside-scope-change')


# Match exact raw bytes only. This never changes physical identity checks.
_LAYOUT_ONLY = frozenset((len(b), sha256(b).hexdigest()) for b in
                         (b' ', b'\t', b'\n', b'\r', b'\r\n', b'\n\n', b'\r\n\r\n'))


def content_boundary(old, new, scope, changing=(), *, complete, reference=None):
    """Only a nonempty removed body is independent evidence of a transfer."""
    reference = old if reference is None else reference
    absent = old.keys() - new.keys() - set(changing)
    removed = {False:{}, True:{}}
    for p in absent:
        item = old[p]
        if item['kind'] == 'regular' and (not complete or
                (item['size'] and (item['size'], item['sha256']) not in _LAYOUT_ONLY)):
            removed[p in scope][item['sha256']] = p
    for p, item in new.items():
        inside = p in scope
        if (inside or complete) and item != reference.get(p) and item.get('sha256') in removed[not inside]:
            boundary_error('content', p if inside else removed[True][item['sha256']])


def recheck(first, last, scope, baseline=None, earlier=(), *, provisional=False, complete=False, stable=()):
    """Compare the strict inputs at publication, without extending the review cut."""
    from .work_impact import check_names
    before = {e['path']:e for e in first.entries}
    after = {e['path']:e for e in last.entries}
    changed = {p for p in before.keys() | after.keys() if before.get(p)!=after.get(p)}
    changed.update(first.changing)
    changed.update(last.changing)
    # Do not let a new alias disappear behind identical file bytes.
    require(not (last.linked - first.linked) and not changed.intersection(last.linked | first.linked),
            'workspace-observation-changed')
    # The output was already captured at the first cut. A new, unrelated
    # transient seen only there is still disclosed in the submitted review.
    # Only new observations carry move evidence. Do not reinterpret old plans.
    sources = file_ids(first, first.changing) if baseline is None else earlier
    if complete:
        # An outside file may have appeared only after the original plan.
        # Even a same-byte replacement during capture must not change sides.
        if first.inventory != last.inventory:
            compare_inventories(inventory(first),inventory(last),scope)
    elif sources:
        if isinstance(sources, dict):
            check_moves(sources, file_ids(last, scope & after.keys()))
        else:
            require(not (set(sources) - after.keys() - set(last.changing)),
                    'workspace-observation-changed')
    if not changed:
        return
    if stable:
        guard = PathIndex(key(p) for p in stable)
        require(not any(guard.overlaps(key(p)) for p in changed), 'workspace-observation-changed')
    boundary = ReadBoundary(scope)
    check_names(before,after,scope, separate=complete)
    from .outside_review import requires_stability
    # A previously excluded name is not permission for a second, different edit.
    require(not any(requires_stability(p) or any(d[p].get('mode')=='100755' for d in (before,after) if p in d)
                    for p in changed), 'workspace-observation-changed')
    # A raced executable might have no body entry on either pass.
    if first.changing or last.changing:
        require(not any(stat.S_ISREG(s.mode) and s.mode & 0o111 and logical_path(s.native_path) in changed
                        for snap in (first,last) for s in snap.inventory),'workspace-observation-changed')
    stamps = {logical_path(s.native_path):s for s in first.stamps}
    latest = {logical_path(s.native_path):s for s in last.stamps}
    for p in changed & stamps.keys() & latest.keys():
        a,b = stamps[p],latest[p]
        require(a.mode==b.mode,'workspace-observation-changed')
        if (a.volume,a.file_id,a.size,a.mtime_ns)==(b.volume,b.file_id,b.size,b.mtime_ns):
            require(before.get(p)==after.get(p),'workspace-observation-changed')
    require(all(boundary.independent(p) and
                all(d[p]['kind']=='regular' for d in (before,after) if p in d)
                for p in changed), 'workspace-observation-changed')
    # A formerly separate file must not become a source for a scoped write.
    if baseline is not None:
        original = {e['path']:e for e in baseline}
        # A provisional listing can return a cached baseline body. If the
        # uncached read disproves it, no exclusion was shown for this path.
        disclosed = set(first.changing) | set(earlier)
        if provisional:
            for p in (changed & before.keys() & original.keys()) - disclosed:
                if before[p] != original[p]:
                    continue
                # A verified NTFS listing followed by a distinguishable save
                # is different from two contradictory reads of one stamp.
                a, b = stamps.get(p), latest.get(p)
                require(a and b and getattr(a, 'attributes', None) is not None
                        and a.attributes == getattr(b, 'attributes', None)
                        and a.volume == b.volume and
                        (a.file_id, a.size, a.mtime_ns) != (b.file_id, b.size, b.mtime_ns),
                        'workspace-observation-changed')
        content_boundary(original, after, scope, last.changing, complete=complete)
        content_boundary(before, after, scope, last.changing, complete=complete, reference=original)


# SHA-256 truncated to 128 bits is a veto only. No match grants any authority.
# Deterministic ranges let successive plans share unchanged immutable pages.
_KEY = 16
_WIDTH = 2 * _KEY
_PAGE = 32768


def _path_key(path):
    # A later explicit scope extension may authorize edits at this exact path.
    return sha256(path.encode('utf-8')).digest()[:_KEY]


def source_pages(snapshot, scope):
    """Index only observed regular files. Never walk excluded directories."""
    from collections import defaultdict
    wanted = {e['path'] for e in snapshot.entries if e['kind'] == 'regular'}
    wanted.update(snapshot.changing)
    wanted.difference_update(scope)
    if not wanted:
        return ()
    buckets = defaultdict(list)
    split = len(wanted) > 4096
    for stamp in snapshot.inventory:
        if not stat.S_ISREG(stamp.mode):
            continue
        # Only compare to names already validated by the observation.
        path = unicodedata.normalize('NFC', stamp.native_path)
        if path not in wanted:
            continue
        wanted.remove(path)
        token = _fingerprint(snapshot, stamp)[:_KEY] + _path_key(path)
        buckets[token[0] >> 2 if split else 0].append(token)
    require(not wanted, 'outside-scope-change')
    pages = []
    for _, bucket in sorted(buckets.items()):
        bucket.sort()
        for i in range(0, len(bucket), _PAGE):
            pages.append(b''.join(bucket[i:i+_PAGE]))
    return tuple(pages)


def _decode_page(payload):
    import base64, binascii
    require(set(payload) == {'links','ids'} and payload['links'] == {} and
            type(payload['ids']) is str, 'invalid-observation')
    try:
        raw = base64.b64decode(payload['ids'], validate=True)
    except (ValueError,binascii.Error):
        require(False,'invalid-observation')
    require(0 < len(raw) <= _WIDTH*_PAGE and len(raw) % _WIDTH == 0 and
            base64.b64encode(raw).decode() == payload['ids'], 'invalid-observation')
    return raw


def page_schema():
    from .graph import Schema
    return Schema('observation.files',1,{},_decode_page,{})


class Inventory(tuple):
    """Unlike v7/v8 external-only pages, these include approved files too."""


def complete(obj):
    return obj.ref.version in (9, 10)


def inventory(snapshot):
    return Inventory(source_pages(snapshot, ()))


def stored_pages(baseline, load):
    """Reject missing or malformed evidence. Older baselines never had pages."""
    from .codec import decode_envelope
    pages = []
    for index in baseline.payload['links'].get('files', ()):
        ref = baseline.edges[index].ref
        require((ref.kind,ref.version)==('observation.files',1), 'invalid-observation')
        obj = decode_envelope(ref,load(ref))
        require(not obj.edges,'invalid-observation')
        pages.append(_decode_page(obj.payload))
    return Inventory(pages) if complete(baseline) else tuple(pages)


def reject_moves(pages, targets, *, scope=None):
    if not pages or not targets:
        return
    allowed = {_path_key(p) for p in scope} if scope is not None else set()
    probes = {}
    for path, token in targets.items():
        key = bytes.fromhex(token)[:_KEY]
        if key in probes:
            boundary_error('identity', path)
        probes[key] = path
    def verify(path, source):
        if source != _path_key(path) and source not in allowed:
            boundary_error('identity', path)
    for raw in pages:
        if len(probes) > 12:
            for i in range(0, len(raw), _WIDTH):
                path = probes.get(raw[i:i+_KEY])
                if path is not None:
                    verify(path, raw[i+_KEY:i+_WIDTH])
        else:
            for token, path in probes.items():
                start = raw.find(token)
                while start >= 0:
                    if start % _WIDTH == 0:
                        verify(path, raw[start+_KEY:start+_WIDTH])
                    start = raw.find(token,start+1)


def scoped_tokens(pages, scope, entries=None, changing=()):
    """Resolve the currently approved names, including later scope grants."""
    wanted = {_path_key(p):p for p in scope}
    expected = None
    if entries is not None:
        expected = {_path_key(e['path']) for e in entries if e['kind']=='regular'}
        expected.update(_path_key(p) for p in changing)
    result = {}
    for raw in pages:
        for i in range(0,len(raw),_WIDTH):
            name = raw[i+_KEY:i+_WIDTH]
            if expected is not None:
                require(name in expected, 'invalid-observation')
                expected.remove(name)
            if name in wanted:
                result[wanted[name]] = raw[i:i+_KEY].hex()
    require(not expected, 'invalid-observation')
    return result


def compare_inventories(first, last, scope, *, before=None, after=None, earlier=(), later=()):
    """The same boundary for live checks and immutable replay. No fresh file reads."""
    start = scoped_tokens(first, scope, before, earlier)
    end = scoped_tokens(last, scope, after, later)
    reject_moves(first, end, scope=scope)
    reject_moves(last, start, scope=scope)


def check_snapshot(pages, snapshot, scope):
    if isinstance(pages, Inventory):
        current = inventory(snapshot)
        compare_inventories(pages, current, scope)
        return current
    if not pages:
        return {}
    existing = set()
    for entry in snapshot.entries:
        if entry['path'] in scope:
            require(entry['kind'] == 'regular', 'opaque-edit-not-supported')
            existing.add(entry['path'])
    targets = file_ids(snapshot,existing,physical=True)
    reject_moves(pages,targets)
    return targets

def check_selected(pages, volume, stamps, entries, scope):
    require(stamps.keys() == {e['path'] for e in entries if e['kind']=='regular'},
            'file-observation-changed')
    tokens = {p:_token(volume,s.file_id)[:_KEY].hex() for p,s in stamps.items()}
    reject_moves(pages, tokens, scope=scope if isinstance(pages, Inventory) else None)
    return tokens
