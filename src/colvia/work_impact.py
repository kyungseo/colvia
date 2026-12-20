"""Evidence for scoped work. Exclusion never authorizes reading or executing a change."""
import hashlib
import re
import unicodedata

from .codec import require


def managed_guides(root):
    from .guide_blocks import read_guide, MARK, _section
    digest = hashlib.sha256(b'colvia:guide-blocks:1\0')
    for name in ('AGENTS.md', 'CLAUDE.md'):
        data = read_guide(root / name)
        if data and MARK in data:
            section = _section(data)
            require(section is not None, 'outside-scope-change')
            digest.update(name.encode() + b'\0' + hashlib.sha256(section[1]).digest())
    return digest.hexdigest()


def key(path):
    return unicodedata.normalize('NFKC',path).casefold()


def managed(path):
    parts = key(path).split('/')
    return (any(part in {'.git','.colvia','.colvia-link.json'} for part in parts)
            or parts[0] in {'colvia','colvia.cmd','colvia.ps1','colvia.exe'})


def check_names(old, new, scope, *, separate=False):
    from .rework import PathIndex
    names = {}
    targets = PathIndex(key(p) for p in scope)
    for path in old.keys() | new.keys() | set(scope):
        folded = key(path)
        prior = names.setdefault(folded, path)
        if prior != path:
            # Only a rename between cuts, never two simultaneous spellings.
            require(separate and not targets.overlaps(folded) and not managed(path)
                    and not any(prior in table and path in table for table in (old, new)),
                    'outside-scope-change')
        if path not in scope and old.get(path) != new.get(path):
            require(not targets.overlaps(folded) and not managed(path), 'outside-scope-change')


def policy_paths(plan, old, new):
    paths = frozenset(plan.payload['scope'])
    if plan.ref.version != 4 or 'git_basis' not in plan.payload:
        return paths
    return paths.union(s.origin.removeprefix('workspace:') for policy in (old,new)
                       for s in policy.sources if s.origin.startswith('workspace:')
                       and s.origin.removeprefix('workspace:').split('/')[-1] == '.gitignore')


def _batches(paths):
    batch, size = [], 0
    for name in paths:
        length = len(name.encode()) + 4
        if batch and size + length > 12000:
            yield batch
            batch, size = [], 0
        batch.append(name)
        size += length
    if batch:
        yield batch


def _collect_objects(data, objects, *, staged, rule_paths=None):
    # -v --stage: status mode oid stage; ls-tree: mode type oid.
    for row in data.split(b'\0'):
        if not row:
            continue
        header, sep, name = row.partition(b'\t')
        fields = header.split()
        require(sep and len(fields) == (4 if staged else 3), 'git-observation-unavailable')
        # ls-files also returns descendants of a directory pathspec.
        if rule_paths is not None:
            path = unicodedata.normalize('NFC',name.decode('utf-8','surrogateescape'))
            if path not in rule_paths:
                continue
        if staged:
            require(fields[3] == b'0','ordinary-git-basis-changed')
        mode = fields[1] if staged else fields[0]
        if mode == b'160000':
            continue  # An opaque gitlink's commit belongs to another repository.
        oid = fields[2]
        require(re.fullmatch(rb'[0-9a-f]{40}|[0-9a-f]{64}',oid), 'git-observation-unavailable')
        objects[oid] = b'tree' if mode == b'040000' else b'blob'


def _check_objects(git, root, objects):
    if not objects:
        return
    # One metadata query for all distinct objects. Never read file contents.
    query = b''.join(oid+b'\n' for oid in objects)
    expected = b''.join(oid+b' '+kind+b'\n' for oid,kind in objects.items())
    result = git._run(root,('cat-file','--batch-check=%(objectname) %(objecttype)'),input_bytes=query)
    require(not result.stderr and result.stdout == expected,'git-observation-unavailable')


def git_basis(workspace, paths, *, expected_head=None, policy='', new_plan=False, ordinary=False):
    """A branch identifies the destination. Detached checkouts require the exact commit."""
    git, root = workspace.git, workspace.root
    ref = git.review_ref(root)
    oid, branch = ref.split(b'\0')
    head = oid.removeprefix(b'HEAD ').decode('ascii')
    require(re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}',head)
            and (expected_head is None or expected_head == head), 'git-observation-changed')
    evidence = hashlib.sha256(b'colvia:scope-git:v1\0')
    def add(data):
        evidence.update(len(data).to_bytes(8,'big'))
        evidence.update(data)
    add(ref if branch == b'detached' else branch)
    add(policy.encode())
    paths = sorted(set(paths))
    require(paths, 'invalid-scope')
    objects = {}
    for batch in _batches(paths):
        raw = b''.join(p.encode() + b'\0' for p in batch)
        add(raw)
        listed = git._run(root,('--literal-pathspecs','ls-files','--stage','-v','-z','--',*batch))
        stage = listed.stdout
        if new_plan:
            require(not listed.stderr,'git-observation-unavailable')
            _collect_objects(stage,objects,staged=True)
        for row in stage.split(b'\0'):
            if row:
                require(row.partition(b'\t')[0].endswith(b' 0'), 'ordinary-git-basis-changed')
        add(stage)
        tree = b''
        if head.strip('0'):
            revision = head+'^{commit}' if new_plan else head
            listing = git._run(root,('--literal-pathspecs','ls-tree','-z',revision,'--',*batch))
            tree = listing.stdout
            if new_plan:
                require(not listing.stderr,'git-observation-unavailable')
                _collect_objects(tree,objects,staged=False)
        add(tree)
        # Only ordinary file observation can use Git's effective attributes
        # after a grammar warning. Keep hashing the actual output, also on resume.
        options = {'ordinary_attributes':True} if ordinary else {}
        add(git._run(root,('check-attr','--all','-z','--stdin'),input_bytes=raw,**options).stdout)
    add(b''.join(p.encode()+b'\0' for p in sorted(git.ignored(root,paths))))
    if new_plan:
        # Never mix supplemental index rows into historical Work digests.
        # Git can use an indexed rule file even when its working copy is absent.
        from .scoped_git_attributes import _attribute_paths
        for group in _batches(_attribute_paths(paths)):
            rules = git._run(root,('--literal-pathspecs','ls-files','--stage','-v','-z','--',*group))
            require(not rules.stderr,'git-observation-unavailable')
            _collect_objects(rules.stdout,objects,staged=True,
                             rule_paths={unicodedata.normalize('NFC',p) for p in group})
        _check_objects(git, root, objects)
    require(ref == git.review_ref(root), 'git-observation-changed')
    return evidence.hexdigest()


def structural_names(before, after, items):
    """Flag structural exclusions without exposing a target or reading a body."""
    from .rework import PathIndex
    paths = {i['path'] for i in items}
    related = PathIndex(key(p) for p in paths)
    folded = {}
    flagged = set()
    for p in paths:
        name = key(p)
        previous = folded.setdefault(name, p)
        if previous != p:
            flagged.update((p, previous))
        if name in related.ancestors or any(parent in related.exact for parent in _parents(name)):
            flagged.add(p)
    flagged.update(e['path'] for tree in (before, after) for e in tree
                   if e['kind'] == 'symlink' and e['path'] in paths)
    return flagged


def _parents(name):
    while '/' in name:
        name = name.rpartition('/')[0]
        yield name


def check_structure(old, new, scope, root):
    """Classify changed links from immutable entries, never by following a link."""
    import base64
    from .rework import PathIndex, boundary_error
    targets = PathIndex(key(p) for p in scope)
    for table, other in ((old, new), (new, old)):
        links = {key(p) for p, e in table.items() if e['kind'] == 'symlink'}
        for path, entry in table.items():
            if entry['kind'] == 'regular' or other.get(path) == entry:
                continue
            def reject():
                boundary_error('structure', path)
            if entry['kind'] != 'symlink' or not root:
                reject()
            try:
                raw = base64.b64decode(entry['target'], validate=True).decode('utf-8')
            except (ValueError, UnicodeError):
                reject()
            # Resolve only lexical components under the recorded project root.
            # A chain, loop, escaping relative path or ambiguous native name
            # cannot be proven independent from the stored evidence.
            windows = root[1:2] == ':' or '\\' in root
            base = key(root.replace('\\', '/')).rstrip('/')
            raw = key(raw.replace('\\', '/'))
            if not raw or '\x00' in raw:
                reject()
            if windows:
                raw = raw.removeprefix('//?/').removeprefix('/??/')
                components = raw[3:] if raw[1:3] == ':/' else raw
                if raw.startswith('/') or any(':' in s or s.endswith((' ', '.')) or '~' in s
                                              for s in components.split('/') if s not in ('.','..')):
                    reject()
            if raw.startswith('/') or windows and raw[1:3] == ':/':
                raw = '/'.join([raw.split('/')[0]] +
                               [s for s in raw.split('/')[1:] if s not in ('', '.')])
                if not raw or raw == base or base.startswith(raw.rstrip('/') + '/'):
                    reject()
                if not raw.startswith(base + '/'):
                    # An external target is opaque. Never dereference it.
                    if '..' in raw.split('/') or windows:
                        reject()
                    continue
                raw = raw[len(base)+1:]
                parts = []
            else:
                if windows and ':' in raw:
                    reject()
                parts = key(path).split('/')[:-1]
            for part in raw.split('/'):
                if part in ('', '.'):
                    continue
                if part == '..':
                    if not parts:
                        reject()
                    parts.pop()
                else:
                    parts.append(part)
                    if '/'.join(parts) in links:
                        reject()
            name = '/'.join(parts)
            if not name or managed(name) or targets.overlaps(name):
                reject()
